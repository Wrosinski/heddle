from __future__ import annotations

import os
import shutil
import traceback
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path

from heddle.contracts.gate_execution import GATE_CLI_BINARIES
from heddle.gate.cli import GateArgs
from heddle.gate.findings import (
    render_review_markdown,
    structured_findings,
    structured_verdict,
)
from heddle.gate.input_navigation import bind_optional_root, route_antigravity_capture
from heddle.gate.io import (
    REPORTS_DIR,
    REPORTS_PENDING,
    GatePaths,
    OptionalReportError,
    append_log,
    build_gate_paths,
    cleanup_previous_artifacts,
    cleanup_temp_dir,
    discard_optional_reports,
    optional_report_operation,
    publish_optional_reports,
    publish_review_result,
    redact_text,
    rotate_existing_artifacts,
    verify_optional_reports,
    verify_staged_inputs,
    write_report_marker,
)
from heddle.gate.preparation import PHYSICAL_DELIVERY_KEYS, prepared_validation_error
from heddle.gate.results import (
    TruncatedReviewError,
    bind_review_result,
    decode_review_content,
    read_bounded,
    serialize_review_result,
)
from heddle.gate.runners.antigravity import (
    AGY_AUTO_COMPACT_DEFAULT,
    AgyRunFailed,
    execute_antigravity,
)
from heddle.gate.runners.antigravity import (
    transport_sizes as antigravity_transport_sizes,
)
from heddle.gate.runners.claude import execute_claude
from heddle.gate.runners.codex import execute_codex
from heddle.gate.runners.codex import transport_sizes as codex_transport_sizes
from heddle.gate.runners.structured import RunLog, with_lost_log
from heddle.gate.summary import build_summary, write_summary
from heddle.gate.types import (
    CLEANUP_WARNING,
    AgyVersion,
    DiffResult,
    ExecutionResult,
    FailureReason,
    GateContext,
    GateSummary,
    GateType,
    LaunchProgress,
    OverlapResult,
    PreflightResult,
    PreparedGateRun,
    ValidationResult,
    failure_category,
    note_monitor,
    tracking_launch,
)
from heddle.gate.validation import validate_review
from heddle.io.process import MonitorResult, Termination
from heddle.kernel.project_config import (
    HEDDLE_CONFIG_FILENAME,
    KernelError,
    load_project_config,
)


@contextmanager
def _launch_input(
    paths: GatePaths,
    prepared: PreparedGateRun,
    checkout: Path,
    cleanup_failures: list[str],
    progress: LaunchProgress,
    unlogged: list[str],
) -> Iterator[PreparedGateRun]:
    """Only the physical transport sees the private path. Keep the logical capture.

    The launch is yielded once its prompt is staged. With private reports,
    one check after the launch covers the staged prompt, each private file
    and each launch file the adapter reported staging in ``progress``. A
    failure that no integrity check raised gets the same check, its findings
    added as a note, unless the private directory is unsafe to read. A
    prompt write failure is refused like a private input, with a note for
    each private file it found damaged or missing. Without private reports,
    the staged prompt and each reported launch file are still checked once
    the launch returns.
    A final cleanup failure after a returned result is logged and added to
    ``cleanup_failures`` for the caller to report with any failed outcome.
    When the log cannot take it, both failures are also added to
    ``unlogged`` for the caller to report with a successful outcome.
    """
    offset = prepared.optional_root_offset
    if offset is None:
        paths.prompt.write_text(prepared.transport.stdin, encoding="utf-8")
        yield prepared
        prompt = (
            paths.prompt,
            prepared.transport.stdin.encode(),
            "staged review prompt",
        )
        with optional_report_operation():
            verify_staged_inputs((prompt, *progress.staged))
        return
    with optional_report_operation():
        root = paths.temp_dir / REPORTS_DIR
        text = bind_optional_root(
            prepared.transport.stdin, offset, root, checkout.resolve()
        )
        route = prepared.antigravity_route
        if route is not None:
            # Refresh the mandatory chunks' digests after binding the fixed-width root.
            bound = route_antigravity_capture(text)
            if (bound.kind, bound.size) != (route.kind, route.size):
                raise ValueError("the bound input differs from its preflight route")
            route = bound
        transport = replace(prepared.transport, stdin=text)
        write_report_marker(paths.temp_dir, prepared)
        root.mkdir(mode=0o700)
    try:
        with optional_report_operation():
            publish_optional_reports(paths, prepared)
        verify_optional_reports(paths, prepared, staged=False)
        launch = replace(prepared, transport=transport, antigravity_route=route)
        try:
            paths.prompt.write_text(launch.transport.stdin, encoding="utf-8")
        except OSError as error:
            # Every private file is already staged. The prompt never was.
            refusal = OptionalReportError(
                f"staged review prompt ({paths.prompt.name}): {error}"
            )
            try:
                verify_optional_reports(paths, launch, staged=False)
            except OptionalReportError as damage:
                refusal.add_note(str(damage))
            raise refusal from error
        try:
            yield launch
        except Exception as stopped:
            if not isinstance(stopped, OptionalReportError):
                try:
                    verify_optional_reports(
                        paths, launch, pointers=tuple(progress.staged)
                    )
                except OptionalReportError as damage:
                    stopped.add_note(str(damage))
            raise
        # One check names every damaged staged input and private file.
        verify_optional_reports(paths, launch, pointers=tuple(progress.staged))
    except BaseException as original:
        # A stuck private directory must not replace the dispatch failure.
        # The failure inventory also records any remaining report pieces.
        try:
            discard_optional_reports(paths.temp_dir)
        except (OSError, ValueError) as cleanup:
            original.add_note(
                f"Private report cleanup failed: {redact_text(str(cleanup))}"
            )
        raise
    try:
        discard_optional_reports(paths.temp_dir)
    except (OSError, ValueError) as cleanup:
        # The verified outcome stands. The attempt inventory lists every
        # private file that remains.
        failure = (
            f"private input cleanup failed for {paths.temp_dir.name}: "
            f"{redact_text(str(cleanup))}"
        )
        try:
            append_log(paths.log, f"{CLEANUP_WARNING}: {failure}")
        except OSError as error:
            # The returned outcome stands. Both failures travel with it.
            failure += f". The gate log could not record it: {redact_text(str(error))}"
            unlogged.append(f"{CLEANUP_WARNING}: {failure}")
        cleanup_failures.append(failure)


def physical_delivery(prepared: PreparedGateRun, temp_dir: Path) -> dict[str, int]:
    """The UTF-8 bytes the selected adapter sends on standard input, with its
    framing, and stages as mandatory transport payload and index files for
    ``prepared`` launched from ``temp_dir``."""
    cli = prepared.invocation.exec_config.cli
    if cli == "antigravity":
        counts = antigravity_transport_sizes(temp_dir, prepared)
    elif cli == "codex":
        counts = codex_transport_sizes(temp_dir, prepared)
    else:
        counts = (len(prepared.transport.stdin.encode("utf-8")), 0, 0)
    return dict(zip(PHYSICAL_DELIVERY_KEYS, counts, strict=True))


def _failure_reason(execution: ExecutionResult) -> str:
    """The adapter's failure, followed by any other it detected."""
    assert execution.failure_reason is not None
    if not execution.other_failures:
        return execution.failure_reason.value
    return f"{execution.failure_reason.value}: also " + ", ".join(
        failure.value for failure in execution.other_failures
    )


class GateRunner:
    def __init__(
        self,
        gate_type: GateType,
        args: GateArgs,
        context: GateContext,
    ):
        self.gate_type = gate_type
        self.args = args
        # The kernel-built GateContext is required: the runtime seam
        # (`build_context_from_snapshot` → `run_gate_for_runtime`) is the only
        # production constructor path, and the engine never parses plan
        # frontmatter.
        self._context = context
        # The bound launch's physical counts, once it is dispatched.
        self.physical: dict[str, int] | None = None
        # How far the launch got, as its adapter reports it. Every exit logs
        # its delivery once from this record.
        self._progress = LaunchProgress()
        self._delivery_logged = False
        # Private input cleanup failures after the launch returned a result.
        # A success keeps them as warnings. A failure reports them.
        self._cleanup_failures: list[str] = []
        # Those the gate log could not record. A success keeps them as
        # structure warnings.
        self._unlogged_cleanup: list[str] = []
        # The first gate-log write after established out-of-scope access that
        # the log could not take. The failure then reports an execution
        # failure too.
        self._lost: OSError | None = None

    def run(self) -> tuple[GateSummary, int]:
        resolved_ctx = self._context
        prepared = resolved_ctx.prepared_run
        if prepared is None:
            raise KernelError(
                code="workspace-invalid",
                message="gate execution requires a prepared invocation",
                hint="prepare the selected gate again",
            )
        prepared_error = prepared_validation_error(
            self.gate_type,
            resolved_ctx,
            prepared,
        )
        if prepared_error is not None:
            raise prepared_error
        paths: GatePaths | None = None
        diff: DiffResult | None = None
        overlap: OverlapResult | None = None
        preflight_result: PreflightResult | None = None
        log_started = False
        try:
            paths = build_gate_paths(resolved_ctx, self.args, truncate_log=False)
            prepared_diff_path = paths.temp_dir / "prepared.diff"
            prepared_diff_path.write_text(
                prepared.diff_text,
                encoding="utf-8",
            )
            diff = DiffResult(
                source=prepared.diff.source,
                source_detail=prepared.diff.source_detail,
                diff_path=prepared_diff_path,
                changed_files=prepared.diff.changed_files,
                untracked_files=prepared.diff.untracked_files,
                warnings=prepared.diff.warnings,
            )
            overlap = prepared.overlap
            preflight_result = prepared.preflight
            paths.log.write_text("")
            log_started = True
            for warning in paths.recovery_warnings:
                append_log(paths.log, f"{CLEANUP_WARNING}: {warning}")
            self._log_start(resolved_ctx, paths, diff)
            prompt_text = prepared.transport.stdin
            append_log(paths.log, f"Prompt:    {paths.prompt}")
            if "AUTHORITATIVE INPUT RESOLUTION OVERRIDE FOR CODEX" in prompt_text:
                append_log(paths.log, "CodexEmbedMilestoneContext: 1")
            append_log(paths.log, f"Preflight: {preflight_result.status}")

            if preflight_result.fatal_reason:
                return self._failure_exit(
                    ctx=resolved_ctx,
                    paths=paths,
                    diff=diff,
                    overlap=overlap,
                    preflight_result=preflight_result,
                    reason=preflight_result.fatal_reason,
                    rotate_output=False,
                    preserve_artifacts=False,
                    cleanup_temp=True,
                )

            execution = None
            try:
                with _launch_input(
                    paths,
                    prepared,
                    resolved_ctx.repo_root,
                    self._cleanup_failures,
                    self._progress,
                    self._unlogged_cleanup,
                ) as launch:
                    planned = physical_delivery(launch, paths.temp_dir)
                    try:
                        with tracking_launch(self._progress):
                            execution = self._execute(
                                paths, launch.transport.stdin, launch
                            )
                    finally:
                        self._log_delivery(paths, planned, execution)
            except OptionalReportError as error:
                if execution is not None and self._lost is not None:
                    # A delivery line lost after access stays a concurrent cause.
                    execution = with_lost_log(execution, self._lost)
                details = "\n".join((str(error), *getattr(error, "__notes__", ())))
                failure = execution.failure_reason if execution is not None else None
                category = FailureReason.EXECUTION_FAILURE
                remedy = "Retry from verified inputs."
                if failure == FailureReason.OUT_OF_SCOPE_ACCESS:
                    category = FailureReason.OUT_OF_SCOPE_ACCESS
                    remedy = (
                        "Investigate the access recorded in the gate log and correct "
                        "the review instructions before retrying from verified inputs."
                    )
                    assert execution is not None
                    if execution.other_failures:
                        others = ", ".join(f.value for f in execution.other_failures)
                        details = f"{others}. {details}"
                elif failure is not None:
                    # Preserve the adapter's finding alongside the integrity
                    # failure without triggering an automatic provider retry.
                    details = f"{failure.value}. {details}"
                inputs = (
                    "staged input"
                    if prepared.optional_root_offset is None
                    else "optional report"
                )
                return self._failure_exit(
                    ctx=resolved_ctx,
                    paths=paths,
                    diff=diff,
                    overlap=overlap,
                    preflight_result=preflight_result,
                    reason=(
                        f"{category.value}: {inputs} "
                        f"integrity failure for {paths.temp_dir.name}: "
                        f"{redact_text(details)}. {remedy}"
                    ),
                    execution=execution,
                    rotate_output=False,
                )
            if execution.failure_reason is not None:
                if self._lost is not None:
                    execution = with_lost_log(execution, self._lost)
                return self._failure_exit(
                    ctx=resolved_ctx,
                    paths=paths,
                    diff=diff,
                    overlap=overlap,
                    preflight_result=preflight_result,
                    reason=_failure_reason(execution),
                    execution=execution,
                    rotate_output=False,
                )

            if execution.response_warning is not None:
                return self._retained_success(
                    resolved_ctx,
                    paths,
                    diff,
                    overlap,
                    preflight_result,
                    execution,
                    prepared,
                    execution.response_warning,
                )

            candidate = execution.msg_out_path
            if (
                candidate is None
                or not candidate.exists()
                or candidate.stat().st_size == 0
            ):
                return self._failure_exit(
                    ctx=resolved_ctx,
                    paths=paths,
                    diff=diff,
                    overlap=overlap,
                    preflight_result=preflight_result,
                    reason=FailureReason.EMPTY_OUTPUT.value,
                    execution=execution,
                    validation=ValidationResult(passed=False, structure_errors=[]),
                    rotate_output=False,
                )

            return self._native_success(
                resolved_ctx,
                paths,
                diff,
                overlap,
                preflight_result,
                execution,
                prepared,
                candidate,
            )
        except Exception as exc:
            if isinstance(exc, KernelError):
                raise
            if paths is not None and not log_started:
                # build_gate_paths(truncate_log=False) defers truncation to
                # paths.log.write_text(""); an exception before that point
                # must still start this run's log fresh rather than append to
                # the prior run's content.
                paths.log.write_text("")
            return self._handle_unexpected_exception(
                exc,
                ctx=resolved_ctx,
                paths=paths,
                diff=diff,
                overlap=overlap,
                preflight_result=preflight_result,
            )

    def _native_success(
        self,
        ctx: GateContext,
        paths: GatePaths,
        diff: DiffResult,
        overlap: OverlapResult,
        preflight_result: PreflightResult,
        execution: ExecutionResult,
        prepared: PreparedGateRun,
        candidate: Path,
    ) -> tuple[GateSummary, int]:
        try:
            if prepared.output_contract is None:
                raise ValueError("prepared run has no output contract")
            content = decode_review_content(
                read_bounded(candidate), prepared.output_contract
            )
            validate_review(content, prepared)
            result = bind_review_result(content, prepared, ctx.feature)
            canonical = serialize_review_result(result)
            view = render_review_markdown(result)
        except ValueError as error:
            self._append(paths, f"ReviewValidationError: {error}", execution)
            if prepared.assignment_id is not None:
                return self._retained_success(
                    ctx,
                    paths,
                    diff,
                    overlap,
                    preflight_result,
                    execution,
                    prepared,
                    str(error),
                )
            return self._failure_exit(
                ctx=ctx,
                paths=paths,
                diff=diff,
                overlap=overlap,
                preflight_result=preflight_result,
                reason=(
                    FailureReason.TRUNCATED_OUTPUT
                    if isinstance(error, TruncatedReviewError)
                    else FailureReason.INVALID_OUTPUT_STRUCTURE
                ).value,
                execution=execution,
                validation=ValidationResult(
                    passed=False, structure_errors=[str(error)]
                ),
                rotate_output=False,
            )
        try:
            paths, warnings = publish_review_result(
                paths,
                canonical,
                view,
                workspace=ctx.workspace_dir or ctx.repo_root / "plans" / ctx.feature,
                prepared=prepared,
            )
        except OSError as error:
            self._append(paths, f"CanonicalPublicationError: {error}", execution)
            return self._failure_exit(
                ctx=ctx,
                paths=paths,
                diff=diff,
                overlap=overlap,
                preflight_result=preflight_result,
                reason=(
                    f"{FailureReason.EXECUTION_FAILURE.value}: "
                    f"canonical review publication failed: {error}"
                ),
                execution=execution,
                validation=ValidationResult(
                    passed=False,
                    structure_errors=[f"canonical review publication failed: {error}"],
                ),
                rotate_output=False,
            )
        for warning in warnings:
            self._append(paths, f"ViewPublicationWarning: {warning}", execution)
        summary = build_summary(
            ctx=ctx,
            args=self.args,
            paths=paths,
            diff=diff,
            overlap=overlap,
            preflight=preflight_result,
            execution=execution,
            validation=ValidationResult(
                passed=True,
                structure_errors=[],
                structure_warnings=[*warnings, *self._unlogged_cleanup],
            ),
            status="success",
            reason="success",
            gate_exit=0,
            findings=structured_findings(content),
            verdict=structured_verdict(content),
            preserve_artifacts=self.args.preserve_success_artifacts,
            prepared=prepared,
        )
        summary.review_result = result
        content_summary = paths.output.with_suffix(".gate-summary.json")
        summary.artifacts.published_views = (
            *summary.artifacts.published_views,
            str(content_summary),
        )
        write_summary(paths.summary, summary)
        # Preserve each native execution's diagnostic projection for trajectory
        # archival; the canonical result already has an immutable digest path.
        write_summary(content_summary, summary)
        self._append(paths, f"CanonicalResult: {paths.output}", execution)
        self._append(paths, "Status:    success", execution)
        cleanup_previous_artifacts(paths)
        if not self.args.preserve_success_artifacts:
            cleanup_temp_dir(paths)
        return summary, 0

    def _retained_success(
        self,
        ctx: GateContext,
        paths: GatePaths,
        diff: DiffResult,
        overlap: OverlapResult,
        preflight_result: PreflightResult,
        execution: ExecutionResult,
        prepared: PreparedGateRun,
        warning: str,
    ) -> tuple[GateSummary, int]:
        from heddle.gate.retained import capture_review, capture_view, serialize_capture

        try:
            capture = capture_review(prepared, execution, warning)
            # A cleanup failure the gate log could not record stays with the
            # capture, before it is published.
            capture = replace(
                capture, warnings=(*capture.warnings, *self._unlogged_cleanup)
            )
            paths, publication_warnings = publish_review_result(
                paths,
                serialize_capture(capture),
                capture_view(capture),
                workspace=ctx.workspace_dir or ctx.repo_root / "plans" / ctx.feature,
                kind="capture",
                prepared=prepared,
            )
        except (OSError, ValueError) as error:
            self._append(paths, f"CaptureStorageError: {error}", execution)
            return self._failure_exit(
                ctx=ctx,
                paths=paths,
                diff=diff,
                overlap=overlap,
                preflight_result=preflight_result,
                reason=FailureReason.CAPTURE_STORAGE.value,
                execution=execution,
                validation=ValidationResult(
                    False, [str(error)], [redact_text(str(error))]
                ),
                rotate_output=False,
                preserve_artifacts=True,
            )
        warnings = [*capture.warnings, *publication_warnings]
        summary = build_summary(
            ctx=ctx,
            args=self.args,
            paths=paths,
            diff=diff,
            overlap=overlap,
            preflight=preflight_result,
            execution=execution,
            validation=ValidationResult(False, [], warnings),
            status="retained",
            reason="review-interpretation-required",
            gate_exit=0,
            findings_note="unavailable: retained response awaits lead interpretation",
            verdict_note="unavailable: retained response is not an accepted review",
            preserve_artifacts=True,
            prepared=prepared,
        )
        summary.retained_review = capture
        content_summary = paths.output.with_suffix(".gate-summary.json")
        summary.artifacts.published_views = (
            *summary.artifacts.published_views,
            str(content_summary),
        )
        write_summary(paths.summary, summary)
        write_summary(content_summary, summary)
        self._append(paths, f"RetainedResponse: {paths.output}", execution)
        self._append(
            paths,
            "Status: retained; interpret without another provider call",
            execution,
        )
        return summary, 0

    def _execute(
        self,
        paths: GatePaths,
        prompt_text: str,
        prepared: PreparedGateRun,
    ) -> ExecutionResult:
        paths.command_output.write_text(prompt_text)
        cli = prepared.invocation.exec_config.cli
        cli_bin = self.args.cli_bin or GATE_CLI_BINARIES.get(cli, cli)
        if not _binary_available(cli_bin):
            return self._launch_failure(paths, f"CLI binary not found: {cli_bin}")
        execution: ExecutionResult
        if cli == "claude":
            try:
                execution = execute_claude(
                    self.gate_type,
                    self.args,
                    paths,
                    prompt_text,
                    prepared,
                )
            except OSError as exc:
                return self._launch_failure(paths, str(exc), stream_kept=True)
        elif cli == "codex":
            try:
                execution = execute_codex(self.args, paths, prepared)
            except OSError as exc:
                # Keep each staged file the adapter found changed with it.
                message = "\n".join((str(exc), *getattr(exc, "__notes__", ())))
                return self._launch_failure(paths, message, stream_kept=True)
        elif cli == "antigravity":
            try:
                execution = execute_antigravity(
                    self.args,
                    paths,
                    prepared,
                    checkout_root=Path(self.args.workdir or self._context.repo_root),
                    compaction=_antigravity_compaction(self._context.repo_root),
                )
            except AgyRunFailed as exc:
                return self._launch_failure(
                    paths,
                    str(exc),
                    agy_version=exc.agy_version,
                    stream_kept=exc.stream_kept,
                )
            except OSError as exc:
                return self._launch_failure(paths, str(exc))
        else:
            raise ValueError(f"unsupported cli: {cli}")
        # A returned adapter result follows its monitor, even where a double
        # replaced the monitor or the whole adapter.
        note_monitor(execution.monitor)
        return execution

    @property
    def undispatched(self) -> bool:
        """Whether this run is known to have started no provider: it stopped
        before its adapter's pre-spawn checks passed, or never reached them."""
        return self._progress.monitor is None and not self._progress.spawning

    def _append(
        self, paths: GatePaths, text: str, execution: ExecutionResult | None
    ) -> None:
        """Append one gate-log line. After the adapter established
        out-of-scope access, a log that cannot take it never costs that
        verdict or its causes: its error is kept for an execution failure.
        Once the log refused this gate's cleanup warning, it is known
        unavailable and no other line is written to it, so the returned
        outcome stands. Any other write failure is raised."""
        access = (
            execution is not None
            and execution.failure_reason is FailureReason.OUT_OF_SCOPE_ACCESS
        )
        if self._unlogged_cleanup and not access:
            return
        log = RunLog(paths, access=access)
        with log.kept():
            append_log(paths.log, text)
        if self._lost is None:
            self._lost = log.lost

    def _log_delivery(
        self,
        paths: GatePaths,
        planned: dict[str, int] | None = None,
        execution: ExecutionResult | None = None,
    ) -> None:
        """Log physical counts only for a launch whose provider monitor
        returned. A launch stopped before its spawn sent nothing. One that
        failed between the spawn and the monitor's return is unconfirmed."""
        progress = self._progress
        self._delivery_logged = True
        if progress.monitor is not None and planned is not None:
            self.physical = planned
            self._append(
                paths,
                "Delivery:  " + " ".join(f"{k}={v}" for k, v in planned.items()),
                execution,
            )
        elif progress.spawning:
            self._append(
                paths,
                "Delivery:  unconfirmed. The launch failed after its pre-spawn "
                "checks and before its provider monitor returned, so whether "
                "any input was sent is unknown.",
                execution,
            )
        else:
            self._append(
                paths,
                "Delivery:  not dispatched. The provider was not started, so no "
                "physical input was sent.",
                execution,
            )

    def _failure_exit(
        self,
        *,
        ctx: GateContext,
        paths: GatePaths,
        diff: DiffResult,
        overlap: OverlapResult,
        preflight_result: PreflightResult,
        reason: str,
        execution: ExecutionResult | None = None,
        validation: ValidationResult | None = None,
        rotate_output: bool,
        preserve_artifacts: bool = True,
        log_status: bool = True,
        cleanup_temp: bool = False,
    ) -> tuple[GateSummary, int]:
        """The one failure exit: preserve or rotate
        artifacts as directed, resolve prior findings, write the failure
        summary, and return exit 1. Preflight/execution failures preserve the
        prior completed output; validation failure keeps its historical
        no-status-log behavior.

        A private input cleanup failure follows the classified reason, so the
        failure category stays first and the attempt is never retried. A
        failure before the launch reached its adapter logs its delivery here.
        The status is logged before the summary, so a line the log cannot
        take after established access is one more cause in it."""
        lost = self._lost
        if not self._delivery_logged:
            self._log_delivery(paths, execution=execution)
        classified = (
            execution is not None
            and execution.failure_reason is not None
            and reason == _failure_reason(execution)
        )

        def with_cleanup(text: str) -> str:
            if not self._cleanup_failures:
                return text
            separator = "." if ":" in text else ":"
            return f"{text}{separator} " + ". ".join(self._cleanup_failures)

        reason = with_cleanup(reason)
        if log_status:
            self._append(paths, f"Status:    failure ({reason})", execution)
        if execution is not None and lost is None and self._lost is not None:
            execution = with_lost_log(execution, self._lost)
            reason = (
                with_cleanup(_failure_reason(execution))
                if classified
                else f"{reason} Also {FailureReason.EXECUTION_FAILURE.value}: "
                "the gate log could not record this outcome."
            )
        rotate_existing_artifacts(
            paths,
            include_output=rotate_output,
            include_summary=True,
        )
        prepared = ctx.prepared_run
        assert prepared is not None
        findings = None
        findings_note = "unavailable: native review did not validate"
        summary = build_summary(
            ctx=ctx,
            args=self.args,
            paths=paths,
            diff=diff,
            overlap=overlap,
            preflight=preflight_result,
            execution=execution,
            validation=validation,
            status="failure",
            reason=reason,
            gate_exit=1,
            findings=findings,
            findings_note=findings_note,
            preserve_artifacts=preserve_artifacts,
            prepared=prepared,
        )
        write_summary(paths.summary, summary)
        category, accompanied = failure_category(reason)
        if (
            execution is not None
            and not accompanied
            and category in {execution.failure_reason, FailureReason.EMPTY_OUTPUT}
        ):
            # A classified provider failure is final for this physical call.
            # In particular, entry may retry truncated output immediately.
            (paths.temp_dir / REPORTS_PENDING).unlink(missing_ok=True)
        if cleanup_temp:
            cleanup_temp_dir(paths)
        return summary, 1

    def _handle_unexpected_exception(
        self,
        exc: Exception,
        *,
        ctx: GateContext,
        paths: GatePaths | None,
        diff: DiffResult | None,
        overlap: OverlapResult | None,
        preflight_result: PreflightResult | None,
    ) -> tuple[GateSummary, int]:
        resolved_ctx = ctx
        prepared = ctx.prepared_run
        assert prepared is not None
        resolved_paths = paths or build_gate_paths(resolved_ctx, self.args)
        rotate_existing_artifacts(
            resolved_paths,
            include_output=False,
            include_summary=True,
        )
        append_log(
            resolved_paths.log,
            f"InternalError: {exc}\n{traceback.format_exc().rstrip()}",
        )
        if not self._delivery_logged:
            self._log_delivery(resolved_paths)
        execution = self._unexpected_execution(resolved_paths)
        summary = build_summary(
            ctx=resolved_ctx,
            args=self.args,
            paths=resolved_paths,
            diff=diff or self._empty_diff(resolved_paths),
            overlap=overlap or OverlapResult(status="unknown", files=()),
            preflight=self._with_internal_error_anomaly(preflight_result, exc),
            execution=execution,
            validation=None,
            status="failure",
            reason=FailureReason.EXECUTION_FAILURE.value,
            gate_exit=1,
            preserve_artifacts=True,
            prepared=prepared,
        )
        write_summary(resolved_paths.summary, summary)
        append_log(
            resolved_paths.log,
            f"Status:    failure ({FailureReason.EXECUTION_FAILURE.value})",
        )
        return summary, 1

    def _log_start(self, ctx: GateContext, paths: GatePaths, diff: DiffResult) -> None:
        append_log(paths.log, f"Feature:   {ctx.feature}")
        append_log(paths.log, f"Gate:      {self.gate_type.name}")
        append_log(paths.log, f"CLI:       {self.args.cli}")
        append_log(paths.log, f"Spec:      {ctx.spec_path or '<none>'}")
        append_log(paths.log, f"Plan:      {ctx.plan_path or '<none>'}")
        append_log(paths.log, f"Milestone: {ctx.milestone or '<none>'}")
        source_detail = f" ({diff.source_detail})" if diff.source_detail else ""
        append_log(paths.log, f"Diff:      {diff.source}{source_detail}")
        for warning in diff.warnings:
            append_log(paths.log, f"DiffWarning: {warning}")
        if diff.untracked_files:
            append_log(
                paths.log,
                "Untracked: "
                + ", ".join(diff.untracked_files[:20])
                + (" ..." if len(diff.untracked_files) > 20 else ""),
            )
        append_log(paths.log, f"Output:    {paths.output}")
        append_log(paths.log, f"Summary:   {paths.summary}")
        append_log(paths.log, "")

    def _launch_failure(
        self,
        paths: GatePaths,
        message: str,
        *,
        agy_version: AgyVersion | None = None,
        stream_kept: bool = False,
    ) -> ExecutionResult:
        """A failed launch's result. Even a failed adapter may already have
        received a response before writing the selected message failed.
        Keep its stream as the lane's cleanup redacted or withheld it."""
        append_log(paths.log, f"ExecutionFailure: {message}")
        if not stream_kept or _stream_missing_or_empty(paths):
            with paths.raw_out.open("a", encoding="utf-8") as stream:
                if stream.tell() == 0:
                    stream.write(message.rstrip() + "\n")
        return ExecutionResult(
            monitor=MonitorResult(
                exit_code=127,
                termination=Termination.COMPLETED,
                saw_stream_activity=False,
                inactivity_seconds=0,
                inactivity_marker="",
                checkpoints=[],
            ),
            cli_exit=127,
            failure_reason=FailureReason.EXECUTION_FAILURE,
            raw_out_path=paths.raw_out,
            msg_out_path=paths.last_message,
            filtered_jsonl_path=paths.filtered_jsonl,
            codex_diagnostics=None,
            json_message_path=paths.json_message,
            agy_version=agy_version,
        )

    def _unexpected_execution(self, paths: GatePaths) -> ExecutionResult:
        return ExecutionResult(
            monitor=MonitorResult(
                exit_code=1,
                termination=Termination.COMPLETED,
                saw_stream_activity=False,
                inactivity_seconds=0,
                inactivity_marker="",
                checkpoints=[],
            ),
            cli_exit=1,
            failure_reason=FailureReason.EXECUTION_FAILURE,
            raw_out_path=paths.raw_out,
            msg_out_path=paths.last_message,
            filtered_jsonl_path=paths.filtered_jsonl,
            codex_diagnostics=None,
            json_message_path=paths.json_message,
        )

    def _empty_diff(self, paths: GatePaths) -> DiffResult:
        paths.raw_out.parent.mkdir(parents=True, exist_ok=True)
        empty_diff = paths.temp_dir / "empty.diff"
        empty_diff.write_text("")
        return DiffResult(
            source="none",
            source_detail="",
            diff_path=empty_diff,
            changed_files=(),
        )

    def _with_internal_error_anomaly(
        self,
        preflight_result: PreflightResult | None,
        exc: Exception,
    ) -> PreflightResult:
        anomalies = (
            list(preflight_result.anomalies) if preflight_result is not None else []
        )
        anomalies.append(f"internal-error: {exc}")
        return PreflightResult(
            status=(
                preflight_result.status if preflight_result is not None else "not-run"
            ),
            fatal_reason=(
                preflight_result.fatal_reason if preflight_result is not None else None
            ),
            anomalies=tuple(anomalies),
        )


def _workflow_control_paths(ctx: GateContext) -> list[str]:
    # The native workspace directory
    # (state.yaml, reviews/, verification/) is a workflow control surface
    # exactly like the plan and spec — its churn rides every milestone's
    # diff (gate recording, session facts) and must never read as
    # off-scope-changed-files. Legacy contexts carry no workspace_dir.
    paths: list[str] = []
    for path in (ctx.plan_path, ctx.spec_path, ctx.workspace_dir):
        if path is None:
            continue
        try:
            paths.append(path.resolve().relative_to(ctx.repo_root).as_posix())
        except ValueError:
            continue
    return paths


def _stream_missing_or_empty(paths: GatePaths) -> bool:
    try:
        return paths.raw_out.stat().st_size == 0
    except FileNotFoundError:
        return True
    except OSError as error:
        append_log(paths.log, f"Could not inspect stream, leaving it intact: {error}")
        return False


def _antigravity_compaction(repo_root: Path) -> str:
    """The host's ``reviews.antigravity_compaction``, else Heddle's default."""
    if not (repo_root / HEDDLE_CONFIG_FILENAME).is_file():
        return AGY_AUTO_COMPACT_DEFAULT
    configured = load_project_config(repo_root).antigravity_compaction
    return configured or AGY_AUTO_COMPACT_DEFAULT


def _binary_available(cli_bin: str) -> bool:
    path = Path(cli_bin)
    if path.is_absolute() or path.parent != Path("."):
        return path.exists() and os.access(path, os.X_OK)
    return shutil.which(cli_bin) is not None
