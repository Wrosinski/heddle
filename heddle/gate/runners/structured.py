"""Bounded, strict event capture shared by the two native review adapters."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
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
    """

    name: str
    raw: bytes

    def parse(self) -> JsonlParseResult:
        """Every event, strictly. An oversize stream, a malformed line or a
        cut record fails, so no such output is ever accepted."""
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

    def complete_events(self) -> list[dict[str, Any]]:
        """The complete events visible within the limit, for the access audit
        only: nothing read this way is ever credited."""
        return complete_events(self.raw)

    @cached_property
    def text(self) -> str:
        """The stream within the limit as text, for diagnostic patterns."""
        return self.raw[:MAX_STREAM_BYTES].decode("utf-8", errors="replace")


def read_native_stream(path: Path) -> NativeStream:
    """Read a provider's captured stream once, bounded. A missing stream is
    empty. A read failure is raised, since no stream is then available."""
    if not path.exists():
        return NativeStream(path.name, b"")
    with path.open("rb") as handle:
        return NativeStream(path.name, handle.read(MAX_STREAM_BYTES + 1))


def monitor_failure(monitor: MonitorResult) -> FailureReason | None:
    """The failure the provider's own ending shows, without its stream."""
    if monitor.termination is Termination.TIMEOUT:
        return FailureReason.TIMEOUT
    if monitor.termination is Termination.INACTIVITY:
        return FailureReason.INACTIVITY_TIMEOUT
    if monitor.exit_code != 0:
        return FailureReason.NONZERO_EXIT
    return None


def audited_failure(
    paths: GatePaths,
    monitor: MonitorResult,
    stream: NativeStream,
    error: Exception,
    reaches: Callable[[list[dict[str, Any]]], bool],
) -> ExecutionResult | None:
    """Audit the stream already read when a later check, read or derived
    artifact failed after the provider returned.

    Access to ``reviews/`` stays the primary cause. The provider's own ending
    and this failure follow it, and the gate log keeps the failure's message.
    Without access the caller raises the failure as before.
    """
    if not reaches(stream.complete_events()):
        return None
    append_log(paths.log, f"PostRunError: {type(error).__name__}: {error}")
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
