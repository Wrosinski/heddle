"""Bounded, strict event capture shared by the two native review adapters,
and AC-7's one cause order with its gate-log rule for every lane."""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from contextlib import contextmanager, suppress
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


def ordered_causes(
    *,
    access: bool,
    unattributed: FailureReason | None = None,
    classified: Iterable[FailureReason | None] = (),
    noted: Iterable[FailureReason | None] = (),
    lost_log: OSError | None = None,
) -> tuple[FailureReason | None, tuple[FailureReason, ...]]:
    """AC-7's one cause order, from each lane's candidate causes as data.

    Forbidden access comes first, then a stream whose results cannot be
    attributed, then the lane's own classification in its order, then any
    failure noted after the run. Each detected cause is kept once, so none
    permits a retry. A gate-log write that failed after access
    (``lost_log``) is an execution failure and never hides access; without
    access it is raised. Return the primary cause, or None, and the others.
    """
    if lost_log is not None and not access:
        raise lost_log
    causes = tuple(
        dict.fromkeys(
            cause
            for cause in (
                FailureReason.OUT_OF_SCOPE_ACCESS if access else None,
                unattributed,
                *classified,
                *noted,
                FailureReason.EXECUTION_FAILURE if lost_log is not None else None,
            )
            if cause is not None
        )
    )
    return (causes[0] if causes else None), causes[1:]


class RunLog:
    """A run's diagnostic gate-log writes under AC-7's rule. Until
    ``access`` is set, a write the log cannot take is raised. Once the run
    established out-of-scope access, it is kept as ``lost`` for
    ``ordered_causes`` and noted as a post-run error where the log allows."""

    def __init__(self, paths: GatePaths, *, access: bool = False) -> None:
        self.paths = paths
        self.access = access
        self.lost: OSError | None = None

    @contextmanager
    def kept(self) -> Iterator[None]:
        """Run one diagnostic write, or several, under the rule."""
        try:
            yield
        except OSError as error:
            if not self.access:
                raise
            if self.lost is None:
                self.lost = error
            _note_post_run(self.paths, error)


def with_lost_log(result: ExecutionResult, error: OSError) -> ExecutionResult:
    """``result`` after a gate-log write that followed it failed: one more
    execution failure when it established access, else ``error`` raised."""
    failure, others = ordered_causes(
        access=result.failure_reason is FailureReason.OUT_OF_SCOPE_ACCESS,
        classified=(result.failure_reason, *result.other_failures),
        lost_log=error,
    )
    return replace(result, failure_reason=failure, other_failures=others)


def note_stream_fault(paths: GatePaths, fault: OSError | None, *, access: bool) -> None:
    """A stream that failed after its bytes were read: without access the
    fault is raised, before any classification; with access the gate log
    keeps its message if it can, and classification still runs."""
    if fault is None:
        return
    if not access:
        raise fault
    _note_post_run(paths, fault)


def audited_result(
    paths: GatePaths,
    monitor: MonitorResult,
    outcome: ExecutionResult | Exception,
    *,
    access: bool,
    fault: OSError | None,
) -> ExecutionResult:
    """A native lane's result from its audit's access verdict, its
    classification ``outcome`` (a result, or the exception classification
    raised) and the stream ``fault``, all as data.

    Access to ``reviews/`` is checked in every complete event the bounded
    stream shows, before anything that can fail, so no fault after the read,
    malformed field, later read or derived artifact can hide it. When
    classification or the stream fails after access, access stays the
    primary cause, the provider's own ending and this failure follow it, and
    the gate log keeps the failure's message if it can be written. Without
    access the failure is raised unchanged.

    A stream that failed after its bytes were read, with access, is still
    classified from those bytes, which access keeps from counting, so the
    provider's own findings stay causes beside the fault.
    """
    if isinstance(outcome, Exception):
        if not access:
            raise outcome
        _note_post_run(paths, outcome)
        failure, others = ordered_causes(
            access=True,
            classified=(monitor_failure(monitor),),
            noted=(FailureReason.EXECUTION_FAILURE,),
        )
        return ExecutionResult(
            monitor=monitor,
            cli_exit=monitor.exit_code,
            failure_reason=failure,
            raw_out_path=paths.raw_out,
            msg_out_path=paths.last_message,
            filtered_jsonl_path=None,
            codex_diagnostics=None,
            json_message_path=None,
            other_failures=others,
        )
    if fault is None:
        return outcome
    failure, others = ordered_causes(
        access=access,
        classified=(outcome.failure_reason, *outcome.other_failures),
        noted=(FailureReason.EXECUTION_FAILURE,),
    )
    return replace(
        outcome,
        failure_reason=failure,
        other_failures=others,
        response_warning=None,
    )


def _note_post_run(paths: GatePaths, error: BaseException) -> None:
    """Log a failure that follows established access. The result already
    records it as ``EXECUTION_FAILURE``, so a gate log that cannot take the
    line, even persistently, never costs the access verdict."""
    with suppress(OSError):
        append_log(paths.log, f"PostRunError: {type(error).__name__}: {error}")
