"""Typed gate application service: lock, prepare, execute, record, and return."""

from __future__ import annotations

import json
import multiprocessing
import multiprocessing.connection
import os
import signal
import sys
import threading
import time
from collections.abc import Callable, Iterable, Iterator, Mapping
from contextlib import ExitStack, contextmanager
from contextvars import ContextVar
from dataclasses import asdict, dataclass, replace
from pathlib import Path, PurePosixPath
from typing import Any, cast

from heddle.contracts import operations as ops
from heddle.contracts.gate_execution import (
    FALLBACK_FAILURE_REASONS,
    NEON_FALLBACK_REASONS,
    model_fallback,
    model_selection_refusal,
)
from heddle.contracts.operations import RunGate, RunGates
from heddle.contracts.result import (
    LAUNCH_REFUSAL_CAUSES,
    Diagnostic,
    ExitCode,
    HeddleError,
    HeddleResult,
    NextAction,
    Severity,
)
from heddle.contracts.review_assignments import (
    ArtifactRef,
    CanonicalReview,
    EngineFailure,
    RetainedReview,
    ReviewAssignment,
    ReviewAttempt,
    UsableReviewCapture,
)
from heddle.contracts.schemas import (
    REVIEW_LAUNCH_MODES,
    WORKSPACE_REVIEWS_DIR,
    WORKSPACE_STATE,
    normalize_decision_route,
)
from heddle.gate import entry
from heddle.gate.preparation import (
    AntigravityInputTooLarge,
    delivery_projection,
    gate_scope,
    legacy_input_hash,
    prepared_validation_error,
)
from heddle.gate.registry import GATES, VERDICT_PRODUCING_GATES
from heddle.gate.types import (
    CLEANUP_WARNING,
    FailureReason,
    GateCanonicalReview,
    GateEngineFailure,
    GateExecutionConfig,
    GateInvocationOverrides,
    GateOutcome,
    GateReportFinding,
    GateType,
    PreparedGateRun,
    ResolvedGateInvocation,
    failure_category,
)
from heddle.kernel.model import FeatureSnapshot, resolve_snapshot
from heddle.kernel.project_config import KernelError, ProjectConfig, feature_state_path
from heddle.kernel.readiness import (
    implementation_pending,
    implementation_pending_details,
    implementation_pending_text,
)
from heddle.kernel.source_manifest import ObservedPath, SourceEvidence
from heddle.kernel.state import GateRun, StateFile
from heddle.runtime import recording
from heddle.runtime.cli_args import parse_gate_options
from heddle.runtime.clock import utc_now_minutes as _utc_now
from heddle.runtime.clock import utc_now_seconds
from heddle.runtime.diagnostics import kernel_error_result
from heddle.runtime.feature_context import (
    ResolvedSnapshotContext,
    ResolveFeatureFailure,
    resolve_snapshot_from_cwd,
)
from heddle.runtime.locking import prepare_state_recording_lock
from heddle.runtime.output import emit_envelope
from heddle.runtime.readiness import (
    current_launch_set,
    readiness_failure,
    select_review_milestone,
)
from heddle.runtime.review_launch import LaunchMember, LaunchSet

# the handler-owned code→exit mapping for the run-gate read surface
# (resolution failures); mirrors status/orient's read-surface mapping.
_RESOLUTION_EXITS: Mapping[str, ExitCode] = {
    "feature-ambiguous": ExitCode.USAGE,
    "usage": ExitCode.USAGE,
    "workspace-invalid": ExitCode.FATAL,
}
# A recorded verdict is a completed review, so an unconverged one is advisory:
# exit 3 stays reserved for a failed (`ok: false`) run.
_VERDICT_EXITS: Mapping[str, ExitCode] = {
    "fail": ExitCode.ADVISORY,
    "pass_with_conditions": ExitCode.ADVISORY,
    "pass": ExitCode.OK,
}
# One progress line per interval while a provider runs, so a long review
# shows which slots are still working without flooding stderr.
_PROGRESS_INTERVAL_S = 60.0
# How long a worker that ended its result without an outcome gets to exit
# before its launches are reaped; one still running is reaped after the batch.
_WORKER_EXIT_GRACE_S = 5.0
# Advice about the selected review inputs' Git status. It is printed before a
# gate runs or reuses a result, so the human summary does not repeat it.
_LAUNCH_ADVICE_CODE = "review-input-git-status"
# An unrecorded publication that a fresh provider call will not reuse.
_UPGRADE_ADVICE_CODE = "unrecorded-review-incompatible"
# Private files a published attempt left behind, whether or not its review is
# used. Admission and recovery only collect these notes, so they never decide
# eligibility. RunGate and RunGates report each once, whatever they return.
_CLEANUP_ADVICE_CODE = "private-input-cleanup"
_CLEANUP_NOTES: ContextVar[dict[str, None] | None] = ContextVar(
    "gate_cleanup_notes", default=None
)
# The one refusal a batch reaches only after recording recovered attempts.
_SIZE_REFUSAL_CODE = "antigravity-input-too-large"
_LOG_SUFFIX = ".log"
_SUMMARY_SUFFIX = ".gate-summary.json"
_PHASE6_ACTIONABLE_KEYS = (
    "critical/implement",
    "important/implement",
    "critical/unknown",
    "important/unknown",
)


class _GateLockDrift(Exception):
    """The queued lock no longer names the refreshed mutable gate context."""

    def __init__(self, context: Any) -> None:
        super().__init__("gate lock identity changed while waiting")
        self.context = context


_USAGE = (
    "usage: heddle run-gate <gate> [--feature <slug>] "
    "[--cli claude|codex|antigravity] "
    "[--model <id>] [--reasoning-effort low|medium|high|xhigh] [--json]"
)
_BATCH_USAGE = "usage: heddle run-gates [--feature <slug>] [--json]"


def requires_codex_lane(required_gates: tuple[str, ...]) -> bool:
    """Whether any required gate's registry default lane is Codex.

    The drive startup probe's query — answered here so the driver reaches
    gate metadata only through its sanctioned ``heddle.runtime.gate_run``
    seam instead of importing the engine registry."""
    for gate in required_gates:
        gate_type = GATES.get(gate)
        if gate_type is not None and gate_type.default_cli == "codex":
            return True
    return False


def review_projection(snapshot: FeatureSnapshot) -> dict[str, Any]:
    """The driver reads the same qualified current matrix through its runtime seam."""
    if snapshot.state.feature_policy is None:
        return {}
    from heddle.kernel.project_config import load_project_config_from_cwd
    from heddle.runtime.review_assignments import projection

    return projection(load_project_config_from_cwd(), snapshot)


def run_gate(argv: list[str]) -> int:
    """Entry point for ``heddle run-gate`` (the dispatcher routes here)."""
    json_mode, parsed, failure = _parse(argv)
    if failure is not None:
        return _emit(failure, json_mode)
    assert parsed is not None
    from heddle.runtime.application import execute

    return _emit(execute(parsed), json_mode)


def run_gates(argv: list[str], json_mode: bool) -> int:
    """Decode the closed batch command served by the generic dispatcher."""
    feature: str | None = None
    index = 0
    while index < len(argv):
        token = argv[index]
        if token != "--feature":
            return _emit(
                _usage(f"unsupported run-gates argument {token!r}", _BATCH_USAGE),
                json_mode,
            )
        if feature is not None or index + 1 >= len(argv):
            return _emit(_usage("invalid --feature option", _BATCH_USAGE), json_mode)
        feature = argv[index + 1]
        index += 2
    return _emit(execute_gates(RunGates(feature=feature)), json_mode)


def _parse(
    argv: list[str],
) -> tuple[bool, RunGate | None, HeddleResult | None]:
    tokens = [token for token in argv if token != "run-gate"]
    json_mode = "--json" in tokens
    rest = [token for token in tokens if token != "--json"]
    options, failure = parse_gate_options(rest, usage=_USAGE)
    if failure is not None:
        return json_mode, None, failure
    assert options is not None
    if len(options.positionals) != 1:
        return (
            json_mode,
            None,
            _usage(
                "run-gate takes exactly one <gate> argument",
                _USAGE,
            ),
        )
    return (
        json_mode,
        RunGate(
            gate=options.positionals[0],
            cli=options.cli,
            model=options.model,
            reasoning_effort=options.reasoning_effort,
            feature=options.feature,
        ),
        None,
    )


def _resolve_invocation(
    snapshot: FeatureSnapshot,
    config: ProjectConfig,
    gate_type: GateType,
    parsed: RunGate,
) -> ResolvedGateInvocation:
    overrides = GateInvocationOverrides(
        cli=cast(Any, parsed.cli),
        model=parsed.model,
        reasoning_effort=cast(Any, parsed.reasoning_effort),
    )
    from heddle.runtime.review_assignments import resolve_invocation

    return resolve_invocation(snapshot, config, gate_type, overrides, admit=True)


def execute_gate(parsed: RunGate) -> HeddleResult:
    """Resolve a lock identity, then perform the authoritative read under it."""
    return _reporting_cleanup(lambda: _execute_gate(parsed))


def _reporting_cleanup(run: Callable[[], HeddleResult]) -> HeddleResult:
    """Run one RunGate or RunGates command, then add each private input cleanup
    note its admission and recovery collected to whatever it returns, once:
    a refusal, a recording failure or a recovered response alike."""
    notes: dict[str, None] = {}
    token = _CLEANUP_NOTES.set(notes)
    try:
        result = run()
    finally:
        _CLEANUP_NOTES.reset(token)
    added = tuple(
        diagnostic
        for diagnostic in _cleanup_diagnostics(notes)
        if diagnostic not in result.diagnostics
    )
    if not added:
        return result
    return replace(result, diagnostics=(*result.diagnostics, *added))


def _report_cleanup(notes: Iterable[str]) -> None:
    """Collect cleanup notes for the command's result, without deciding anything."""
    collected = _CLEANUP_NOTES.get()
    if collected is not None:
        collected.update(dict.fromkeys(notes))


def _report_remnants(outcome: GateOutcome) -> None:
    """Name the private files a ready completion's attempt left behind, from
    the inventory validated with it, whether or not it is ever recorded.
    Notes are collected once each, so a completion reported again at another
    boundary adds nothing."""
    _report_cleanup(entry.private_remnant_notes(outcome.artifacts))


def _execute_gate(parsed: RunGate) -> HeddleResult:
    gate_type = GATES.get(parsed.gate)
    if gate_type is None:
        return _usage(
            f"unknown or retired gate {parsed.gate!r}",
            "run `heddle help` for the gate surface",
        )
    resolved = resolve_snapshot_from_cwd(parsed.feature, writable=True)
    if isinstance(resolved, ResolveFeatureFailure):
        return kernel_error_result(
            resolved.error,
            exit_codes=_RESOLUTION_EXITS,
            diagnostics=resolved.diagnostics,
            include_feature_switch_action=False,
        )
    _recover_departed_launches(resolved)
    decodes = entry.ReviewDecodes()
    try:
        with decodes.reading(resolved.snapshot):
            pending = _retained_reuse(resolved, parsed)
        if pending is not None:
            return pending
        invocation = _resolve_invocation(
            resolved.snapshot, resolved.config, gate_type, parsed
        )
    except KernelError as error:
        return kernel_error_result(
            error,
            exit_codes=_RESOLUTION_EXITS,
            include_feature_switch_action=False,
        )
    try:
        milestone_id = None
        if gate_type.requires_milestone:
            with decodes.reading(resolved.snapshot):
                milestone_id = select_review_milestone(
                    resolved.config, resolved.snapshot, parsed.gate
                )
        context = entry.build_gate_lock_context(
            resolved.snapshot, resolved.config, gate_type, milestone_id=milestone_id
        )
    except (KernelError, OSError, UnicodeDecodeError, MemoryError) as error:
        typed_error = (
            error
            if isinstance(error, KernelError)
            else KernelError(
                code="workspace-invalid",
                message=f"gate context could not be constructed: {error}",
                hint=(
                    "restore readable UTF-8 plan and feature-spec inputs, "
                    "then rerun the gate"
                ),
            )
        )
        return readiness_failure(typed_error, resolved.diagnostics)
    try:
        prepare_state_recording_lock(
            resolved.config.root / resolved.snapshot.workspace / WORKSPACE_STATE
        )
    except (KernelError, OSError) as error:
        typed_error = (
            error
            if isinstance(error, KernelError)
            else KernelError(
                code="workspace-invalid",
                message=f"state lock metadata could not be prepared: {error}",
                hint="restore writable state-lock metadata, then rerun the gate",
            )
        )
        return kernel_error_result(
            typed_error,
            exit_codes=_RESOLUTION_EXITS,
            diagnostics=resolved.diagnostics,
            include_feature_switch_action=False,
        )

    lock_context = context
    for _lock_attempt in range(2):
        lock_stack = ExitStack()
        try:
            held_lock_path = lock_stack.enter_context(
                entry.gate_lock_for_runtime(lock_context, invocation)
            )
        except (KernelError, OSError) as error:
            typed_error = (
                error
                if isinstance(error, KernelError)
                else KernelError(
                    code="workspace-invalid",
                    message=f"gate lock could not be acquired: {error}",
                    hint="restore writable gate-lock metadata, then rerun the gate",
                )
            )
            return kernel_error_result(
                typed_error,
                exit_codes=_RESOLUTION_EXITS,
                diagnostics=resolved.diagnostics,
                include_feature_switch_action=False,
            )
        with lock_stack:
            try:
                # `_run_locked` deliberately re-resolves the snapshot and
                # captures semantic inputs in a fresh frame. Current-milestone
                # lock selection uses metadata; all-done scope selection also
                # observes readiness before the lock and rechecks it under lock.
                return _run_locked(
                    parsed,
                    gate_type=gate_type,
                    invocation=invocation,
                    held_lock_path=held_lock_path,
                    decodes=decodes,
                )
            except _GateLockDrift as drift:
                lock_context = drift.context

    return kernel_error_result(
        KernelError(
            code="workspace-invalid",
            message="gate lock identity changed repeatedly while waiting",
            hint="rerun the gate after workflow milestone changes settle",
        ),
        exit_codes=_RESOLUTION_EXITS,
        diagnostics=resolved.diagnostics,
        include_feature_switch_action=False,
    )


@dataclass
class _BatchMember:
    parsed: RunGate
    gate_type: GateType
    invocation: ResolvedGateInvocation
    context: Any
    prepared: PreparedGateRun
    policy: _ReviewPolicy
    scope: str
    attempt: int
    reuse: str
    preparation_diagnostics: tuple[Diagnostic, ...] = ()
    completion: GateOutcome | ReuseResult | None = None
    decision: _GateDecision | None = None
    run_id: str | None = None
    publication: str = "pending"
    execution: str = "pending"
    error: HeddleError | None = None
    error_exit: ExitCode = ExitCode.FATAL
    launch: LaunchMember | None = None
    # When this member's worker ran; unset for a member nothing launched.
    started_at: str | None = None
    finished_at: str | None = None
    started_monotonic: float | None = None
    duration_s: int | None = None
    # The model-fallback rerun of a failed member, when one ran.
    fallback: HeddleResult | None = None
    # A recovered member whose new launch is over the lane's size limit: the
    # batch records the earlier attempt, then refuses the whole new batch.
    size_refusal: AntigravityInputTooLarge | None = None

    @property
    def key(self) -> tuple[str, str, str]:
        assert self.launch is not None
        return self.launch.key

    @property
    def label(self) -> str:
        assert self.launch is not None
        return self.launch.label


@dataclass
class _Publication:
    """Publication-order recording progress shared by the batch loop."""

    expected_revision: int
    cursor: int = 0
    stopped: bool = False


# Success carries the most severe member exit, as a standalone run would.
_EXIT_SEVERITY = (ExitCode.OK, ExitCode.ADVISORY, ExitCode.FATAL)


def execute_gates(parsed: RunGates) -> HeddleResult:
    """Run the current launch set: review slots that read no member's findings."""
    return _reporting_cleanup(lambda: _execute_gates(parsed))


def _execute_gates(parsed: RunGates) -> HeddleResult:
    resolved = resolve_snapshot_from_cwd(parsed.feature, writable=True)
    if isinstance(resolved, ResolveFeatureFailure):
        return kernel_error_result(
            resolved.error,
            exit_codes=_RESOLUTION_EXITS,
            diagnostics=resolved.diagnostics,
            include_feature_switch_action=False,
        )
    _recover_departed_launches(resolved)
    launch: LaunchSet | None = None
    # Derive the set on both sides of the lock. Only decoding identical
    # report bytes may be shared across the two independent observations.
    decodes = entry.ReviewDecodes()
    try:
        with decodes.reading(resolved.snapshot):
            launch, current_actions = current_launch_set(
                resolved.config, resolved.snapshot
            )
        if len(launch.members) < 2:
            return _batch_ineligible(resolved, launch, current_actions)
        prepare_state_recording_lock(
            resolved.config.root / resolved.snapshot.workspace / WORKSPACE_STATE
        )
        lock_inputs = _batch_lock_inputs(resolved, launch.members)
    except (KernelError, OSError, UnicodeDecodeError, MemoryError) as error:
        return _batch_input_failure(resolved, "batch lock inputs", error, launch)

    derived: LaunchSet | None = launch  # the set as last derived, for a refusal
    try:
        with ExitStack() as stack:
            held = {
                gate: stack.enter_context(entry.gate_lock_for_runtime(*lock_input))
                for gate, lock_input in lock_inputs.items()
            }
            derived = None
            refreshed = resolve_snapshot_from_cwd(resolved.feature, writable=True)
            if isinstance(refreshed, ResolveFeatureFailure):
                return kernel_error_result(
                    refreshed.error,
                    exit_codes=_RESOLUTION_EXITS,
                    diagnostics=refreshed.diagnostics,
                    include_feature_switch_action=False,
                )
            resolved = refreshed
            with decodes.reading(resolved.snapshot):
                current, current_actions = current_launch_set(
                    resolved.config, resolved.snapshot
                )
            derived = current
            # Another lead may have recorded a slot, or the milestone moved,
            # while this command waited; either way the set it derived first
            # is no longer the one readiness offers.
            if [member.key for member in current.members] != [
                member.key for member in launch.members
            ] or {
                gate: entry.gate_lock_path_for_runtime(*lock_input)
                for gate, lock_input in _batch_lock_inputs(
                    resolved, current.members
                ).items()
            } != held:
                return _batch_changed(resolved, current, current_actions)
            with decodes.reading(resolved.snapshot):
                prepared = _prepare_batch_members(resolved, current)
            decodes.clear()
            if isinstance(prepared, HeddleResult):
                return prepared
            publication = _Publication(resolved.snapshot.state.revision)
            interrupted = _execute_batch_workers(
                resolved, prepared, publication, current
            )
            if interrupted is not None:
                return interrupted
            for member in prepared:
                if member.execution == "failed" and member.error is None:
                    member.fallback = _model_fallback(member, None)
            return _batch_result(resolved, prepared, current)
    except (KernelError, OSError, UnicodeDecodeError, MemoryError) as error:
        return _batch_input_failure(resolved, "batch admission", error, derived)


def _batch_lock_inputs(
    resolved: ResolvedSnapshotContext, launch: tuple[LaunchMember, ...]
) -> dict[str, tuple[Any, ResolvedGateInvocation]]:
    """One lock input per distinct member gate, in the members' catalog order."""
    inputs: dict[str, tuple[Any, ResolvedGateInvocation]] = {}
    for member in launch:
        if member.role in inputs:
            continue
        gate_type = GATES[member.role]
        invocation = _resolve_invocation(
            resolved.snapshot,
            resolved.config,
            gate_type,
            _slot_operation(resolved.feature, member),
        )
        context = entry.build_gate_lock_context(
            resolved.snapshot,
            resolved.config,
            gate_type,
            milestone_id=member.scope if gate_type.requires_milestone else None,
        )
        inputs[member.role] = (context, invocation)
    return inputs


def _slot_operation(feature: str, member: LaunchMember) -> RunGate:
    """The member's own standalone command, carrying its frozen reviewer."""
    return RunGate(member.role, feature=feature, **asdict(member.reviewer))


def _prepare_batch_members(
    resolved: ResolvedSnapshotContext, launch: LaunchSet
) -> list[_BatchMember] | HeddleResult:
    """Prepare every member's immutable input before any provider call.

    A member whose preparation refuses refuses the batch with the refusal its
    standalone ``run-gate`` would return, naming that member and the slots
    the set left out. A size refusal first records every member's earlier
    attempt that preparation recovered, as each standalone retry would.
    """
    snapshot, config = resolved.snapshot, resolved.config
    try:
        from heddle.runtime.review_assignments import (
            ReviewEvidenceAccess,
            validate_sources,
        )
        from heddle.runtime.verification import verification_statuses

        retained = validate_sources(
            ReviewEvidenceAccess(
                config.root,
                snapshot.workspace,
                snapshot.feature,
                snapshot.state,
            )
        )
        verification_statuses(config.root, snapshot.state)
    except (KernelError, OSError, UnicodeDecodeError, ValueError, MemoryError) as error:
        return _batch_input_failure(resolved, "batch inputs", error, launch)
    members = []
    refusal: HeddleResult | None = None
    for launch_member in launch.members:
        parsed = _slot_operation(resolved.feature, launch_member)
        gate_type = GATES[launch_member.role]
        try:
            invocation = _resolve_invocation(snapshot, config, gate_type, parsed)
            member = _prepare_member(resolved, parsed, gate_type, invocation, retained)
        except (
            KernelError,
            OSError,
            UnicodeDecodeError,
            ValueError,
            MemoryError,
        ) as error:
            member = _preparation_failure(resolved, error)
        if not isinstance(member, HeddleResult) and member.size_refusal is not None:
            member.launch = launch_member
            members.append(member)
            member = _preparation_failure(resolved, member.size_refusal)
        if isinstance(member, HeddleResult):
            if refusal is None:
                refusal = _naming_member(member, launch_member, launch)
                assert member.error is not None
                if member.error.code != _SIZE_REFUSAL_CODE:
                    return refusal
            continue
        member.launch = launch_member
        members.append(member)
    if refusal is None:
        return members
    return _reconcile_before_refusal(resolved, members, refusal)


def _reconcile_before_refusal(
    resolved: ResolvedSnapshotContext,
    members: list[_BatchMember],
    refusal: HeddleResult,
) -> HeddleResult:
    """Record each recovered earlier attempt, then refuse the new batch."""
    recovered = [member for member in members if member.reuse == "recovered"]
    if not recovered:
        return refusal
    publication = _Publication(resolved.snapshot.state.revision)
    _publish_ready(resolved, recovered, publication)
    _stop_publication(recovered, publication)
    return _with_details(
        refusal,
        reconciled=[_batch_member_summary(member) for member in recovered],
    )


def _preparation_failure(
    resolved: ResolvedSnapshotContext, error: BaseException
) -> HeddleResult:
    """The typed refusal a standalone run-gate returns for unpreparable inputs."""
    typed_error = (
        error
        if isinstance(error, KernelError)
        else KernelError(
            code="workspace-invalid",
            message=f"gate inputs could not be prepared: {error}",
            hint="restore every declared readable gate input, then rerun the gate",
        )
    )
    return kernel_error_result(
        typed_error,
        exit_codes=_RESOLUTION_EXITS,
        diagnostics=resolved.diagnostics,
        include_feature_switch_action=False,
    )


def _naming_member(
    result: HeddleResult, member: LaunchMember, launch: LaunchSet
) -> HeddleResult:
    return _with_details(
        result,
        selected_member=_member_identity(member),
        excluded_slots=[row.payload() for row in launch.exclusions],
    )


def _with_details(result: HeddleResult, **details: Any) -> HeddleResult:
    assert result.error is not None
    error = result.error
    return replace(
        result,
        error=HeddleError(
            error.code, error.message, error.hint, {**error.details, **details}
        ),
    )


def _member_identity(member: LaunchMember) -> dict[str, str]:
    return {"gate": member.role, "scope": member.scope, "reviewer_slot": member.slot}


def _prepare_member(
    resolved: ResolvedSnapshotContext,
    parsed: RunGate,
    gate_type: GateType,
    invocation: ResolvedGateInvocation,
    retained: Mapping[str, entry.ReviewResult],
    *,
    held_lock_path: Path | None = None,
) -> _BatchMember | HeddleResult:
    from heddle.runtime.review_assignments import build_review_context

    snapshot, config = resolved.snapshot, resolved.config
    captures: dict[str, ObservedPath] = {}
    milestone_id = (
        select_review_milestone(
            config, snapshot, parsed.gate, source_observations=captures
        )
        if gate_type.requires_milestone
        else None
    )
    lock_context = entry.build_gate_lock_context(
        snapshot, config, gate_type, milestone_id=milestone_id
    )
    if held_lock_path is not None:
        expected_lock_path = entry.gate_lock_path_for_runtime(lock_context, invocation)
        if expected_lock_path != held_lock_path:
            raise _GateLockDrift(lock_context)
    context = build_review_context(
        snapshot,
        config,
        gate_type,
        cli=invocation.exec_config.cli,
        milestone_id=milestone_id,
        source_observations=captures,
    )
    scope = gate_scope(gate_type, context)
    policy = _review_policy(snapshot, parsed.gate, scope, invocation.exec_config.cli)
    size_refusal: AntigravityInputTooLarge | None = None
    try:
        prepared = entry.prepare_gate_run(
            context,
            gate_type=gate_type,
            invocation=invocation,
        )
    except AntigravityInputTooLarge as error:
        # A retry reconciles a previous launch without dispatch. A batch then
        # still refuses every member before any launch.
        prepared = error.prepared
        size_refusal = error
    invalid = prepared_validation_error(gate_type, context, prepared)
    if invalid is not None:
        return kernel_error_result(
            invalid,
            exit_codes=_RESOLUTION_EXITS,
            diagnostics=resolved.diagnostics,
            include_feature_switch_action=False,
        )
    if prepared.assignment_id is not None and prepared.reviewer_basis_manifest is None:
        # Recorded without one, the attempt would read as opened before
        # review-equivalence records; refuse before any provider call.
        return kernel_error_result(
            KernelError(
                code="workspace-invalid",
                message=(
                    f"{parsed.gate} prepared no reviewer-basis manifest for "
                    f"review assignment {prepared.assignment_id}"
                ),
                hint="retry the launch; no provider was called",
            ),
            exit_codes=_RESOLUTION_EXITS,
            diagnostics=resolved.diagnostics,
            include_feature_switch_action=False,
        )
    preparation_diagnostics = tuple(
        Diagnostic(
            severity=Severity.ADVISORY,
            code=_LAUNCH_ADVICE_CODE,
            message=message,
        )
        for message in prepared.diagnostics
    )
    # A resumed command can be the first time the operator sees the switch.
    if policy.assignment.rounds:
        from heddle.kernel import review_assignments as core
        from heddle.runtime.review_assignments import neon_fallback_note

        failure = core.neon_fallback_failure(
            core.assignment_runs(snapshot.state, policy.assignment),
            policy.assignment,
            policy.assignment.rounds[-1],
        )
        if failure is not None:
            preparation_diagnostics += (neon_fallback_note(policy.assignment, failure),)
    candidates = tuple(
        run
        for fact in snapshot.state.gates
        if fact.gate == parsed.gate and fact.scope == scope
        for run in fact.runs
    )
    stale: list[str] = []
    recovered = _unrecorded_completion(resolved, parsed, prepared, stale=stale)
    if size_refusal is not None and recovered is None:
        raise size_refusal
    if recovered is not None:
        attempt = _review_attempt(
            policy, snapshot.state, invocation.exec_config.cli, cached=False
        )
        if isinstance(attempt, HeddleResult):
            return attempt
        return _BatchMember(
            parsed,
            gate_type,
            invocation,
            context,
            prepared,
            policy,
            scope,
            attempt,
            "recovered",
            preparation_diagnostics,
            recovered,
            size_refusal=size_refusal,
        )
    context.prepared_run = prepared

    def legacy_identity(run: GateRun) -> str | None:
        # Only this slot-round's accepted record can predate private delivery.
        if (
            prepared.assignment_id is None
            or run.run_id not in retained
            or run.effective_prompt_sha256 is None
            or (run.assignment_id, run.round_number, run.reviewer_slot)
            != (prepared.assignment_id, prepared.round_number, prepared.reviewer_slot)
        ):
            return None
        return legacy_input_hash(context, prepared, run.effective_prompt_sha256)

    reuse = (
        Execute()
        if prepared.preflight.fatal_reason is not None
        else decide_review_reuse(
            prepared,
            candidates,
            lambda run: retained[run.run_id],
            legacy_identity,
        )
    )
    if isinstance(reuse, Repair):
        return kernel_error_result(
            reuse.error,
            exit_codes=_RESOLUTION_EXITS,
            diagnostics=resolved.diagnostics,
            include_feature_switch_action=False,
        )
    if isinstance(reuse, Execute):
        # Every fresh run, standalone or batch member, is decided here before
        # any attempt or ledger write, so this is where a confirmed tuple meets
        # the current naming rule. Replay, recovery and preview never get here.
        execution = invocation.exec_config
        refusal = model_selection_refusal(
            execution.cli, execution.model, effort_axis="--reasoning-effort"
        )
        if refusal is not None:
            return kernel_error_result(
                KernelError(
                    code="workspace-invalid", message=refusal[0], hint=refusal[1]
                ),
                exit_codes=_RESOLUTION_EXITS,
                diagnostics=resolved.diagnostics,
                include_feature_switch_action=False,
            )
    attempt = _review_attempt(
        policy,
        snapshot.state,
        invocation.exec_config.cli,
        cached=isinstance(reuse, ReuseResult),
    )
    if isinstance(attempt, HeddleResult):
        return attempt
    if isinstance(reuse, ReuseResult):
        return _BatchMember(
            parsed,
            gate_type,
            invocation,
            context,
            prepared,
            policy,
            scope,
            attempt,
            "exact",
            preparation_diagnostics,
            reuse,
            _cached_decision(policy, reuse),
            reuse.run.run_id,
            "exact",
            "completed",
        )
    # Shown before dispatch: the kept output cannot fill this launch.
    preparation_diagnostics += tuple(
        Diagnostic(
            severity=Severity.ADVISORY,
            code=_UPGRADE_ADVICE_CODE,
            message=(
                f"unrecorded review output {artifact} has an incompatible launch "
                "identity, probably from an earlier Heddle version. It stays "
                "unrecorded and this launch makes one new provider call, which "
                "can cost money. Record completed reviews before upgrading Heddle."
            ),
        )
        for artifact in stale
    )
    return _BatchMember(
        parsed,
        gate_type,
        invocation,
        context,
        prepared,
        policy,
        scope,
        attempt,
        "none",
        preparation_diagnostics,
    )


def _unrecorded_publications(
    workspace: Path, state: StateFile, gate: str, *, cli: str | None
) -> tuple[set[str], tuple[GateOutcome, ...]]:
    """Scan both durable output formats, excluding recorded and rejected work."""
    from heddle.kernel.review_assignments import attempt_artifacts, retained_responses

    recorded_paths = {
        item.path for item in attempt_artifacts(state.review_assignments.attempts)
    }
    recorded_paths |= {run.artifact for fact in state.gates for run in fact.runs}
    recorded_paths |= {row.artifact for row in retained_responses(state)}
    rejected_sha256 = {
        item.sha256
        for attempt in state.review_assignments.attempts
        if isinstance(attempt.outcome, EngineFailure)
        for item in attempt.artifacts
    }
    publications = tuple(
        outcome
        for scan in (entry.unrecorded_review_results, entry.unrecorded_review_captures)
        for outcome in scan(
            workspace,
            recorded_paths=recorded_paths,
            rejected_sha256=rejected_sha256,
            feature=state.feature,
            gate=gate,
            cli=cli,
        )
    )
    return recorded_paths, publications


def _publication_invocation(publication: GateOutcome) -> entry.ReviewInvocation:
    output = publication.review_result or publication.retained_review
    assert output is not None
    return output.invocation


def pending_review_for_rebind(
    config: ProjectConfig, state: StateFile, assignment: ReviewAssignment
) -> tuple[Path, entry.ReviewInvocation] | None:
    """Read-only check under the role lock, before replacing the frozen slots."""
    workspace = feature_state_path(config, state.feature).parent
    paths, publications = _unrecorded_publications(
        workspace, state, assignment.role, cli=None
    )
    frozen = assignment.rounds[-1]
    for publication in publications:
        invocation = _publication_invocation(publication)
        if (
            invocation.assignment_id != assignment.id
            or invocation.scope != assignment.scope
            or invocation.round_number != frozen.number
        ):
            continue
        # Compare with the launch under the still-committed policy. The state
        # passed by the policy writer already contains the proposed revision.
        resolved = ResolvedSnapshotContext(
            config, state.feature, (), resolve_snapshot(config, state.feature)
        )
        if not _stale_publication(
            publication,
            _recorded_outcomes(resolved),
            _publication_preparation(resolved, GATES[assignment.role], publication),
        ):
            return workspace / publication.artifact_relpath, invocation
    return entry.pending_review_attempt(
        workspace,
        feature=state.feature,
        assignment=assignment,
        recorded_paths=paths,
    )


def _unrecorded_completion(
    resolved: ResolvedSnapshotContext,
    parsed: RunGate,
    prepared: PreparedGateRun,
    *,
    stale: list[str] | None = None,
) -> GateOutcome | None:
    """Resolve a published or interrupted attempt under the gate lock.

    ``stale`` collects the artifact of each unrecorded publication of this
    very launch whose identity alone is incompatible with ``prepared``. The
    command reports the private files that any published attempt of the
    launch left behind: those of a recovered publication are listed with its
    outcome, and the others only described.
    """
    snapshot = resolved.snapshot
    workspace = resolved.config.root / snapshot.workspace
    recorded_paths, publications = _unrecorded_publications(
        workspace, snapshot.state, parsed.gate, cli=prepared.invocation.exec_config.cli
    )
    # A stale publication is neither reused nor refused, so a member whose own
    # publication is stale makes one provider call, as a recorded run whose
    # input hash changed executes again.
    recorded = _recorded_outcomes(resolved)
    launch = (
        prepared.feature,
        prepared.gate,
        prepared.scope,
        prepared.assignment_id,
        prepared.round_number,
        prepared.reviewer_slot,
    )
    current = []
    unused = []
    for item in publications:
        if not _stale_publication(item, recorded, lambda: prepared):
            current.append(item)
        elif _launch(_publication_invocation(item)) == launch:
            unused.append(item)
    if stale is not None:
        stale.extend(item.artifact_relpath for item in unused)
    if len(current) > 1:
        raise ValueError(
            f"multiple unrecorded {parsed.gate} outputs need reconciliation"
        )
    # Inventory every published attempt of the launch before its marker is
    # retired, whether or not its review can be used.
    leftovers: tuple[ArtifactRef, ...] = ()
    if current or unused:
        leftovers, notes = entry.attempt_cleanup_inventory(
            workspace,
            _publication_invocation((current or unused)[0]),
            recorded_paths=recorded_paths,
            adopted=current[0] if current else None,
        )
        _report_cleanup(notes)
    # Reconcile a marker left by a crash after publication as well. A marker
    # alone can produce only a failed attempt, never credit or interpretation.
    interrupted = entry.unverified_review_failure(
        workspace, prepared=prepared, recorded_paths=recorded_paths
    )
    if not current:
        return interrupted
    outcome = current[0]
    if outcome.review_result is not None:
        entry.validate_review_replay(outcome.review_result, prepared, snapshot.feature)
    else:
        capture = outcome.retained_review
        assert capture is not None
        _check_capture_replay(capture, prepared)
    return _with_leftovers(outcome, leftovers)


def _with_leftovers(
    outcome: GateOutcome, leftovers: tuple[ArtifactRef, ...]
) -> GateOutcome:
    """List the private files a recovered publication's attempt left behind."""
    added = tuple(item for item in leftovers if item not in outcome.artifacts)
    if not added:
        return outcome
    return replace(outcome, artifacts=(*outcome.artifacts, *added))


def _cleanup_diagnostics(notes: Iterable[str]) -> tuple[Diagnostic, ...]:
    return tuple(
        Diagnostic(severity=Severity.ADVISORY, code=_CLEANUP_ADVICE_CODE, message=note)
        for note in notes
    )


def _check_capture_replay(
    capture: entry.CapturedReview, prepared: PreparedGateRun
) -> None:
    """Refuse a capture whose binding differs from its exact prepared replay."""
    invocation = capture.invocation
    expected = (
        prepared.feature,
        prepared.gate,
        prepared.scope,
        prepared.assignment_id,
        prepared.round_number,
        prepared.reviewer_slot,
        prepared.input_hash,
        prepared.review_basis_hash,
        prepared.prompt_version,
        prepared.effective_prompt_sha256,
        asdict(prepared.invocation.exec_config),
    )
    observed = (
        invocation.feature,
        invocation.gate,
        invocation.scope,
        invocation.assignment_id,
        invocation.round_number,
        invocation.reviewer_slot,
        invocation.input_hash,
        invocation.review_basis_hash,
        invocation.prompt_version,
        invocation.effective_prompt_sha256,
        asdict(invocation.execution),
    )
    if observed != expected:
        raise ValueError("retained invocation binding differs from prepared replay")


def _launch(invocation: entry.ReviewInvocation) -> tuple[object, ...]:
    """The slot-round an invocation is bound to."""
    return (
        invocation.feature,
        invocation.gate,
        invocation.scope,
        invocation.assignment_id,
        invocation.round_number,
        invocation.reviewer_slot,
    )


@dataclass(frozen=True)
class _RecordedOutcomes:
    """The usable outcomes the ledger records, by launch.

    Indexed from the ledger alone: a canonical review or a usable capture
    records a slot-round's output; an engine failure records none, so a launch
    whose only attempts failed is absent. A binding is read only for the
    launch asked about, from each of its outcomes' own artifacts, so an
    unrelated attempt's artifact is never opened here; integrity of the whole
    feature stays with the consumers that validate it.
    """

    resolved: ResolvedSnapshotContext
    attempts: Mapping[tuple[object, ...], tuple[ReviewAttempt, ...]]

    def __contains__(self, launch: object) -> bool:
        return launch in self.attempts

    def bindings(self, launch: tuple[object, ...]) -> list[entry.ReviewInvocation]:
        """The bindings `launch`'s recorded outcomes were recorded under."""
        return [
            _recorded_binding(self.resolved, attempt)
            for attempt in self.attempts.get(launch, ())
        ]


def _recorded_outcomes(resolved: ResolvedSnapshotContext) -> _RecordedOutcomes:
    """Index the recorded usable outcomes by launch, opening no artifact."""
    snapshot = resolved.snapshot
    assignments = {
        assignment.id: assignment
        for assignment in snapshot.state.review_assignments.assignments
    }
    attempts: dict[tuple[object, ...], list[ReviewAttempt]] = {}
    for attempt in snapshot.state.review_assignments.attempts:
        assignment = assignments.get(attempt.assignment_id)
        if assignment is None or not isinstance(
            attempt.outcome, (CanonicalReview, UsableReviewCapture)
        ):
            continue
        launch = (
            snapshot.feature,
            assignment.role,
            assignment.scope,
            attempt.assignment_id,
            attempt.round_number,
            attempt.reviewer_slot,
        )
        attempts.setdefault(launch, []).append(attempt)
    return _RecordedOutcomes(
        resolved, {launch: tuple(rows) for launch, rows in attempts.items()}
    )


def _recorded_binding(
    resolved: ResolvedSnapshotContext, attempt: ReviewAttempt
) -> entry.ReviewInvocation:
    """The binding one recorded outcome was recorded under, from its artifact.

    The artifact owns it. A canonical review is read against its gate event and
    a usable capture against its retained row, bytes and bindings both; an
    unreadable or mismatched artifact refuses.
    """
    from heddle.kernel.review_assignments import retained_responses

    snapshot = resolved.snapshot
    workspace = resolved.config.root / snapshot.workspace
    try:
        if isinstance(attempt.outcome, UsableReviewCapture):
            row = next(
                (
                    row
                    for row in retained_responses(snapshot.state)
                    if row.run_id == attempt.attempt_id
                ),
                None,
            )
            if row is None:
                raise ValueError("no retained row records it")
            return entry.read_retained_capture(workspace, row).invocation
        owner = next(
            (
                (fact, run)
                for fact in snapshot.state.gates
                for run in fact.runs
                if run.run_id == attempt.attempt_id
            ),
            None,
        )
        if owner is None:
            raise ValueError("no gate event records it")
        fact, run = owner
        return entry.read_recorded_review(
            workspace, run, feature=snapshot.feature, gate=fact.gate, scope=fact.scope
        ).invocation
    except (KernelError, OSError, ValueError) as error:
        detail = error.message if isinstance(error, KernelError) else str(error)
        raise ValueError(
            f"its slot round's recorded review {attempt.attempt_id} could not be "
            f"validated: {detail}"
        ) from error


def _stale_publication(
    publication: GateOutcome,
    recorded: _RecordedOutcomes,
    prepared: Callable[[], PreparedGateRun],
) -> bool:
    """Whether an unrecorded publication is stale, judged against its own launch.

    A publication's launch is the feature, gate, scope, assignment, round and
    reviewer slot it is bound to; its identity is its input hash and effective
    prompt digest. It is stale when its identity is the only thing that differs
    from what its own launch stands for, decided in this order:
    1. A launch that recorded a usable outcome stands for that outcome and
       only that, read from its own artifact: a publication differing from it
       only in identity is superseded, as the one a rerun leaves behind.
       `prepared` is not consulted, so no scope is prepared again for it, and
       no other launch's artifact is opened.
    2. A launch with no recorded usable outcome that is the launch `prepared`
       gives stands for that preparation, as for a run in flight across an
       identity change.

    Every other publication keeps its binding check, so these still refuse: one
    that also differs in review basis, prompt version, execution, output
    contract or policy; a duplicate, carrying a recorded outcome's identity;
    and one for a launch with no recorded usable outcome that is not the
    prepared launch, including a launch whose only attempts failed.
    """
    published = _publication_invocation(publication)
    launch = _launch(published)
    targets = recorded.bindings(launch)
    if not targets:
        current = prepared()
        if launch != (
            current.feature,
            current.gate,
            current.scope,
            current.assignment_id,
            current.round_number,
            current.reviewer_slot,
        ):
            return False
        targets = [entry.bind_review_invocation(current, current.feature)]
    identity = (published.input_hash, published.effective_prompt_sha256)
    if any(
        (target.input_hash, target.effective_prompt_sha256) == identity
        for target in targets
    ):
        return False
    return any(
        replace(
            published,
            input_hash=target.input_hash,
            effective_prompt_sha256=target.effective_prompt_sha256,
        )
        == target
        for target in targets
    )


def _batch_worker(sender: Any, member: _BatchMember, feature: str) -> None:
    """Execute one immutable member in an isolated process and return its outcome."""
    message: tuple[str, Any]
    try:
        if hasattr(os, "setsid"):
            os.setsid()
        outcome = entry.run_gate_for_runtime(
            member.gate_type,
            member.context,
            feature=feature,
            iteration=member.attempt,
            max_iterations=member.policy.max_attempts,
        )
        message = ("outcome", outcome)
    except BaseException as error:  # noqa: BLE001 - cross-process error carrier
        message = ("error", f"{type(error).__name__}: {error}")
    try:
        sender.send(message)
    except Exception as error:  # noqa: BLE001 - pickling fails before any byte
        sender.send(("error", f"its result could not be sent: {error}"))
    finally:
        sender.close()


def _execute_batch_workers(
    resolved: ResolvedSnapshotContext,
    members: list[_BatchMember],
    publication: _Publication,
    launch: LaunchSet,
) -> HeddleResult | None:
    """Call every member that needs a provider and record results in order.

    Recovered output is recorded in its turn without a call, so a set with
    nothing to call still records inside the locks.
    """
    _present_preparation_diagnostics(_preparation_notes(members))
    _publish_ready(resolved, members, publication)
    pending = [member for member in members if member.reuse == "none"]
    if not pending:
        _stop_publication(members, publication)
        return None
    context = multiprocessing.get_context("fork")
    processes: list[Any] = []
    # Each worker alone holds its pipe's sending end, so a worker that dies,
    # even partway through a result, leaves its pipe at end of file.
    receivers: dict[multiprocessing.connection.Connection, _BatchMember] = {}
    workers: dict[multiprocessing.connection.Connection, Any] = {}
    launched_members: list[_BatchMember] = []
    try:
        for member in pending:
            receiver, sender = context.Pipe(duplex=False)
            process = context.Process(
                target=_batch_worker,
                args=(sender, member, resolved.feature),
                name=f"heddle-{member.parsed.gate}-{member.prepared.reviewer_slot}",
            )
            try:
                process.start()
            except Exception as error:  # noqa: BLE001 - this member alone fails
                receiver.close()
                _member_failed(member, f"its worker could not start: {error}")
                continue
            finally:
                sender.close()
            member.started_at = utc_now_seconds()
            member.started_monotonic = time.monotonic()
            processes.append(process)
            receivers[receiver] = member
            workers[receiver] = process
            launched_members.append(member)
        launched = time.monotonic()
        # A completion does not restart the interval; only a printed line does.
        next_line = launched + _PROGRESS_INTERVAL_S
        while receivers:
            ready_set = multiprocessing.connection.wait(
                list(receivers), timeout=max(0.0, next_line - time.monotonic())
            )
            for ready in ready_set:
                receiver = cast(multiprocessing.connection.Connection, ready)
                member = receivers[receiver]
                worker = workers.pop(receiver)
                failure: str | None = None
                try:
                    kind, value = receiver.recv()
                except EOFError:
                    failure = "its worker exited without a result"
                except Exception as error:  # noqa: BLE001 - a torn result
                    failure = f"its result could not be read: {error}"
                else:
                    if kind != "outcome":
                        failure = value
                finally:
                    _finish_timing(member)
                    del receivers[receiver]
                    receiver.close()
                if failure is not None:
                    _member_failed(member, failure)
                    _reap_after_worker(worker, member)
                    continue
                member.completion = value
                member.execution = _execution_name(value)
                _publish_ready(resolved, members, publication)
            now = time.monotonic()
            if receivers and now >= next_line:
                print(
                    _batch_progress_line(
                        now - launched,
                        [_slot_progress(member) for member in pending],
                    ),
                    file=sys.stderr,
                )
                next_line = now + _PROGRESS_INTERVAL_S
        _stop_publication(members, publication)
    except KeyboardInterrupt:
        # A launched member that was still running ran until the interrupt;
        # the shutdown that follows is not its run time.
        for member in receivers.values():
            if member.finished_at is None:
                _finish_timing(member)
        _terminate_batch_processes(processes)
        return _interrupted_batch(resolved, members, launch)
    finally:
        _terminate_batch_processes(processes)
        for receiver in receivers:
            receiver.close()
        # Every worker has ended: launches their workers left unfinished,
        # killed or interrupted, are reaped and redacted here.
        _print_cleanup_warnings(
            entry.recover_launches_for_runtime(
                member.context for member in launched_members
            )
        )
    return None


def _reap_after_worker(worker: Any, member: _BatchMember) -> None:
    """Reap the launches a worker that ended without an outcome left behind,
    while its siblings still run. A worker still exiting keeps its launches
    for the pass after every worker has ended."""
    worker.join(timeout=_WORKER_EXIT_GRACE_S)
    _print_cleanup_warnings(entry.recover_launches_for_runtime([member.context]))


def _print_cleanup_warnings(warnings: tuple[str, ...]) -> None:
    for warning in warnings:
        print(f"warning: launch-cleanup: {warning}", file=sys.stderr)


def _recover_departed_launches(resolved: ResolvedSnapshotContext) -> None:
    """Reap and redact the feature's launches whose launcher is gone, once per
    invocation and before any reuse decision, so a run that only reuses
    output still recovers a crashed launch. Live launches are left alone."""
    workspace = resolved.config.root / resolved.snapshot.workspace
    _print_cleanup_warnings(
        entry.recover_launches_in(workspace / WORKSPACE_REVIEWS_DIR)
    )


def _finish_timing(member: _BatchMember) -> None:
    if member.started_monotonic is None:
        return
    member.finished_at = utc_now_seconds()
    member.duration_s = round(time.monotonic() - member.started_monotonic)


def _member_failed(member: _BatchMember, detail: str) -> None:
    member.execution = "failed"
    member.error = HeddleError(
        "internal",
        f"{member.label} did not return a result: {detail}",
        f"rerun {member.label} with its own run-gate",
    )
    member.error_exit = ExitCode.INTERNAL


def _publish_ready(
    resolved: ResolvedSnapshotContext,
    members: list[_BatchMember],
    publication: _Publication,
) -> None:
    """Record each next member in publication order as soon as it has a result."""
    while not publication.stopped and publication.cursor < len(members):
        member = members[publication.cursor]
        if member.reuse == "exact":
            publication.cursor += 1
            continue
        if member.completion is None:
            return
        _accept_batch_outcome(resolved, member, cast(GateOutcome, member.completion))
        recorded = _record_batch_member(resolved, member, publication.expected_revision)
        if isinstance(recorded, HeddleError):
            publication.stopped = True
            return
        publication.expected_revision = recorded
        publication.cursor += 1


def _stop_publication(members: list[_BatchMember], publication: _Publication) -> None:
    """Report what recording left behind once it stopped at a member."""
    for member in members[publication.cursor :]:
        if member.publication != "pending":
            continue
        outcome = member.completion
        if outcome is not None and not isinstance(outcome, ReuseResult):
            # A completion whose turn never came still names its own remnants.
            _report_remnants(outcome)
        if outcome is None:
            member.publication = "not-produced"
        elif not isinstance(outcome, ReuseResult) and (
            outcome.gate_exit == 0 or outcome.retained_review is not None
        ):
            member.publication = "recoverable"
        else:
            member.publication = "not-recorded"


def _interrupted_batch(
    resolved: ResolvedSnapshotContext,
    members: list[_BatchMember],
    launch: LaunchSet,
) -> HeddleResult:
    """Keep finished output recoverable after the workers are stopped."""
    for member in members:
        if member.publication != "pending":
            continue
        recovered: GateOutcome | None = (
            cast(GateOutcome, member.completion)
            if member.reuse == "recovered"
            else None
        )
        if member.reuse == "none":
            try:
                recovered = _unrecorded_completion(
                    resolved, member.parsed, member.prepared
                )
            except (OSError, ValueError, KernelError):
                recovered = None
        if recovered is not None:
            _report_remnants(recovered)
            member.completion = recovered
            member.execution = _execution_name(recovered)
            member.publication = "recoverable"
        else:
            member.execution = "interrupted"
            member.publication = "not-produced"
    selected = next(
        (member for member in members if member.execution == "interrupted"),
        next(
            (member for member in members if member.publication == "recoverable"),
            members[0],
        ),
    )
    selected.error = HeddleError(
        "internal",
        "run-gates was interrupted",
        "restart run-gates to recover completed output and retry unfinished work",
    )
    selected.error_exit = ExitCode.INTERNAL
    return _batch_result(resolved, members, launch)


def _accept_batch_outcome(
    resolved: ResolvedSnapshotContext,
    member: _BatchMember,
    outcome: GateOutcome,
) -> None:
    _report_remnants(outcome)
    if member.policy.assignment is not None and outcome.gate_exit == 0:
        outcome, _current = _check_completed_source(
            resolved.snapshot,
            resolved.config,
            member.gate_type,
            member.scope,
            member.invocation,
            member.prepared.review_basis_hash,
            outcome,
            launch=member.prepared.reviewer_basis_manifest,
            launch_observations=member.context.source_observations,
        )
    member.completion = outcome
    member.decision = _completed_decision(
        member.policy,
        resolved.snapshot.state,
        member.parsed.gate,
        member.scope,
        member.attempt,
        outcome,
    )
    member.execution = _execution_name(outcome)


def _terminate_batch_processes(processes: list[Any]) -> None:
    for process in processes:
        if not process.is_alive():
            continue
        try:
            os.killpg(process.pid, signal.SIGTERM)
        except (PermissionError, ProcessLookupError):
            process.terminate()
    for process in processes:
        process.join(timeout=5)
        if process.is_alive():
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except (PermissionError, ProcessLookupError):
                process.kill()
            process.join(timeout=5)


def _batch_result(
    resolved: ResolvedSnapshotContext,
    members: list[_BatchMember],
    launch: LaunchSet,
) -> HeddleResult:
    """Succeed when every member completed and was recorded, whatever its verdict.

    Success and failure alike list the routed slots the launch set left out.
    """
    excluded = [row.payload() for row in launch.exclusions]
    refreshed = resolve_snapshot_from_cwd(resolved.feature, writable=True)
    if isinstance(refreshed, ResolveFeatureFailure):
        unresolved = kernel_error_result(
            refreshed.error,
            exit_codes=_RESOLUTION_EXITS,
            diagnostics=refreshed.diagnostics,
            include_feature_switch_action=False,
        )
        return _with_details(unresolved, excluded_slots=excluded)
    member_actions = {
        member.key: _batch_member_actions(refreshed, member) for member in members
    }
    failing = [
        member
        for member in members
        if member.error is not None
        or member.execution == "interrupted"
        or member.execution == "failed"
        and (member.fallback is None or not member.fallback.ok)
    ]
    if failing:
        selected = failing[0]
        fallback_error = (
            selected.fallback.error if selected.fallback is not None else None
        )
        run_error = _member_run_error(selected)
        error = (
            selected.error
            or fallback_error
            or (
                HeddleError(
                    run_error.code,
                    run_error.message,
                    f"{run_error.hint}; follow every member remedy, then reassess",
                    run_error.details,
                )
                if run_error is not None
                else HeddleError(
                    "gate-not-converged",
                    f"{selected.label} did not complete its review",
                    "follow every member remedy, then reassess",
                )
            )
        )
        return _batch_failure(
            members,
            selected,
            error,
            selected.fallback.exit_code
            if selected.error is None
            and selected.fallback is not None
            and fallback_error is not None
            else selected.error_exit,
            actions=member_actions,
            excluded=excluded,
            diagnostics=resolved.diagnostics
            + _preparation_notes(members)
            + _fallback_notes(members),
        )
    exit_code = max(
        (
            exit_for
            for member in members
            if (exit_for := _member_exit(member)) is not None
        ),
        key=_EXIT_SEVERITY.index,
        default=ExitCode.OK,
    )
    return HeddleResult.success(
        {
            "feature": resolved.feature,
            "workspace": refreshed.snapshot.workspace,
            "gates": list(dict.fromkeys(member.parsed.gate for member in members)),
            "members": [
                _batch_member_summary(member, member_actions[member.key])
                for member in members
            ],
            "excluded_slots": excluded,
            "revision": refreshed.snapshot.state.revision,
        },
        diagnostics=resolved.diagnostics
        + _preparation_notes(members)
        + _fallback_notes(members),
        next_actions=_steering_next_actions(resolved.feature),
        exit_code=exit_code,
    )


def _record_batch_member(
    resolved: ResolvedSnapshotContext,
    member: _BatchMember,
    expected_revision: int,
) -> int | HeddleError:
    outcome = cast(GateOutcome, member.completion)
    identity: PreparedGateRun | entry.ReviewInvocation = member.prepared
    invocation = member.prepared.invocation
    manifest = member.prepared.reviewer_basis_manifest
    observations = member.context.source_observations
    if (
        isinstance(outcome, GateEngineFailure)
        and outcome.interrupted_invocation is not None
    ):
        # A retry prepares today's inputs. The interrupted launch owns this
        # event, including its original basis when the plan has since changed.
        identity = outcome.interrupted_invocation
        invocation = ResolvedGateInvocation(
            identity.execution, outcome.interrupted_explicit_axes
        )
        manifest = outcome.interrupted_basis_manifest
        observations = None
    try:
        if identity.assignment_id is not None:
            outcome = _with_basis_manifest(
                resolved.config.root,
                resolved.config.root / resolved.snapshot.workspace,
                outcome,
                manifest,
                observations,
            )
        accepted = _record(
            resolved.config.root / resolved.snapshot.workspace,
            member.parsed.gate,
            member.scope,
            invocation.exec_config.cli,
            identity.input_hash,
            outcome,
            invocation=invocation,
            review_basis_hash=identity.review_basis_hash,
            prompt_version=identity.prompt_version,
            effective_prompt_sha256=identity.effective_prompt_sha256,
            expected_revision=expected_revision,
            errored=outcome.gate_exit != 0,
            accept_minor=True,
            assignment_id=identity.assignment_id,
            round_number=identity.round_number,
            reviewer_slot=identity.reviewer_slot,
        )
    except (
        KernelError,
        OSError,
        UnicodeDecodeError,
        ValueError,
        MemoryError,
    ) as error:
        typed = (
            error
            if isinstance(error, KernelError)
            else KernelError(
                code="workspace-invalid",
                message=f"{member.parsed.gate} publication failed: {error}",
                hint="restart run-gates to recover the completed artifact",
            )
        )
        member.publication = "recoverable"
        member.error = HeddleError(typed.code, typed.message, typed.hint, typed.details)
        return member.error
    member.run_id = accepted.run_id
    if outcome.retained_review is not None:
        member.publication = "retained"
        member.execution = "retained"
    elif outcome.gate_exit != 0:
        member.publication = "recorded-error"
        member.execution = "failed"
    else:
        member.publication = "recorded"
        member.execution = "completed"
    return accepted.revision


def _batch_member_actions(
    resolved: ResolvedSnapshotContext, member: _BatchMember
) -> tuple[NextAction, ...]:
    """The member's own remedy: interpret, retry or recover its slot alone."""
    outcome = member.completion
    if isinstance(outcome, ReuseResult):
        return ()
    if (
        outcome is not None
        and outcome.retained_review is not None
        and member.publication == "retained"
    ):
        from heddle.kernel.review_assignments import pending_retained
        from heddle.runtime.review_assignments import retained_response_result

        retained = next(
            row
            for row in pending_retained(resolved.snapshot.state)
            if row.run_id == member.run_id
        )
        return retained_response_result(
            resolved.config,
            resolved.snapshot,
            retained,
            cached=member.reuse == "recovered",
        ).next_actions
    if member.fallback is not None and member.fallback.ok:
        if (member.fallback.data or {}).get("status") == "retained":
            return member.fallback.next_actions
        return ()
    if member.publication == "recorded":
        return ()
    reason = (
        f"record the durable {member.label} output without a provider call"
        if member.publication == "recoverable"
        else f"retry {member.label}"
    )
    return (NextAction(ops.CommandAction(_retry_operation(resolved, member)), reason),)


def _retry_operation(
    resolved: ResolvedSnapshotContext, member: _BatchMember
) -> RunGate:
    """A member's retry command on the reviewer now serving its slot.

    A qualifying recorded failure moves the round to the model fallback
    whether or not the batch reached the fallback rerun.
    """
    from heddle.kernel import review_assignments as core

    state = resolved.snapshot.state
    prepared = member.prepared
    assignment = next(
        (
            a
            for a in state.review_assignments.assignments
            if a.id == prepared.assignment_id
        ),
        None,
    )
    number = prepared.round_number
    if assignment is None or number is None or not 0 < number <= len(assignment.rounds):
        return member.parsed
    row = assignment.rounds[number - 1]
    active = core.serving_slots(state, assignment, row)
    slot = next((s for s in active if s.name == prepared.reviewer_slot), None)
    if slot is None:
        return member.parsed
    return replace(member.parsed, **asdict(slot.reviewer))


def _batch_member_summary(
    member: _BatchMember, actions: tuple[NextAction, ...] = ()
) -> dict[str, Any]:
    outcome = member.completion
    status: str | None = None
    input_hash = member.prepared.input_hash
    findings: Mapping[str, Any] = {}
    artifact = ""
    if isinstance(outcome, ReuseResult):
        projection = entry.machine_projection_from_result(outcome.result)
        status, findings = projection["status"], projection["findings"]
        artifact = str(outcome.run.artifact)
        # The validated original names the identity it is credited under.
        input_hash = outcome.result.invocation.input_hash
    elif outcome is not None:
        status, findings = outcome.status, outcome.findings
        artifact = outcome.artifact_relpath
        # A completed or interrupted call names the identity it ran under,
        # which differs from today's preparation when it is recovered.
        bound: entry.ReviewInvocation | None
        if isinstance(outcome, GateEngineFailure):
            bound = outcome.interrupted_invocation
        elif isinstance(outcome, GateCanonicalReview):
            bound = outcome.result.invocation
        else:
            bound = outcome.capture.invocation
        if bound is not None:
            input_hash = bound.input_hash
    return {
        "gate": member.parsed.gate,
        "scope": member.scope,
        "assignment_id": member.prepared.assignment_id,
        "round_number": member.prepared.round_number,
        "reviewer_slot": member.prepared.reviewer_slot,
        "input_hash": input_hash,
        "execution": member.execution,
        "publication": member.publication,
        "reuse": member.reuse,
        # The verdict and finding counts a standalone run reports, so the
        # driver's fold can name them for every member.
        "status": status,
        "findings": dict(findings),
        "artifact": artifact,
        "run_id": member.run_id,
        "started_at": member.started_at,
        "finished_at": member.finished_at,
        "duration_s": member.duration_s,
        "error": (
            {"code": error.code, "message": error.message, "hint": error.hint}
            if (error := member.error or _member_run_error(member)) is not None
            else None
        ),
        "fallback": _fallback_summary(member.fallback),
        "next_actions": [
            {
                "action": ops.action_payload(action.action),
                "command": action.command,
                "reason": action.reason,
            }
            for action in actions
        ],
    }


def failed_member_lines(error: HeddleError) -> list[str]:
    """One text line per failed batch member besides the selected failure,
    which the error's own lines already name: its label, reason and remedy,
    read from the member summaries the batch error carries."""
    lines: list[str] = []
    for row in error.details.get("members") or ():
        if not isinstance(row, Mapping):
            continue
        fallback = row.get("fallback")
        if isinstance(fallback, Mapping) and fallback.get("ok"):
            continue
        failure = (
            fallback.get("error") if isinstance(fallback, Mapping) else None
        ) or row.get("error")
        if not isinstance(failure, Mapping) or failure.get("message") == error.message:
            continue
        label = " ".join(
            str(part) for part in (row.get("gate"), row.get("reviewer_slot")) if part
        )
        lines.append(
            f"  member {label}: {failure.get('message')}; remedy: {failure.get('hint')}"
        )
    return lines


def _member_run_error(member: _BatchMember) -> HeddleError | None:
    """The typed reason and remedy of a member's own failed run, as its
    standalone run-gate reports them; None when its run did not fail."""
    outcome = member.completion
    if (
        outcome is None
        or isinstance(outcome, ReuseResult)
        or outcome.retained_review is not None
        or outcome.gate_exit == 0
    ):
        return None
    return _failed_run_error(
        member.label,
        str(outcome.reason or "unknown failure"),
        outcome.artifacts,
        member.context.workspace_dir,
        run_id=member.run_id,
        refused=_refused_launch(outcome, member.prepared),
    )


def _member_exit(member: _BatchMember) -> ExitCode | None:
    """A member's exit as its standalone run reports it, fallback included."""
    if member.fallback is not None:
        return member.fallback.exit_code
    return member.decision.exit_code if member.decision is not None else None


def _fallback_summary(result: HeddleResult | None) -> dict[str, Any] | None:
    """The model-fallback rerun of a failed member, as its standalone run reports it."""
    if result is None:
        return None
    if result.error is not None:
        return {
            "ok": False,
            "exit_code": int(result.exit_code),
            "error": {
                "code": result.error.code,
                "message": result.error.message,
                "hint": result.error.hint,
            },
            "run_id": None,
        }
    data = result.data or {}
    return {
        "ok": True,
        "exit_code": int(result.exit_code),
        "run_id": data.get("run_id"),
        "status": data.get("status"),
        "findings": data.get("findings") or {},
        "execution": data.get("execution"),
        # Repo-relative, as a standalone run-gate reports it.
        "artifact": data.get("artifact"),
    }


def _fallback_notes(members: list[_BatchMember]) -> tuple[Diagnostic, ...]:
    return tuple(
        diagnostic
        for member in members
        if member.fallback is not None
        for diagnostic in member.fallback.diagnostics
        if diagnostic.code == "model-fallback"
    )


def _batch_failure(
    members: list[_BatchMember],
    selected: _BatchMember,
    error: HeddleError,
    exit_code: ExitCode,
    *,
    actions: Mapping[tuple[str, str, str], tuple[NextAction, ...]],
    excluded: list[dict[str, Any]],
    diagnostics: tuple[Diagnostic, ...],
) -> HeddleResult:
    assert selected.launch is not None
    return HeddleResult.failure(
        HeddleError(
            error.code,
            error.message,
            error.hint,
            {
                # The selected run's refused delivery, as its standalone
                # run reports it. No other error detail is carried over.
                **{k: v for k, v in error.details.items() if k == "delivery"},
                "members": [
                    _batch_member_summary(member, actions[member.key])
                    for member in members
                ],
                "selected_member": _member_identity(selected.launch),
                "excluded_slots": excluded,
            },
        ),
        exit_code=exit_code,
        diagnostics=diagnostics,
        next_actions=tuple(
            action for member in members for action in actions[member.key]
        ),
    )


def _execution_name(outcome: GateOutcome) -> str:
    if outcome.retained_review is not None:
        return "retained"
    return "failed" if outcome.gate_exit != 0 else "completed"


def _batch_ineligible(
    resolved: ResolvedSnapshotContext,
    launch: LaunchSet,
    actions: tuple[NextAction, ...],
) -> HeddleResult:
    """Refuse a batch, naming why no two review slots launch together."""
    details, message, hint = _launch_refusal(resolved, launch, actions)
    return HeddleResult.failure(
        HeddleError("gate-not-converged", message, hint, details),
        exit_code=ExitCode.FATAL,
        diagnostics=resolved.diagnostics,
        next_actions=actions,
    )


def _launch_refusal(
    resolved: ResolvedSnapshotContext,
    launch: LaunchSet,
    actions: tuple[NextAction, ...],
) -> tuple[dict[str, Any], str, str]:
    """The first cause in LAUNCH_REFUSAL_CAUSES order, with its message and hint."""
    state = resolved.snapshot.state
    excluded = [row.payload() for row in launch.exclusions]
    follow = "follow the current actions; each slot's run-gate runs it alone"

    def refusal(
        cause: str, message: str, hint: str, **details: Any
    ) -> tuple[dict[str, Any], str, str]:
        if cause not in LAUNCH_REFUSAL_CAUSES:
            raise ValueError(f"unknown launch refusal cause {cause!r}")
        return {"cause": cause, **details, "excluded_slots": excluded}, message, hint

    if resolved.config.review_launch != REVIEW_LAUNCH_MODES[0]:
        return refusal(
            "launch-sequential",
            "no review slots launch together: reviews.launch is sequential",
            follow,
        )
    pending = implementation_pending(state, state.stage)
    if pending is not None:
        details = implementation_pending_details(state, pending)
        message, hint = implementation_pending_text(details)
        details.pop("cause")
        return refusal(
            "implementation-pending",
            f"no review slots launch together now: {message}",
            hint,
            **details,
        )
    if actions and not _runs_review(actions[0]):
        first = actions[0]
        return refusal(
            "other-work-first",
            f"other work comes first; the next action is {first.command}",
            follow,
            action={"command": first.command, "reason": first.reason},
        )
    if launch.members:
        member = launch.members[0]
        command = ops.action_command(
            ops.CommandAction(_slot_operation(resolved.feature, member))
        )
        return refusal(
            "single-slot",
            f"only {member.role} {member.scope} slot {member.slot} can launch now",
            f"run it alone: {command}",
            command=command,
        )
    message = "no routed review slot can launch now"
    blocking = [row for row in launch.exclusions if row.reason != "slot-recorded"]
    if blocking:
        first_exclusion = blocking[0]
        message += f": {first_exclusion.role} {first_exclusion.scope} is "
        message += first_exclusion.reason
        if first_exclusion.message:
            message += f" ({first_exclusion.message})"
    return refusal("no-launchable-slot", message, follow)


def _runs_review(action: NextAction) -> bool:
    """Whether a routed action launches review slots."""
    return isinstance(action.action, ops.CommandAction) and isinstance(
        action.action.operation, (RunGate, RunGates)
    )


def _batch_changed(
    resolved: ResolvedSnapshotContext,
    current: LaunchSet,
    actions: tuple[NextAction, ...],
) -> HeddleResult:
    return HeddleResult.failure(
        HeddleError(
            "gate-not-converged",
            "the launch set changed while run-gates waited for its locks",
            "follow the current actions and reassess",
            {
                "cause": "launch-set-changed",
                "excluded_slots": [row.payload() for row in current.exclusions],
            },
        ),
        exit_code=ExitCode.FATAL,
        diagnostics=resolved.diagnostics,
        next_actions=actions,
    )


def _batch_input_failure(
    resolved: ResolvedSnapshotContext,
    subject: str,
    error: BaseException,
    launch: LaunchSet | None,
) -> HeddleResult:
    """The typed refusal for unreadable batch inputs, with the set's exclusions."""
    typed = (
        error
        if isinstance(error, KernelError)
        else KernelError(
            code="workspace-invalid",
            message=f"{subject} could not be resolved: {error}",
            hint="repair the declared batch inputs and retry",
        )
    )
    result = kernel_error_result(
        typed,
        exit_codes=_RESOLUTION_EXITS,
        diagnostics=resolved.diagnostics,
        include_feature_switch_action=False,
    )
    if launch is None:
        return result
    return _with_details(
        result, excluded_slots=[row.payload() for row in launch.exclusions]
    )


def _run_locked(
    parsed: RunGate,
    *,
    gate_type: GateType | None = None,
    invocation: ResolvedGateInvocation | None = None,
    held_lock_path: Path | None = None,
    recovering: HeddleError | None = None,
    decodes: entry.ReviewDecodes | None = None,
) -> HeddleResult:
    requested_invocation = invocation
    gate_type = gate_type or GATES.get(parsed.gate)
    if gate_type is None:
        return _usage(
            f"unknown gate {parsed.gate!r}",
            "run `heddle help` for the gate surface",
        )
    resolved = resolve_snapshot_from_cwd(parsed.feature, writable=True)
    if isinstance(resolved, ResolveFeatureFailure):
        return kernel_error_result(
            resolved.error,
            exit_codes=_RESOLUTION_EXITS,
            diagnostics=resolved.diagnostics,
            include_feature_switch_action=False,
        )
    config = resolved.config
    snapshot = resolved.snapshot
    decodes = decodes or entry.ReviewDecodes()

    try:
        with decodes.reading(snapshot):
            pending = _retained_reuse(resolved, parsed)
            if pending is not None:
                return pending
            # Resolve again under the lock: a run that waited on it may find the
            # round's reviewer changed by another run's model fallback.
            invocation = _resolve_invocation(snapshot, config, gate_type, parsed)
            from heddle.runtime.review_assignments import (
                ReviewEvidenceAccess,
                validate_sources,
            )
            from heddle.runtime.verification import verification_statuses

            retained = validate_sources(
                ReviewEvidenceAccess(
                    config.root,
                    snapshot.workspace,
                    snapshot.feature,
                    snapshot.state,
                )
            )
            verification_statuses(config.root, snapshot.state)
            prepared_member = _prepare_member(
                resolved,
                parsed,
                gate_type,
                invocation,
                retained,
                held_lock_path=held_lock_path,
            )
        decodes.clear()
    except _GateLockDrift:
        raise
    except (
        KernelError,
        OSError,
        UnicodeDecodeError,
        ValueError,
        MemoryError,
    ) as error:
        return _preparation_failure(resolved, error)
    if isinstance(prepared_member, HeddleResult):
        return prepared_member
    member = prepared_member
    if recovering is not None and member.reuse == "none":
        return HeddleResult.failure(
            recovering,
            exit_code=_RESOLUTION_EXITS.get(recovering.code, ExitCode.FATAL),
            diagnostics=resolved.diagnostics,
        )

    _present_preparation_diagnostics(member.preparation_diagnostics)
    completion: GateOutcome | ReuseResult
    if member.reuse == "exact":
        completion = cast(ReuseResult, member.completion)
        decision = cast(_GateDecision, member.decision)
        result_run_id = cast(str, member.run_id)
        result_revision = snapshot.state.revision
    else:
        try:
            if member.reuse == "none":
                slot = member.prepared.reviewer_slot
                with _progress_ticker(
                    f"{parsed.gate} {slot}" if slot else parsed.gate,
                    member.invocation.exec_config.cli,
                ):
                    outcome = entry.run_gate_for_runtime(
                        gate_type,
                        member.context,
                        feature=resolved.feature,
                        iteration=member.attempt,
                        max_iterations=member.policy.max_attempts,
                    )
            else:
                outcome = cast(GateOutcome, member.completion)
            _accept_batch_outcome(resolved, member, outcome)
            outcome = cast(GateOutcome, member.completion)
            recorded = _record_batch_member(resolved, member, snapshot.state.revision)
            if isinstance(recorded, HeddleError):
                if (
                    recovering is None
                    and recorded.details.get("cause") == recording.REVISION_DRIFT
                ):
                    return _recover_revision_drift(
                        parsed,
                        gate_type,
                        requested_invocation,
                        held_lock_path,
                        recorded,
                    )
                return HeddleResult.failure(
                    recorded,
                    exit_code=_RESOLUTION_EXITS.get(recorded.code, ExitCode.FATAL),
                    diagnostics=resolved.diagnostics,
                )
            if outcome.gate_exit != 0:
                rerun = _model_fallback(member, held_lock_path)
                if rerun is not None:
                    return rerun
            if outcome.retained_review is not None:
                from heddle.kernel.review_assignments import pending_retained
                from heddle.runtime.review_assignments import retained_response_result

                current = resolve_snapshot_from_cwd(resolved.feature)
                if isinstance(current, ResolveFeatureFailure):
                    raise current.error
                captured_response = next(
                    row
                    for row in pending_retained(current.snapshot.state)
                    if row.run_id == member.run_id
                )
                response_result = retained_response_result(
                    current.config,
                    current.snapshot,
                    captured_response,
                    cached=member.reuse == "recovered",
                )
                # As for a canonical review, only this call's own dispatch
                # has physical counts. A recovered response reports none.
                physical = getattr(outcome, "physical_delivery", None)
                if (
                    member.reuse != "none"
                    or physical is None
                    or response_result.data is None
                ):
                    return response_result
                return replace(
                    response_result,
                    data={
                        **response_result.data,
                        "delivery": delivery_projection(member.prepared, physical),
                    },
                )
        except (KernelError, OSError, UnicodeDecodeError, MemoryError) as error:
            typed_error = (
                error
                if isinstance(error, KernelError)
                else KernelError(
                    code="workspace-invalid",
                    message=f"gate artifact could not be read: {error}",
                    hint=(
                        "check that the completed gate artifact exists and "
                        "is valid UTF-8, then rerun the gate"
                    ),
                )
            )
            return kernel_error_result(
                typed_error,
                exit_codes=_RESOLUTION_EXITS,
                diagnostics=resolved.diagnostics,
                include_feature_switch_action=False,
            )
        completion = outcome
        decision = cast(_GateDecision, member.decision)
        result_run_id = cast(str, member.run_id)
        result_revision = recorded
        if member.reuse == "recovered" and outcome.review_result is not None:
            refreshed = resolve_snapshot_from_cwd(resolved.feature)
            if isinstance(refreshed, ResolveFeatureFailure):
                return kernel_error_result(
                    refreshed.error,
                    exit_codes=_RESOLUTION_EXITS,
                    diagnostics=resolved.diagnostics,
                    include_feature_switch_action=False,
                )
            recorded_run = next(
                run
                for fact in refreshed.snapshot.state.gates
                if fact.gate == parsed.gate and fact.scope == member.scope
                for run in fact.runs
                if run.run_id == result_run_id
            )
            completion = ReuseResult(recorded_run, outcome.review_result)

    next_actions = (
        _steering_next_actions(resolved.feature)
        if isinstance(completion, ReuseResult) or completion.gate_exit == 0
        else ()
    )
    return _gate_result(
        parsed,
        resolved,
        member.prepared,
        member.policy,
        member.scope,
        member.attempt,
        completion,
        decision,
        run_id=result_run_id,
        revision=result_revision,
        preparation_diagnostics=member.preparation_diagnostics,
        next_actions=next_actions,
    )


def _model_fallback(
    member: _BatchMember, held_lock_path: Path | None
) -> HeddleResult | None:
    """Apply the round's fallback after recording the failed review.

    A replacement runs once under the same locks and records its own model.
    A skipped secondary leaves its primary responsible for the review.
    """
    from heddle.kernel import review_assignments as core

    execution = member.invocation.exec_config
    neon_failure = (
        isinstance(member.completion, GateEngineFailure)
        and member.completion.reason in NEON_FALLBACK_REASONS
    )
    if member.run_id is None or (
        not neon_failure and model_fallback(execution.cli, execution.model) is None
    ):
        return None
    current = resolve_snapshot_from_cwd(member.parsed.feature, writable=True)
    if isinstance(current, ResolveFeatureFailure):
        return _fallback_not_started(member, None, current.error)
    state = current.snapshot.state
    assignment = core.assignment_for(state, member.parsed.gate, member.scope)
    runs = core.assignment_runs(state, assignment)
    failed = next((run for run in runs if run.run_id == member.run_id), None)
    if failed is None or failed.round_number is None:
        return None
    row = assignment.rounds[failed.round_number - 1]
    if neon_failure:
        if core.neon_fallback_failure(runs, assignment, row) != failed:
            return None
        if failed.reviewer_slot == "secondary":
            # The primary runs through its own normal path, exactly once.
            skipped = HeddleResult.success(
                {
                    "feature": current.feature,
                    "gate": assignment.role,
                    "reviewer_slot": "secondary",
                    "status": "quota-skipped",
                    "revision": state.revision,
                },
                next_actions=_steering_next_actions(current.feature),
            )
            return _noting_fallback(skipped, assignment, failed)
    elif failed.failure_reason not in FALLBACK_FAILURE_REASONS:
        return None
    # The replacement can use a different CLI. Bind it to the original slot.
    active = core.serving_slots(state, assignment, row)
    reviewer = next(s.reviewer for s in active if s.name == failed.reviewer_slot)
    parsed = replace(member.parsed, **asdict(reviewer))
    try:
        invocation = _resolve_invocation(
            current.snapshot, current.config, member.gate_type, parsed
        )
    except KernelError as error:
        blocked = _fallback_not_started(member, failed, error)
        return (
            _noting_fallback(blocked, assignment, failed) if neon_failure else blocked
        )
    if invocation.exec_config == execution:
        return None
    result = _run_locked(
        parsed,
        gate_type=member.gate_type,
        invocation=invocation,
        held_lock_path=held_lock_path,
    )
    return _noting_fallback(result, assignment, failed)


def _fallback_not_started(
    member: _BatchMember, failed: GateRun | None, error: KernelError
) -> HeddleResult:
    """A due model fallback that could not start, reported as the failure."""
    execution = member.invocation.exec_config
    reason = failed.failure_reason if failed is not None else "a provider failure"
    return HeddleResult.failure(
        HeddleError(
            error.code,
            f"{member.parsed.gate} on {execution.model} at "
            f"{execution.reasoning_effort} failed with {reason} (run "
            f"{member.run_id}), and Heddle's model fallback could not start: "
            f"{error.message}",
            error.hint,
            {"fallback_not_started": {"run_id": member.run_id}},
        ),
        exit_code=_RESOLUTION_EXITS.get(error.code, ExitCode.FATAL),
    )


def _noting_fallback(
    result: HeddleResult, assignment: ReviewAssignment, failed: GateRun
) -> HeddleResult:
    """Name the failed run a fallback replaced, in the fallback's own envelope."""
    from heddle.runtime.review_assignments import neon_fallback_note

    execution = dict(failed.execution_config or {})
    origin = {
        "run_id": failed.run_id,
        "execution": {
            key: execution.get(key) for key in ("cli", "model", "reasoning_effort")
        },
        "failure_reason": failed.failure_reason,
    }
    failed_on = f"{execution.get('model')} at {execution.get('reasoning_effort')}"
    note = (
        neon_fallback_note(assignment, failed)
        if failed.failure_reason in NEON_FALLBACK_REASONS
        else Diagnostic(
            severity=Severity.ADVISORY,
            code="model-fallback",
            message=(
                f"{assignment.role} on {failed_on} failed with {failed.failure_reason} "
                f"(run {failed.run_id}). Heddle reran the slot on its model fallback"
            ),
        )
    )
    diagnostics = tuple(dict.fromkeys((note, *result.diagnostics)))
    if result.error is not None:
        error = result.error
        return replace(
            result,
            error=HeddleError(
                error.code,
                f"{error.message} (after {failed_on} failed with "
                f"{failed.failure_reason})",
                error.hint,
                {**error.details, "fallback_from": origin},
            ),
            diagnostics=diagnostics,
        )
    return replace(
        result,
        data={**(result.data or {}), "fallback_from": origin},
        diagnostics=diagnostics,
    )


def _recover_revision_drift(
    parsed: RunGate,
    gate_type: GateType,
    invocation: ResolvedGateInvocation | None,
    held_lock_path: Path | None,
    drift: HeddleError,
) -> HeddleResult:
    result = _run_locked(
        parsed,
        gate_type=gate_type,
        invocation=invocation,
        held_lock_path=held_lock_path,
        recovering=drift,
    )
    if not result.ok:
        return result
    advisory = Diagnostic(
        severity=Severity.ADVISORY,
        code="review-recorded-after-state-change",
        message=(
            f"workflow state changed while {parsed.gate} ran; its completed "
            "output was revalidated against the current state and recorded "
            "without another provider call"
        ),
    )
    return replace(result, diagnostics=(*result.diagnostics, advisory))


def _with_basis_manifest(
    root: Path,
    workspace: Path,
    outcome: GateOutcome,
    manifest: SourceEvidence | None,
    observations: Mapping[str, ObservedPath] | None,
) -> GateOutcome:
    """Publish the reviewer-basis manifest and name it on the attempt.

    Identity is stamped from the launch captures, so a formatting edit made
    while the reviewer ran keeps the manifest's identities those of the
    reviewed bytes. An attempt is never recorded without its manifest, which
    would read as one opened before review-equivalence records.
    """
    if manifest is None:
        raise ValueError("no reviewer-basis manifest describes the reviewed basis")
    from heddle.runtime.verification import publish_source_evidence

    reference, _reused = publish_source_evidence(
        workspace, manifest, root=root, observed=observations
    )
    artifact = ArtifactRef(reference.artifact, reference.artifact_sha256, "evidence")
    if artifact in outcome.artifacts:
        return outcome
    return replace(outcome, artifacts=(*outcome.artifacts, artifact))


def _check_completed_source(
    snapshot: FeatureSnapshot,
    config: ProjectConfig,
    gate_type: GateType,
    scope: str,
    invocation: ResolvedGateInvocation,
    basis: str,
    outcome: GateOutcome,
    *,
    launch: SourceEvidence | None = None,
    launch_observations: Mapping[str, ObservedPath] | None = None,
) -> tuple[GateOutcome, SourceEvidence | None]:
    """Persist rejection through the ordinary error-event path, never as credit.

    A change while the reviewer ran is accepted only when it is review
    equivalent to the launch manifest; the run still records the launch basis.
    The current reviewer-basis manifest is returned only when it describes
    ``basis`` exactly, so a recovery can record it without preparing again.
    """
    try:
        context = entry.build_gate_context(
            snapshot,
            config,
            gate_type,
            cli=invocation.exec_config.cli,
            milestone_id=scope if gate_type.requires_milestone else None,
            source_observations={},
            basis_only=True,
        )
        current, manifest = entry.prepare_current_review_manifest(context, invocation)
        if current.review_basis_hash == basis:
            return outcome, manifest
        if (
            launch is not None
            and manifest is not None
            and _equivalent_to_launch(
                config.root, launch, manifest, launch_observations
            )
        ):
            return outcome, None
        reason = FailureReason.REVIEWED_SOURCE_CHANGED
        warnings = ("reviewed source changed while the reviewer was running",)
    except (KernelError, OSError, ValueError, MemoryError) as error:
        reason = FailureReason.REVIEWED_SOURCE_UNAVAILABLE
        warnings = (f"reviewed source could not be revalidated: {error}",)
    rejected = GateEngineFailure(
        gate_exit=1,
        reason=reason.value,
        rerun_recommended=None,
        structure_warnings=warnings,
        artifacts=outcome.artifacts,
    )
    return rejected, None


def _equivalent_to_launch(
    root: Path,
    launch: SourceEvidence,
    current: SourceEvidence,
    observations: Mapping[str, ObservedPath] | None,
) -> bool:
    from heddle.kernel.source_manifest import compare_source_evidence
    from heddle.runtime.verification import (
        stamp_changed_equivalence,
        stamp_recorded_equivalence,
    )

    launched = stamp_recorded_equivalence(root, launch, observed=observations)
    return compare_source_evidence(
        launched, stamp_changed_equivalence(root, current, launched)
    ).equivalent


def _retained_reuse(
    resolved: ResolvedSnapshotContext, parsed: RunGate
) -> HeddleResult | None:
    """A completed slot awaiting interpretation cannot purchase another response."""
    from heddle.kernel.review_assignments import (
        attempt_artifacts,
        pending_retained,
        retained_responses,
        serving_slots,
    )
    from heddle.runtime.review_assignments import retained_response_result

    snapshot = resolved.snapshot
    # An indexed response keeps its explicit old-input interpretation semantics
    # and answers before any preparation.
    for retained in pending_retained(snapshot.state):
        assignment = next(
            a
            for a in snapshot.state.review_assignments.assignments
            if a.id == retained.assignment_id
        )
        round_ = assignment.rounds[retained.round_number - 1]
        active = serving_slots(snapshot.state, assignment, round_)
        if assignment.role == parsed.gate and (
            parsed.cli is None
            or any(
                parsed.cli == s.reviewer.cli and s.name == retained.reviewer_slot
                for s in active
            )
        ):
            return retained_response_result(
                resolved.config, snapshot, retained, cached=True
            )
    if snapshot.state.feature_policy is None:
        return None
    gate_type = cast(GateType, GATES.get(parsed.gate))
    try:
        orphans = entry.unrecorded_review_captures(
            resolved.config.root / snapshot.workspace,
            recorded_paths={r.artifact for r in retained_responses(snapshot.state)}
            | {r.artifact for fact in snapshot.state.gates for r in fact.runs},
            rejected_sha256={
                r.artifact_sha256
                for fact in snapshot.state.gates
                for r in fact.runs
                if r.verdict.get("status") == "error" and r.artifact_sha256
            },
            feature=snapshot.feature,
            gate=parsed.gate,
            cli=parsed.cli,
        )
        # A stale capture is neither recovered nor refused here, so its member
        # makes its one call, as at recovery under the lock. One superseded by
        # its launch's recorded outcome is set aside before any preparation.
        recorded = _recorded_outcomes(resolved)
        current = [
            orphan
            for orphan in orphans
            if not _stale_publication(
                orphan, recorded, _publication_preparation(resolved, gate_type, orphan)
            )
        ]
        if not current:
            return None
        if len(current) != 1:
            raise ValueError("multiple unrecorded responses need owner reconciliation")
        orphan = current[0]
        capture = orphan.retained_review
        assert capture is not None
        if _launch(capture.invocation) in recorded:
            # Its launch recorded an outcome that does not supersede it, so it
            # is recoverable only as its launch's exact replay, as under the
            # lock; a duplicate of that outcome refuses.
            _check_capture_replay(
                capture, _publication_preparation(resolved, gate_type, orphan)()
            )
        # Publication before ledger failure is recoverable only when the
        # captured basis still applies.
        checked, manifest = _check_completed_source(
            snapshot,
            resolved.config,
            gate_type,
            capture.invocation.scope,
            _capture_invocation(capture),
            capture.invocation.review_basis_hash,
            orphan,
        )
        if checked.gate_exit != 0:
            raise ValueError(checked.structure_warnings[0])
        workspace = resolved.config.root / snapshot.workspace
        # The same inventory as recovery under the lock: this response's own
        # attempt is adopted, and any other published attempt of its slot,
        # such as a stale one this response replaced, is only described.
        leftovers, notes = entry.attempt_cleanup_inventory(
            workspace,
            capture.invocation,
            recorded_paths={
                item.path
                for item in attempt_artifacts(
                    snapshot.state.review_assignments.attempts
                )
            },
            adopted=orphan,
        )
        adopted = _with_leftovers(orphan, leftovers)
        _report_cleanup((*notes, *entry.private_remnant_notes(adopted.artifacts)))
        recovered = recording.record_retained_review(
            workspace / WORKSPACE_STATE,
            outcome=_with_basis_manifest(
                resolved.config.root,
                workspace,
                adopted,
                manifest,
                None,
            ),
            expected_revision=snapshot.state.revision,
        )
        refreshed = resolve_snapshot_from_cwd(snapshot.feature, writable=True)
        if isinstance(refreshed, ResolveFeatureFailure):
            raise refreshed.error
        row = next(
            r
            for r in pending_retained(refreshed.snapshot.state)
            if r.run_id == recovered.run_id
        )
        return retained_response_result(
            refreshed.config, refreshed.snapshot, row, cached=True
        )
    except (OSError, ValueError) as error:
        raise KernelError(
            code="workspace-invalid",
            message=f"unrecorded completed response needs recovery: {error}",
            hint=(
                "preserve the capture and repair recording; do not rerun the provider"
            ),
        ) from error


def _capture_invocation(capture: entry.CapturedReview) -> ResolvedGateInvocation:
    """The invocation a capture ran under: its execution and overridden axes."""
    return ResolvedGateInvocation(
        GateExecutionConfig(**asdict(capture.invocation.execution)),
        frozenset(capture.overridden_axes),
    )


def _publication_preparation(
    resolved: ResolvedSnapshotContext, gate_type: GateType, orphan: GateOutcome
) -> Callable[[], PreparedGateRun]:
    """Prepare a publication under its own lane, scope and model on demand."""
    binding = _publication_invocation(orphan)
    capture = orphan.retained_review
    invocation = (
        _capture_invocation(capture)
        if capture is not None
        else ResolvedGateInvocation(binding.execution, frozenset())
    )

    def prepare() -> PreparedGateRun:
        from heddle.runtime.review_assignments import build_review_context

        try:
            context = build_review_context(
                resolved.snapshot,
                resolved.config,
                gate_type,
                cli=binding.execution.cli,
                milestone_id=binding.scope if gate_type.requires_milestone else None,
                source_observations={},
            )
            return entry.prepare_gate_run(
                context, gate_type=gate_type, invocation=invocation
            )
        except AntigravityInputTooLarge as error:
            # This preparation is used only to compare publication bindings.
            return error.prepared
        except KernelError as error:
            raise ValueError(
                f"reviewed source could not be revalidated: {error.message}"
            ) from error

    return prepare


@dataclass(frozen=True)
class _ReviewPolicy:
    verdict_gate: bool
    assignment: ReviewAssignment
    assignment_limit: int | None = None

    @property
    def max_attempts(self) -> int | None:
        return self.assignment_limit


@dataclass(frozen=True)
class _GateDecision:
    exit_code: ExitCode


def _review_policy(
    snapshot: FeatureSnapshot, gate: str, scope: str, cli: str
) -> _ReviewPolicy:
    del cli
    from heddle.kernel.review_assignments import assignment_for, selected_policy

    assignment = assignment_for(snapshot.state, gate, scope)
    selected = selected_policy(snapshot.state, gate)
    return _ReviewPolicy(
        verdict_gate=gate in VERDICT_PRODUCING_GATES,
        assignment=assignment,
        assignment_limit=selected.limit,
    )


def _review_attempt(
    policy: _ReviewPolicy,
    state: StateFile,
    cli: str,
    *,
    cached: bool,
) -> int | HeddleResult:
    """Admit the selected slot in the explicit current assignment round."""
    from heddle.kernel.review_assignments import launch_round, serving_slots

    current = launch_round(state, policy.assignment)
    if cached:
        return current.number
    active = serving_slots(state, policy.assignment, current)
    slot = next(s.name for s in active if s.reviewer.cli == cli)
    if state.review_assignments.attempts:
        accepted_slot = any(
            attempt.assignment_id == policy.assignment.id
            and attempt.round_number == current.number
            and attempt.reviewer_slot == slot
            and (
                isinstance(attempt.outcome, CanonicalReview)
                or attempt.interpretation is not None
            )
            for attempt in state.review_assignments.attempts
        )
    else:
        accepted_slot = any(
            source.assignment_id == policy.assignment.id
            and source.round_number == current.number
            and source.reviewer_slot == slot
            for source in state.review_assignments.sources
        )
    if accepted_slot:
        return _usage(
            "this round slot is already accepted and its input changed",
            _accepted_slot_hint(state, policy.assignment),
        )
    return current.number


def _accepted_slot_hint(state: StateFile, assignment: ReviewAssignment) -> str:
    from heddle.kernel import review_assignments as core
    from heddle.kernel.review_closure import assess_review_closure

    if core.assignment_sealed(state, assignment):
        return "Preserve the sealed acceptance; use a new feature for new review scope."
    policy = core.selected_policy(state, assignment.role)
    if policy.mode == "off":
        return "The role is off; obtain an explicit feature policy amendment."
    pending = next(
        (
            d
            for d in state.decisions
            if d.id == assignment.stop_decision_id and d.status == "pending"
        ),
        None,
    )
    if pending is not None:
        return f"Use heddle decisions resolve for stop decision {pending.id} first."
    closure = assess_review_closure(
        core.closure_facts(state, assignment, current_basis="")
    )
    if closure.missing_slots:
        return "Complete the missing reviewer slots first: " + ", ".join(
            closure.missing_slots
        )
    if policy.limit is not None and len(assignment.rounds) >= policy.limit:
        return (
            "The round limit is reached; obtain an owner-approved heddle review "
            "allowance or feature policy amendment."
        )
    payload = json.dumps(
        {
            "schema": "heddle.review-round-input/v1",
            "role": assignment.role,
            "scope": assignment.scope,
            "purpose": "verification",
            "reason": "Verify the original required concerns against current inputs.",
        }
    )
    return (
        "Use heddle review round-open --input-json <file> --feature "
        + state.feature
        + " with JSON "
        + payload
        + "; then run heddle run-gate "
        + assignment.role
        + ". Record ordinary review dispositions for every unresolved original "
        "and the new @coverage duty. Opening is legal before or after lead closure "
        "while the assignment is unsealed and allowance remains."
    )


def _cached_decision(policy: _ReviewPolicy, reuse: ReuseResult) -> _GateDecision:
    projection = entry.machine_projection_from_result(reuse.result)
    return _GateDecision(
        _exit_for(
            verdict_gate=policy.verdict_gate,
            accept_minor=True,
            status=projection["status"],
            findings=projection["findings"],
            severity_classification=projection["severity_classification"],
            gate_exit=0,
        )
    )


def _completed_decision(
    policy: _ReviewPolicy,
    state: StateFile,
    gate: str,
    scope: str,
    attempt: int,
    outcome: GateOutcome,
) -> _GateDecision:
    """Compute recording flags and envelope semantics from the same completion."""
    if outcome.retained_review is not None:
        return _GateDecision(ExitCode.ADVISORY)
    exit_code = _exit_for(
        verdict_gate=policy.verdict_gate,
        accept_minor=True,
        status=outcome.status,
        findings=outcome.findings,
        severity_classification=outcome.severity_classification,
        gate_exit=outcome.gate_exit,
    )
    del state, gate, scope, attempt
    return _GateDecision(exit_code)


def _gate_result(
    parsed: RunGate,
    resolved: ResolvedSnapshotContext,
    prepared: PreparedGateRun,
    policy: _ReviewPolicy,
    scope: str,
    attempt: int,
    completion: GateOutcome | ReuseResult,
    decision: _GateDecision,
    *,
    run_id: str,
    revision: int,
    preparation_diagnostics: tuple[Diagnostic, ...],
    next_actions: tuple[NextAction, ...],
) -> HeddleResult:
    """Render recorded or reused evidence; all state observations are supplied."""
    physical = None
    # The identity a call is credited under. A reused or recovered review
    # keeps its validated original's, which can predate today's preparation.
    credited: PreparedGateRun | entry.ReviewInvocation = prepared
    if isinstance(completion, ReuseResult):
        projection = entry.machine_projection_from_result(completion.result)
        status, findings = projection["status"], projection["findings"]
        structure_warnings = projection["structure_warnings"]
        artifact_relpath = str(completion.run.artifact)
        gate_exit, failure_reason, is_cached = 0, "", True
        credited = completion.result.invocation
    else:
        status, findings = completion.status, completion.findings
        structure_warnings = completion.structure_warnings
        artifact_relpath = completion.artifact_relpath
        gate_exit = completion.gate_exit
        failure_reason = str(completion.reason or "unknown failure")
        is_cached = False
        physical = getattr(completion, "physical_delivery", None)
    from heddle.kernel.review_assignments import (
        retained_responses,
        review_interpretations,
    )

    original = next(
        (r for r in retained_responses(resolved.snapshot.state) if r.run_id == run_id),
        None,
    )
    interpretation = next(
        (
            r
            for r in review_interpretations(resolved.snapshot.state)
            if r.run_id == run_id
        ),
        None,
    )
    if original is not None:
        structure_warnings = [*structure_warnings, *original.warnings]
    diagnostics = (
        resolved.diagnostics
        + preparation_diagnostics
        + tuple(
            Diagnostic(
                severity=Severity.ADVISORY,
                code="gate-output-structure",
                message=(
                    f"{parsed.gate} artifact {artifact_relpath} "
                    f"was not accepted: {warning}"
                )
                if gate_exit != 0
                else (
                    # A cleanup failure the gate log could not record is no
                    # structure drift in the accepted review.
                    f"{parsed.gate} artifact {artifact_relpath} was accepted. "
                    f"{warning}; inspect and remove the private files its "
                    "attempt lists"
                )
                if failure_category(warning)[0] == CLEANUP_WARNING
                else (
                    f"{parsed.gate} artifact {artifact_relpath} was accepted with "
                    f"recoverable structure drift: {warning}; inspect the original "
                    "review and normalize its presentation if coherence requires"
                ),
            )
            for warning in structure_warnings
        )
    )
    if gate_exit != 0:
        assert not isinstance(completion, ReuseResult)
        result = HeddleResult.failure(
            _failed_run_error(
                parsed.gate,
                failure_reason,
                completion.artifacts,
                resolved.config.root / resolved.snapshot.workspace,
                run_id=run_id,
                refused=_refused_launch(completion, prepared),
            ),
            exit_code=decision.exit_code,
            diagnostics=diagnostics,
        )
    else:
        result = HeddleResult.success(
            {
                "feature": resolved.feature,
                "gate": parsed.gate,
                "scope": scope,
                "status": status,
                "cached": is_cached,
                "run_id": run_id,
                "revision": revision,
                "accepted": gate_exit == 0,
                **(
                    {
                        "original_capture": resolved.snapshot.workspace
                        + original.artifact,
                        "interpretation": asdict(interpretation),
                    }
                    if original is not None and interpretation is not None
                    else {}
                ),
                "attempt": attempt,
                "max_attempts": policy.max_attempts,
                # A policy without a round limit (convergence) bounds no rerun.
                "rerun_allowed": policy.max_attempts is None
                or attempt < policy.max_attempts,
                "cap_decision_recorded": False,
                "findings": findings,
                "execution": entry.execution_projection(prepared.invocation),
                "prompt_identity": entry.prompt_identity_projection(
                    prompt_version=credited.prompt_version,
                    effective_prompt_sha256=credited.effective_prompt_sha256,
                    review_basis_hash=credited.review_basis_hash,
                    input_hash=credited.input_hash,
                    review_policy_id=None,
                    output_contract_version=credited.output_contract_version,
                    output_contract_sha256=credited.output_contract_sha256,
                ),
                # Repo-relative artifact path for human/driver consumption
                # (the run fact itself records the workspace-relative form).
                "artifact": (
                    (Path(resolved.snapshot.workspace) / artifact_relpath).as_posix()
                    if artifact_relpath
                    else ""
                ),
                # Only a dispatched launch has bound physical counts.
                **(
                    {"delivery": delivery_projection(prepared, physical)}
                    if physical is not None
                    else {}
                ),
            },
            diagnostics=diagnostics,
            exit_code=decision.exit_code,
            next_actions=next_actions,
        )
    return result


def _failed_run_error(
    name: str,
    failure_reason: str,
    artifacts: tuple[ArtifactRef, ...],
    workspace: Path,
    *,
    run_id: str | None,
    refused: PreparedGateRun | None = None,
) -> HeddleError:
    """A failed gate run's error: its typed reason and failure-guide remedy,
    the same in standalone and batch output. A run that stopped before any
    provider started reports the logical delivery it refused, without
    physical counts."""
    attempt = f" (run {run_id})" if run_id else ""
    return HeddleError(
        code="gate-not-converged",
        message=(
            f"the {name} gate run did not complete cleanly: {failure_reason}{attempt}"
        ),
        hint=_failure_guidance_hint(
            failure_category(failure_reason)[0], artifacts, workspace
        ),
        details=(
            {"delivery": {**delivery_projection(refused), "route": "refused"}}
            if refused is not None
            else {}
        ),
    )


def _refused_launch(
    outcome: GateOutcome, prepared: PreparedGateRun
) -> PreparedGateRun | None:
    """The preparation a failed run refused, when no provider was started."""
    if isinstance(outcome, GateEngineFailure) and outcome.undispatched:
        return prepared
    return None


def _failure_guidance_hint(
    failure_reason: str, artifacts: tuple[ArtifactRef, ...], workspace: Path
) -> str:
    """Point a failed run at the evidence it published and its packaged remedy:
    the immutable log the failure published, ``<output>.<sha256>.log``, and
    the gate summary the run wrote beside it, ``<output>.gate-summary.json``,
    named only when it exists."""
    log = next((ref.path for ref in artifacts if ref.role == "log"), None)
    if log is None:
        evidence = next(
            (ref.path for ref in artifacts if ref.role == "temporary"),
            "the gate summary and the gate log",
        )
    else:
        log_path = PurePosixPath(log)
        output = log_path.name.removesuffix(_LOG_SUFFIX).rpartition(".")[0]
        summary = log_path.with_name(output + _SUMMARY_SUFFIX).as_posix()
        evidence = f"{summary} and {log}" if (workspace / summary).is_file() else log
    guide = (
        f"consult the `{failure_reason}` entry in the installed gate failure "
        "guide; run `heddle doctor` to check the installed guide before rerunning"
    )
    if failure_reason == FailureReason.OUT_OF_SCOPE_ACCESS:
        # Name only this attempt's evidence, never what the reviewer read.
        return (
            f"Investigate the unauthorized read in {evidence}. Correct its cause "
            f"before a manual retry. Then {guide}"
        )
    return f"inspect {evidence}; then {guide}"


def _steering_next_actions(feature: str) -> tuple[NextAction, ...]:
    """The kernel's §12.2 projection, re-resolved AFTER the run-fact write
    and attached to a completed run's envelope — the same walk orient and
    status surface (steering fix: the moment a dual-suite leg
    completes, the CLI itself names the next step). Takes the ALREADY
    resolved slug so the re-resolve never repeats pointer resolution.
    Guidance only: any fault degrades to no actions, never a failed run."""
    try:
        resolved = resolve_snapshot_from_cwd(feature)
        if isinstance(resolved, ResolveFeatureFailure):
            return ()
        from heddle.runtime.readiness import assess_current_readiness

        actions = assess_current_readiness(
            resolved.config,
            resolved.snapshot,
            purpose="command",
        ).next_actions
    except Exception:  # noqa: BLE001 — deliberate catch-all: the run fact
        # is already recorded; steering guidance must never turn a
        # completed gate run into a failure.
        return ()
    return actions


def _exit_for(
    *,
    verdict_gate: bool,
    accept_minor: bool,
    status: str | None,
    findings: Mapping[str, Any],
    severity_classification: Mapping[str, Any] | None,
    gate_exit: int,
) -> ExitCode:
    """Map engine completion + explicit gate kind onto the process exit.

    ``gate_exit != 0`` has first precedence and is always FATAL/3; it is the
    only FATAL result, because every other completion is recorded.
    Verdict gates fail closed (ADVISORY/4) on missing/unrecognized status.
    A clean non-verdict run uses the IMPLEMENT/unknown/contradiction rule.
    Phase 6 callers may opt into accepting minor findings: only the
    Critical/Important IMPLEMENT/unknown intersections plus contradictions are
    actionable; every Minor is accepted.
    """
    if gate_exit != 0:
        return ExitCode.FATAL
    if not verdict_gate and status == "fail":
        return ExitCode.ADVISORY
    if verdict_gate:
        if status is None:
            return ExitCode.ADVISORY
        return _VERDICT_EXITS.get(status, ExitCode.ADVISORY)
    classifications = findings.get("by_classification")
    if not isinstance(classifications, Mapping):
        return ExitCode.ADVISORY
    contradictions = findings.get("contradictions", 0)
    if type(contradictions) is not int or contradictions < 0:
        return ExitCode.ADVISORY
    if accept_minor:
        if not isinstance(severity_classification, Mapping):
            return ExitCode.ADVISORY
        counts = [severity_classification.get(key) for key in _PHASE6_ACTIONABLE_KEYS]
        if any(type(count) is not int or count < 0 for count in counts):
            return ExitCode.ADVISORY
        actionable = sum(cast(int, count) for count in counts) + contradictions
    else:
        counts = [classifications.get(key) for key in ("implement", "unknown")]
        if any(type(count) is not int or count < 0 for count in counts):
            return ExitCode.ADVISORY
        actionable = sum(cast(int, count) for count in counts) + contradictions
    return ExitCode.ADVISORY if actionable > 0 else ExitCode.OK


@dataclass(frozen=True)
class ReuseResult:
    run: GateRun
    result: entry.ReviewResult


@dataclass(frozen=True)
class Execute:
    """No latest same-lane completed event owns this exact input."""


@dataclass(frozen=True)
class Repair:
    error: KernelError


ResultReader = Callable[[GateRun], entry.ReviewResult]


def decide_review_reuse(
    prepared: PreparedGateRun,
    candidates: tuple[GateRun, ...],
    read_result: ResultReader,
    legacy_identity: Callable[[GateRun], str | None] | None = None,
) -> ReuseResult | Execute | Repair:
    """Select one same-lane event and validate its captured canonical replay.

    The reader supplies the event-bound result from the single contained source
    capture. Changed input executes; no older matching event can hide a newer
    completed input. Errors are attempts, never completed review candidates.

    ``legacy_identity`` gives the identity an accepted event would have had
    before private delivery under today's facts, or None. An event recorded
    under exactly that identity replays with its own identity and rendering
    digest, through the same binding and review checks.
    """
    latest = next(
        (
            run
            for run in reversed(candidates)
            if run.cli == prepared.invocation.exec_config.cli
            and run.verdict.get("status") != "error"
        ),
        None,
    )
    if latest is None:
        return Execute()
    replay = prepared
    if latest.input_hash != prepared.input_hash:
        legacy = legacy_identity(latest) if legacy_identity is not None else None
        if legacy is None or latest.input_hash != legacy:
            return Execute()
        replay = replace(
            prepared,
            input_hash=latest.input_hash,
            effective_prompt_sha256=cast(str, latest.effective_prompt_sha256),
        )
    try:
        result = read_result(latest)
        entry.validate_review_replay(result, replay, prepared.feature)
    except (KernelError, OSError, ValueError, MemoryError) as error:
        return Repair(
            error
            if isinstance(error, KernelError)
            else KernelError(
                code="workspace-invalid",
                message=f"cached gate result could not be validated: {error}",
                hint=(
                    "restore the completed canonical gate result before "
                    "rerunning the gate"
                ),
            )
        )
    return ReuseResult(latest, result)


def _record(
    workspace_dir: Path,
    gate: str,
    scope: str,
    cli: str,
    input_hash: str,
    outcome: GateOutcome,
    *,
    invocation: ResolvedGateInvocation,
    review_basis_hash: str | None = None,
    prompt_version: str | None = None,
    effective_prompt_sha256: str | None = None,
    errored: bool = False,
    accept_minor: bool = False,
    expected_revision: int | None = None,
    assignment_id: str | None = None,
    round_number: int | None = None,
    reviewer_slot: str | None = None,
    interpretation: dict[str, Any] | None = None,
    recorded_at: str | None = None,
    review_policy_id: str | None = None,
) -> recording.GateRecording:
    if outcome.retained_review is not None:
        return recording.record_retained_review(
            workspace_dir / WORKSPACE_STATE,
            outcome=outcome,
            expected_revision=cast(int, expected_revision),
        )
    if not errored:
        expected_reports = outcome.findings["by_classification"].get("report")
        if (
            type(expected_reports) is not int
            or len(outcome.report_findings) != expected_reports
        ):
            raise KernelError(
                code="workspace-invalid",
                message="gate REPORT projection is incomplete",
                hint="repair the artifact/detail projection before recording",
            )
    now = recorded_at or _utc_now()
    execution_config = invocation.exec_config
    run_fact: dict[str, Any] = {
        "at": now,
        "cli": execution_config.cli,
        "artifact": outcome.artifact_relpath,
        "input_hash": input_hash,
        "execution_config": entry.execution_config_projection(invocation),
        "overridden_axes": sorted(invocation.explicit_axes),
        **(
            {"review_policy_id": review_policy_id}
            if review_policy_id is not None
            else {}
        ),
        **(
            {"review_basis_hash": review_basis_hash}
            if review_basis_hash is not None
            else {}
        ),
        **({"prompt_version": prompt_version} if prompt_version is not None else {}),
        **(
            {"effective_prompt_sha256": effective_prompt_sha256}
            if effective_prompt_sha256 is not None
            else {}
        ),
        # an engine run that did not complete cleanly is recorded with
        # the error marker so the gate cap can count it; the engine's own
        # (partial) verdict is never trustworthy on this path.
        "verdict": {"status": "error"} if errored else outcome.verdict,
        "findings": dict(outcome.findings),
        "report_findings": [
            {
                "finding_id": finding.finding_id,
                "title": finding.title,
                "severity": finding.severity,
            }
            for finding in outcome.report_findings
        ]
        if not errored
        else [],
        **(
            {"artifact_sha256": outcome.artifact_sha256}
            if outcome.artifact_sha256 is not None
            else {}
        ),
        **(
            {"failure_reason": str(outcome.reason or "unknown failure")}
            if errored
            else {}
        ),
    }
    if assignment_id is not None:
        run_fact.update(
            assignment_id=assignment_id,
            round_number=round_number,
            reviewer_slot=reviewer_slot,
        )
    decisions = [
        {
            "kind": "finding",
            "class": 4,
            "origin_finding_id": finding.finding_id,
            "source": f"{gate}#{seq}",
            "title": finding.title,
            **(
                {"recommendation": finding.recommendation}
                if finding.recommendation is not None
                else {}
            ),
            "status": "pending",
            "routes_to": _recorded_routes_to(finding),
            "created_at": now,
        }
        for seq, finding in enumerate(outcome.report_findings, start=1)
        if not errored and not (accept_minor and finding.severity == "minor")
    ]
    for decision in decisions:
        decision.update(
            rationale=None, resolution=None, resolution_source=None, resolved_at=None
        )
    return recording.record_gate_run(
        workspace_dir / WORKSPACE_STATE,
        gate=gate,
        scope=scope,
        run_fact=run_fact,
        decisions=decisions,
        expected_revision=expected_revision,
        interpretation=interpretation,
        artifacts=outcome.artifacts,
    )


def record_interpreted_review(
    snapshot: FeatureSnapshot,
    workspace: Path,
    retained: RetainedReview,
    capture: entry.CapturedReview,
    outcome: GateOutcome,
    *,
    author: str,
    reason: str,
) -> recording.GateRecording:
    """Use normal REPORT allocation with the original provider attempt identity."""
    invocation = capture.invocation
    return _record(
        workspace,
        invocation.gate,
        invocation.scope,
        invocation.execution.cli,
        invocation.input_hash,
        outcome,
        invocation=ResolvedGateInvocation(
            invocation.execution, frozenset(capture.overridden_axes)
        ),
        review_basis_hash=invocation.review_basis_hash,
        prompt_version=invocation.prompt_version,
        effective_prompt_sha256=invocation.effective_prompt_sha256,
        review_policy_id=invocation.review_policy_id,
        expected_revision=snapshot.state.revision,
        accept_minor=True,
        assignment_id=invocation.assignment_id,
        round_number=invocation.round_number,
        reviewer_slot=invocation.reviewer_slot,
        recorded_at=retained.at,
        interpretation={
            "run_id": retained.run_id,
            "capture_sha256": retained.artifact_sha256,
            "result_sha256": outcome.artifact_sha256,
            "author": author,
            "reason": reason,
            "at": _utc_now(),
        },
    )


def _recorded_routes_to(finding: GateReportFinding) -> list[str]:
    """Normalize one transcribed route; every incomplete shape fails closed."""
    raw_route = finding.route
    if not isinstance(raw_route, str):
        return []
    route = normalize_decision_route(raw_route)
    return [route] if route is not None else []


def _elapsed(seconds: float) -> str:
    hours, rest = divmod(int(seconds), 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return f"{hours}h{minutes:02d}m"
    return f"{minutes}m{secs:02d}s" if minutes else f"{secs}s"


@dataclass(frozen=True)
class _SlotProgress:
    label: str
    cli: str
    state: str
    duration_s: int | None = None


def _slot_progress(member: _BatchMember) -> _SlotProgress:
    state = {"pending": "running", "failed": "failed"}.get(member.execution, "done")
    return _SlotProgress(
        member.label, member.invocation.exec_config.cli, state, member.duration_s
    )


def _batch_progress_line(elapsed_s: float, slots: list[_SlotProgress]) -> str:
    """One stderr line naming every launched slot's reviewer and state."""
    rows = []
    for slot in slots:
        state = slot.state
        if slot.duration_s is not None and state != "running":
            state += f" after {_elapsed(slot.duration_s)}"
        rows.append(f"{slot.label} ({slot.cli}) {state}")
    return f"heddle run-gates: {_elapsed(elapsed_s)} elapsed; " + "; ".join(rows)


def _gate_progress_line(label: str, cli: str, elapsed_s: float) -> str:
    return f"heddle run-gate: {label} ({cli}) running, {_elapsed(elapsed_s)} elapsed"


@contextmanager
def _progress_ticker(label: str, cli: str) -> Iterator[None]:
    """Print one progress line per interval while the provider runs, on
    stderr so the envelope on stdout stays clean."""
    stop = threading.Event()
    started = time.monotonic()

    def tick() -> None:
        while not stop.wait(_PROGRESS_INTERVAL_S):
            line = _gate_progress_line(label, cli, time.monotonic() - started)
            print(line, file=sys.stderr)

    thread = threading.Thread(target=tick, name="heddle-run-gate-progress", daemon=True)
    thread.start()
    try:
        yield
    finally:
        stop.set()
        thread.join()


def _preparation_notes(members: list[_BatchMember]) -> tuple[Diagnostic, ...]:
    """Members' launch advice once each: slots of one review share its inputs."""
    return tuple(
        dict.fromkeys(
            diagnostic
            for member in members
            for diagnostic in member.preparation_diagnostics
        )
    )


def _present_preparation_diagnostics(
    diagnostics: tuple[Diagnostic, ...],
) -> None:
    """Surface advisory preparation facts before any provider dispatch."""
    for diagnostic in diagnostics:
        if diagnostic.code not in (_LAUNCH_ADVICE_CODE, _UPGRADE_ADVICE_CODE):
            continue
        print(
            f"note: {diagnostic.code}: {diagnostic.message}",
            file=sys.stderr,
        )


def _usage(message: str, hint: str) -> HeddleResult:
    return HeddleResult.failure(
        HeddleError(code="usage", message=message, hint=hint),
        exit_code=ExitCode.USAGE,
    )


def _emit(result: HeddleResult, json_mode: bool) -> int:
    return emit_envelope(result, json_mode, _render_human)


def _render_human(result: HeddleResult) -> None:
    if result.error is not None:
        error = result.error
        print(f"heddle: error[{error.code}]: {error.message}", file=sys.stderr)
        print(f"  hint: {error.hint}", file=sys.stderr)
        for line in failed_member_lines(error):
            print(line, file=sys.stderr)
    else:
        data = result.data or {}
        # run-gates reports one row per member; run-gate reports one gate.
        for row in data.get("members") or [data]:
            slot = f" {row['reviewer_slot']}" if row.get("reviewer_slot") else ""
            cached = " (cached)" if row.get("cached") else ""
            print(
                f"{row.get('gate')}{slot} [{data.get('feature')}] — "
                f"{row.get('status') or 'reported'}{cached}"
            )
    for diagnostic in result.diagnostics:
        if diagnostic.code in (_LAUNCH_ADVICE_CODE, _UPGRADE_ADVICE_CODE):
            continue
        print(f"note: {diagnostic.code}: {diagnostic.message}", file=sys.stderr)
