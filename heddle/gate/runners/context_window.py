"""Context-window facts every lane records: token counts read from a lane's
stream and the gate-log lines that show them. Nothing here judges a run."""

from __future__ import annotations

from collections.abc import Iterable, Mapping

from heddle.gate.io import GatePaths, append_log
from heddle.gate.types import ContextInfo

# The setting recorded where Heddle sets no compaction threshold, so the CLI
# and its own configuration decide.
CLI_DEFAULT = "cli-default"


def token_count(value: object) -> int | None:
    """A token count as a lane reports it: a non-negative integer, or None."""
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return None
    return value


def prompt_tokens(usage: object, keys: Iterable[str]) -> int | None:
    """The prompt size one usage block reports: the sum of the counts it
    carries under ``keys``, or None when it carries none of them."""
    if not isinstance(usage, Mapping):
        return None
    counts = [
        count for key in keys if (count := token_count(usage.get(key))) is not None
    ]
    return sum(counts) if counts else None


def log_context(paths: GatePaths, context: ContextInfo) -> None:
    """One ``ContextWindow`` line for the launch, then one ``Compaction`` line
    for each compaction its stream reported."""
    compactions = (
        str(len(context.compactions)) if context.observable else "unobservable"
    )
    append_log(
        paths.log,
        f"ContextWindow: setting {context.compaction_setting}; "
        f"compactions {compactions}; "
        f"peak context {_tokens(context.peak_context_tokens)}",
    )
    for event in context.compactions:
        append_log(
            paths.log,
            f"Compaction: position {event.position}; "
            f"trigger {event.trigger or 'unreported'}; "
            f"context {_tokens(event.pre_tokens)} -> {_tokens(event.post_tokens)}",
        )


def _tokens(count: int | None) -> str:
    return "unreported" if count is None else f"{count} tokens"
