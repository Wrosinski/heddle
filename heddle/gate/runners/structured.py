"""Bounded, strict event capture shared by the two native review adapters."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass, replace
from functools import cached_property
from pathlib import Path
from typing import Any

from heddle.gate.io import GatePaths, append_log
from heddle.gate.results import (
    MAX_EVENT_BYTES,
    MAX_STREAM_BYTES,
    complete_events,
    strict_json,
)
from heddle.gate.types import ExecutionResult, FailureReason, JsonlParseResult
from heddle.io.process import MonitorResult, Termination


@dataclass(frozen=True)
class NativeStream:
    """One bounded read of a provider's captured stream.

    It holds at most one byte past the stream limit, so an oversize stream is
    known without reading the rest. Every later use reads these bytes, never
    the file again, so a later read failure cannot hide what the stream showed.
    ``fault`` is a failure after the bytes were read, such as closing the file.
    """

    name: str
    raw: bytes
    fault: OSError | None = None

    def parse(self) -> JsonlParseResult:
        """Every event, strictly. An oversize stream, a malformed line or a
        cut record fails, so no such output is ever accepted."""
        parsed = self._strict
        if isinstance(parsed, ValueError):
            raise parsed
        return parsed

    @cached_property
    def _strict(self) -> JsonlParseResult | ValueError:
        try:
            return self._parse()
        except ValueError as error:
            return error

    def _parse(self) -> JsonlParseResult:
        if len(self.raw) > MAX_STREAM_BYTES:
            raise ValueError(
                f"review input exceeds the {MAX_STREAM_BYTES}-byte size limit: "
                f"{self.name}"
            )
        events = []
        offsets = []
        diagnostics = []
        lines = self.raw.splitlines(keepends=True)
        offset = 0
        non_json = 0
        for line in lines:
            offset += len(line)
            if len(line) > MAX_EVENT_BYTES:
                raise ValueError(
                    f"provider event exceeds the {MAX_EVENT_BYTES}-byte size limit"
                )
            text = line.decode("utf-8").strip()
            if text.startswith("{"):
                events.append(strict_json(line, maximum=MAX_EVENT_BYTES))
                offsets.append(offset)
            elif text:
                # Providers merge diagnostic stderr into the captured stream.
                # These lines remain diagnostics; they cannot supply completion.
                diagnostics.append(text)
                non_json += 1
        return JsonlParseResult(
            events=events,
            total_lines=len(lines),
            json_lines_attempted=len(events),
            json_lines_parsed=len(events),
            parse_errors=0,
            non_json_lines=non_json,
            error_samples=[],
            diagnostic_lines=diagnostics,
            event_offsets=offsets,
        )

    @cached_property
    def visible_events(self) -> list[dict[str, Any]]:
        """Every complete event within the limit, for the access audit only:
        the strict events when the stream parses, else each complete line
        that does. Nothing read this way is ever credited."""
        parsed = self._strict
        if isinstance(parsed, ValueError):
            return complete_events(self.raw)
        return parsed.events

    @cached_property
    def text(self) -> str:
        """The stream within the limit as text, for diagnostic patterns."""
        return self.raw[:MAX_STREAM_BYTES].decode("utf-8", errors="replace")


def read_native_stream(path: Path) -> NativeStream:
    """Read a provider's captured stream once, bounded. A missing stream is
    empty. A failure before the bytes are read is raised, since no stream is
    then available. One after, such as closing the file, travels with them."""
    if not path.exists():
        return NativeStream(path.name, b"")
    raw = b""
    read = False
    try:
        with path.open("rb") as handle:
            raw = handle.read(MAX_STREAM_BYTES + 1)
            read = True
    except OSError as error:
        if not read:
            raise
        return NativeStream(path.name, raw, fault=error)
    return NativeStream(path.name, raw)


def monitor_failure(monitor: MonitorResult) -> FailureReason | None:
    """The failure the provider's own ending shows, without its stream."""
    if monitor.termination is Termination.TIMEOUT:
        return FailureReason.TIMEOUT
    if monitor.termination is Termination.INACTIVITY:
        return FailureReason.INACTIVITY_TIMEOUT
    if monitor.exit_code != 0:
        return FailureReason.NONZERO_EXIT
    return None


def audited_result(
    paths: GatePaths,
    monitor: MonitorResult,
    stream: NativeStream,
    reaches: Callable[[list[dict[str, Any]]], bool],
    classify: Callable[[bool], ExecutionResult],
) -> ExecutionResult:
    """Audit access once, before anything that can fail, then classify.

    Access to ``reviews/`` is checked in every complete event the bounded
    stream shows, so no fault after the read, malformed field, later read or
    derived artifact can hide it. ``classify`` receives the verdict. When it
    or the stream fails after access, access stays the primary cause, the
    provider's own ending and this failure follow it, and the gate log keeps
    the failure's message if it can be written. Without access the failure
    is raised unchanged.

    A stream that failed after its bytes were read, with access, is still
    classified from those bytes, which access keeps from counting, so the
    provider's own findings stay causes beside the fault.
    """
    access = reaches(stream.visible_events)
    fault = stream.fault
    try:
        if fault is not None:
            if not access:
                raise fault
            _note_post_run(paths, fault)
        result = classify(access)
    except Exception as error:
        if not access:
            raise
        _note_post_run(paths, error)
    else:
        if fault is None:
            return result
        causes = dict.fromkeys(
            cause
            for cause in (
                FailureReason.OUT_OF_SCOPE_ACCESS,
                result.failure_reason,
                *result.other_failures,
                FailureReason.EXECUTION_FAILURE,
            )
            if cause is not None
        )
        return replace(
            result,
            failure_reason=FailureReason.OUT_OF_SCOPE_ACCESS,
            other_failures=tuple(causes)[1:],
            response_warning=None,
        )
    ended = monitor_failure(monitor)
    return ExecutionResult(
        monitor=monitor,
        cli_exit=monitor.exit_code,
        failure_reason=FailureReason.OUT_OF_SCOPE_ACCESS,
        raw_out_path=paths.raw_out,
        msg_out_path=paths.last_message,
        filtered_jsonl_path=None,
        codex_diagnostics=None,
        json_message_path=None,
        other_failures=(
            *(() if ended is None else (ended,)),
            FailureReason.EXECUTION_FAILURE,
        ),
    )


def _note_post_run(paths: GatePaths, error: BaseException) -> None:
    """Log a failure that follows established access. The result already
    records it as ``EXECUTION_FAILURE``, so a gate log that cannot take the
    line, even persistently, never costs the access verdict."""
    with suppress(OSError):
        append_log(paths.log, f"PostRunError: {type(error).__name__}: {error}")
