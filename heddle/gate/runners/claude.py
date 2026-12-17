from __future__ import annotations

import json
import re
import shlex
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

from heddle.contracts.limits import (
    GATE_BASH_DEFAULT_TIMEOUT_S,
    GATE_BASH_MAX_TIMEOUT_S,
)
from heddle.gate.cli import GateArgs
from heddle.gate.io import GatePaths, append_log, verify_optional_reports
from heddle.gate.results import (
    MAX_EVENT_BYTES,
    MAX_REVIEW_BYTES,
    MAX_STREAM_BYTES,
    TruncatedReviewError,
    canonical_json,
)
from heddle.gate.runners.context_window import (
    log_context,
    prompt_tokens,
    token_count,
)
from heddle.gate.runners.environment import (
    GATE_AGENT_SESSION,
    HEDDLE_AGENT_SESSION_ENV,
)
from heddle.gate.runners.review_scope import (
    ambiguous_warning,
    reviews_access,
    simple_commands,
    unrecognized_warning,
)
from heddle.gate.runners.structured import (
    NativeStream,
    audited_result,
    read_native_stream,
)
from heddle.gate.types import (
    CompactionEvent,
    ContextInfo,
    ExecutionResult,
    FailureReason,
    GateType,
    PreparedGateRun,
    note_monitor,
    note_spawn,
)
from heddle.io.claude_events import (
    DISABLE_REFUSAL_FALLBACK_ENV,
    last_result_event,
    model_refusal,
    model_substitution,
)
from heddle.io.process import MonitorConfig, MonitorResult, Termination, run_monitored

CLAUDE_MAX_TURNS = "500"
CLAUDE_MAX_BUDGET_USD = "50.00"
CLAUDE_PREAPPROVED_TOOLS = frozenset({"Read", "Grep", "Glob"})
# Tool parameters that name a path, and the tools whose results list entries.
CLAUDE_PATH_PARAMETERS = ("file_path", "path", "notebook_path")
CLAUDE_INSPECTED_RESULTS = frozenset({"Bash", "Grep", "Glob"})
# Every Claude reviewer compacts at the auto-compaction window Claude Code
# tunes for its model. The launch removes the overrides a host environment may
# carry, so the recorded setting is the one in effect.
CLAUDE_AUTO_COMPACT_WINDOW_ENV = "CLAUDE_CODE_AUTO_COMPACT_WINDOW"
CLAUDE_AUTO_COMPACT_WINDOW = "auto"
CLAUDE_COMPACTION_OVERRIDES = (
    "CLAUDE_AUTOCOMPACT_PCT_OVERRIDE",
    "DISABLE_AUTO_COMPACT",
)
CLAUDE_COMPACTION_SETTING = (
    f"{CLAUDE_AUTO_COMPACT_WINDOW_ENV}={CLAUDE_AUTO_COMPACT_WINDOW}"
)
# The usage fields whose sum is one request's prompt, cached tokens included.
_CLAUDE_PROMPT_FIELDS = (
    "input_tokens",
    "cache_read_input_tokens",
    "cache_creation_input_tokens",
)


def classify_claude(
    monitor: MonitorResult,
    raw_out: Path,
    events: list[dict[str, Any]],
    *,
    content: str | None = None,
) -> FailureReason | None:
    """Classify a returned run. ``content`` is the stream text already read,
    when there is one; otherwise ``raw_out`` is read for it."""
    # Parsed events only: review prose that mentions a refusal never matches.
    if model_substitution(events) is not None:
        return FailureReason.MODEL_SUBSTITUTED
    if model_refusal(events) is not None:
        return FailureReason.REFUSAL
    if content is None:
        content = _diagnostic_prefix(raw_out)
    if (
        monitor.termination is Termination.INACTIVITY or monitor.exit_code != 0
    ) and re.search(r'overloaded_error|"error_status":529', content):
        return FailureReason.OVERLOADED
    if monitor.termination is Termination.INACTIVITY:
        return FailureReason.INACTIVITY_TIMEOUT
    if monitor.termination is Termination.TIMEOUT:
        return FailureReason.TIMEOUT
    if monitor.exit_code != 0:
        if re.search(r'"error_max_budget"|"max_budget"', content):
            return FailureReason.BUDGET_EXHAUSTED
        if _model_unsupported(content):
            return FailureReason.UNSUPPORTED_MODEL
        return FailureReason.NONZERO_EXIT
    result_event = last_result_event(events)
    if result_event:
        subtype = str(result_event.get("subtype", ""))
        if subtype == "error_max_budget":
            return FailureReason.BUDGET_EXHAUSTED
        if subtype == "error_max_turns":
            return FailureReason.MAX_TURNS
        if subtype == "error_during_execution":
            return FailureReason.EXECUTION_FAILURE
    return None


def _model_unsupported(content: str) -> bool:
    return bool(
        re.search(
            r"unsupported model|model (?:is )?not supported|invalid model"
            r"|model\s+\S+\s+is not available(?:\s+for this account)?"
            r"|(?:do not|don't) have access to (?:the )?model",
            content,
            re.IGNORECASE,
        )
    )


def execute_claude(
    gate_type: GateType,
    args: GateArgs,
    paths: GatePaths,
    prompt_text: str,
    prepared: PreparedGateRun,
) -> ExecutionResult:
    _ = prompt_text
    execution_config = prepared.invocation.exec_config
    system_prompt = prepared.transport.system
    if system_prompt is None:
        raise ValueError("prepared Claude transport requires a system prompt")
    cli_bin = args.cli_bin or "claude"
    tools = ",".join(gate_type.tool_permissions)
    preapproved_tools = ",".join(
        tool for tool in gate_type.tool_permissions if tool in CLAUDE_PREAPPROVED_TOOLS
    )
    command = [
        "env",
        "-u",
        "CLAUDECODE",
        *(part for name in CLAUDE_COMPACTION_OVERRIDES for part in ("-u", name)),
        f"{HEDDLE_AGENT_SESSION_ENV}={GATE_AGENT_SESSION}",
        f"CLAUDE_CODE_EFFORT_LEVEL={execution_config.reasoning_effort}",
        f"BASH_DEFAULT_TIMEOUT_MS={GATE_BASH_DEFAULT_TIMEOUT_S * 1000}",
        f"BASH_MAX_TIMEOUT_MS={GATE_BASH_MAX_TIMEOUT_S * 1000}",
        f"{DISABLE_REFUSAL_FALLBACK_ENV}=1",
        CLAUDE_COMPACTION_SETTING,
        cli_bin,
        "--print",
        "--input-format",
        "text",
        "--model",
        execution_config.model,
        "--output-format",
        "stream-json",
        "--verbose",
        "--append-system-prompt",
        system_prompt,
        "--tools",
        tools,
        "--allowedTools",
        preapproved_tools,
        "--permission-mode",
        execution_config.sandbox,
        "--max-turns",
        CLAUDE_MAX_TURNS,
        "--no-session-persistence",
        "--max-budget-usd",
        CLAUDE_MAX_BUDGET_USD,
    ]
    assert prepared.output_contract is not None
    command.extend(["--json-schema", prepared.output_contract.schema_json])
    append_log(paths.log, f"ClaudeCmd: {shlex.join(command)}")
    config = MonitorConfig(
        hard_timeout_s=args.timeout_seconds,
        inactivity_timeout_s=args.inactivity_timeout_seconds,
        poll_s=args.poll_seconds,
        term_grace_s=args.term_grace_seconds,
    )

    def verify_before_spawn() -> None:
        verify_optional_reports(paths, prepared)
        note_spawn()

    monitor = note_monitor(
        run_monitored(
            command,
            paths.raw_out,
            config,
            stdin_source=paths.prompt,
            activity_filter=_claude_meaningful_activity,
            before_spawn=verify_before_spawn,
        )
    )
    stream = read_native_stream(paths.raw_out)
    # The audit always finishes. A diagnostic it could not write is a fault
    # after the read: with access it cannot hide the verdict, and without
    # access it still fails the run.
    reached, ambiguous, fault = _reaches_reviews(paths, stream.visible_events)
    if fault is not None and stream.fault is None:
        stream = replace(stream, fault=fault)
    return audited_result(
        paths,
        monitor,
        stream,
        lambda _: reached,
        lambda access: _claude_result(
            paths, prepared, monitor, stream, access, ambiguous
        ),
    )


def _claude_result(
    paths: GatePaths,
    prepared: PreparedGateRun,
    monitor: MonitorResult,
    stream: NativeStream,
    access: bool,
    ambiguous: bool,
) -> ExecutionResult:
    """Classify a returned provider run from the stream already read and
    its access verdict. A stream whose results cannot be attributed to their
    calls (``ambiguous``) proves no access, and no response from it counts."""
    failure_reason: FailureReason | None
    response_warning = None
    response_channel = "claude.structured_output"
    # Neither a response after unauthorized access nor one from a stream that
    # cannot be audited is ever kept.
    withheld = access or ambiguous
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

    try:
        events = stream.parse().events
    except (ValueError, UnicodeError) as error:
        note(append_log, paths.log, f"NativeStreamError: {error}")
        events = []
        failure_reason = classify_claude(
            monitor, paths.raw_out, events, content=stream.text
        ) or (
            FailureReason.TRUNCATED_OUTPUT
            if isinstance(error, TruncatedReviewError)
            else FailureReason.INVALID_OUTPUT_STRUCTURE
        )
    else:
        failure_reason = classify_claude(
            monitor, paths.raw_out, events, content=stream.text
        )
        note(_log_model_change, paths, events)
        terminals = [event for event in events if event.get("type") == "result"]
        if failure_reason is None:
            if (
                len(terminals) != 1
                or terminals[0].get("subtype") != "success"
                or terminals[0].get("is_error") is not False
            ):
                failure_reason = FailureReason.EXECUTION_FAILURE
            elif not isinstance(terminals[0].get("structured_output"), dict):
                if prepared.assignment_id is None:
                    failure_reason = FailureReason.INVALID_OUTPUT_STRUCTURE
                elif not withheld:
                    response_warning = (
                        "completed provider response has no native object"
                    )
                    response_channel = "claude.result-event"
                    # The exact event stream remains the authority; do not replace
                    # a missing structured channel with unrelated assistant prose.
            else:
                try:
                    raw = canonical_json(
                        terminals[0]["structured_output"], newline=True
                    )
                except (ValueError, TypeError, RecursionError) as error:
                    failure_reason = FailureReason.INVALID_OUTPUT_STRUCTURE
                    note(append_log, paths.log, f"NativeContentError: {error}")
                else:
                    if len(raw) > MAX_REVIEW_BYTES:
                        failure_reason = FailureReason.INVALID_OUTPUT_STRUCTURE
                        note(
                            append_log,
                            paths.log,
                            "NativeContentError: review content exceeds byte limit",
                        )
                    elif not withheld:
                        paths.last_message.write_bytes(raw)
    context = claude_context(events)
    note(log_context, paths, context)
    # The `reviews/` rule outranks an unattributable stream, which outranks
    # the lane's own classification. Each stays a cause, so none permits a
    # retry. The content checks above still ran.
    causes = tuple(
        dict.fromkeys(
            cause
            for cause in (
                FailureReason.OUT_OF_SCOPE_ACCESS if access else None,
                FailureReason.INVALID_OUTPUT_STRUCTURE if ambiguous else None,
                failure_reason,
                FailureReason.EXECUTION_FAILURE if unlogged else None,
            )
            if cause is not None
        )
    )
    failure_reason = causes[0] if causes else None
    other_failures = causes[1:]
    return ExecutionResult(
        monitor=monitor,
        cli_exit=monitor.exit_code,
        failure_reason=failure_reason,
        raw_out_path=paths.raw_out,
        msg_out_path=paths.last_message,
        filtered_jsonl_path=None,
        codex_diagnostics=None,
        json_message_path=None,
        response_warning=response_warning,
        response_channel=response_channel,
        context=context,
        other_failures=other_failures,
    )


def claude_context(events: list[dict[str, Any]]) -> ContextInfo:
    """The context-window facts of one Claude stream: each
    ``compact_boundary`` event, and the largest context any assistant event's
    usage or any compaction reports."""
    compactions: list[CompactionEvent] = []
    sizes: list[int] = []
    for position, event in enumerate(events):
        if event.get("type") == "system" and event.get("subtype") == "compact_boundary":
            metadata = event.get("compact_metadata")
            facts = metadata if isinstance(metadata, dict) else {}
            trigger = facts.get("trigger")
            compaction = CompactionEvent(
                position=position,
                trigger=trigger if isinstance(trigger, str) else None,
                pre_tokens=token_count(facts.get("pre_tokens")),
                post_tokens=token_count(facts.get("post_tokens")),
            )
            compactions.append(compaction)
            size = compaction.pre_tokens
        elif event.get("type") == "assistant":
            message = event.get("message")
            usage = message.get("usage") if isinstance(message, dict) else None
            size = prompt_tokens(usage, _CLAUDE_PROMPT_FIELDS)
        else:
            continue
        if size is not None:
            sizes.append(size)
    return ContextInfo(
        compaction_setting=CLAUDE_COMPACTION_SETTING,
        observable=True,
        compactions=tuple(compactions),
        peak_context_tokens=max(sizes) if sizes else None,
    )


# How a call's shown output is read: its semantic key, any command, and the
# directory it starts in. None for a call whose results are never paths.
type _Source = tuple[tuple[object, ...], str | None, Path | None] | None


class _Claim:
    """The results under one tool-use ID since a call took it, and the names
    of the calls awaiting them. A call that reuses the ID before each earlier
    one has a result joins it, and then no result can be attributed. Such
    calls record how their results would be read, in ``sources``."""

    def __init__(self, name: str, received: list[str | None]) -> None:
        self.names = [name]
        self.received = received
        self.sources: list[_Source] = []


def _reaches_reviews(
    paths: GatePaths, events: list[dict[str, Any]]
) -> tuple[bool, bool, OSError | None]:
    """Whether any tool call named or showed a path under the feature's
    ``reviews/`` outside this run's temp directory, whether any results
    could not be attributed to their calls, and the first failure to write a
    warning to the gate log. Such a failure never ends the audit early, so
    the verdict it supports survives for the caller to classify.

    File tools resolve against Claude's process directory, this process's
    working directory. The ``Bash`` tool keeps its directory between calls,
    so each call starts where the previous one's parseable ``cd`` left it.

    Every call is checked on its own, in stream order, so no later call can
    replace an earlier one, even under the same ID. Each result, in an
    unrecognized shape or not, belongs to the latest call with its ID before
    it in the stream, or to the first such call when it precedes them all.
    A call keeps every result it receives, so each shown entry is inspected.
    A result that no call with its ID claims is logged, never attributed.
    When a call reuses an ID while an earlier call with it still awaits a
    result, their results are ambiguous and attributed to none of them,
    while each call's named paths still are checked. Only when every such
    call would read its output the same way, the same search from the same
    directory, are their results inspected together, once.
    """
    faults: list[OSError] = []

    def warn(message: str) -> None:
        try:
            append_log(paths.log, message)
        except OSError as error:
            faults.append(error)

    calls: list[tuple[str, dict[str, Any], _Claim]] = []
    # Each ID's latest claim, and the results that arrived before any call
    # with their ID, which the first such call takes.
    latest: dict[str, _Claim] = {}
    unclaimed: dict[str, list[str | None]] = {}
    overlaps: list[_Claim] = []
    for event in events:
        message = event.get("message")
        content = message.get("content") if isinstance(message, dict) else None
        for block in content if isinstance(content, list) else ():
            if not isinstance(block, dict):
                continue
            if event.get("type") == "assistant" and block.get("type") == "tool_use":
                inputs = block.get("input")
                name = str(block.get("name"))
                call_id = str(block.get("id"))
                claim = latest.get(call_id)
                if claim is not None and len(claim.received) < len(claim.names):
                    if len(claim.names) == 1:
                        overlaps.append(claim)
                    claim.names.append(name)
                else:
                    claim = latest[call_id] = _Claim(name, unclaimed.pop(call_id, []))
                calls.append((name, inputs if isinstance(inputs, dict) else {}, claim))
            elif event.get("type") == "user" and block.get("type") == "tool_result":
                call_id = str(block.get("tool_use_id"))
                text = _result_text(block.get("content"))
                if call_id in latest:
                    latest[call_id].received.append(text)
                else:
                    unclaimed.setdefault(call_id, []).append(text)
    process_dir = Path.cwd()
    shell_dir: Path | None = process_dir
    reached = False
    for name, inputs, claim in calls:
        grouped = len(claim.names) > 1
        received = [] if grouped else claim.received
        shown = [text for text in received if text is not None]
        output = "\n".join(shown) if shown else None
        if (
            name in CLAUDE_INSPECTED_RESULTS
            and len(claim.names) == 1
            and (not received or len(shown) < len(received))
        ):
            warn(unrecognized_warning("claude", name))
        if name == "Bash":
            command = inputs.get("command")
            text = command if isinstance(command, str) else None
            if grouped:
                claim.sources.append(
                    None
                    if text is None
                    else (("Bash", *simple_commands(text, shell_dir)), text, shell_dir)
                )
            verdict = reviews_access(
                reviews_dir=paths.output.parent,
                temp_dir=paths.temp_dir,
                cwd=shell_dir,
                command=text,
                output=output,
            )
            shell_dir = verdict.directory
        else:
            if grouped:
                # File tools list entries from the process directory alone.
                claim.sources.append(
                    (("entries",), None, process_dir)
                    if name in CLAUDE_INSPECTED_RESULTS
                    else None
                )
            named = [
                inputs[key]
                for key in CLAUDE_PATH_PARAMETERS
                if isinstance(inputs.get(key), str)
            ]
            pattern = inputs.get("pattern")
            if name == "Glob" and isinstance(pattern, str):
                named.append(str(Path(named[0] if named else process_dir) / pattern))
            listed = name in CLAUDE_INSPECTED_RESULTS and output is not None
            verdict = reviews_access(
                reviews_dir=paths.output.parent,
                temp_dir=paths.temp_dir,
                cwd=process_dir,
                paths=named,
                entries=output.splitlines() if listed and output else (),
            )
        if verdict.ambiguous:
            warn(ambiguous_warning("claude", name))
        if verdict.named or verdict.observed:
            how = "named" if verdict.named else "showed"
            warn(
                f"ReviewScope: out-of-scope access on the claude lane: a {name} "
                f"call {how} a path under reviews/ outside the run temp directory",
            )
            reached = True
    for claim in overlaps:
        names = ", ".join(claim.names)
        first = claim.sources[0]
        if first is None or any(
            source is None or source[0] != first[0] for source in claim.sources
        ):
            warn(
                "ReviewScope: ambiguous results on the claude lane: "
                f"{len(claim.names)} calls ({names}) shared one tool_use ID "
                "while an earlier one still awaited a result, so none of their "
                "results was inspected or attributed",
            )
            continue
        warn(
            "ReviewScope: ambiguous results on the claude lane: "
            f"{len(claim.names)} equivalent calls ({names}) shared one tool_use "
            "ID while an earlier one still awaited a result, so their results "
            "were inspected together and attributed to none of them",
        )
        shown = [text for text in claim.received if text is not None]
        if not shown:
            continue
        _, command, cwd = first
        output = "\n".join(shown)
        verdict = reviews_access(
            reviews_dir=paths.output.parent,
            temp_dir=paths.temp_dir,
            cwd=cwd,
            command=command,
            output=output if command is not None else None,
            entries=output.splitlines() if command is None else (),
        )
        if verdict.observed:
            warn(
                "ReviewScope: out-of-scope access on the claude lane: equivalent "
                f"calls ({names}) showed a path under reviews/ outside the run "
                "temp directory",
            )
            reached = True
    for received in unclaimed.values():
        for _ in received:
            warn(
                "ReviewScope: a tool_result on the claude lane answers no "
                "tool_use call; its shown entries were not inspected",
            )
    return reached, bool(overlaps), faults[0] if faults else None


def _result_text(content: object) -> str | None:
    """A ``tool_result`` block's text: a string, or a list of text blocks.
    Any other shape is unrecognized (None)."""
    if isinstance(content, str):
        return content
    if isinstance(content, list) and all(
        isinstance(part, dict)
        and part.get("type") == "text"
        and isinstance(part.get("text"), str)
        for part in content
    ):
        return "\n".join(part["text"] for part in content)
    return None


def _log_model_change(paths: GatePaths, events: list[dict[str, Any]]) -> None:
    """Name the refusal or model switch in the gate log, for the failure guide."""
    for kind, event in (
        ("ModelSubstituted", model_substitution(events)),
        ("ModelRefusal", model_refusal(events)),
    ):
        if event is None:
            continue
        message = event.get("message")
        detail = {
            key: event.get(key)
            for key in (
                "subtype",
                "original_model",
                "fallback_model",
                "api_refusal_category",
            )
            if event.get(key) is not None
        }
        if isinstance(message, dict) and message.get("model"):
            detail["model"] = message["model"]
        append_log(paths.log, f"{kind}: {json.dumps(detail, sort_keys=True)}")


def _claude_meaningful_activity(
    raw_out: Path,
    start_offset: int,
    end_offset: int,
) -> bool:
    if end_offset <= start_offset:
        return False
    with raw_out.open("rb") as handle:
        handle.seek(start_offset)
        chunk = handle.read(min(end_offset - start_offset, MAX_EVENT_BYTES))
    text = chunk.decode("utf-8", errors="ignore")
    saw_retry_only = False
    for line in text.splitlines():
        if not line.startswith("{"):
            return True
        try:
            parsed = json.loads(line)
        except json.JSONDecodeError:
            return True
        if (
            isinstance(parsed, dict)
            and parsed.get("type") == "system"
            and parsed.get("subtype") == "api_retry"
        ):
            saw_retry_only = True
            continue
        return True
    return not saw_retry_only


def _diagnostic_prefix(path: Path) -> str:
    if not path.exists():
        return ""
    with path.open("rb") as stream:
        return stream.read(MAX_STREAM_BYTES).decode("utf-8", errors="replace")
