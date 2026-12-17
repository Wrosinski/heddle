"""Canonical gate-input preparation and semantic identity.

This module owns the pure, domain-separated manifest encoding. File discovery
is deliberately declaration-driven: feature documents, registry context
builders, explicitly supplied reviewed inputs, and milestone ownership are the
only source inputs. Repository-wide walks are never used as implicit review
scope.
"""

from __future__ import annotations

import ast
import hashlib
import io
import json
import posixpath
import re
import tokenize
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import asdict, dataclass, replace
from functools import cache
from pathlib import Path, PurePosixPath
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Literal, Protocol
from urllib.parse import unquote, urlsplit

from heddle.contracts.schemas import WORKSPACE_BRIEF
from heddle.gate.diff import BaselineTestChange, baseline_test_changes
from heddle.gate.extraction import (
    extract_acceptance_criteria_blocks,
    extract_command_test_paths,
    extract_explicit_test_paths,
    unsupported_command_test_tokens,
    unsupported_explicit_test_tokens,
)
from heddle.gate.input_navigation import (
    CODEX_INLINE_LIMIT,
    INDEX_KIND,
    NAVIGATION_POLICY,
    OPTIONAL_ROOT,
    PRIVATE_INDEX,
    CaptureRoute,
    diff_paths,
    private_input_digest,
    private_input_pages,
    private_report_files,
    route_antigravity_capture,
)
from heddle.gate.overlap import compute_overlap
from heddle.gate.preflight import preflight
from heddle.gate.prompt import (
    ANTIGRAVITY_LANE_BLOCK,
    RELEVANT_TEST_FILES,
    WITNESS_PROPOSAL,
    RerunLedger,
    _checkout_label,
    build_antigravity_milestone_context,
    build_codex_local_review_instructions,
    build_codex_milestone_context,
    build_rerun_ledger,
    build_runtime_manifest,
    build_test_scaffolding_context,
    measure_runtime_manifest,
    render_template,
    resolve_tests_root,
)
from heddle.gate.results import ReviewOutputContract, canonical_json
from heddle.gate.types import (
    ContextProjection,
    DiffResult,
    GateContext,
    GateExecutionConfig,
    GateInputContract,
    GateType,
    OverlapResult,
    PreflightResult,
    PreparedDiff,
    PreparedGateRun,
    PromptTransport,
    RenderedText,
    ResolvedGateInvocation,
    ResolvedGatePrompt,
    ReviewBasis,
    ReviewDecision,
    ReviewDuty,
    ReviewedInput,
    ReviewInputs,
)
from heddle.io.git import (
    GitError,
    observe_dirty_paths,
    read_commit_blob,
    read_head_blob,
)
from heddle.io.source import (
    capture_source_path,
    observe_source,
    resolve_source_definition,
)
from heddle.kernel.managed_regions import authored_plan, authored_plan_observation
from heddle.kernel.markdown_structure import markdown_lines
from heddle.kernel.project_config import KernelError
from heddle.kernel.review_equivalence import equivalence_identity
from heddle.kernel.source_manifest import (
    EvidenceComponent,
    ObservedPath,
    SourceDefinition,
    SourceEvidence,
    build_source_evidence,
    normalize_paths,
    safe_relative_parts,
)
from heddle.kernel.test_bindings import (
    PARSER_PYTHON,
    PrimaryTestBinding,
    PythonSymbolInspection,
    TestBindingIssue,
    inspect_python_test_source,
    is_python_source_issue,
    parse_primary_test_bindings,
    resolve_primary_test_binding,
)

if TYPE_CHECKING:
    from markdown_it import MarkdownIt
    from markdown_it.token import Token

_BASIS_DOMAIN = b"heddle.gate-review-basis/v4"
# Every current launch, with or without private inputs. The v4 domain only
# rebuilds the identity an accepted launch had before private delivery.
_INPUT_DOMAIN = b"heddle.gate-input/v5"
_LEGACY_INPUT_DOMAIN = b"heddle.gate-input/v4"
_HEX64 = re.compile(r"^[0-9a-f]{64}$")
_DIFF_CONSUMING_CONTEXT_BUILDERS = frozenset({"milestone", "test-scaffolding"})


class _MilestoneContextBuilder(Protocol):
    def __call__(
        self, ctx: GateContext, diff: DiffResult, gate_name: str, *, diff_text: str
    ) -> RenderedText: ...


@dataclass(frozen=True)
class _LocalInstructions:
    """A lane's local-workspace instruction section and the gates that carry it."""

    gates: frozenset[str]
    build: Callable[[GateContext, str], RenderedText]


@dataclass(frozen=True)
class _LaneCapabilities:
    """The lane-specific decisions gate preparation takes for one review lane.

    Each field answers one decision, and its default takes none of it:
    - ``navigation_limit``: an assembled input longer than this many characters
      is led by the captured-input navigation policy;
    - ``local_instructions``: the section placed before the runtime manifest
      for the gates it names;
    - ``milestone_context``: builds the embedded milestone context for a gate
      with the milestone context builder, inserted after the runtime manifest;
    - ``lane_block``: the lane's own rules, the last runtime section of every
      gate;
    - ``route_capture``: decides the assembled capture's delivery route, which
      is frozen with the prepared run. A refused route refuses preparation.
    """

    navigation_limit: int | None = None
    local_instructions: _LocalInstructions | None = None
    milestone_context: _MilestoneContextBuilder | None = None
    lane_block: str | None = None
    route_capture: Callable[[str], CaptureRoute] | None = None

    def needs_navigation(self, text: str) -> bool:
        return self.navigation_limit is not None and len(text) > self.navigation_limit


_NO_LANE_CAPABILITIES = _LaneCapabilities()
# One row per lane; adding a lane is a row. A lane without a row takes none of
# the decisions, as every lane but Codex did before this table.
_LANE_CAPABILITIES: Mapping[str, _LaneCapabilities] = MappingProxyType(
    {
        "claude": _NO_LANE_CAPABILITIES,
        "codex": _LaneCapabilities(
            navigation_limit=CODEX_INLINE_LIMIT,
            local_instructions=_LocalInstructions(
                frozenset(
                    {
                        "spec-review",
                        "plan-review",
                        "milestone-review",
                        "review-test-scaffolding",
                    }
                ),
                build_codex_local_review_instructions,
            ),
            milestone_context=build_codex_milestone_context,
        ),
        "antigravity": _LaneCapabilities(
            milestone_context=build_antigravity_milestone_context,
            lane_block=ANTIGRAVITY_LANE_BLOCK,
            route_capture=route_antigravity_capture,
        ),
    }
)


def _lane_capabilities(cli: str) -> _LaneCapabilities:
    """The one resolver of a lane's preparation decisions."""
    return _LANE_CAPABILITIES.get(cli, _NO_LANE_CAPABILITIES)


def delivery_route(prepared: PreparedGateRun) -> str:
    """Report the prepared route before binding the private directory."""
    if prepared.antigravity_route is not None:
        return prepared.antigravity_route.kind
    lane = _lane_capabilities(prepared.invocation.exec_config.cli)
    return "indexed" if lane.needs_navigation(prepared.transport.stdin) else "stdin"


# The physical launch: standard input with its framing, then the transport
# files an adapter stages for mandatory content and their index.
PHYSICAL_DELIVERY_KEYS = (
    "physical_stdin_bytes",
    "transport_payload_bytes",
    "transport_index_bytes",
)


def delivery_projection(
    prepared: PreparedGateRun,
    physical: Mapping[str, int] | None = None,
    *,
    estimated: bool = False,
) -> dict[str, Any]:
    """One prepared launch's delivery, every count in UTF-8 bytes.

    ``required_bytes`` is the assembled launch text before adapter routing,
    ``required_volume_bytes`` adds the system text and required files, and
    ``optional_bytes`` counts the eligible report bodies delivered privately.
    ``physical`` gives the adapter's counts, None for a launch that is not
    sent, and ``estimated`` marks counts measured at a reserved attempt path.
    Workspace duties stay unverified. Nothing private is named.
    """
    inputs = prepared.review_inputs
    transport = prepared.transport
    required = len(transport.stdin.encode())
    system = len((transport.system or "").encode())
    sizes = dict(inputs.sizes) if inputs is not None else {}
    return {
        "route": delivery_route(prepared),
        "required_bytes": required,
        "system_bytes": system,
        "optional_bytes": sum(
            len(data)
            for name, data in inputs.files.items()
            if inputs.kinds[name] == "reports"
        )
        if inputs is not None
        else 0,
        "sizes": sizes,
        "required_volume_bytes": required + system + sizes.get("required_files", 0),
        "duties": [
            {
                **asdict(duty),
                **({"verified": False} if duty.kind == "workspace" else {}),
            }
            for duty in (inputs.duties if inputs is not None else ())
        ],
        "physical_estimated": estimated,
        **{
            key: physical[key] if physical is not None else None
            for key in PHYSICAL_DELIVERY_KEYS
        },
    }


def encode_gate_manifest(records: tuple[tuple[str, bytes], ...]) -> bytes:
    """Encode ordered named byte records using the ratified v1 framing."""
    encoded = bytearray()
    for name, value in records:
        if not isinstance(name, str) or not isinstance(value, bytes):
            raise TypeError("gate manifest records must be (str, bytes) pairs")
        name_bytes = name.encode("utf-8")
        encoded += len(name_bytes).to_bytes(8, "big") + name_bytes
        encoded += len(value).to_bytes(8, "big") + value
    return bytes(encoded)


def input_contract_for(gate_type: GateType) -> GateInputContract:
    """Derive the one immutable input-contract projection from GateType."""
    return GateInputContract(
        requires_spec=gate_type.requires_spec,
        requires_plan=gate_type.requires_plan,
        requires_milestone=gate_type.requires_milestone,
        requires_diff=gate_type.requires_diff,
        context_builders=gate_type.context_builders,
        source_selector=gate_type.source_selector,
    )


def gate_requires_diff_resolution(gate_type: GateType) -> bool:
    """Whether preparation consumes diff data, directly or through context."""
    return gate_type.requires_diff or bool(
        _DIFF_CONSUMING_CONTEXT_BUILDERS.intersection(gate_type.context_builders)
    )


def gate_scope(gate_type: GateType, context: GateContext) -> str:
    """Return the canonical scope for a gate and its resolved context."""
    return (
        str(context.milestone)
        if gate_type.requires_milestone and context.milestone is not None
        else "feature"
    )


def prepared_validation_error(
    gate_type: GateType,
    context: GateContext,
    prepared: PreparedGateRun,
) -> KernelError | None:
    """Validate one prepared handoff before any runner uses its contents."""
    expected_scope = gate_scope(gate_type, context)
    if (
        prepared.feature != context.feature
        or prepared.gate != gate_type.name
        or prepared.scope != expected_scope
    ):
        return KernelError(
            code="workspace-invalid",
            message=(
                "prepared gate identity does not match requested "
                f"{gate_type.name}/{expected_scope}"
            ),
            hint="prepare the selected gate again",
        )
    prepared_cli = prepared.invocation.exec_config.cli
    if prepared_cli not in gate_type.supported_clis:
        return KernelError(
            code="workspace-invalid",
            message=(
                f"prepared CLI {prepared_cli} is not supported by gate {gate_type.name}"
            ),
            hint="prepare the selected gate again",
        )
    return None


@dataclass(frozen=True)
class _CapturedReviewInputs:
    basis: ReviewBasis
    scope: str
    output_version: str | None
    output_digest: str | None
    contract: GateInputContract
    prompt: ResolvedGatePrompt
    diff: PreparedDiff
    diff_text: str
    overlap: OverlapResult
    preflight: PreflightResult
    reviewed: tuple[ReviewedInput, ...]
    projections: tuple[ContextProjection, ...]
    rule_context: str
    diagnostics: tuple[str, ...]
    binding_issues: tuple[TestBindingIssue, ...]
    manifest: SourceEvidence | None = None
    # The RELEVANT TEST FILES a scaffolding launch carries, in delivered order.
    relevant_tests: tuple[str, ...] = ()
    # The tests root as resolved once at capture, when the role uses it.
    tests_root: str | None = None


def _capture_review_inputs(
    context: GateContext,
    *,
    gate_type: GateType,
    invocation: ResolvedGateInvocation,
    prompt: ResolvedGatePrompt,
    diff: DiffResult,
    basis_only: bool = False,
) -> _CapturedReviewInputs:
    """Capture stable sources once for both full and producer-basis preparation.

    Basis-only preparation and an assignment launch also name the reviewer-basis
    manifest from this same capture, so it always describes the prepared basis.
    Basis-only preparation skips the uncommitted-input advice, which only a
    launch reports.
    """
    contract = input_contract_for(gate_type)
    exec_config = invocation.exec_config
    output_version, output_digest = _output_contract_identity(gate_type)
    diff_bytes = diff.diff_path.read_bytes()
    diff_text = diff_bytes.decode("utf-8")
    workflow_paths = _workflow_control_paths(context)
    diff = replace(
        diff,
        untracked_files=tuple(
            path
            for path in diff.untracked_files
            if not any(_paths_overlap(path, control) for control in workflow_paths)
        ),
    )
    scope = gate_scope(gate_type, context)
    overlap = (
        compute_overlap(diff.changed_files, context.owned_paths)
        if gate_requires_diff_resolution(gate_type)
        else OverlapResult(status="unassessed", files=())
    )
    preflight_result = preflight(
        gate_type=gate_type,
        # An anomaly reaches the runtime manifest, so it names the plan by the
        # checkout-relative label the reviewer's instructions use.
        plan_path=(
            _stable_document_path(context, context.plan_path)
            if context.plan_path
            else None
        ),
        milestone=context.milestone,
        milestone_section=context.milestone_section,
        satisfies_ac_ids=context.satisfies_ac_ids,
        diff_non_empty=bool(diff_bytes),
        changed_files=diff.changed_files,
        owned_paths=context.owned_paths,
        overlap_files=overlap.files,
        untracked_files=diff.untracked_files,
        allowed_non_owned_paths=workflow_paths,
    )
    allow_missing = preflight_result.fatal_reason is not None
    owned, source_paths, owned_definition = _owned_content(
        context, contract, allow_empty=allow_missing
    )
    # Every current and replay variant selects, renders and classifies against
    # this one resolution, read only for a role whose subject or duties use it.
    tests_root = (
        resolve_tests_root(context.repo_root)
        if "test-scaffolding" in contract.context_builders
        or "tests" in _WORKSPACE_DUTIES.get(gate_type.name, ())
        else None
    )
    projections, scaffold_paths, binding_issues = _context_projections(
        context,
        contract,
        diff,
        _lane_capabilities(exec_config.cli),
        diff_text=diff_text,
        tests_root=tests_root,
    )
    reviewed = _declared_reviewed_inputs(
        context,
        contract,
        projections,
        allow_missing_required=allow_missing,
    )
    document_paths = tuple(
        _logical_document_path(context, path, label)
        for required, path, label in (
            (contract.requires_spec, context.spec_path, "spec"),
            (contract.requires_plan, context.plan_path, "plan"),
        )
        if required and path is not None
    )
    source_advice: tuple[str, ...] = ()
    if not basis_only:
        advised = {*document_paths, *source_paths, *scaffold_paths}
        if contract.requires_plan and context.plan_path is not None:
            plan = _logical_document_path(context, context.plan_path, "plan")
            if not _authored_plan_uncommitted(context, plan):
                # A change confined to the generated plan-status region is not
                # an authored change to commit before review.
                advised.discard(plan)
        source_advice = _review_source_advice(context.repo_root, tuple(advised))
    basis_records = _review_basis_records(
        context,
        contract,
        gate_type,
        scope,
        exec_config,
        prompt,
        reviewed,
        owned,
        allow_missing=allow_missing,
    )
    basis = ReviewBasis(
        gate=gate_type.name,
        review_basis_hash=hashlib.sha256(
            encode_gate_manifest(tuple(basis_records))
        ).hexdigest(),
        ac_ids=tuple(
            context.satisfies_ac_ids
            if gate_type.requires_milestone
            else context.spec_ac_ids
        ),
        active_rules=None,
        output_contract_version=output_version,
        output_contract_sha256=output_digest,
    )
    return _CapturedReviewInputs(
        basis=basis,
        scope=scope,
        output_version=output_version,
        output_digest=output_digest,
        contract=contract,
        prompt=prompt,
        diff=PreparedDiff(
            source=diff.source,
            source_detail=diff.source_detail,
            changed_files=diff.changed_files,
            untracked_files=diff.untracked_files,
            warnings=diff.warnings,
        ),
        diff_text=diff_text,
        overlap=overlap,
        preflight=preflight_result,
        reviewed=reviewed,
        projections=projections,
        rule_context="",
        diagnostics=(*context.preparation_diagnostics, *source_advice),
        binding_issues=binding_issues,
        manifest=(
            _reviewer_basis_manifest(
                context,
                basis_records,
                reviewed,
                owned_definition,
                (*document_paths, *scaffold_paths),
            )
            if basis_only or context.review_assignment is not None
            else None
        ),
        relevant_tests=scaffold_paths,
        tests_root=tests_root,
    )


def prepare_review_basis(
    context: GateContext,
    *,
    gate_type: GateType,
    invocation: ResolvedGateInvocation,
    prompt: ResolvedGatePrompt,
    diff: DiffResult,
) -> ReviewBasis:
    """Compute stable role validation inputs without rendering rerun history."""
    return prepare_review_basis_manifest(
        context, gate_type=gate_type, invocation=invocation, prompt=prompt, diff=diff
    )[0]


def prepare_review_basis_manifest(
    context: GateContext,
    *,
    gate_type: GateType,
    invocation: ResolvedGateInvocation,
    prompt: ResolvedGatePrompt,
    diff: DiffResult,
) -> tuple[ReviewBasis, SourceEvidence | None]:
    """The stable basis and the reviewer-basis manifest naming its parts."""
    captured = _capture_review_inputs(
        context,
        gate_type=gate_type,
        invocation=invocation,
        prompt=prompt,
        diff=diff,
        basis_only=True,
    )
    return captured.basis, captured.manifest


def prepare_gate_run(
    context: GateContext,
    *,
    gate_type: GateType,
    invocation: ResolvedGateInvocation,
    prompt: ResolvedGatePrompt,
    diff: DiffResult,
) -> PreparedGateRun:
    """Render exact current/replay transports from one captured source set."""
    captured = _capture_review_inputs(
        context, gate_type=gate_type, invocation=invocation, prompt=prompt, diff=diff
    )
    if gate_type.name == "review-test-scaffolding" and captured.binding_issues:
        details = "; ".join(
            f"{issue.ac_id}: {issue.target}: {issue.reason}"
            for issue in captured.binding_issues
        )
        hint = (
            "add or repair each Verified-by target using a module test function "
            "or a Test class-qualified method"
        )
        if any(is_python_source_issue(i.reason) for i in captured.binding_issues):
            hint = (
                f"Heddle parses bound test files with its own Python {PARSER_PYTHON}; "
                "fix the reported source, or run Heddle on a Python version that "
                f"accepts its syntax; otherwise {hint}"
            )
        raise _input_error(
            f"review-test-scaffolding primary bindings are invalid: {details}", hint
        )
    current = _prepare_variant(context, captured, gate_type, invocation)
    if context.review_assignment is not None:
        return current
    if (
        context.prior_review_artifacts
        and context.latest_lane_run_id == context.prior_review_artifacts[-1].run_id
    ):
        latest = context.prior_review_artifacts[-1]
        replay_context = replace(
            context,
            prior_review_artifacts=context.prior_review_artifacts[:-1],
            prior_completed_runs=context.prior_completed_runs - 1,
            prior_decisions=[
                decision
                for decision in context.prior_decisions
                if not (
                    decision.get("status") == "pending"
                    and decision.get("origin_run_id") == latest.run_id
                )
            ],
        )
        replay = _prepare_variant(replay_context, captured, gate_type, invocation)
        if replay.input_hash == latest.input_hash:
            return replay
    return current


def _prepare_variant(
    context: GateContext,
    captured: _CapturedReviewInputs,
    gate_type: GateType,
    invocation: ResolvedGateInvocation,
) -> PreparedGateRun:
    """Pure rendering and identity over captured sources and disposition data."""
    lane = _lane_capabilities(invocation.exec_config.cli)
    ledger = build_rerun_ledger(context)
    private = _private_plan(context, captured, ledger)
    rendered, manifest_index, duties = _runtime_sections(
        context, captured, gate_type, lane, ledger, private
    )
    runtime_sections = tuple(section.text for section in rendered)
    fixed = sum(section.fixed for section in rendered)
    stdin = "\n\n".join(
        section
        for section in (captured.prompt.transport.stdin, *runtime_sections)
        if section
    ).strip()
    if lane.needs_navigation(stdin):
        # This changes review behavior, unlike the transport-only wrapper.
        # Test the original assembled length once: the inline boundary stays put.
        stdin = NAVIGATION_POLICY + "\n\n" + stdin
        fixed += len(NAVIGATION_POLICY.encode())
    route = lane.route_capture(stdin) if lane.route_capture is not None else None
    optional_root_offset = None
    if private.index is not None:
        # The root is the final field in the generated manifest. Measure back
        # from the end so navigation and leading whitespace cannot shift it.
        # Never search the full prompt: a diff or report may quote the marker.
        manifest = runtime_sections[manifest_index]
        tail = "\n\n".join(runtime_sections[manifest_index:]).rstrip()
        optional_root_offset = (
            len(stdin) - len(tail) + manifest.rindex(json.dumps(OPTIONAL_ROOT))
        )
    transport = PromptTransport(system=captured.prompt.transport.system, stdin=stdin)
    effective_digest = hashlib.sha256(
        canonical_json({"system": transport.system, "stdin": transport.stdin})
    ).hexdigest()
    input_hash = hashlib.sha256(
        encode_gate_manifest(
            tuple(
                _input_records(
                    context,
                    captured.basis.review_basis_hash,
                    effective_digest,
                    private.identity,
                )
            )
        )
    ).hexdigest()
    prepared = PreparedGateRun(
        assignment_id=context.review_assignment.id
        if context.review_assignment
        else None,
        round_number=context.assignment_round.number
        if context.assignment_round
        else None,
        reviewer_slot=context.reviewer_slot,
        required_prior_references=context.required_prior_references,
        reviewer_basis_manifest=captured.manifest,
        feature=context.feature,
        gate=gate_type.name,
        scope=captured.scope,
        invocation=invocation,
        prompt=captured.prompt,
        prompt_version=captured.prompt.prompt_version,
        effective_prompt_sha256=effective_digest,
        transport=transport,
        runtime_sections=runtime_sections,
        reviewed_inputs=captured.reviewed,
        review_basis_hash=captured.basis.review_basis_hash,
        input_hash=input_hash,
        diff=captured.diff,
        diff_text=captured.diff_text,
        overlap=captured.overlap,
        preflight=captured.preflight,
        diagnostics=captured.diagnostics,
        output_contract=gate_type.output_contract,
        output_contract_version=captured.output_version,
        output_contract_sha256=captured.output_digest,
        ac_ids=captured.basis.ac_ids,
        prior_reviews=context.prior_review_artifacts,
        active_rules=captured.basis.active_rules,
        review_decisions=tuple(
            ReviewDecision(
                item["id"],
                item["status"],
                item["origin_run_id"],
                item["origin_finding_id"],
            )
            for item in context.prior_decisions
        ),
        antigravity_route=route,
        optional_root_offset=optional_root_offset,
        review_inputs=_review_inputs(
            captured,
            transport,
            private,
            duties,
            fixed=fixed,
            required=sum(section.required for section in rendered),
        ),
    )
    if route is not None and route.kind == "refused":
        raise AntigravityInputTooLarge(prepared, route, ledger.ledger_bytes)
    return prepared


class AntigravityInputTooLarge(KernelError):
    """Refuse dispatch while preserving the binding needed for recovery."""

    def __init__(
        self, prepared: PreparedGateRun, route: CaptureRoute, ledger_bytes: int
    ) -> None:
        self.prepared = prepared
        super().__init__(
            code="antigravity-input-too-large",
            message=(
                f"the {prepared.gate} capture for the antigravity lane is "
                f"{route.size:,} UTF-8 bytes (ledger {ledger_bytes:,}, remaining "
                f"{route.size - ledger_bytes:,}), above the lane's "
                f"{route.ceiling:,}-byte ceiling. No provider was launched"
            ),
            hint=(
                "For a started round the reviewer is frozen. Reduce the size of "
                "the prompt template or other editable inputs while keeping all "
                "required evidence, then retry. Only for an unstarted round, "
                f"amend the feature policy (heddle feature policy {prepared.feature} "
                f"--from-file <policy>) to assign {prepared.gate} to another lane."
            ),
            details={"delivery": delivery_projection(prepared)},
        )


def _runtime_sections(
    context: GateContext,
    captured: _CapturedReviewInputs,
    gate_type: GateType,
    lane: _LaneCapabilities,
    ledger: RerunLedger,
    private: _PrivatePlan,
) -> tuple[tuple[RenderedText, ...], int, tuple[ReviewDuty, ...]]:
    """The rendered runtime sections, the manifest's position and the duties.

    The manifest names every duty, so it is built from the other sections'
    carried material; it carries none of its own.
    """
    before: list[RenderedText] = []
    if captured.rule_context:
        before.append(RenderedText(captured.rule_context))
    if ledger.text:
        before.append(
            RenderedText(ledger.text, ledger.fixed, ledger.required, ledger.duties)
        )
    for builder, projection in zip(
        captured.contract.context_builders, captured.projections, strict=True
    ):
        if builder == "test-scaffolding" and projection.rendered.text:
            before.append(projection.rendered)
    local = lane.local_instructions
    if local is not None and gate_type.name in local.gates:
        before.append(local.build(context, gate_type.name))
    after: list[RenderedText] = []
    if "milestone" in captured.contract.context_builders:
        milestone_projection = captured.projections[
            captured.contract.context_builders.index("milestone")
        ]
        # Only a lane with a milestone-context builder constructed any text.
        if milestone_projection.rendered.text:
            after.append(milestone_projection.rendered)
    if lane.lane_block is not None:
        after.append(RenderedText(lane.lane_block, fixed=len(lane.lane_block.encode())))
    carried = tuple(
        dict.fromkeys(duty for section in (*before, *after) for duty in section.duties)
    )
    duties, itemized = _review_duties(
        context, captured, gate_type, ledger, carried, private.movable
    )
    manifest = measure_runtime_manifest(
        build_runtime_manifest(
            context,
            captured.diff,
            captured.overlap,
            captured.preflight,
            duties=duties,
            paged=private.paged,
            private_index=private.index,
        ),
        itemized,
    )
    return (*before, manifest, *after), len(before), duties


_AUXILIARY_LISTS = ("changed_files", "untracked_files", "overlap")
# The workspace reads each role keeps (the spec's What each role must still do).
_WORKSPACE_DUTIES: Mapping[str, tuple[str, ...]] = MappingProxyType(
    {
        "spec-review": ("spec", "commitments", "criteria"),
        "plan-review": ("plan", "state", "grants", "spec", "commitments", "criteria"),
        "review-test-scaffolding": (
            "criteria",
            "commitments",
            "state",
            "relevant_tests",
            "spec",
        ),
        "milestone-review": (
            "criteria",
            "commitments",
            "implementation",
            "tests",
            "plan",
            "spec",
        ),
        "peer-review-sequential": (
            "spec",
            "plan",
            "state",
            "implementation",
            "tests",
            "commitments",
            "criteria",
        ),
        "behavior-review": (
            "commitments",
            "criteria",
            "implementation",
            "tests",
            "decisions",
            "limitations",
            "spec",
        ),
        "complexity-review": (
            "commitments",
            "criteria",
            "implementation",
            "tests",
            "architecture",
            "dependencies",
            "spec",
        ),
        "robustness-analysis": (
            "spec",
            "criteria",
            "commitments",
            "integration_boundaries",
        ),
    }
)
# The authoritative source of each duty, resolved by _duty_sources.
_DUTY_SOURCES: Mapping[str, str] = MappingProxyType(
    {
        **dict.fromkeys(
            ("spec", "commitments", "criteria", "decision_log", "limitations"), "spec"
        ),
        **dict.fromkeys(
            (
                "plan",
                "plan_header",
                "plan_sections",
                "milestone_section",
                "architecture",
            ),
            "plan",
        ),
        **dict.fromkeys(
            (
                "state",
                "command_facts",
                "decisions",
                "ownership",
                "implementation",
                "dependencies",
                "integration_boundaries",
            ),
            "state",
        ),
        **dict.fromkeys(("milestone_diff", *_AUXILIARY_LISTS), "diff"),
        "tests": "tests",
        "relevant_tests": "relevant_tests",
        "grants": "grants",
        "verification": "verification",
        "reports": "reports",
    }
)


@dataclass(frozen=True)
class _PrivatePlan:
    """The private delivery of one prepared variant, planned once.

    ``movable`` classifies each nonempty auxiliary list and ``paged`` names
    those that move. ``files`` holds each private file's name, bytes, kind
    and frozen label in delivery order, ``index`` the root page or None when
    nothing is private, and ``identity`` the digest of the logical private
    items. Every file of an earlier report is labelled with its original run
    ID, and every other file with its collection or the root index.
    """

    movable: Mapping[str, bool]
    paged: tuple[str, ...]
    index: str | None
    files: tuple[tuple[str, bytes, str, str], ...]
    identity: str | None


def _private_plan(
    context: GateContext, captured: _CapturedReviewInputs, ledger: RerunLedger
) -> _PrivatePlan:
    """Page each movable auxiliary list and the eligible report index.

    Report bodies travel as pieces behind their locators. The identity binds
    each logical item's name, kind, order and content, never a file name.
    """
    lists = {
        "changed_files": captured.diff.changed_files,
        "untracked_files": captured.diff.untracked_files,
        "overlap": captured.overlap.files,
    }
    movable = _movable_lists(context, captured, lists)
    collections: list[tuple[str, tuple[Any, ...]]] = [
        (name, lists[name]) for name, moves in movable.items() if moves
    ]
    paged = tuple(name for name, _ in collections)
    items = [
        (name, name, json.dumps(values).encode("ascii")) for name, values in collections
    ]
    reports = context.prior_review_artifacts if ledger.entries else ()
    if reports:
        collections.append(("reports", ledger.entries))
        items.append(("reports", "index", json.dumps(ledger.entries).encode("ascii")))
        items.extend(
            (report.path, "reports", report.content.encode()) for report in reports
        )
    files = (
        *private_input_pages(collections),
        *(
            (name, data, kind, report.run_id)
            for number, report in enumerate(reports, start=1)
            for name, data, kind in private_report_files(
                number, report.content.encode()
            )
        ),
    )
    return _PrivatePlan(
        movable=MappingProxyType(movable),
        paged=paged,
        index=PRIVATE_INDEX if collections else None,
        files=files,
        identity=private_input_digest(items) if items else None,
    )


def _review_inputs(
    captured: _CapturedReviewInputs,
    transport: PromptTransport,
    private: _PrivatePlan,
    duties: tuple[ReviewDuty, ...],
    *,
    fixed: int,
    required: int,
) -> ReviewInputs:
    """Describe one prepared variant's launch and private inputs.

    The assembled categories partition the launch text. ``optional`` counts
    the private list and report data once and ``index`` every page, locator
    and report metadata piece.
    """
    core = len(captured.prompt.transport.stdin.encode())
    index = sum(len(data) for _, data, kind, _ in private.files if kind == INDEX_KIND)
    sizes = {
        "core": core,
        "fixed": fixed,
        "navigation": len(transport.stdin.encode()) - core - fixed - required,
        "required_inline": required,
        "required_files": 0,
        "system": len((transport.system or "").encode()),
        "optional": sum(len(data) for _, data, _, _ in private.files) - index,
        "index": index,
    }
    return ReviewInputs(
        sizes=MappingProxyType(sizes),
        duties=duties,
        index=private.index,
        files=MappingProxyType({name: data for name, data, _, _ in private.files}),
        identity=private.identity,
        kinds=MappingProxyType({name: kind for name, _, kind, _ in private.files}),
        labels=MappingProxyType({name: label for name, _, _, label in private.files}),
    )


def _movable_lists(
    context: GateContext,
    captured: _CapturedReviewInputs,
    lists: Mapping[str, tuple[str, ...]],
) -> dict[str, bool]:
    """Whether each nonempty auxiliary list can move to a private page.

    A list moves only where material that stays inline keeps every duty the
    list carries (the spec's What moves first), and an overlap only as exactly
    what that material and the inline ownership reproduce, in order. Every
    other list, including a list with a name whose scope is uncertain and each
    list of a role without a rule, stays required on its existing route.
    """
    builders = dict(
        zip(captured.contract.context_builders, captured.projections, strict=True)
    )
    movable = dict.fromkeys(lists, False)
    owned = context.owned_paths
    if "test-scaffolding" in builders and captured.tests_root is not None:
        # RELEVANT TEST FILES must carry each test a list names on a line of
        # its own. A quoted Git name may be a test, so it never moves.
        root = _normalize_path(captured.tests_root)
        subject = captured.relevant_tests
        preserved = {path for path in subject if _one_line(path)}
        for name in ("changed_files", "untracked_files"):
            movable[name] = all(
                path in preserved
                for path in lists[name]
                if path.startswith((f"{root}/", '"'))
            )
        movable["changed_files"] = movable["changed_files"] and _default_headers(
            captured.diff_text
        )
        movable["overlap"] = (
            len(preserved) == len(subject)
            and compute_overlap(subject, owned).files == lists["overlap"]
        )
    elif "milestone" in builders:
        if builders["milestone"].rendered.text:
            # The embedded authoritative diff must account for every path.
            headers = diff_paths(captured.diff_text)
            untracked = lists["untracked_files"]
            movable["changed_files"] = set(lists["changed_files"]) <= set(
                headers
            ) and _default_headers(captured.diff_text)
            movable["untracked_files"] = not any(
                path.startswith('"') for path in untracked
            ) and set(compute_overlap(untracked, owned).files) <= set(headers)
            movable["overlap"] = (
                compute_overlap(headers, owned).files == lists["overlap"]
            )
        else:
            # Changed paths stay inline beside ownership.
            movable["overlap"] = (
                compute_overlap(lists["changed_files"], owned).files == lists["overlap"]
            )
    return {name: movable[name] for name, paths in lists.items() if paths}


def _one_line(path: str) -> bool:
    """Whether a name reads back as exactly one line of a delivered list."""
    return path.splitlines() == [path]


def _default_headers(diff_text: str) -> bool:
    """Whether every Git header that yields a changed name affirmatively shows
    one path, unrenamed, under Git's default ``a/`` and ``b/`` prefixes.

    The changed-name parser keeps a header's first whitespace-separated name
    without its ``a/``. Only ``diff --git a/<path> b/<path>`` with no other
    token makes that the path. Under a mnemonic, custom or absent prefix, in a
    quoted header, or for a rename, a copy or a name holding whitespace, the
    kept name can alias another path, so its list keeps its existing route. A
    line that yields no name, such as a supplied list's generated text, has no
    representation to contradict.
    """
    for line in diff_text.splitlines():
        if line.startswith(("rename from ", "copy from ")):
            return False
        if line.startswith("diff --git ") and len(parts := line.split()) >= 4:
            source = parts[2]
            if (
                len(parts) != 4
                or not source.startswith("a/")
                or parts[3] != "b/" + source[2:]
            ):
                return False
    return True


def _review_duties(
    context: GateContext,
    captured: _CapturedReviewInputs,
    gate_type: GateType,
    ledger: RerunLedger,
    carried: Sequence[str],
    movable: Mapping[str, bool],
) -> tuple[tuple[ReviewDuty, ...], frozenset[int]]:
    """Name every obligation of this role, round and lane with its source.

    Required duties are those whose material this launch actually carries,
    the inline ownership and each list that cannot move. Also return the
    positions of the rows that are not optional and whose source the captured
    material enumerates, one row per cited grant or flat review event. Their
    number grows with that material, so they count as required inline.
    """
    required = list(carried)
    if gate_type.requires_milestone and context.owned_paths:
        required.append("ownership")
    required.extend(name for name, moves in movable.items() if not moves)
    optional = [name for name, moves in movable.items() if moves]
    if ledger.entries:
        optional.append("reports")
    groups: tuple[
        tuple[Literal["workspace", "required", "optional"], Sequence[str]], ...
    ] = (
        ("workspace", _WORKSPACE_DUTIES.get(gate_type.name, ())),
        ("required", tuple(dict.fromkeys(required))),
        ("optional", optional),
    )
    sources, itemized = _duty_sources(context, captured, gate_type)
    rows = [
        (ReviewDuty(name, source, kind), _DUTY_SOURCES[name] in itemized)
        for kind, names in groups
        for name in names
        for source in sources[_DUTY_SOURCES[name]]
    ]
    return tuple(duty for duty, _ in rows), frozenset(
        index
        for index, (duty, enumerated) in enumerate(rows)
        if enumerated and duty.kind != "optional"
    )


def _duty_sources(
    context: GateContext, captured: _CapturedReviewInputs, gate_type: GateType
) -> tuple[dict[str, tuple[str, ...]], frozenset[str]]:
    """Checkout-relative authoritative sources. An absent source names none.

    Also return the source keys that enumerate captured items, one source
    per item, rather than naming one fixed document.
    """
    plan = _stable_document_path(context, context.plan_path)
    state = (
        _stable_document_path(context, context.workspace_dir / "state.yaml")
        if context.workspace_dir is not None
        else ""
    )
    labels = {
        "spec": _stable_document_path(context, context.spec_path),
        "plan": plan,
        "state": state,
        # The diff is named as the runtime manifest names it.
        "diff": _checkout_label(context, captured.diff.source_detail)
        or captured.diff.source,
        "tests": f"{captured.tests_root}/" if captured.tests_root is not None else "",
        "relevant_tests": RELEVANT_TEST_FILES,
    }
    sources: dict[str, tuple[str, ...]] = {
        key: (label,) if label else () for key, label in labels.items()
    }
    itemized = {"grants"}
    if context.review_assignment is not None:
        sources["verification"] = sources["reports"] = (context.review_assignment.id,)
    elif state:
        # Without a native assignment, state records the reviewed runs and
        # their dispositions.
        sources["verification"] = sources["reports"] = (state,)
    else:
        # A flat capture names the review events it carries, as its rerun
        # ledger labels them.
        sources["reports"] = tuple(
            dict.fromkeys(
                f"review-event/{artifact.run_id}"
                for artifact in context.prior_review_artifacts
            )
        )
        sources["verification"] = tuple(
            dict.fromkeys(
                f"review-event/{run_id}"
                for run_id, _ in context.required_prior_references or ()
            )
        )
        itemized |= {"reports", "verification"}
    sources["grants"] = (
        _proposal_grants(context.plan_content, plan, state)
        if "grants" in _WORKSPACE_DUTIES.get(gate_type.name, ())
        else ()
    )
    return sources, frozenset(itemized)


# The proposal ends at the next authored heading of its level or higher, as
# the plan's section extraction reads it.
_PROPOSAL_END = re.compile(r"#{1,3} ")
# A decision citation is a whole word of prose: one ID or a slash- or
# comma-delimited list of IDs, optionally possessive, between any opening and
# closing punctuation. Every part of the word must belong to that grammar, so
# no ID is read from inside a URL, an email address or a path.
#
# Markdown structure is read first (see _inline_grants). Only unformatted text,
# including each link label on its own, falls to this lexical convention, as
# docs/workflow/host-integration.md describes it. Words end at whitespace.
# Table cells are the parser's, so a pipe in text, escaped or not, is part of
# a word. En and em dashes also end words within an unspaced run, but a URL or
# path runs to the next space. Words before a slash stay prose, as D7 does in
# D7—read/write, and the slashed part and the rest of the run are data, as
# D96 is in docs/file–D96. A run whose last slashed segment is a filename with
# a suffix, any text after a dot, as in D7—draft/notes.md or
# D7—draft/project.code-workspace, is a path and data whole. So is a run
# holding an email address or an @version. Unformatted text cannot say which
# of D7—draft/notes and D7—read/write is a path, so both cite D7. Spacing the
# dash (D7 — draft/notes), linking the decision ([D7](state.yaml#D7)) or
# writing the path as code makes the intent explicit.
_WORD_BREAK = re.compile(r"\s+")
_DASH = re.compile(r"[\u2013\u2014]+")
_EMAIL = re.compile(r"\w@")
_CLOSING = ")]\"'”’.,;:!?"
_DECISION = re.compile(r"D[0-9]+")
_DECISION_CITATION = re.compile(
    rf"[(\[\"'“‘]*(D[0-9]+(?:[/,]D[0-9]+)*)(?:['’]s)?[{re.escape(_CLOSING)}]*"
)
_RESEARCH = re.compile(r"\bresearch\b", re.IGNORECASE)
# Inline markup that does not separate the words around it.
_EMPHASIS = frozenset(("em_open", "em_close", "strong_open", "strong_close"))


def _proposal_grants(plan_content: str, plan: str, state: str) -> tuple[str, ...]:
    """The grant sources the plan's Integrated Witness Proposal cites.

    The whole captured plan is parsed as CommonMark, so a reference resolves
    through any of its link definitions. In the proposal's prose, a decision ID
    in text, or alone in a code span, names its ruling in the workspace state.
    A link labelled as research, or any link into the workspace brief, names
    the local file it resolves to from the plan's directory. Code, HTML and
    comments, link destinations, external URLs and paths escaping the checkout
    name nothing. No other file is read, and a citation confers no access.
    """
    lines = markdown_lines(plan_content, whole_document=True)
    start = next(
        (
            index
            for index, line in enumerate(lines)
            if not line.verbatim and line.text == WITNESS_PROPOSAL
        ),
        None,
    )
    if start is None:
        return ()
    end = next(
        (
            index
            for index in range(start + 1, len(lines))
            if not lines[index].verbatim
            and lines[index].text != WITNESS_PROPOSAL
            and _PROPOSAL_END.match(lines[index].text)
        ),
        len(lines),
    )
    # Frontmatter, fenced code and HTML blocks hold no citation. Blank lines
    # replace them, so every line keeps its number.
    source = "".join("\n" if line.verbatim else line.raw for line in lines)
    brief = posixpath.join(posixpath.dirname(state), WORKSPACE_BRIEF) if state else ""
    sources: list[str] = []
    for token in _commonmark().parse(source):
        if token.type == "inline" and token.map and start < token.map[0] < end:
            sources.extend(_inline_grants(token.children or (), plan, state, brief))
    return tuple(dict.fromkeys(sources))


def _inline_grants(
    children: Sequence[Token], plan: str, state: str, brief: str
) -> Iterator[str]:
    """The grant sources one inline run of the proposal cites.

    Markdown structure decides before any word is read:

    - Every link label is read on its own, apart from the text around it, so
      neither side can join or hide the other. Its own text, emphasis
      included, is read like any prose, as in [Decision **D7**](state.yaml#D7).
    - An autolink, and a link that displays its own destination, as a file
      link showing its path does, are data.
    - A code span that is wholly a decision citation cites it.
    - Emphasis joins the words around it. Every other element separates them.

    Text is then read by the lexical convention above. A link's destination
    never cites a decision. Link sources are named as each link closes, then
    the decisions in the order the run cites them.
    """
    decisions: list[str] = []
    prose: list[str] = []

    def separate() -> None:
        for word in _prose_words("".join(prose)):
            decisions.extend(_cited(word))
        prose.clear()

    def read(child: Token) -> None:
        if child.type == "text":
            prose.append(child.content)
        elif child.type not in _EMPHASIS:
            separate()
            if child.type == "code_inline":
                decisions.extend(_cited(child.content))

    link: Token | None = None
    label: list[Token] = []
    for child in children:
        if child.type == "link_open":
            separate()
            link, label = child, []
            continue
        if link is None:
            read(child)
            continue
        if child.type != "link_close":
            label.append(child)
            continue
        parts = [t.content for t in label if t.type in ("text", "code_inline")]
        href = str(link.attrGet("href") or "")
        autolink = link.markup == "autolink"
        link = None
        if not autolink and not _displays_destination("".join(parts), href):
            for item in label:
                read(item)
        separate()
        if not autolink:
            local = _local_reference(href, plan)
            if local is not None and (
                _RESEARCH.search(" ".join(parts)) or local[0] == brief
            ):
                yield f"{local[0]}#{local[1]}" if local[1] else local[0]
    separate()
    if state:
        for decision in decisions:
            yield f"{state}#{decision}"


def _cited(word: str) -> list[str]:
    """The decision IDs ``word`` cites when it is wholly a citation."""
    citation = _DECISION_CITATION.fullmatch(word)
    return _DECISION.findall(citation[1]) if citation else []


def _displays_destination(label: str, href: str) -> bool:
    """Whether a link's visible text is its own destination, with or without
    its fragment. Such a label shows a path or address, never a citation.

    The parser percent-encodes a destination, and a label may show the same
    path encoded or not, so both are compared decoded. Text that is not
    valid percent-encoded UTF-8 is compared as written.
    """
    shown = _decoded(label.strip())
    target = _decoded(href)
    return bool(shown) and any(
        posixpath.normpath(shown) == posixpath.normpath(candidate)
        for candidate in (target, target.partition("#")[0])
        if candidate
    )


def _decoded(text: str) -> str:
    try:
        return unquote(text, errors="strict")
    except UnicodeDecodeError:
        return text


def _names_file(run: str) -> bool:
    """Whether an unspaced run ends in a slashed path whose last segment is a
    filename with a suffix, whatever characters the suffix uses."""
    _, slash, name = run.rstrip(_CLOSING).rpartition("/")
    return bool(slash) and "." in name


def _prose_words(prose: str) -> Iterator[str]:
    """Each word of unformatted ``prose`` that can be a citation, by the
    lexical convention above."""
    for run in _WORD_BREAK.split(prose):
        if _EMAIL.search(run) or _names_file(run):
            continue
        for word in _DASH.split(run):
            if "/" in word and not _DECISION_CITATION.fullmatch(word):
                break
            yield word


def _local_reference(href: str, plan: str) -> tuple[str, str] | None:
    """The checkout-relative path and fragment a local link names, or None.

    The parser percent-encodes a destination, so it is split first, decoded
    strictly as UTF-8, resolved from the plan's directory and then held to the
    native repository path contract, which keeps it inside the checkout.
    """
    try:
        parts = urlsplit(href)
        path = unquote(parts.path, errors="strict")
        fragment = unquote(parts.fragment, errors="strict")
    except ValueError:
        return None
    if (
        not plan
        or parts.scheme
        or parts.netloc
        or parts.query
        or not path
        or path.startswith("/")
        or (fragment and not _one_line(fragment))
    ):
        return None
    try:
        (local,) = normalize_paths(
            (posixpath.normpath(posixpath.join(posixpath.dirname(plan), path)),)
        )
    except KernelError:
        return None
    return local, fragment


@cache
def _commonmark() -> MarkdownIt:
    """The citation parser, loaded only when a proposal is read: CommonMark
    with its built-in table rule, so each actual cell is its own inline run
    and an escaped pipe stays literal text within its cell."""
    from markdown_it import MarkdownIt

    return MarkdownIt("commonmark").enable("table")


def _review_basis_records(
    context: GateContext,
    contract: GateInputContract,
    gate_type: GateType,
    scope: str,
    exec_config: GateExecutionConfig,
    prompt: ResolvedGatePrompt,
    reviewed: tuple[ReviewedInput, ...],
    owned: tuple[tuple[str, str, str], ...],
    *,
    allow_missing: bool = False,
) -> list[tuple[str, bytes]]:
    records: list[tuple[str, bytes]] = [
        ("domain", _BASIS_DOMAIN),
        ("feature", context.feature.encode("utf-8")),
        ("gate", gate_type.name.encode("utf-8")),
        ("scope", scope.encode("utf-8")),
        ("exec.cli", exec_config.cli.encode("utf-8")),
        ("exec.model", exec_config.model.encode("utf-8")),
        ("exec.reasoning_effort", exec_config.reasoning_effort.encode("utf-8")),
        ("exec.sandbox", exec_config.sandbox.encode("utf-8")),
        ("input-contract", canonical_json(asdict(contract))),
    ]
    version, digest = _output_contract_identity(gate_type)
    records.extend(
        (
            ("review.output_contract_version", (version or "").encode("utf-8")),
            ("review.output_contract_sha256", (digest or "").encode("ascii")),
            (
                "prompt.effective_instructions",
                _canonical_logical_instructions(
                    context, prompt, exec_config.cli
                ).encode("utf-8"),
            ),
        )
    )
    records.extend(
        _required_fact_records(context, contract, allow_missing=allow_missing)
    )
    for index, item in enumerate(reviewed):
        prefix = f"reviewed/{index:08d}"
        records.extend(
            (
                (f"{prefix}/name", item.name.encode("utf-8")),
                (f"{prefix}/kind", item.kind.encode("utf-8")),
                (f"{prefix}/identity", item.identity.encode("ascii")),
            )
        )
    for index, (path, kind, identity) in enumerate(owned):
        prefix = f"owned/{index:08d}"
        records.extend(
            (
                (f"{prefix}/path", path.encode("utf-8")),
                (f"{prefix}/kind", kind.encode("ascii")),
                (f"{prefix}/identity", identity.encode("ascii")),
            )
        )
    return records


def _reviewer_basis_manifest(
    context: GateContext,
    records: list[tuple[str, bytes]],
    reviewed: tuple[ReviewedInput, ...],
    owned: SourceDefinition | None,
    reviewed_paths: tuple[str, ...],
) -> SourceEvidence | None:
    """Name the review basis as components and observed paths.

    Each non-path basis record is one component; the reviewed and owned paths
    are observations, read from the same capture as the basis. Every raw basis
    difference therefore names a typed change, and two equivalent manifests
    differ only by formatting. A basis with no path has no manifest.
    """
    callers = {_normalize_path(item.name) for item in context.reviewed_inputs}
    components = [
        EvidenceComponent(name, hashlib.sha256(value).hexdigest())
        for name, value in records
        if not name.startswith(("reviewed/", "owned/"))
    ]
    components.extend(
        EvidenceComponent(
            f"reviewed-input/{item.name}",
            hashlib.sha256(
                encode_gate_manifest(
                    (("kind", item.kind.encode()), ("identity", item.identity.encode()))
                )
            ).hexdigest(),
        )
        for item in reviewed
        if item.name in callers
    )
    path_inputs = [[i.name, i.kind] for i in reviewed if i.name not in callers]
    components.append(
        EvidenceComponent(
            "reviewed-paths", hashlib.sha256(canonical_json(path_inputs)).hexdigest()
        )
    )
    declarations = set(reviewed_paths)
    selected = set(reviewed_paths)
    if owned is not None:
        components.append(
            EvidenceComponent(
                "owned-source",
                hashlib.sha256(
                    canonical_json(
                        {
                            "kind": owned.kind,
                            "declarations": list(owned.declaration_paths),
                            "paths": list(owned.paths),
                        }
                    )
                ).hexdigest(),
            )
        )
        declarations.update(owned.declaration_paths)
        selected.update(owned.paths)
    if not declarations:
        return None
    plan = _stable_document_path(context, context.plan_path)
    observations = []
    for path in sorted(declarations | selected, key=lambda value: value.encode()):
        captured = capture_source_path(
            context.repo_root, path, context.source_observations
        )
        observations.append(
            authored_plan_observation(captured) if path == plan else captured
        )
    evidence = build_source_evidence(
        SourceDefinition(
            "feature-inputs", tuple(sorted(declarations)), tuple(sorted(selected))
        ),
        observations,
    )
    return replace(evidence, components=tuple(components))


def legacy_input_hash(
    context: GateContext, prepared: PreparedGateRun, effective_prompt_sha256: str
) -> str:
    """The v4 exact call identity of this launch before private delivery.

    Rebuilt from today's source facts with a recorded launch's own rendering
    digest. No private input takes part, and no current identity can equal it.
    """
    records = _input_records(
        context,
        prepared.review_basis_hash,
        effective_prompt_sha256,
        domain=_LEGACY_INPUT_DOMAIN,
    )
    return hashlib.sha256(encode_gate_manifest(tuple(records))).hexdigest()


def _input_records(
    context: GateContext,
    review_basis_hash: str,
    effective_prompt_sha256: str,
    private_inputs: str | None = None,
    *,
    domain: bytes = _INPUT_DOMAIN,
) -> list[tuple[str, bytes]]:
    """The exact call identity's records. ``private_inputs`` digests the
    logical private items and is recorded only when there are any."""
    records: list[tuple[str, bytes]] = [
        ("domain", domain),
        ("review_basis_hash", review_basis_hash.encode("ascii")),
        ("effective_prompt_sha256", effective_prompt_sha256.encode("ascii")),
        ("prior_completed_runs", str(context.prior_completed_runs).encode("ascii")),
        ("decisions", canonical_json(context.prior_decisions)),
    ]
    if context.review_assignment is not None:
        records.append(("reviewer_slot", (context.reviewer_slot or "").encode()))
    if context.document_review_context:
        records.append(
            ("document_review_context", context.document_review_context.encode("utf-8"))
        )
    for index, artifact in enumerate(context.prior_review_artifacts):
        prefix = f"prior_artifact/{index:08d}"
        records.extend(
            (
                (f"{prefix}/run_id", artifact.run_id.encode("utf-8")),
                (
                    f"{prefix}/identity",
                    hashlib.sha256(artifact.content.encode("utf-8"))
                    .hexdigest()
                    .encode("ascii"),
                ),
            )
        )
    if private_inputs is not None:
        records.append(("private_inputs", private_inputs.encode("ascii")))
    return records


def _declared_reviewed_inputs(
    context: GateContext,
    contract: GateInputContract,
    projections: tuple[ContextProjection, ...],
    *,
    allow_missing_required: bool = False,
) -> tuple[ReviewedInput, ...]:
    items: list[ReviewedInput] = []
    if contract.requires_spec:
        if allow_missing_required and (
            context.spec_path is None or not context.spec_content
        ):
            pass
        else:
            _require_document(
                context.spec_path,
                context.spec_content,
                label="spec",
            )
            items.append(_reviewed("reviewed/spec", "content", context.spec_content))
            items.append(_document_identity(context, context.spec_path, "spec"))
    if contract.requires_plan:
        if allow_missing_required and (
            context.plan_path is None or not context.plan_content
        ):
            pass
        else:
            _require_document(
                context.plan_path,
                context.plan_content,
                label="plan",
            )
            items.append(
                _reviewed(
                    "reviewed/plan", "content", authored_plan(context.plan_content)
                )
            )
            items.append(_document_identity(context, context.plan_path, "plan"))

    for item in context.reviewed_inputs:
        content = _content_bytes(item.content)
        actual = hashlib.sha256(content).hexdigest()
        if item.identity != actual or not _HEX64.fullmatch(item.identity):
            raise _input_error(
                f"reviewed input {item.name!r} has an invalid content identity",
                "recompute the reviewed input identity from its exact raw bytes",
            )
        items.append(item)

    for projection in projections:
        items.extend(projection.reviewed_inputs)

    by_name: dict[str, ReviewedInput] = {}
    for item in items:
        logical_name = _normalize_path(item.name)
        if logical_name in by_name:
            raise _input_error(
                f"duplicate reviewed input component {logical_name}",
                "declare each reviewed input logical name exactly once",
            )
        by_name[logical_name] = replace(item, name=logical_name)
    return tuple(sorted(by_name.values(), key=lambda item: item.name.encode("utf-8")))


def _context_projections(
    context: GateContext,
    contract: GateInputContract,
    prepared_diff: DiffResult,
    lane: _LaneCapabilities,
    *,
    diff_text: str,
    tests_root: str | None = None,
) -> tuple[
    tuple[ContextProjection, ...], tuple[str, ...], tuple[TestBindingIssue, ...]
]:
    projections: list[ContextProjection] = []
    selected_paths: set[str] = set()
    binding_issues: list[TestBindingIssue] = []
    bindings: tuple[PrimaryTestBinding, ...] = ()
    for builder in contract.context_builders:
        if builder == "test-scaffolding":
            subject = reviewed_test_subject(
                context, prepared_diff, reviewer=True, tests_root=tests_root
            )
            mandatory_paths = subject.mandatory
            bindings = subject.bindings
            binding_issues.extend(subject.binding_issues)
            valid_bindings = subject.valid_bindings
            binding_paths = {binding.path for binding in valid_bindings}
            selected = subject.paths
            selected_paths.update(selected)
            rendered = build_test_scaffolding_context(
                context, prepared_diff, relevant_paths=selected, tests_root=tests_root
            )
            reviewed_inputs = []
            captures: dict[str, ObservedPath] = {}
            inspections: dict[str, PythonSymbolInspection] = {}
            for relative in selected:
                captured = capture_source_path(
                    context.repo_root, relative, context.source_observations
                )
                if captured.kind != "file":
                    if relative in mandatory_paths:
                        raise _input_error(
                            f"required reviewed test artifact {relative} "
                            "is missing or nonregular",
                            f"restore or create {relative} before running this gate",
                        )
                    captures[relative] = captured
                    if subject.baseline_relative:
                        # A test deleted since the baseline is reviewed as missing.
                        reviewed_inputs.append(
                            _captured_identity(captured, "test/" + relative)
                        )
                    continue
                captures[relative] = captured
                if relative in binding_paths:
                    inspections[relative] = inspect_python_test_source(captured.content)
                content = captured.content
                reviewed_inputs.append(_captured_identity(captured, "test/" + relative))
                reviewed_inputs.append(
                    _reviewed(
                        f"reviewed/test/{relative}",
                        "content",
                        content,
                    )
                )
            for binding in valid_bindings:
                captured = captures[binding.path]
                if captured.kind != "file":
                    binding_issues.append(
                        TestBindingIssue(
                            binding.ac_id,
                            binding.target,
                            f"referenced path is {captured.kind}",
                        )
                    )
                    continue
                resolution = resolve_primary_test_binding(
                    binding,
                    inspections[binding.path],
                    policy="native",
                )
                if resolution.issue is not None:
                    binding_issues.append(resolution.issue)
        elif builder == "milestone":
            rendered = (
                lane.milestone_context(
                    context,
                    prepared_diff,
                    context.gate_type.name,
                    diff_text=diff_text,
                )
                if lane.milestone_context is not None
                else RenderedText("")
            )
            reviewed_inputs = []
        else:
            raise _input_error(
                f"unknown gate context builder {builder!r}",
                "register a typed context projection before using this builder",
            )
        projections.append(
            ContextProjection(rendered=rendered, reviewed_inputs=tuple(reviewed_inputs))
        )
    return (
        tuple(projections),
        tuple(sorted(selected_paths, key=lambda value: value.encode())),
        _ordered_binding_issues(context, bindings, binding_issues),
    )


def _required_scaffold_bindings(
    context: GateContext,
) -> tuple[tuple[PrimaryTestBinding, ...], tuple[TestBindingIssue, ...]]:
    bindings: list[PrimaryTestBinding] = []
    issues: list[TestBindingIssue] = []
    for ac_id in context.spec_ac_ids:
        block = extract_acceptance_criteria_blocks(context.spec_content, [ac_id])
        parsed = parse_primary_test_bindings(ac_id, block)
        bindings.extend(parsed.bindings)
        issues.extend(parsed.issues)
    return tuple(bindings), tuple(issues)


def _ordered_binding_issues(
    context: GateContext,
    bindings: tuple[PrimaryTestBinding, ...],
    issues: list[TestBindingIssue],
) -> tuple[TestBindingIssue, ...]:
    ac_order = {ac_id: index for index, ac_id in enumerate(context.spec_ac_ids)}
    target_order: dict[tuple[str, str], int] = {}
    for ordinal, binding in enumerate(bindings):
        target_order.setdefault((binding.ac_id, binding.target), ordinal)
    return tuple(
        sorted(
            issues,
            key=lambda issue: (
                ac_order.get(issue.ac_id, len(ac_order)),
                target_order.get((issue.ac_id, issue.target), -1),
            ),
        )
    )


def _required_fact_records(
    context: GateContext,
    contract: GateInputContract,
    *,
    allow_missing: bool = False,
) -> list[tuple[str, bytes]]:
    plan_facts = context.operational_plan_facts
    if contract.requires_milestone:
        plan_facts = tuple(
            item for item in plan_facts if item["id"] == context.milestone
        )
    elif context.gate_type.name not in {"plan-review", "review-test-scaffolding"} and (
        contract.source_selector == "none"
    ):
        plan_facts = ()
    include_tasks = context.gate_type.name in {"plan-review", "review-test-scaffolding"}
    facts = tuple(
        {key: value for key, value in item.items() if key != "tasks" or include_tasks}
        for item in plan_facts
    )
    records = [("fact/operational-plan", canonical_json(facts))]
    if contract.requires_spec:
        spec_path = (
            ""
            if allow_missing and context.spec_path is None
            else _logical_document_path(context, context.spec_path, "spec")
        )
        records.append(
            (
                "fact/requires_spec",
                spec_path.encode("utf-8"),
            )
        )
    if contract.requires_plan:
        plan_path = (
            ""
            if allow_missing and context.plan_path is None
            else _logical_document_path(context, context.plan_path, "plan")
        )
        records.append(
            (
                "fact/requires_plan",
                plan_path.encode("utf-8"),
            )
        )
    if contract.requires_milestone:
        if not context.milestone and not allow_missing:
            raise _input_error(
                f"{context.gate_type.name} requires a current milestone",
                "create or select the current milestone before running this gate",
            )
        records.append(
            (
                "fact/requires_milestone",
                str(context.milestone or "").encode("utf-8"),
            )
        )
    return records


def _owned_content(
    context: GateContext,
    contract: GateInputContract,
    *,
    allow_empty: bool = False,
) -> tuple[tuple[tuple[str, str, str], ...], tuple[str, ...], SourceDefinition | None]:
    if contract.source_selector == "none":
        return (), (), None
    declarations = (
        tuple(context.owned_paths)
        if contract.source_selector == "milestone-owns"
        else context.feature_owned_paths
    )
    if not declarations:
        if allow_empty:
            return (), (), None
        raise _input_error(
            f"{context.gate_type.name} has no declared implementation source",
            "declare the applicable milestone ownership before review",
        )
    definition = resolve_source_definition(
        context.repo_root, contract.source_selector, declarations
    )
    observed = observe_source(
        context.repo_root, definition, observations=context.source_observations
    )
    return (
        (("declared-source", definition.kind, observed.source_sha256),),
        tuple(
            sorted(
                {*definition.declaration_paths, *definition.paths},
                key=lambda value: value.encode(),
            )
        ),
        definition,
    )


def _review_source_advice(repo_root: Path, paths: tuple[str, ...]) -> tuple[str, ...]:
    observation = observe_dirty_paths(repo_root, paths)
    if observation.warning is not None:
        return (
            "Git status for selected review inputs is unknown; review will continue "
            "without claiming those inputs are clean: " + observation.warning,
        )
    if not observation.dirty_paths:
        return ()
    rendered = ", ".join(f"`{path}`" for path in observation.dirty_paths)
    return (
        "Selected review inputs have uncommitted Git changes: "
        f"{rendered}. Format these exact paths and commit them before paid review "
        "when appropriate; captured input identity remains authoritative.",
    )


def _authored_plan_uncommitted(context: GateContext, plan: str) -> bool:
    """Whether the plan differs from HEAD outside its generated status region.

    An unreadable or uncommitted plan counts as changed, so it is still advised.
    """
    try:
        committed = authored_plan(read_head_blob(context.repo_root, plan).decode())
        current = authored_plan_observation(
            capture_source_path(context.repo_root, plan, context.source_observations)
        )
    except (KernelError, ValueError):
        return True
    return current.kind != "file" or current.content != committed.encode()


def _document_identity(
    context: GateContext, path: Path | None, label: str
) -> ReviewedInput:
    relative = _logical_document_path(context, path, label)
    captured = capture_source_path(
        context.repo_root, relative, context.source_observations
    )
    if label == "plan":
        captured = authored_plan_observation(captured)
    return _captured_identity(captured, label)


def _captured_identity(captured: ObservedPath, label: str) -> ReviewedInput:
    definition = SourceDefinition("feature-inputs", (captured.path,), (captured.path,))
    evidence = build_source_evidence(definition, (captured,))
    return _reviewed("reviewed/identity/" + label, "fact", evidence.source_sha256)


@dataclass(frozen=True)
class ReviewedTestSubject:
    """The test paths a scaffolding review covers, and the bindings among them.

    ``mandatory`` paths must be present for a launch; any other selected path
    that is absent is recorded as a missing observation when the subject is
    baseline-relative.
    """

    paths: tuple[str, ...]
    mandatory: frozenset[str]
    bindings: tuple[PrimaryTestBinding, ...]
    valid_bindings: tuple[PrimaryTestBinding, ...]
    binding_issues: tuple[TestBindingIssue, ...]
    baseline_relative: bool


def reviewed_test_subject(
    context: GateContext,
    cascade: DiffResult | None = None,
    *,
    reviewer: bool,
    tests_root: str | None = None,
) -> ReviewedTestSubject:
    """Select the reviewed-test subject for the reviewer and assignment bases.

    With a recorded feature baseline the subject is the declared tests, the
    ``Verified-by:`` bindings and their helpers, and every test under the tests
    root whose content differs from the baseline under review equivalence, so
    history alone never changes it. Without a baseline each surface keeps its
    earlier selection: the reviewer adds the HEAD ``cascade`` and the bindings,
    the assignment only the declarations. ``tests_root`` is a root already
    resolved for this capture; otherwise it is resolved here.
    """
    if tests_root is None:
        tests_root = resolve_tests_root(context.repo_root)
    bindings, parse_issues = _required_scaffold_bindings(context)
    issues = list(parse_issues)
    valid_bindings: list[PrimaryTestBinding] = []
    for binding in bindings:
        try:
            safe_relative_parts(binding.path)
        except KernelError as error:
            issues.append(
                TestBindingIssue(binding.ac_id, binding.target, error.message)
            )
            continue
        valid_bindings.append(binding)
    binding_paths = {binding.path for binding in valid_bindings}
    baseline = context.source_baseline
    if baseline is None:
        if reviewer:
            declared = declared_scaffold_paths(context, cascade, tests_root=tests_root)
            selected = set(declared) | binding_paths
        else:
            declared = declared_scaffold_paths(
                context, require_existing=False, tests_root=tests_root
            )
            selected = set(declared)
        return ReviewedTestSubject(
            paths=tuple(sorted(selected, key=lambda value: value.encode("utf-8"))),
            mandatory=frozenset(declared),
            bindings=bindings,
            valid_bindings=tuple(valid_bindings),
            binding_issues=tuple(issues),
            baseline_relative=False,
        )
    tests_root = _normalize_path(tests_root)
    explicit = set(
        _explicit_scaffold_paths(context, tests_root, require_existing=reviewer)
    )
    # A declared or bound path joins anyway, so only an undeclared test
    # needs its baseline comparison.
    settled = explicit | binding_paths
    changed = {
        change.path
        for change in baseline_test_changes(
            context.repo_root, baseline, tests_root=tests_root
        )
        if change.path.startswith(f"{tests_root}/")
        and change.path not in settled
        and _differs_from_baseline(context, baseline.oid, change)
    }
    helpers = _scaffold_helpers(
        context.repo_root, explicit | binding_paths | changed, tests_root
    )
    subject = explicit | helpers | binding_paths | changed
    return ReviewedTestSubject(
        paths=tuple(sorted(subject, key=lambda value: value.encode("utf-8"))),
        mandatory=frozenset(explicit | helpers),
        bindings=bindings,
        valid_bindings=tuple(valid_bindings),
        binding_issues=tuple(issues),
        baseline_relative=True,
    )


def _differs_from_baseline(
    context: GateContext, baseline: str, change: BaselineTestChange
) -> bool:
    """Whether a path's working content differs from the baseline for review.

    Only a path Git reports as modified can still be review-equivalent; its
    equivalence identity is computed only when the raw bytes differ.
    """
    if change.status != "M" or change.baseline_mode not in {"100644", "100755"}:
        return True
    captured = capture_source_path(
        context.repo_root, change.path, context.source_observations
    )
    if captured.kind != "file" or captured.executable != (
        change.baseline_mode == "100755"
    ):
        return True
    try:
        committed = read_commit_blob(context.repo_root, baseline, change.path)
    except GitError:
        return True
    if committed == captured.content:
        return False
    current = equivalence_identity(change.path, captured.content)
    return current is None or current != equivalence_identity(change.path, committed)


def declared_scaffold_paths(
    context: GateContext,
    diff: DiffResult | None = None,
    *,
    require_existing: bool = True,
    tests_root: str | None = None,
) -> tuple[str, ...]:
    """Resolve explicit plan declarations and current changed test files once."""
    tests_root = _normalize_path(
        resolve_tests_root(context.repo_root) if tests_root is None else tests_root
    )
    declared = set(
        _explicit_scaffold_paths(context, tests_root, require_existing=require_existing)
    )
    if diff is not None:
        for value in (*diff.changed_files, *diff.untracked_files):
            declared.update(
                _resolve_scaffold_path(context, tests_root, value, explicit=False)
            )
    declared |= _scaffold_helpers(context.repo_root, declared, tests_root)
    return tuple(sorted(declared, key=lambda value: value.encode("utf-8")))


def _explicit_scaffold_paths(
    context: GateContext, tests_root: str, *, require_existing: bool
) -> tuple[str, ...]:
    """The test files the plan and the verification commands declare."""
    unsupported_plan = unsupported_explicit_test_tokens(
        context.plan_content, tests_root=tests_root
    )
    if unsupported_plan:
        token = unsupported_plan[0]
        raise _input_error(
            f"unsupported plan test declaration {token!r}",
            f"replace {token!r} with exact test file paths or supported selectors",
        )
    unsupported_commands = unsupported_command_test_tokens(
        tuple(context.verification_commands.values()), tests_root=tests_root
    )
    if unsupported_commands:
        token = unsupported_commands[0]
        raise _input_error(
            f"unsupported command test declaration {token!r}",
            f"replace {token!r} with exact test file paths or supported selectors",
        )
    explicit_paths = list(
        extract_explicit_test_paths(context.plan_content, tests_root=tests_root)
    )
    explicit_paths.extend(
        extract_command_test_paths(
            tuple(context.verification_commands.values()), tests_root=tests_root
        )
    )
    declared: set[str] = set()
    for value in explicit_paths:
        declared.update(
            _resolve_scaffold_path(
                context,
                tests_root,
                value,
                explicit=True,
                require_existing=require_existing,
            )
        )
    return tuple(sorted(declared, key=lambda value: value.encode("utf-8")))


def _resolve_scaffold_path(
    context: GateContext,
    tests_root: str,
    value: str,
    *,
    explicit: bool,
    require_existing: bool = True,
) -> tuple[str, ...]:
    """Expand one declared or changed path under the tests root to test files.

    An absent explicit declaration is refused, or kept when absence is
    allowed; an absent changed path is dropped.
    """
    logical = _normalize_path(value)
    if not logical.startswith(f"{tests_root}/"):
        return ()
    candidate = context.repo_root.joinpath(*PurePosixPath(logical).parts)
    if not candidate.exists():
        if explicit:
            if not require_existing:
                return (logical,)
            raise _input_error(
                f"required reviewed test artifact {logical} is missing",
                f"restore or create {logical} before running this gate",
            )
        return ()
    if candidate.is_dir():
        return tuple(
            path.relative_to(context.repo_root).as_posix()
            for path in candidate.rglob("*.py")
            if path.is_file()
        )
    return (logical,)


def _scaffold_helpers(repo_root: Path, paths: set[str], tests_root: str) -> set[str]:
    """The conftest, helper and local test modules beside each present test."""
    helpers: set[str] = set()
    for relative in paths:
        candidate = repo_root.joinpath(*PurePosixPath(relative).parts)
        if not candidate.is_file():
            continue
        for helper_name in ("conftest.py", "helpers.py"):
            helper_path = candidate.parent / helper_name
            if helper_path.is_file():
                helpers.add(helper_path.relative_to(repo_root).as_posix())
        parent_helper = candidate.parent.parent / "helpers.py"
        if parent_helper.is_file():
            helpers.add(parent_helper.relative_to(repo_root).as_posix())
        helpers.update(_local_test_dependencies(repo_root, candidate, tests_root))
    return helpers


def missing_scaffold_paths(context: GateContext) -> tuple[str, ...]:
    """Return every declared scaffold path that is missing or nonregular.

    Scaffold admission refuses on these one at a time; a read-only caller
    can report them together. Unsupported declarations raise as they do there.
    """
    observations = context.source_observations
    return tuple(
        path
        for path in declared_scaffold_paths(context, require_existing=False)
        if capture_source_path(context.repo_root, path, observations).kind != "file"
    )


# Dotted ``tests.`` names anywhere in text that does not even tokenize.
_TESTS_DOTTED_NAME = re.compile(r"\btests(?:\.[A-Za-z_]\w*)+")


def _local_test_dependencies(
    repo_root: Path, path: Path, tests_root: str
) -> tuple[str, ...]:
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, ValueError):
        return ()
    try:
        names = _imported_module_names(ast.parse(text))
    except (SyntaxError, ValueError):
        # Newer syntax than Heddle's interpreter parses still tokenizes, so the
        # import statements are read from tokens instead.
        names = _scanned_module_names(text)
    dependencies = {
        dependency
        for module_name in names
        if (
            dependency := _tests_module_to_relative_path(
                repo_root, module_name, tests_root
            )
        )
        is not None
    }
    return tuple(sorted(dependencies, key=lambda value: value.encode("utf-8")))


def _imported_module_names(module: ast.Module) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(module):
        if isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module)
        elif isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
    return names


def _scanned_module_names(text: str) -> set[str]:
    """The module names `_imported_module_names` reads, found from tokens.

    Tokens follow continuations, semicolons and same-line compound statements
    and skip strings and comments. Text that does not tokenize falls back to
    every dotted ``tests.`` name and its prefixes, which can select an extra
    helper but not drop an imported one.
    """
    try:
        tokens = [
            token
            for token in tokenize.generate_tokens(io.StringIO(text).readline)
            if token.type not in {tokenize.NL, tokenize.COMMENT}
        ]
    except (tokenize.TokenError, SyntaxError):
        names: set[str] = set()
        for match in _TESTS_DOTTED_NAME.findall(text):
            parts = match.split(".")
            names.update(".".join(parts[:end]) for end in range(2, len(parts) + 1))
        return names

    def dotted(index: int) -> tuple[str | None, int]:
        if index >= len(tokens) or tokens[index].type != tokenize.NAME:
            return None, index
        parts = [tokens[index].string]
        index += 1
        while (
            index + 1 < len(tokens)
            and tokens[index].string == "."
            and tokens[index + 1].type == tokenize.NAME
        ):
            parts.append(tokens[index + 1].string)
            index += 2
        return ".".join(parts), index

    def is_name(index: int, value: str) -> bool:
        return (
            index < len(tokens)
            and tokens[index].type == tokenize.NAME
            and tokens[index].string == value
        )

    names = set()
    index = 0
    while index < len(tokens):
        if is_name(index, "from"):
            cursor = index + 1
            while cursor < len(tokens) and tokens[cursor].string in {".", "..."}:
                cursor += 1
            if is_name(cursor, "import"):
                # `from . import x` names no module, as for a parsed file.
                index = cursor + 1
                continue
            module, cursor = dotted(cursor)
            if module is not None and is_name(cursor, "import"):
                names.add(module)
                index = cursor + 1
                continue
        elif is_name(index, "import"):
            cursor = index + 1
            while True:
                module, cursor = dotted(cursor)
                if module is None:
                    break
                names.add(module)
                if is_name(cursor, "as"):
                    cursor += 2
                if cursor < len(tokens) and tokens[cursor].string == ",":
                    cursor += 1
                    continue
                break
            index = cursor
            continue
        index += 1
    return names


def _tests_module_to_relative_path(
    repo_root: Path, module_name: str, tests_root: str
) -> str | None:
    if not module_name.startswith("tests."):
        return None
    module_parts = module_name.removeprefix("tests.").split(".")
    base_path = repo_root / tests_root / Path(*module_parts)
    for candidate in (base_path.with_suffix(".py"), base_path / "__init__.py"):
        if candidate.is_file():
            return candidate.relative_to(repo_root).as_posix()
    return None


def _reviewed(
    name: str,
    kind: str,
    content: str | bytes,
) -> ReviewedInput:
    raw = _content_bytes(content)
    if kind not in {"fact", "content", "producer"}:
        raise ValueError(kind)
    return ReviewedInput(
        name=name,
        kind=kind,  # type: ignore[arg-type]
        identity=hashlib.sha256(raw).hexdigest(),
        content=content,
    )


def _content_bytes(content: str | bytes) -> bytes:
    return content.encode("utf-8") if isinstance(content, str) else content


def _require_document(path: Path | None, content: str, *, label: str) -> None:
    if path is None or not content:
        raise _input_error(
            f"required {label} input is missing or empty",
            f"restore or provide the readable {label} before running this gate",
        )


def _logical_document_path(context: GateContext, path: Path | None, label: str) -> str:
    if path is None:
        raise _input_error(
            f"required {label} input is missing",
            f"restore or provide the {label} before running this gate",
        )
    try:
        return _normalize_path(
            path.absolute().relative_to(context.repo_root.absolute()).as_posix()
        )
    except (OSError, ValueError) as error:
        raise _input_error(
            f"required {label} path is outside the repository",
            f"provide the {label} as a repo-contained input",
        ) from error


def _normalize_path(value: str) -> str:
    # Existing milestone ownership uses a single trailing slash to denote a
    # directory. It is presentation, not a semantic path segment; canonical
    # manifest names omit it. Internal/repeated empty segments still fail.
    if value.endswith("/") and not value.endswith("//"):
        value = value[:-1]
    if not value or "\\" in value:
        raise _input_error(
            f"input path is empty or not POSIX-normalized: {value!r}",
            "use a non-empty repo-relative POSIX path",
        )
    pure = PurePosixPath(value)
    parts = value.split("/")
    if (
        pure.is_absolute()
        or any(part in {"", ".", ".."} for part in parts)
        or tuple(parts) != pure.parts
    ):
        raise _input_error(
            f"input path is not a normalized repo-relative path: {value!r}",
            "use a normalized repo-relative POSIX path without dot segments",
        )
    return pure.as_posix()


def _output_contract_identity(gate_type: GateType) -> tuple[str | None, str | None]:
    """Capture the current native schema identity."""
    if isinstance(gate_type.output_contract, ReviewOutputContract):
        contract = gate_type.output_contract
        return contract.version, contract.schema_sha256
    return None, None


def _canonical_logical_instructions(
    context: GateContext,
    prompt: ResolvedGatePrompt,
    cli: str,
) -> str:
    """Rebuild captured logical instructions with stable producer markers.

    Producer presence, location, and digest belong to the full input manifest;
    the review basis describes the reusable reviewer instructions. Rebuilding
    from captured resources avoids a second filesystem read while keeping an
    absent optional lane and its later concrete artifact on one source basis.
    """
    from heddle.gate.prompt import expand_captured_partials
    from heddle.kernel.decision_guidance import compose_decision_guidance

    expanded = expand_captured_partials(
        prompt.template.effective_text,
        {
            PurePosixPath(partial.logical_name).stem: partial.effective_text
            for partial in prompt.partials
        },
    )
    variables = {
        "feature": context.feature,
        "spec-path": _stable_document_path(context, context.spec_path),
        "plan-path": _stable_document_path(context, context.plan_path),
        "milestone": str(context.milestone or ""),
        "cli-tool": cli,
        "review-file-suffix": "" if cli == "claude" else f".{cli}",
    }
    logical = render_template(expanded, variables, strip_validation=True).strip()
    logical = compose_decision_guidance(prompt.decision_policy, logical)
    return "\n\n".join((prompt.output_constraint, logical))


def _stable_document_path(context: GateContext, path: Path | None) -> str:
    if path is None:
        return ""
    try:
        return _normalize_path(
            path.absolute().relative_to(context.repo_root.absolute()).as_posix()
        )
    except (OSError, ValueError):
        return path.as_posix()


def _workflow_control_paths(context: GateContext) -> list[str]:
    paths: list[str] = []
    for path in (context.plan_path, context.spec_path, context.workspace_dir):
        if path is None:
            continue
        try:
            paths.append(
                path.resolve().relative_to(context.repo_root.resolve()).as_posix()
            )
        except ValueError:
            continue
    return paths


def _paths_overlap(left: str, right: str) -> bool:
    left_path = PurePosixPath(left)
    right_path = PurePosixPath(right)
    return (
        left_path == right_path
        or left_path in right_path.parents
        or right_path in left_path.parents
    )


def _input_error(message: str, hint: str) -> KernelError:
    return KernelError(code="workspace-invalid", message=message, hint=hint)
