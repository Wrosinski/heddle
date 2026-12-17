from __future__ import annotations

import hashlib
import json
import re
import shlex
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path

from heddle.gate.cli import GateArgs
from heddle.gate.input_navigation import (
    CODEX_INLINE_LIMIT,
    NAVIGATION_POLICY,
    navigation_index,
)
from heddle.gate.io import (
    GatePaths,
    StagedInput,
    append_log,
    staged_input_failures,
    temporary_artifacts,
    verify_optional_reports,
    verify_staged_inputs,
)
from heddle.gate.results import TruncatedReviewError, read_bounded
from heddle.gate.runners.codex_diagnostics import build_bundle
from heddle.gate.runners.context_window import CLI_DEFAULT, log_context
from heddle.gate.runners.environment import gate_agent_env
from heddle.gate.runners.review_scope import (
    ambiguous_warning,
    reviews_access,
    unrecognized_warning,
    unwrap_shell,
)
from heddle.gate.runners.structured import (
    NativeStream,
    audited_result,
    monitor_failure,
    read_native_stream,
)
from heddle.gate.types import (
    ContextInfo,
    ExecutionResult,
    FailureReason,
    PreparedGateRun,
    note_monitor,
    note_spawn,
    note_staged,
)
from heddle.io.process import MonitorConfig, MonitorResult, Termination, run_monitored


def _prompt_capture(paths: GatePaths, prepared: PreparedGateRun) -> StagedInput:
    return (
        paths.prompt,
        prepared.transport.stdin.encode("utf-8"),
        "captured Codex prompt",
    )


def navigation_pointers(
    paths: GatePaths, prepared: PreparedGateRun
) -> tuple[StagedInput, ...]:
    """The staged index and launch pointer of an indexed launch, else none."""
    if len(prepared.transport.stdin) <= CODEX_INLINE_LIMIT:
        return ()
    expected = navigation_index(prepared.transport.stdin, prepared.diff_text)
    launch = _launch_instructions(
        paths.temp_dir, prepared.transport.stdin.encode(), expected
    )
    return (
        (paths.temp_dir / "input-index.json", expected, "captured Codex input index"),
        (
            paths.temp_dir / "launch.md",
            launch.encode(),
            "captured Codex launch pointer",
        ),
    )


class _LaunchChecks:
    """The files one Codex launch has staged, and their checks.

    Each pointer is recorded once it exists, so a check never calls a file
    that was never staged missing. An indexed launch without private reports
    checks its prompt and these pointers itself, before the spawn and after
    the monitor. A failure that no check raised, before that last check,
    gets one more check: every staged file that differs is added to it as a
    note, and its type stays its own. With private reports the shared report
    check covers them, and the runner checks after the launch or a failure.
    """

    def __init__(self, paths: GatePaths, prepared: PreparedGateRun) -> None:
        self._paths = paths
        self._prepared = prepared
        self._own = (
            prepared.optional_root_offset is None
            and len(prepared.transport.stdin) > CODEX_INLINE_LIMIT
        )
        self.pointers: list[StagedInput] = []
        self._finished = False
        self._raised: BaseException | None = None

    def stage(self, pointer: StagedInput) -> None:
        """Write one pointer exclusively, then record it."""
        with pointer[0].open("xb") as handle:
            handle.write(pointer[1])
        self.pointers.append(pointer)
        note_staged(pointer)

    def verify(self, *, after: bool = False) -> None:
        """Check what is staged before the spawn, or ``after`` the monitor."""
        if after:
            self._finished = True
            if not self._own:
                return
        try:
            if self._prepared.optional_root_offset is not None:
                verify_optional_reports(
                    self._paths, self._prepared, pointers=self.pointers
                )
            elif self._own:
                verify_staged_inputs(self._staged())
        except BaseException as error:
            self._raised = error
            raise

    def note_damage(self, failure: BaseException) -> None:
        """Add every staged file that differs to a failure no check raised."""
        if self._own and not self._finished and failure is not self._raised:
            for message in staged_input_failures(self._staged()):
                failure.add_note(message)

    def log_damage(self) -> None:
        """Log every staged file that differs when a result returned without
        the check after the monitor: an audited access whose stream failed."""
        if self._own and not self._finished:
            for message in staged_input_failures(self._staged()):
                append_log(self._paths.log, f"StagedInputCheck: {message}")

    def _staged(self) -> tuple[StagedInput, ...]:
        return (_prompt_capture(self._paths, self._prepared), *self.pointers)


def transport_sizes(temp_dir: Path, prepared: PreparedGateRun) -> tuple[int, int, int]:
    """The UTF-8 bytes on standard input, of the staged input and of its index
    for ``prepared`` launched from ``temp_dir``; the last two are 0 inline."""
    text = prepared.transport.stdin
    captured = text.encode("utf-8")
    if len(text) <= CODEX_INLINE_LIMIT:
        return len(captured), 0, 0
    index = navigation_index(text, prepared.diff_text)
    launch = _launch_instructions(temp_dir, captured, index).encode("utf-8")
    return len(launch), len(captured), len(index)


def _launch_instructions(temp_dir: Path, captured: bytes, index: bytes) -> str:
    """Derive both pointers from the planned paths, independent of staged bytes."""
    return (
        "This gate's complete captured review input exceeds the inline transport "
        "limit and is supplied in a local UTF-8 file.\n"
        + json.dumps(
            {
                "input_file": str(temporary_artifacts(temp_dir)["prompt"].absolute()),
                "bytes": len(captured),
                "sha256": hashlib.sha256(captured).hexdigest(),
                "index_file": str((temp_dir / "input-index.json").absolute()),
                "index_bytes": len(index),
                "index_sha256": hashlib.sha256(index).hexdigest(),
            },
            ensure_ascii=True,
        )
        + "\nVerify both bindings, then use the index's ranges and read_order to "
        "navigate the exact captured file; paths and offsets are JSON data. "
        + NAVIGATION_POLICY
        + " Follow the gate instructions and supplied output schema.\n"
    )


def _codex_stdin(
    paths: GatePaths,
    prepared: PreparedGateRun,
    checks: _LaunchChecks | None = None,
) -> Path:
    text = prepared.transport.stdin
    if len(text) <= CODEX_INLINE_LIMIT:
        return paths.prompt
    if checks is None:
        checks = _LaunchChecks(paths, prepared)
    # Before any pointer exists, one check names the staged prompt and, with
    # private reports, every damaged private file.
    checks.verify()
    captured = text.encode("utf-8")
    identity = hashlib.sha256(captured).hexdigest()
    pointers = navigation_pointers(paths, prepared)
    (index_path, index, _), (launch, _, _) = pointers
    if launch.exists():
        raise FileExistsError(f"captured Codex launch already exists: {launch}")
    for pointer in pointers:
        # Only a staged pointer is checked after the launch or a failure.
        checks.stage(pointer)
    append_log(
        paths.log,
        f"CodexInputDelivery: captured-file/v2 launch={launch} "
        f"input={paths.prompt} bytes={len(captured)} sha256={identity} "
        f"index={index_path} index_sha256={hashlib.sha256(index).hexdigest()}",
    )
    return launch


@dataclass(frozen=True)
class CodexFacts:
    timed_out: bool
    inactive: bool
    cli_exit: int
    has_tool_events: bool
    has_message_events: bool
    has_turn_completed: bool
    last_message_nonempty: bool
    json_message_nonempty: bool
    model_unsupported: bool
    transport_error: bool
    capacity_error: bool


def classify_codex(facts: CodexFacts) -> FailureReason | None:
    # A capacity refusal explains the failure however the run then ended;
    # otherwise it reads as a generic exit or a tool-loop timeout.
    if facts.capacity_error and (
        facts.inactive or facts.timed_out or facts.cli_exit != 0
    ):
        return FailureReason.CODEX_CAPACITY
    if facts.inactive and facts.has_tool_events and not facts.has_message_events:
        return FailureReason.INACTIVITY_NO_FINAL
    if facts.inactive:
        return FailureReason.INACTIVITY_TIMEOUT
    if facts.timed_out:
        return FailureReason.TIMEOUT
    if facts.cli_exit != 0 and facts.model_unsupported:
        return FailureReason.UNSUPPORTED_MODEL
    if facts.cli_exit != 0 and facts.transport_error:
        return FailureReason.TRANSPORT_ERROR
    if facts.cli_exit != 0:
        return FailureReason.NONZERO_EXIT
    if not facts.last_message_nonempty and facts.json_message_nonempty:
        return FailureReason.OUTPUT_LAST_MSG_EMPTY
    if not facts.last_message_nonempty:
        return FailureReason.MISSING_FINAL_MESSAGE
    if not facts.has_message_events:
        return FailureReason.MISSING_MESSAGE_EVENT
    return None


def _codex_workdir(args: GateArgs, paths: GatePaths) -> Path:
    """The ``-C`` directory: the configured workdir, else the feature directory."""
    return Path(args.workdir or paths.output.parent.parent)


def _codex_command(
    args: GateArgs, paths: GatePaths, prepared: PreparedGateRun
) -> list[str]:
    cli_bin = args.cli_bin or "codex"
    config = prepared.invocation.exec_config
    command = [
        cli_bin,
        "exec",
        "--json",
        "--ephemeral",
        "--sandbox",
        config.sandbox,
        "-o",
        str(paths.last_message),
        "-m",
        config.model,
        "-c",
        f'model_reasoning_effort="{config.reasoning_effort}"',
        "-C",
        str(_codex_workdir(args, paths)),
        "-",
    ]
    command[-1:-1] = ["--output-schema", str(paths.temp_dir / "review-schema.json")]
    return command


def execute_codex(
    args: GateArgs, paths: GatePaths, prepared: PreparedGateRun
) -> ExecutionResult:
    assert prepared.output_contract is not None
    checks = _LaunchChecks(paths, prepared)
    try:
        result = _launch_codex(args, paths, prepared, checks)
    except Exception as failure:
        checks.note_damage(failure)
        raise
    checks.log_damage()
    return result


def _launch_codex(
    args: GateArgs,
    paths: GatePaths,
    prepared: PreparedGateRun,
    checks: _LaunchChecks,
) -> ExecutionResult:
    assert prepared.output_contract is not None
    (paths.temp_dir / "review-schema.json").write_text(
        prepared.output_contract.schema_json, encoding="utf-8"
    )
    command = _codex_command(args, paths, prepared)
    config = MonitorConfig(
        hard_timeout_s=args.timeout_seconds,
        inactivity_timeout_s=args.inactivity_timeout_seconds,
        poll_s=args.poll_seconds,
        term_grace_s=args.term_grace_seconds,
    )
    stdin_source = _codex_stdin(paths, prepared, checks)

    def verify_before_spawn() -> None:
        # One check names the prompt, each staged pointer and, with private
        # reports, each private file.
        checks.verify()
        note_spawn()

    monitor = note_monitor(
        run_monitored(
            command,
            paths.raw_out,
            config,
            stdin_source=stdin_source,
            env=gate_agent_env(),
            before_spawn=verify_before_spawn,
        )
    )
    # The stream is read and audited once. Every later check and derived
    # artifact that fails leaves that verdict in place.
    stream = read_native_stream(paths.raw_out)
    # The audit always finishes. A diagnostic it could not write is a fault
    # after the read: with access it cannot hide the verdict, and without
    # access it still fails the run.
    reached, fault, malformed = _reaches_reviews(args, paths, stream.visible_events)
    if fault is not None and stream.fault is None:
        stream = replace(stream, fault=fault)

    def classify(access: bool) -> ExecutionResult:
        # With private reports the runner checks navigation after this
        # adapter returns.
        checks.verify(after=True)
        if malformed is not None and not access:
            # Without access a malformed event fails the run.
            raise malformed
        return _codex_result(args, paths, prepared, monitor, stream, access, malformed)

    return audited_result(paths, monitor, stream, lambda _: reached, classify)


def _codex_result(
    args: GateArgs,
    paths: GatePaths,
    prepared: PreparedGateRun,
    monitor: MonitorResult,
    stream: NativeStream,
    access: bool,
    malformed: ValueError | None = None,
) -> ExecutionResult:
    """Classify a returned provider run from its stream, final message and
    access verdict. A ``malformed`` event the audit found leaves the stream
    unclassifiable, like one that does not parse, and is also an execution
    failure."""
    unlogged = False

    def note(write: Callable[..., object], *args: object) -> None:
        # With access the run fails anyway: a diagnostic the gate log cannot
        # take costs none of its causes and becomes an execution failure.
        # Without access the write failure is raised.
        nonlocal unlogged
        try:
            write(*args)
        except OSError:
            if not access:
                raise
            unlogged = True

    def lost() -> tuple[FailureReason, ...]:
        return (FailureReason.EXECUTION_FAILURE,) if unlogged else ()

    try:
        if malformed is not None:
            raise malformed
        parsed = stream.parse()
        if paths.last_message.exists():
            read_bounded(paths.last_message)
    except (ValueError, UnicodeError) as error:
        note(append_log, paths.log, f"NativeStreamError: {error}")
        failure = monitor_failure(monitor) or (
            FailureReason.TRUNCATED_OUTPUT
            if isinstance(error, TruncatedReviewError)
            else FailureReason.INVALID_OUTPUT_STRUCTURE
        )
        context = _codex_context()
        note(log_context, paths, context)
        others: tuple[FailureReason, ...] = ()
        if access:
            # Access outranks the stream failure, which stays a cause and
            # therefore permits no retry.
            fault = (FailureReason.EXECUTION_FAILURE,) if error is malformed else ()
            others = tuple(dict.fromkeys((failure, *fault, *lost())))
            failure = FailureReason.OUT_OF_SCOPE_ACCESS
        return ExecutionResult(
            monitor=monitor,
            cli_exit=monitor.exit_code,
            failure_reason=failure,
            raw_out_path=paths.raw_out,
            msg_out_path=paths.last_message,
            filtered_jsonl_path=None,
            codex_diagnostics=None,
            json_message_path=None,
            context=context,
            other_failures=others,
        )
    bundle = build_bundle(
        raw_out=paths.raw_out,
        msg_out=paths.last_message,
        filtered_jsonl=paths.filtered_jsonl,
        checkpoints=monitor.checkpoints,
        launch_time=monitor.launch_time,
        termination_time=monitor.termination_time,
        failed=monitor.exit_code != 0
        or monitor.termination is not Termination.COMPLETED,
        parsed=parsed,
    )
    json_text = "\n".join(
        [
            event["item"]["text"]
            for event in bundle.parse_result.events
            if event.get("type") == "item.completed"
            and isinstance(event.get("item"), dict)
            and event["item"].get("type") in {"agent_message", "assistant_message"}
            and isinstance(event["item"].get("text"), str)
        ]
    )
    paths.json_message.write_text(json_text)
    facts = CodexFacts(
        timed_out=monitor.termination is Termination.TIMEOUT,
        inactive=monitor.termination is Termination.INACTIVITY,
        cli_exit=monitor.exit_code,
        has_tool_events=bundle.event_info.tool_event_count > 0,
        has_message_events=bundle.event_info.message_event_count > 0,
        has_turn_completed=bundle.event_info.turn_completed_count > 0,
        last_message_nonempty=paths.last_message.exists()
        and paths.last_message.stat().st_size > 0,
        json_message_nonempty=paths.json_message.exists()
        and paths.json_message.stat().st_size > 0,
        model_unsupported=_model_unsupported(stream.text),
        transport_error=bundle.event_info.transport_error_count > 0,
        capacity_error=bundle.event_info.capacity_error_count > 0,
    )
    failure_reason = classify_codex(facts)
    response_warning = None
    adapter_failures: tuple[FailureReason, ...] = ()
    if failure_reason is None or (
        prepared.assignment_id is not None
        and failure_reason
        in {FailureReason.OUTPUT_LAST_MSG_EMPTY, FailureReason.MISSING_FINAL_MESSAGE}
    ):
        terminals = [
            event
            for event in bundle.parse_result.events
            if event.get("type") in {"turn.completed", "turn.failed"}
        ]
        if len(terminals) != 1 or terminals[0].get("type") != "turn.completed":
            failure_reason = FailureReason.MISSING_TURN_COMPLETED
        elif failure_reason is not None:
            response_warning = failure_reason.value
            failure_reason = None
    context = _codex_context()
    note(log_context, paths, context)
    if access:
        # The `reviews/` rule outranks the lane's own classification, which
        # stays a cause only when the output was not otherwise recoverable.
        if failure_reason is not None:
            adapter_failures = (failure_reason,)
        adapter_failures = (*adapter_failures, *lost())
        failure_reason = FailureReason.OUT_OF_SCOPE_ACCESS
        response_warning = None
    return ExecutionResult(
        monitor=monitor,
        cli_exit=monitor.exit_code,
        failure_reason=failure_reason,
        raw_out_path=paths.raw_out,
        msg_out_path=paths.last_message,
        filtered_jsonl_path=paths.filtered_jsonl,
        codex_diagnostics=bundle,
        json_message_path=paths.json_message,
        response_warning=response_warning,
        response_channel="codex.output-last-message",
        context=context,
        other_failures=adapter_failures,
    )


def _codex_context() -> ContextInfo:
    """The Codex lane's context-window facts. Heddle sets no threshold, so
    Codex compacts at its own default or the user's configuration, and
    ``codex exec --json`` reports no compaction event, so none is recorded."""
    return ContextInfo(compaction_setting=CLI_DEFAULT, observable=False)


# The lifecycle events of one item, each of which can show what it names.
_ITEM_EVENTS = frozenset({"item.started", "item.updated", "item.completed"})


def _reaches_reviews(
    args: GateArgs, paths: GatePaths, events: list[dict]
) -> tuple[bool, OSError | None, ValueError | None]:
    """Whether any item named or showed a path under the feature's
    ``reviews/`` outside this run's temp directory, the first failure to
    write a warning to the gate log, and the first event whose ``type`` is
    present but no string. Neither ends the audit early, so the verdict they
    accompany survives for the caller to classify.

    Each ``command_execution`` item is its own process, so it starts in the
    ``-C`` directory; its command is checked with the shell wrapper removed,
    and its completed ``aggregated_output`` is its shown output. A
    ``file_change`` item's paths are named; it returns no result. What an
    item names is checked in every lifecycle event, started and updated as
    well as completed, so a command whose completion is lost or changed
    keeps what it named. Each item logs a warning once per command or path
    set it names, so a start and its identical completion are logged once.
    """
    faults: list[OSError] = []

    def warn(message: str) -> None:
        try:
            append_log(paths.log, message)
        except OSError as error:
            faults.append(error)

    workdir = _codex_workdir(args, paths)
    reached = False
    malformed: ValueError | None = None
    logged: set[tuple[object, ...]] = set()
    for event in events:
        item = event.get("item")
        phase = event.get("type")
        if phase is not None and not isinstance(phase, str):
            # Checked before set membership: an unhashable type raises there.
            if malformed is None:
                malformed = ValueError(
                    f"codex event type is a {type(phase).__name__}, not a string"
                )
            continue
        if phase not in _ITEM_EVENTS or not isinstance(item, dict):
            continue
        completed = phase == "item.completed"
        kind = item.get("type")
        if kind == "command_execution":
            command = item.get("command")
            if isinstance(command, list):
                command = shlex.join(str(part) for part in command)
            script = unwrap_shell(command) if isinstance(command, str) else None
            # Only a completion's output is what the command showed.
            output = None
            if completed:
                output = item.get("aggregated_output")
                if not isinstance(output, str):
                    warn(unrecognized_warning("codex", str(kind)))
                    output = None
            named: tuple[str, ...] = ()
            verdict = reviews_access(
                reviews_dir=paths.output.parent,
                temp_dir=paths.temp_dir,
                cwd=workdir,
                command=script,
                output=output,
            )
        elif kind == "file_change":
            changes = item.get("changes")
            script = None
            named = tuple(
                change["path"]
                for change in (changes if isinstance(changes, list) else ())
                if isinstance(change, dict) and isinstance(change.get("path"), str)
            )
            verdict = reviews_access(
                reviews_dir=paths.output.parent,
                temp_dir=paths.temp_dir,
                cwd=workdir,
                paths=named,
            )
        else:
            continue
        key = (str(item.get("id")), kind, script, named)
        if verdict.ambiguous and (*key, "ambiguous") not in logged:
            logged.add((*key, "ambiguous"))
            warn(ambiguous_warning("codex", str(kind)))
        if verdict.named or verdict.observed:
            reached = True
            how = "named" if verdict.named else "showed"
            if (*key, how) not in logged:
                logged.add((*key, how))
                warn(
                    f"ReviewScope: out-of-scope access on the codex lane: a {kind} "
                    f"item {how} a path under reviews/ outside the run temp "
                    "directory",
                )
    return reached, faults[0] if faults else None, malformed


def _model_unsupported(content: str) -> bool:
    return bool(
        re.search(
            r"model is not supported when using Codex with a ChatGPT account"
            r"|unsupported for this account|unsupported model",
            content,
        )
    )
