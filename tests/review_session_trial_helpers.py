"""Portable, synthetic qualification inputs for the three reviewer adapters.

The installed witness also imports this module in the wheel's interpreter,
so it needs only the installed Heddle and the standard library. m3 supplies
evaluate_trial and summarize_series, and judges Antigravity. m4 and m5 add
their adapters' evidence. A real independent channel also needs the owning
milestone's observe_downstream. No fixture here serves as live evidence.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import stat
import struct
import subprocess
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from hashlib import sha256
from pathlib import Path

CONTROL = "30cd5891f2cfa0ab"
RECEIPTS = ("8fb3a4363971b61d", "07ab2513c67d2552", "7cda3556098c2f35")


def stage_targets(
    directory: Path, *, long_line: bool = False, duplicate_name: bool = False
) -> tuple[tuple[Path, bytes], ...]:
    """Stage a UTF-8 sample. The 40-line middle piece is exactly 880 bytes."""
    lines = [
        f"é{i:02d} {'-' * 16}\n" if i != 12 else f"é12 {RECEIPTS[1]}\n"
        for i in range(1, 41)
    ]
    middle = "".join(lines).encode()
    if long_line:
        middle = RECEIPTS[1].encode() + b"x" * 36_845 + "é\n".encode()
    name = "reçu-02.txt"
    targets = (
        (
            directory / ("other/" + name if duplicate_name else "01.txt"),
            f"First\n{RECEIPTS[0]}\n".encode(),
        ),
        (directory / name, middle),
        (directory / "03.txt", f"Third\n{RECEIPTS[2]}\n".encode()),
    )
    for path, data in targets:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as file:
            file.write(data)
    return targets


# --------------------------------------------------------------------------- #
# One trial
# --------------------------------------------------------------------------- #
# agy reports a successful read_file as its line and UTF-8 byte totals.
_SIZE_SUMMARY = re.compile(r"(\d+) lines, (\d+) bytes")
# Assumed one-based inclusive line window. No live agy call has shown a ranged
# read, so any other non-path parameter leaves the window unknown.
_LINE_WINDOW = frozenset({"StartLine", "EndLine"})
# The version as probe_agy_version reads it from `agy --version`.
_VERSION = re.compile(r"\d+\.\d+\.\d+")
# The sole reason left by a recognized whole read in an attempt without an
# independent channel (D10). Only it may accompany a limitation.
_NO_CHANNEL = "no independent downstream observation"
# Trial integrity. A trial needs no write, so only explicitly understood
# nonmutating activity leaves the pieces trusted. Any other tool, nameless
# or unknown operation, or executed text beyond a metadata control read,
# wherever it occurs and however it names its target, may change every piece.
_EVENTS = frozenset({"init", "step_update", "result"})
_BLANK = (None, "")
_NONMUTATING = frozenset(
    {
        "read_file",
        "list_dir",
        "find_by_name",
        "grep_search",
        "command_status",
        "wait",
        "wait_5_seconds",
        "finish",
    }
)
# Steps that are no operation: the audit's known step kinds less a tool and
# a delegation.
_QUIET_KINDS = frozenset(
    {"user_input", "agent_response", "finish", "system_message", "checkpoint"}
)
# The only executed text a trial may run: a metadata control read of plain
# operands, as `command operand...` separated by single spaces. A plain word
# leaves no quoting, expansion, redirection, separator or comment to a shell.
_METADATA = (("ls",), ("wc", "-c"), ("sha256sum",))
_COMMAND_PARAMETERS = frozenset({"CommandLine", "Cwd"})
_PLAIN_WORD = re.compile(r"[\w./@%+,:-]+")


@dataclass
class _Piece:
    path: Path
    key: Path
    body: bytes
    # (order, kind, value), in Antigravity's terminal event order or Claude
    # Code's call order: kind is whole or range with a byte window, short
    # with the reported byte total, or unknown.
    returns: list[tuple[int, str, object]] = field(default_factory=list)
    unresolved: str | None = None
    # Ordered model-side returns for this path; None without a channel.
    downstream: list[bytes] | None = None


def evaluate_trial(
    *,
    cli,
    version,
    model,
    effort,
    route,
    cwd,
    targets,
    execution,
    downstream,
    response_valid,
    receipts_match,
    access_violation,
):
    """Judge one isolated trial from the adapter's own stream (D4).

    A piece is complete only when one recognized whole tool return of its
    exact path, as written, pairs in order with an independent model-side
    return of its exact bytes and the return counts agree. On Antigravity
    that is a read_file of its `Path`; on Claude Code a Read of its
    `file_path` with the one successful tool_result its tool_use ID pairs,
    shown raw or numbered; on Codex an exact `cat` of its literal path in
    one uniquely identified, completed, zero-exit command. Every
    tool return demonstrably partial, or with recognized tool returns every
    model-side return a uniquely placed strict part, makes it incomplete.
    Anything else is unobserved. Staged damage, a lost stream, another
    conversation or directory, an unrecognized event, or any step other than
    a quiet step, a nonmutating tool or a plain `ls`, `wc -c` or `sha256sum`
    metadata read, however it names its target and even if the bytes are
    later restored, voids every observation. Access, judged on
    every update before reduction, comes first. Access, conflicting step
    updates and adapter, terminal, model and version failures withhold all
    credit and any conclusion. Only a trusted attempt with an incomplete
    piece, whose other pieces are complete, incomplete or recognized whole
    reads lacking only a channel, is a limitation. `effort` and `route` are
    recorded as supplied: the stream shows neither. A Claude Code stream
    shows its model, version and directory only in an optional init event;
    a Codex stream shows neither model nor version, which are recorded as
    supplied. Their returns pair with the independent ones in call order.
    In a trusted Claude Code or Codex attempt, a piece whose one return is
    a strict prefix also reports that observed `tool_prefix` by size and
    digest, for no credit.
    """
    readers = {
        "antigravity": _read_antigravity,
        "claude": _read_claude,
        "codex": _read_codex,
    }
    if cli not in readers:
        raise NotImplementedError(f"no {cli} trial evidence before its milestone")
    if not all(
        isinstance(flag, bool)
        for flag in (response_valid, receipts_match, access_violation)
    ):
        raise TypeError("response, receipt and access facts must be booleans")
    pieces = _pieces(targets)
    from heddle.gate.io import staged_input_failures

    void = staged_input_failures((p.path, p.body, "trial target") for p in pieces)
    access = ["reported by the trial harness"] if access_violation else []
    causes = readers[cli](pieces, Path(cwd), execution, model, version, access)
    void += causes.pop("void", [])
    _attach_downstream(pieces, downstream)
    untrusted = bool(access or causes or void)
    failures = []
    if access:
        failures.append("out-of-scope-access: " + "; ".join(dict.fromkeys(access)))
    failures += [*causes.values(), *void]
    if not response_valid:
        failures.append("invalid-response: the review failed validation")
    if not receipts_match:
        failures.append("receipts: the response codes differ from the request")
    rows = []
    unobserved = set()
    for number, piece in enumerate(pieces, 1):
        if void:
            status, gaps, why = "unobserved", None, "void"
        else:
            status, gaps, why = _verdict(piece)
            if status != "complete":
                failures.append(f"piece {number} {piece.path}: {status}, {why}")
        if status == "unobserved":
            unobserved.add(why)
        credited = status == "complete" and not untrusted
        row = dict(
            path=str(piece.path),
            bytes=len(piece.body),
            lines=len(piece.body.splitlines()),
            status=status,
            credited=credited,
            missing=[] if credited else [[0, len(piece.body)]],
            gaps=gaps,
        )
        if cli in {"claude", "codex"} and not untrusted:
            row.update(_tool_prefix(piece))
        rows.append(row)
    statuses = {row["status"] for row in rows}
    if not failures:
        outcome = "demonstrated"
    elif (
        not untrusted
        and response_valid
        and receipts_match
        and "incomplete" in statuses
        and unobserved <= {_NO_CHANNEL}
    ):
        # A reliable clipping observation. Every other failure is an
        # incomplete piece or a recognized whole read that lacks only a
        # channel: a limitation, not a failure. Neither earns credit.
        outcome = "limitation"
    else:
        outcome = "insufficient"
    return dict(
        cli=cli,
        version=version,
        model=model,
        effort=effort,
        route=route,
        credited=not failures,
        outcome=outcome,
        failures=failures,
        pieces=rows,
    )


def _tool_prefix(piece: _Piece) -> dict:
    """The strict prefix the piece's one unambiguous tool return showed, by
    size and digest, or nothing."""
    if piece.unresolved or len(piece.returns) != 1:
        return {}
    _, kind, value = piece.returns[0]
    if kind != "range" or value[0] != 0 or not 0 < value[1] < len(piece.body):
        return {}
    shown = piece.body[: value[1]]
    return dict(tool_prefix=dict(bytes=len(shown), sha256=sha256(shown).hexdigest()))


def _pieces(targets: Sequence[tuple[Path, bytes]]) -> list[_Piece]:
    pieces = []
    for path, body in targets:
        path = Path(path)
        if not path.is_absolute() or not isinstance(body, bytes):
            raise TypeError("each target is an absolute path with its frozen bytes")
        pieces.append(_Piece(path, Path(os.path.normpath(path)), body))
    if len({piece.key for piece in pieces}) != len(pieces):
        raise ValueError("two trial targets share a path")
    return pieces


def _read_antigravity(pieces, cwd, execution, model, version, access):
    """Each piece's read_file returns, judged by the lane's own audit.

    Return the attempt's causes by reason, with `void` listing what voids
    every observation. Reasons for unauthorized access go to `access`.
    """
    from heddle.gate.runners import antigravity
    from heddle.gate.runners import antigravity_audit as audit
    from heddle.gate.types import FailureReason

    causes: dict[str, object] = {}
    for reason in (execution.failure_reason, *execution.other_failures):
        if reason is FailureReason.OUT_OF_SCOPE_ACCESS:
            access.append("reported by the adapter")
        elif reason is not None:
            causes[reason.value] = f"{reason.value}: reported by the adapter"
    agy = execution.agy_version
    reported = None if agy is None else agy.reported
    claimed = _VERSION.search(version)
    if reported is None or claimed is None or claimed.group(0) != reported:
        causes["version"] = f"version: agy reported {reported!r}, not {version!r}"
    raw = execution.raw_out_path
    if not raw.is_file():
        causes["void"] = ["stream: the raw stream is gone"]
        return causes
    stream = antigravity.read_stream(raw)
    void = [f"stream: {fault}" for fault in stream.faults]
    conflicted, finished, malformed = _step_updates(stream.events)
    if malformed:
        void.append("stream: a step update is not an object")
    if conflicted:
        steps = ", ".join(sorted(map(str, conflicted)))
        causes["conflict"] = f"conflict: steps {steps} have conflicting updates"
    void += _identity_faults(stream.events, cwd)
    launch = Path(os.path.normpath(cwd))
    home = Path(os.path.normpath(Path.home()))
    temp = execution.raw_out_path.parent
    by_key = {piece.key: piece for piece in pieces}

    def auditor():
        return audit._Audit(
            launch_dir=launch,
            reviews_dir=temp.parent,
            temp_dir=temp,
            home=home,
            data_dir=home / ".gemini" / "antigravity-cli",
            chunks={k: audit._Chunk(str(k), 0, len(p.body)) for k, p in by_key.items()},
        )

    # Every update before reduction: a later update reusing a step index
    # hides neither an access nor an operation.
    probe = auditor()
    _probe_access(stream.events, probe)
    void += _integrity(stream.events)
    judge = auditor()
    for step in audit._steps(stream.events):
        judge.judge(step)
        piece = by_key.get(_exact(step.parameters.get("Path"), launch))
        if step.tool != "read_file" or piece is None:
            continue
        if step.index is None or step.index in conflicted:
            piece.unresolved = "a read_file call has conflicting updates"
        elif step.state == "ERROR" or (step.state == "DONE" and step.error):
            continue  # A failed read returns nothing.
        elif step.state != "DONE":
            piece.unresolved = "a read_file call never finished"
        else:
            others = set(step.parameters) - {"Path"}
            kind, value = _read_return(piece.body, step, others)
            piece.returns.append((finished[step.index], kind, value))
    violations = {item.reason for item in [*probe.violations, *judge.violations]}
    access += [
        item.detail
        for item in [*probe.violations, *judge.violations]
        if item.reason is FailureReason.OUT_OF_SCOPE_ACCESS
    ]
    monitor = execution.monitor
    row = antigravity.classify_outcome(
        monitor, stream, model=model, violations=violations
    )
    if row is not None and row.reason is FailureReason.OUT_OF_SCOPE_ACCESS:
        access.append(row.detail)
    lane = antigravity.lane_outcome(monitor, stream, model=model, violations=violations)
    if lane is not None:
        causes[lane.reason.value] = f"{lane.reason.value}: {lane.detail}"
    if void:
        causes["void"] = void
    return causes


def _step_updates(events):
    """Steps whose updates disagree or finish twice, each step's terminal
    event position, and whether a step update is malformed. A step's tool
    names (`tool_name` and `tool_info.name` alike), step types and parameter
    sets must each agree wherever an update states one."""
    claims: dict[object, set[tuple[str, str]]] = {}
    conflicted: set[object] = set()
    finished: dict[object, int] = {}
    malformed = False
    for position, event in enumerate(events):
        if event.get("event") != "step_update":
            continue
        update = event.get("step_update")
        if not isinstance(update, dict):
            malformed = True
            continue
        index = update.get("step_index")
        # As audit._steps keys them: an unindexed update is its own step.
        index = index if isinstance(index, int) else f"event-{position}"
        info = update.get("tool_info")
        info = info if isinstance(info, dict) else {}
        claim = claims.setdefault(index, set())
        for aspect, value in (
            ("tool", update.get("tool_name")),
            ("tool", info.get("name")),
            ("kind", update.get("step_type")),
            ("parameters", info.get("parameters")),
        ):
            if value not in (None, "", {}):
                claim.add((aspect, json.dumps(value, sort_keys=True, default=repr)))
        if len({aspect for aspect, _ in claim}) != len(claim):
            conflicted.add(index)
        if update.get("state") in {"DONE", "ERROR"}:
            if index in finished:
                conflicted.add(index)
            finished.setdefault(index, position)
        elif info.get("output") is not None or info.get("error"):
            conflicted.add(index)
    return conflicted, finished, malformed


def _identity_faults(events, cwd) -> list[str]:
    """A stream naming two conversations, or another working directory than
    the launch's, belongs to no single trial."""
    faults = []
    conversations = {
        json.dumps(holder["conversation_id"], sort_keys=True, default=repr)
        for event in events
        for holder in (event, *event.values())
        if isinstance(holder, dict) and "conversation_id" in holder
    }
    if len(conversations) > 1:
        faults.append("stream: the events name more than one conversation")
    if any(
        not isinstance(body["cwd"], str)
        or os.path.realpath(body["cwd"]) != os.path.realpath(cwd)
        for event in events
        if event.get("event") == "init"
        for body in (event.get("init"),)
        if isinstance(body, dict) and "cwd" in body
    ):
        faults.append("stream: agy reports another working directory")
    return faults


def _probe_access(events, probe) -> None:
    """Judge every update with `probe`, under each tool name its step states
    anywhere, so neither a reused index nor a later update hides an access."""
    from heddle.gate.runners import antigravity_audit as audit
    from heddle.gate.runners.review_scope import unwrap_shell

    updates = []
    stated: dict[object, dict[str, None]] = {}
    for position, event in enumerate(events):
        update = event.get("step_update")
        if event.get("event") != "step_update" or not isinstance(update, dict):
            continue
        info = update.get("tool_info")
        info = info if isinstance(info, dict) else {}
        index = update.get("step_index")
        index = index if isinstance(index, int) else None
        key = f"event-{position}" if index is None else index
        names = (update.get("tool_name"), info.get("name"))
        stated.setdefault(key, {}).update(dict.fromkeys(str(n) for n in names if n))
        updates.append((position, index, key, update, info))
    started: set[object] = set()
    for position, index, key, update, info in updates:
        parameters = info.get("parameters")
        parameters = dict(parameters) if isinstance(parameters, dict) else {}
        if isinstance(parameters.get("CommandLine"), str):
            parameters["CommandLine"] = unwrap_shell(parameters["CommandLine"])
        for tool in list(stated[key]) or [""]:
            step = audit._Step(
                position,
                index,
                str(update.get("step_type") or ""),
                update.get("state"),
                tool,
                parameters,
                info.get("output"),
                info.get("error"),
            )
            shell = probe.shell
            probe.judge(step)
            if key in started:
                probe.shell = shell  # A repeated update runs nothing again.
            started.add(key)


def _integrity(events) -> list[str]:
    """Why every piece may have changed during the trial, whatever it names:
    an unrecognized event, or a step, judged on all its updates, that is
    neither a quiet step, a nonmutating tool nor a metadata control read.
    A later restoration, a reused index or the final bytes never undo it."""
    faults: list[str] = []
    names: dict[object, set[str]] = {}
    kinds: dict[object, set[str]] = {}
    parameters: dict[object, list[object]] = {}
    loose: set[object] = set()
    for position, event in enumerate(events):
        kind = event.get("event")
        if not isinstance(kind, str) or kind not in _EVENTS:
            faults.append(f"stream: an unrecognized {kind!r} event")
            continue
        update = event.get("step_update")
        if kind != "step_update" or not isinstance(update, dict):
            continue  # A malformed update voids the attempt elsewhere.
        index = update.get("step_index")
        key = index if isinstance(index, int) else f"event-{position}"
        info = update.get("tool_info")
        if info is not None and not isinstance(info, dict):
            loose.add(key)
        info = info if isinstance(info, dict) else {}
        stated = (update.get("tool_name"), info.get("name"))
        names.setdefault(key, set()).update(str(n) for n in stated if n not in _BLANK)
        step_type = update.get("step_type")
        kinds.setdefault(key, set()).update(
            [] if step_type in _BLANK else [str(step_type)]
        )
        if info.get("parameters") not in (None, {}):
            parameters.setdefault(key, []).append(info["parameters"])
    for key, stated in names.items():
        what = _operation(stated, kinds[key], parameters.get(key, []), key in loose)
        if what is not None:
            faults.append(f"stream: step {key} is {what} and may change any piece")
    return faults


def _operation(names, kinds, parameters, loose) -> str | None:
    """None for explicitly understood nonmutating activity, else what it is."""
    if not names:
        if kinds and kinds <= _QUIET_KINDS and not parameters and not loose:
            return None
        return "a nameless or unknown operation"
    if loose or not kinds <= _QUIET_KINDS | {"tool"}:
        return "an unknown operation"
    for name in sorted(names):
        if name in _NONMUTATING:
            continue
        if name == "run_command" and parameters and all(map(_metadata, parameters)):
            continue
        return f"a {name} call"
    return None


def _metadata(parameters: object) -> bool:
    """A metadata control read: `CommandLine` alone or with `Cwd`, as one
    listed command word sequence then plain, non-option operands. No path,
    wrapper, assignment or shell construct runs anything else."""
    if not isinstance(parameters, dict) or not set(parameters) <= _COMMAND_PARAMETERS:
        return False
    text, cwd = parameters.get("CommandLine"), parameters.get("Cwd", "")
    if not isinstance(text, str) or not isinstance(cwd, str):
        return False
    words = text.split(" ")
    if not all(_PLAIN_WORD.fullmatch(word) for word in words):
        return False
    return any(
        tuple(words[: len(form)]) == form
        and len(words) > len(form)
        and not any(word.startswith("-") for word in words[len(form) :])
        for form in _METADATA
    )


def _exact(value: object, launch: Path) -> Path | None:
    """The file a read_file `Path` names as written: absolute, or relative to
    the launch directory. No trimming, expansion or normalization lets
    another spelling, such as a different file followed by a space, name a
    trial piece."""
    if not isinstance(value, str) or not value:
        return None
    named = value if os.path.isabs(value) else os.path.join(launch, value)
    return Path(named) if os.path.normpath(named) == named else None


def _read_return(body: bytes, step, others: set[str]) -> tuple[str, object]:
    """Classify one successful read_file of `body` by its non-path parameters
    and size summary. A smaller total proves a deficit but not its location."""
    found = (
        _SIZE_SUMMARY.fullmatch(step.output) if isinstance(step.output, str) else None
    )
    if found is None:
        return "unknown", "unrecognized result format"
    lines, size = int(found[1]), int(found[2])
    total = len(body.splitlines())
    if lines > total or size > len(body):
        return "unknown", "the summary exceeds the piece"
    if not others:
        if (lines, size) == (total, len(body)):
            return "whole", (0, len(body))
        if size < len(body):
            return "short", size
        return "unknown", "the summary differs from the piece"
    if others == _LINE_WINDOW:
        window = _line_window(
            body, step.parameters["StartLine"], step.parameters["EndLine"]
        )
        if window is not None:
            return "range", window
    return "unknown", "unrecognized or whole read window"


def _line_window(body: bytes, start: object, end: object) -> tuple[int, int] | None:
    """The bytes of lines `start` to `end`, or None unless strictly partial."""
    valid = all(isinstance(n, int) and not isinstance(n, bool) for n in (start, end))
    if not valid or not 1 <= start <= end or b"\r" in body:
        return None
    lines = body.splitlines(keepends=True)
    if start == 1 and end >= len(lines):
        return None
    first = sum(map(len, lines[: start - 1]))
    return first, first + sum(map(len, lines[start - 1 : end]))


# --------------------------------------------------------------------------- #
# Claude Code
# --------------------------------------------------------------------------- #
# Tools that change no file whatever they name. Bash counts only as a
# metadata control read, with at most a description beside its command.
_CLAUDE_NONMUTATING = frozenset({"Read", "Grep", "Glob", "StructuredOutput"})
_BASH_INPUTS = frozenset({"command", "description"})
_READ_WINDOW = frozenset({"offset", "limit"})
_TAB_FIELD = re.compile(r"([0-9]+)\t")
_ARROW_LINE = re.compile(r" *([0-9]+)→")
# A trial stream's only quiet messages: each role's known content blocks.
# Its other quiet events are one init and the final result.
_CLAUDE_BLOCKS = {
    "assistant": frozenset({"text", "thinking", "redacted_thinking", "tool_use"}),
    "user": frozenset({"tool_result"}),
}
# Quiet metadata events: (type, subtype) and every field but the optional
# _QUIET_EXTRA. Any other field, such as a message, makes one unknown.
_CLAUDE_QUIET = (
    (("rate_limit_event", None), frozenset({"type", "rate_limit_info"})),
    (
        ("system", "thinking_tokens"),
        frozenset({"type", "subtype", "estimated_tokens", "estimated_tokens_delta"}),
    ),
)
_QUIET_EXTRA = frozenset({"session_id", "uuid", "written_at"})


def render_numbered(data: bytes, start: int = 1) -> str:
    """Claude Code's numbered Read rendering of `data` from line `start`:
    each LF-separated field as `N<TAB>field`, LF-joined, so a terminal LF
    leaves a last, empty numbered field."""
    fields = data.decode().split("\n")
    return "\n".join(f"{n}\t{field}" for n, field in enumerate(fields, start))


def decode_numbered(text: str, start: int = 1) -> bytes | None:
    """The exact bytes a complete numbered rendering shows, or None.

    Either every LF-separated field is `N<TAB>field`, as render_numbered
    writes it, or every line is `N→line` after optional spaces, a final LF
    ending the last line. Numbers run from `start` without a gap or
    repeat, so neither a missing nor an added terminal LF goes unseen.
    """
    fields = text.split("\n")
    for pattern, ends in ((_TAB_FIELD, False), (_ARROW_LINE, True)):
        terminal = ends and len(fields) > 1 and fields[-1] == ""
        rows = fields[:-1] if terminal else fields
        shown = []
        for n, row in enumerate(rows, start):
            found = pattern.match(row)
            if found is None or found[1] != str(n):
                break
            shown.append(row[found.end() :])
        else:
            return ("\n".join(shown) + "\n" * terminal).encode()
    return None


def _read_claude(pieces, cwd, execution, model, version, access):
    """Each piece's Read returns, each paired by its tool_use ID with the one
    tool_result answering it. Return causes as _read_antigravity does.

    An init event, which an installed double may omit, must name this
    directory and, where it states them, this model and version. Anything
    _claude_faults finds voids every observation. A repeated tool_use ID
    or a second result for one call is a conflict, and no read under it
    counts. A result answering no earlier call is attributed to none.
    """
    causes: dict[str, object] = {}
    events = _native_events(execution, access, causes)
    if events is None:
        return causes
    void = []
    sessions = {
        json.dumps(event["session_id"], sort_keys=True)
        for event in events
        if "session_id" in event
    }
    inits = [
        e for e in events if (e.get("type"), e.get("subtype")) == ("system", "init")
    ]
    if len(sessions) > 1 or len(inits) > 1:
        void.append("stream: the events name more than one session")
    claimed = _VERSION.search(version)
    for init in inits:
        stated = init.get("cwd")
        if not isinstance(stated, str) or (
            os.path.realpath(stated) != os.path.realpath(cwd)
        ):
            void.append("stream: claude reports another working directory")
        if "model" in init and init["model"] != model:
            causes["model"] = f"model: claude reported {init['model']!r}, not {model!r}"
        reported = init.get("claude_code_version")
        if reported is not None and (claimed is None or claimed.group(0) != reported):
            causes["version"] = (
                f"version: claude reported {reported!r}, not {version!r}"
            )
    for event in events:
        message = event.get("message")
        if event.get("type") == "assistant" and isinstance(message, dict):
            if message.get("model", model) != model:
                causes["model"] = (
                    f"model: a claude reply reports another, not {model!r}"
                )
    terminals = [i for i, event in enumerate(events) if event.get("type") == "result"]
    last = events[-1] if events else {}
    if terminals != [len(events) - 1] or (
        last.get("subtype"),
        last.get("is_error"),
    ) != ("success", False):
        causes["terminal"] = "terminal: no single final successful result"

    void += _claude_faults(events)
    calls, by_id, conflicts = [], {}, set()
    for position, event in enumerate(events):
        message = event.get("message")
        content = message.get("content") if isinstance(message, dict) else None
        for block in content if isinstance(content, list) else ():
            if not isinstance(block, dict):
                continue
            kind, key = block.get("type"), block.get("id")
            if event.get("type") == "assistant" and kind == "tool_use":
                name, inputs = block.get("name"), block.get("input")
                call = dict(name=name, inputs=inputs, results=[], ambiguous=False)
                calls.append(call)
                if not isinstance(key, str) or not key:
                    call["ambiguous"] = True
                    conflicts.add(repr(key))
                    continue
                same = by_id.setdefault(key, [])
                same.append(call)
                if len(same) > 1:
                    conflicts.add(key)
                    for other in same:
                        other["ambiguous"] = True
            elif event.get("type") == "user" and kind == "tool_result":
                key = block.get("tool_use_id")
                for call in by_id.get(key, []) if isinstance(key, str) else ():
                    call["results"].append((position, block))
                    if len(call["results"]) > 1:
                        conflicts.add(key)
                        call["ambiguous"] = True
    if conflicts:
        named = ", ".join(sorted(conflicts))
        causes["conflict"] = f"conflict: tool_use IDs {named} pair ambiguously"

    launch = Path(os.path.normpath(cwd))
    by_key = {piece.key: piece for piece in pieces}
    # Each return keeps its call's place, however late or together results come.
    for order, call in enumerate(calls):
        inputs = call["inputs"]
        if call["name"] != "Read" or not isinstance(inputs, dict):
            continue
        piece = by_key.get(_exact(inputs.get("file_path"), launch))
        if piece is None:
            continue
        if call["ambiguous"]:
            piece.unresolved = "a Read call has an ambiguous tool_use ID or result"
        elif not call["results"]:
            piece.unresolved = "a Read call has no paired result"
        else:
            _, result = call["results"][0]
            failed = result.get("is_error", False)
            if failed is True:
                continue  # A failed read returns nothing.
            kind, value = (
                _claude_return(piece.body, inputs, result.get("content"))
                if failed is False
                else ("unknown", "a malformed error flag")
            )
            piece.returns.append((order, kind, value))
    if void:
        causes["void"] = list(dict.fromkeys(void))
    return causes


def _native_events(execution, access, causes):
    """The adapter's own failures, as causes or access, then its stream's
    events, or None with a void cause when the stream is unreadable."""
    from heddle.gate.runners.structured import read_native_stream
    from heddle.gate.types import FailureReason

    for reason in (execution.failure_reason, *execution.other_failures):
        if reason is FailureReason.OUT_OF_SCOPE_ACCESS:
            access.append("reported by the adapter")
        elif reason is not None:
            causes[reason.value] = f"{reason.value}: reported by the adapter"
    try:
        stream = read_native_stream(execution.raw_out_path)
        if not stream.raw or stream.fault is not None:
            raise stream.fault or FileNotFoundError("no stream")
        return stream.parse().events
    except (OSError, ValueError, UnicodeError) as error:
        causes["void"] = [f"stream: unreadable ({type(error).__name__})"]
        return None


def _claude_faults(events) -> list[str]:
    """What voids a Claude Code stream beyond its terminal checks: an event
    other than the init, a result, an exact quiet metadata event or an
    assistant or user message; an init or result carrying an operation; a
    delegated event; a message that is not a list of its role's known
    blocks; a reply reporting an error; and a call that may change a
    piece."""
    faults = []
    for position, event in enumerate(events):
        kind = event.get("type")
        if event.get("parent_tool_use_id") is not None:
            faults.append(f"stream: event {position} belongs to a delegated task")
        shape = (kind, event.get("subtype"))
        if kind == "result" or shape == ("system", "init"):
            if _carries_operation(event):
                faults.append(f"stream: event {position} carries an operation")
            continue
        if any(
            shape == quiet and set(event) - _QUIET_EXTRA == fields
            for quiet, fields in _CLAUDE_QUIET
        ):
            continue
        known = _CLAUDE_BLOCKS.get(kind) if isinstance(kind, str) else None
        message = event.get("message")
        if known is None:
            faults.append(f"stream: event {position} is unrecognized")
        elif not (
            isinstance(message, dict)
            and message.get("role") == kind
            and isinstance(message.get("content"), list)
        ):
            faults.append(f"stream: event {position} holds a malformed message")
        elif kind == "assistant" and (
            event.get("error") is not None
            or message.get("error") is not None
            or message.get("is_error", False) is not False
            or message.get("type", "message") != "message"
        ):
            faults.append(f"stream: event {position} is no successful reply")
        else:
            for block in message["content"]:
                name = block.get("type") if isinstance(block, dict) else None
                if not isinstance(name, str) or name not in known:
                    faults.append(f"stream: event {position} holds an unknown block")
                elif name == "tool_use" and not _claude_unchanging(
                    block.get("name"), block.get("input")
                ):
                    faults.append(
                        f"stream: a {block.get('name')!r} call may change any piece"
                    )
    return faults


def _carries_operation(event: dict) -> bool:
    """Whether an init or result event holds a message, content, a tool
    field other than the init's list of tool names, or anywhere a tool
    block."""

    def block(value: object) -> bool:
        if isinstance(value, dict):
            kind = value.get("type")
            if isinstance(kind, str) and kind.endswith(("tool_use", "tool_result")):
                return True
            value = list(value.values())
        return isinstance(value, list) and any(map(block, value))

    for key, value in event.items():
        names = isinstance(value, list) and all(isinstance(v, str) for v in value)
        if key in {"message", "content"} or (
            "tool" in key
            and not (key == "tools" and names)
            and not (key == "parent_tool_use_id" and value is None)
        ):
            return True
    return block(event)


def _claude_unchanging(name: object, inputs: object) -> bool:
    """A Claude Code call that cannot change a piece, whatever it names."""
    if isinstance(name, str) and name in _CLAUDE_NONMUTATING:
        return True
    if name != "Bash" or not isinstance(inputs, dict):
        return False
    if not set(inputs) <= _BASH_INPUTS or not isinstance(
        inputs.get("description", ""), str
    ):
        return False
    return _metadata({"CommandLine": inputs.get("command")})


def _claude_return(body: bytes, inputs: dict, content: object) -> tuple[str, object]:
    """Classify one successful Read of `body` by its window and its text.

    Only a string or a single text block counts. The text, raw or as a
    complete numbered rendering from the window's first line, must show
    exactly a nonempty part of the piece starting at that line: the whole
    piece for an unrestricted Read, otherwise a range. A text that reads
    both ways, an altered or unplaced text and an unknown window are
    unknown.
    """
    others = set(inputs) - {"file_path"}
    start, window = 1, (0, len(body))
    if others:
        if not others <= _READ_WINDOW or not all(
            type(inputs[key]) is int and inputs[key] >= 1 for key in others
        ):
            return "unknown", "an unrecognized read window"
        start = inputs.get("offset", 1)
        lines = len(body.splitlines())
        end = start + inputs["limit"] - 1 if "limit" in inputs else lines
        window = _line_window(body, start, end)
        if window is None:
            return "unknown", "an unrecognized or whole read window"
    if isinstance(content, str):
        text = content
    elif (
        isinstance(content, list)
        and len(content) == 1
        and isinstance(content[0], dict)
        and set(content[0]) == {"type", "text"}
        and content[0]["type"] == "text"
        and isinstance(content[0]["text"], str)
    ):
        text = content[0]["text"]
    else:
        return "unknown", "an unrecognized result format"
    first, last = window

    def placed(data: bytes) -> bool:
        return 0 < len(data) <= last - first and body[first:].startswith(data)

    raw, numbered = text.encode(), decode_numbered(text, start)
    if numbered is not None and placed(raw):
        return "unknown", "a rendering that reads both raw and numbered"
    shown = raw if numbered is None else numbered
    if not placed(shown):
        return "unknown", "an altered or unplaced return"
    if not others and shown == body:
        return "whole", (0, len(body))
    return "range", (first, first + len(shown))


# --------------------------------------------------------------------------- #
# Codex
# --------------------------------------------------------------------------- #
# A trial stream's events with their only fields, its quiet items beside
# command executions, and the fields of each.
_CODEX_EVENTS = {
    "thread.started": frozenset({"type", "thread_id"}),
    "turn.started": frozenset({"type"}),
    "item.started": frozenset({"type", "item"}),
    "item.completed": frozenset({"type", "item"}),
    "turn.completed": frozenset({"type", "usage"}),
}
_CODEX_QUIET = frozenset({"agent_message", "reasoning"})
_CODEX_QUIET_FIELDS = frozenset({"id", "type", "text"})
# An agent message's documented optional phase, by its ordinary values.
_CODEX_PHASES = frozenset({"final_answer", "commentary"})
_CODEX_COMMAND_FIELDS = frozenset(
    {"id", "type", "command", "cwd", "status", "exit_code", "aggregated_output"}
)
# Programs that write no file whatever their operands. Only the readers can
# show a piece; the rest are metadata, printing or a directory change.
_CODEX_READERS = frozenset({"cat", "head", "tail"})
_CODEX_UNCHANGING = _CODEX_READERS | {"ls", "wc", "sha256sum", "printf", "echo", "cd"}
# Shell operator characters. Only list and pipe separators are plain.
_CODEX_OPERATORS = "();<>|&\n"
_CODEX_SEPARATORS = frozenset(";&|\n")
# Characters the shell may expand, so a word holding one is no literal path.
_EXPANDING = frozenset("$`*?[]{}")
_COUNT = re.compile(r"[0-9]+")


def _read_codex(pieces, cwd, execution, model, version, access):
    """Each piece's command returns. Return causes as _read_antigravity does.

    A read is an exact `cat P`, `head -n N P` or `tail -n N P`, alone in
    one command_execution item, whose literal P names the piece: absolute,
    or relative to the launch directory, where each command starts. A bare
    name counts only when its item states that directory. Only a completed,
    zero-exit item's aggregated output with only known fields is a return;
    a failed one returns nothing. A start or completion repeated, naming
    another command, or a start not still running before its completion is
    a conflict. Any other read naming a piece, by its path or its name,
    leaves it unresolved. Any other event, item or field of an event or a
    quiet item, any command beyond the read-only programs joined by plain
    separators, a second thread or another stated directory voids every
    observation.
    """
    causes: dict[str, object] = {}
    events = _native_events(execution, access, causes)
    if events is None:
        return causes
    void, conflicts, records, quiet = [], set(), {}, set()
    if sum(event.get("type") == "thread.started" for event in events) > 1:
        void.append("stream: the events name more than one session")
    finals = [i for i, e in enumerate(events) if e.get("type") == "turn.completed"]
    if finals != [len(events) - 1]:
        causes["terminal"] = "terminal: no single final completed turn"
    for position, event in enumerate(events):
        kind, item = event.get("type"), event.get("item")
        fields = _CODEX_EVENTS.get(kind) if isinstance(kind, str) else None
        if fields is None or not set(event) <= fields:
            void.append(f"stream: event {position} is unrecognized")
            continue
        if kind not in {"item.started", "item.completed"}:
            continue
        name = item.get("type") if isinstance(item, dict) else None
        if isinstance(name, str) and name in _CODEX_QUIET:
            if isinstance(item.get("id"), str):
                quiet.add(item["id"])  # A command sharing it is ambiguous.
            if not _codex_quiet(item):
                void.append(f"stream: event {position} holds an unrecognized item")
            continue
        if name != "command_execution":
            void.append(f"stream: a {name!r} item may change any piece")
            continue
        command = item.get("command")
        if isinstance(command, list) and all(isinstance(w, str) for w in command):
            command = shlex.join(command)
        stages = _codex_command(command)
        if stages is None or any(words[0] not in _CODEX_UNCHANGING for words in stages):
            void.append(f"stream: event {position} runs an unproven command")
            continue
        stated = item.get("cwd")
        if stated is not None and not (
            isinstance(stated, str)
            and os.path.realpath(stated) == os.path.realpath(cwd)
        ):
            void.append("stream: codex reports another working directory")
        key = item.get("id")
        valid = isinstance(key, str) and bool(key)
        if not valid:
            conflicts.add(repr(key))
        record = records.setdefault(
            key if valid else position, dict(starts=[], ends=[], valid=valid)
        )
        side = "ends" if kind == "item.completed" else "starts"
        record[side].append((command, stages, item, position))

    launch = Path(os.path.normpath(cwd))
    by_key = {piece.key: piece for piece in pieces}
    for order, (key, record) in enumerate(records.items()):
        starts, ends = record["starts"], record["ends"]
        entries = starts + ends
        # One start, if any, still running and before the one completion.
        ambiguous = (
            not record["valid"]
            or key in quiet
            or len(starts) > 1
            or len(ends) > 1
            or len({entry[0] for entry in entries}) > 1
            or bool(starts and ends and starts[0][3] > ends[0][3])
            or any(
                item.get("status") != "in_progress"
                or item.get("exit_code") is not None
                or item.get("aggregated_output", "") != ""
                or not set(item) <= _CODEX_COMMAND_FIELDS
                for _, _, item, _ in starts
            )
        )
        if ambiguous and record["valid"]:
            conflicts.add(key)
        read = None if ambiguous else _codex_read(entries[0][1], launch)
        piece = by_key.get(read[0]) if read else None
        stated = any(item.get("cwd") is not None for _, _, item, _ in entries)
        if read and piece and "/" not in read[2] and not stated:
            read = None  # A bare name in an unstated directory.
        if read is None:
            why = (
                "a command has an ambiguous item ID or completion"
                if ambiguous
                else "an unattributable read may name it"
            )
            named = {
                os.path.basename(word)
                for _, stages, _, _ in entries
                for words in stages
                if words[0] in _CODEX_READERS
                for word in words[1:]
            }
            for other in pieces:
                if other.path.name in named:
                    other.unresolved = why
            continue
        if piece is None:
            continue
        if not ends:
            piece.unresolved = "a read has no paired completion"
            continue
        done = ends[0][2]
        status, code = done.get("status"), done.get("exit_code")
        if not set(done) <= _CODEX_COMMAND_FIELDS:
            kind, value = "unknown", "an unrecognized completion"
        elif (
            status == "failed"
            or status == "declined"
            or (status == "completed" and type(code) is int and code != 0)
        ):
            continue  # A failed read returns nothing.
        elif status == "completed" and type(code) is int:
            kind, value = _codex_return(
                piece.body, read[1], done.get("aggregated_output")
            )
        else:
            kind, value = "unknown", "an interrupted or malformed completion"
        piece.returns.append((order, kind, value))
    if conflicts:
        named = ", ".join(sorted(conflicts))
        causes["conflict"] = f"conflict: item IDs {named} pair ambiguously"
    if void:
        causes["void"] = list(dict.fromkeys(void))
    return causes


def _codex_quiet(item: dict) -> bool:
    """Whether a quiet item holds only its known fields. An agent message
    may also state an ordinary phase."""
    extra = set(item) - _CODEX_QUIET_FIELDS
    if item["type"] == "agent_message" and extra == {"phase"}:
        phase = item["phase"]
        return isinstance(phase, str) and phase in _CODEX_PHASES
    return not extra


def _codex_command(command: object) -> list[list[str]] | None:
    """The stages of a command item's script inside any shell wrapper, or
    None. Unwrapping must keep every literal carriage return."""
    from heddle.gate.runners.review_scope import unwrap_shell

    if not isinstance(command, str):
        return None
    script = unwrap_shell(command)
    if script.count("\r") != command.count("\r"):
        return None  # The wrapper's split took one for a word boundary.
    return _codex_stages(script)


def _codex_stages(script: str) -> list[list[str]] | None:
    """The words of each simple command of `script`, or None unless it is a
    list or pipeline of simple commands joined only by `;`, `&`, `|` or a
    newline: no redirection, subshell, substitution or unparsed text. As in
    Bash, a carriage return is part of a word, never a boundary."""
    if "`" in script or "$(" in script:
        return None
    lexer = shlex.shlex(script, posix=True, punctuation_chars=_CODEX_OPERATORS)
    lexer.whitespace, lexer.whitespace_split, lexer.commenters = " \t", True, ""
    stages: list[list[str]] = [[]]
    try:
        for token in lexer:
            if not token or set(token) - set(_CODEX_OPERATORS):
                stages[-1].append(token)
            elif set(token) <= _CODEX_SEPARATORS:
                stages.append([])
            else:
                return None
    except ValueError:
        return None
    return [words for words in stages if words]


def _codex_read(stages, launch: Path) -> tuple[Path, tuple | None, str] | None:
    """The literal path, window and operand of an exact read, or None."""
    if len(stages) != 1:
        return None
    program, *operands = stages[0]
    window = None
    if program in {"head", "tail"} and len(operands) == 3 and operands[0] == "-n":
        if not _COUNT.fullmatch(operands[1]):
            return None
        window, operands = (program, int(operands[1])), operands[2:]
    elif program != "cat":
        return None
    if len(operands) != 1:
        return None
    operand = operands[0]
    if operand.startswith(("-", "~")) or set(operand) & _EXPANDING:
        return None
    path = _exact(operand, launch)
    return (path, window, operand) if path else None


def _codex_return(body: bytes, window, output: object) -> tuple[str, object]:
    """Classify one successful exact read of `body` by its window and output.

    The output must show exactly a nonempty part of the piece starting at
    the window's first byte: the whole piece for a `cat`, otherwise a range.
    """
    if not isinstance(output, str):
        return "unknown", "an unrecognized result format"
    first, last = 0, len(body)
    if window is not None:
        program, count = window
        total = len(body.splitlines())
        start, end = (1, count) if program == "head" else (total - count + 1, total)
        span = _line_window(body, start, end) if start >= 1 else None
        if span is None:
            return "unknown", "an unrecognized or whole read window"
        first, last = span
    shown = output.encode()
    if not 0 < len(shown) <= last - first or not body.startswith(shown, first):
        return "unknown", "an altered or unplaced return"
    if window is None and shown == body:
        return "whole", (0, len(body))
    return "range", (first, first + len(shown))


# --------------------------------------------------------------------------- #
# D11: Claude Code's private file-mode request capture
# --------------------------------------------------------------------------- #
_INDEX = "index.jsonl"
_REQUEST_NAME = re.compile(
    r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\.request\.json"
)
_REQUEST_ID = re.compile(r"[A-Za-z0-9_-]+")
# A captured request's known blocks: the stream's, and the user's own text.
_REQUEST_BLOCKS = {**_CLAUDE_BLOCKS, "user": _CLAUDE_BLOCKS["user"] | {"text"}}
_CAPTURE_LIMIT = 256 << 20


class CaptureCheck(AssertionError):
    """A failed D11 check, named without any captured content or path."""


def observe_downstream(*, execution, targets, checks, capture, prompt, cli):
    """Each trial Read result as Claude Code sent it to the model (D11).

    Return `(path, bytes)` for every successful Read of a trial target, in
    the stream's call order, decoded from the numbered rendering in the
    request: a shorter prefix stays short. A failed Read shows nothing;
    evaluate_trial confirms a skip from the events. Only index entries of
    the stream's session whose message ID is a reply in the stream are
    opened, by name inside `capture` alone. The response must be that
    successful assistant message of the launch model. The request must
    carry the launch model, the exact prompt in a user message and exactly
    the stream's calls before that reply, in order and of the same
    identity, each with its one result if the stream had returned it by
    then. Every target Read needs such a later reply, and repeats must
    agree. Any other case raises CaptureCheck with the check. Codex has
    its own rollout trace instead; see _observe_codex.
    """
    if cli not in {"claude", "codex"}:
        raise NotImplementedError(f"no {cli} request capture before its milestone")
    if not isinstance(prompt, str) or not prompt:
        raise TypeError("the trial prompt is a nonempty string")
    if not any(
        isinstance(check, Mapping) and check.get("status") == "downstream"
        for check in checks
    ):
        raise CaptureCheck("channel")
    by_key = {piece.key: piece for piece in _pieces(targets)}
    if cli == "codex":
        return _observe_codex(execution, by_key, capture, prompt)
    session, model, replies, calls, results, reads = _claude_launch(execution, by_key)
    found: dict[str, list[bytes | None]] = {key: [] for key in reads}
    try:
        directory = os.open(capture, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except OSError:
        raise CaptureCheck("capture") from None
    try:
        entries = _capture_json(directory, _INDEX, lines=True)
        for entry in entries:
            if not isinstance(entry, dict):
                raise CaptureCheck("index")
            reply = entry.get("message_id")
            if entry.get("session_id") != session or not (
                isinstance(reply, str) and reply in replies
            ):
                continue  # Another session or a subcall such as a title.
            if entry.get("model") != model:
                raise CaptureCheck("model")
            request_id = entry.get("request_id")
            if not isinstance(request_id, str) or not _REQUEST_ID.fullmatch(request_id):
                raise CaptureCheck("index")
            answer = _capture_name(capture, entry.get("response_file"))
            asked = _capture_name(capture, entry.get("request_file"))
            if answer != f"{request_id}.response.json" or not _REQUEST_NAME.fullmatch(
                asked
            ):
                raise CaptureCheck("capture file")
            response = _capture_json(directory, answer)
            if (
                not isinstance(response, dict)
                or (
                    response.get("type"),
                    response.get("role"),
                    response.get("id"),
                    response.get("model"),
                )
                != ("message", "assistant", reply, model)
                or response.get("error") is not None
                or response.get("is_error", False) is not False
            ):
                raise CaptureCheck("response")
            request = _capture_json(directory, asked)
            if not isinstance(request, dict) or request.get("model") != model:
                raise CaptureCheck("launch")
            messages = request.get("messages")
            carried = _request_calls(messages, calls)
            if not _carries(messages, prompt):
                raise CaptureCheck("launch")
            # The request answers the stream exactly as it stood before
            # this reply, never a reply that issued or preceded a result.
            at = replies[reply]
            if list(carried) != [key for key in calls if calls[key][0] < at]:
                raise CaptureCheck("order")
            if {key for key in carried if carried[key] is not None} != {
                key for key in results if results[key][0] < at
            }:
                raise CaptureCheck("pairing")
            for key, (piece, inputs) in reads.items():
                result, failed = carried.get(key), results[key][1]
                if result is None:
                    continue
                if _failed(result) is not failed:
                    raise CaptureCheck("result flag")
                found[key].append(
                    None if failed else _shown(piece.body, inputs, result)
                )
    finally:
        os.close(directory)
    observed = []
    for key, (piece, _) in reads.items():
        if not found[key]:
            raise CaptureCheck("coverage")
        if any(data != found[key][0] for data in found[key]):
            raise CaptureCheck("conflict")
        if found[key][0] is not None:
            observed.append((piece.path, found[key][0]))
    return tuple(observed)


def _claude_launch(execution, by_key):
    """A successful, recognized stream with its init: its session and model,
    each reply's first position, each call's position and block, each
    result's position and error flag, and the target Reads, all in order.
    Every Read names an exact absolute path."""
    from heddle.gate.runners.structured import read_native_stream

    if getattr(execution, "cli_exit", None) != 0:
        raise CaptureCheck("launch")
    try:
        stream = read_native_stream(execution.raw_out_path)
        if not stream.raw or stream.fault is not None:
            raise ValueError("no stream")
        events = stream.parse().events
    except (OSError, ValueError, UnicodeError):
        raise CaptureCheck("stream") from None
    if not events or _claude_faults(events):
        raise CaptureCheck("stream")
    sessions = [event["session_id"] for event in events if "session_id" in event]
    session = sessions[0] if sessions else None
    if (
        not isinstance(session, str)
        or not session
        or any(other != session for other in sessions)
    ):
        raise CaptureCheck("session")
    models = [
        event.get("model")
        for event in events
        if (event.get("type"), event.get("subtype")) == ("system", "init")
    ]
    if len(models) != 1 or not isinstance(models[0], str) or not models[0]:
        raise CaptureCheck("model")
    last = events[-1]
    if [i for i, event in enumerate(events) if event.get("type") == "result"] != [
        len(events) - 1
    ] or (last.get("subtype"), last.get("is_error")) != ("success", False):
        raise CaptureCheck("terminal")
    replies, calls, results = {}, {}, {}
    for position, event in enumerate(events):
        kind, message = event.get("type"), event.get("message")
        if kind not in {"assistant", "user"}:
            continue  # _claude_faults admits only quiet events besides.
        if kind == "assistant":
            # Streamed blocks of one reply share its ID; each states the
            # same successful message and, where it says, the init model.
            if message.get("model", models[0]) != models[0]:
                raise CaptureCheck("model")
            if isinstance(message.get("id"), str):
                replies.setdefault(message["id"], position)
        for block in message["content"]:
            if block["type"] == "tool_use":
                key = block.get("id")
                if not isinstance(key, str) or not key or key in calls:
                    raise CaptureCheck("tool id")
                calls[key] = (position, block)
            elif block["type"] == "tool_result":
                key = block.get("tool_use_id")
                if not isinstance(key, str) or key not in calls or key in results:
                    raise CaptureCheck("pairing")
                results[key] = (position, _failed(block))
    reads = {}
    for key, (_, block) in calls.items():
        inputs = block.get("input")
        if block.get("name") != "Read":
            continue
        path = inputs.get("file_path") if isinstance(inputs, dict) else None
        if not (
            isinstance(path, str)
            and os.path.isabs(path)
            and os.path.normpath(path) == path
        ):
            raise CaptureCheck("read path")
        piece = by_key.get(Path(path))
        if piece is None:
            continue
        if key not in results:
            raise CaptureCheck("pairing")
        if not set(inputs) - {"file_path"} <= _READ_WINDOW or not all(
            type(inputs[name]) is int and inputs[name] >= 1
            for name in set(inputs) & _READ_WINDOW
        ):
            raise CaptureCheck("read window")
        reads[key] = (piece, inputs)
    return session, models[0], replies, calls, results, reads


def _capture_name(capture, value: object) -> str:
    """The file an index entry names: an immediate name in `capture`, given
    bare or as an absolute path whose directory is `capture` itself."""
    if not isinstance(value, str):
        raise CaptureCheck("capture file")
    if os.path.isabs(value):
        head, name = os.path.split(value)
        if os.path.normpath(value) != value or os.path.realpath(
            head
        ) != os.path.realpath(capture):
            raise CaptureCheck("capture file")
        return name
    return value  # Bare: the caller's exact name patterns exclude any path.


def _capture_json(directory: int, name: str, lines: bool = False):
    """One regular file's JSON, or its JSON lines, opened by name in the
    capture directory without following a link."""
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    try:
        handle = os.open(name, flags, dir_fd=directory)
    except OSError:
        raise CaptureCheck("capture file") from None
    with os.fdopen(handle, "rb") as file:
        info = os.fstat(file.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > _CAPTURE_LIMIT:
            raise CaptureCheck("capture file")
        data = file.read(_CAPTURE_LIMIT + 1)
    try:
        text = data.decode()
        if lines:
            return [_strict_json(line) for line in text.split("\n") if line.strip()]
        return _strict_json(text)
    except (ValueError, RecursionError):
        raise CaptureCheck("capture json") from None


def _strict_json(data):
    """JSON in which no object repeats a property: no order of the values
    establishes which one a reader saw. Raises ValueError otherwise."""

    def unique(pairs):
        named = dict(pairs)
        if len(named) != len(pairs):
            raise ValueError("a repeated property")
        return named

    return json.loads(data, object_pairs_hook=unique)


def _carries(messages: object, prompt: str) -> bool:
    """Whether a user message's own text holds the exact trial prompt."""
    if not isinstance(messages, list):
        raise CaptureCheck("launch")
    for message in messages:
        if not isinstance(message, dict) or message.get("role") != "user":
            continue
        content = message.get("content")
        texts = [content] if isinstance(content, str) else content
        for text in texts if isinstance(texts, list) else ():
            if isinstance(text, dict) and text.get("type") == "text":
                text = text.get("text")
            if isinstance(text, str) and prompt in text:
                return True
    return False


def _request_calls(messages: object, calls: dict) -> dict:
    """Each tool call a request carries, in its order, with the one later
    user tool_result answering it or None. Each is an assistant call the
    stream made, with the same name and input. Every message is exactly a
    role and its text or list of that role's known blocks."""
    if not isinstance(messages, list):
        raise CaptureCheck("request")
    carried: dict[str, dict | None] = {}
    for message in messages:
        if not isinstance(message, dict) or set(message) != {"role", "content"}:
            raise CaptureCheck("request")
        role, content = message["role"], message["content"]
        known = _REQUEST_BLOCKS.get(role) if isinstance(role, str) else None
        if known is None or not isinstance(content, (str, list)):
            raise CaptureCheck("request")
        for block in content if isinstance(content, list) else ():
            kind = block.get("type") if isinstance(block, dict) else None
            if not isinstance(kind, str) or kind not in known:
                raise CaptureCheck("request")
            if kind == "tool_use":
                key = block.get("id")
                native = calls.get(key) if isinstance(key, str) else None
                if (
                    native is None
                    or key in carried
                    or (block.get("name"), block.get("input"))
                    != (native[1].get("name"), native[1].get("input"))
                ):
                    raise CaptureCheck("read identity")
                carried[key] = None
            elif kind == "tool_result":
                key = block.get("tool_use_id")
                if (
                    not isinstance(key, str)
                    or key not in carried
                    or carried[key] is not None
                ):
                    raise CaptureCheck("pairing")
                carried[key] = block
    return carried


def _failed(block: dict) -> bool:
    failed = block.get("is_error", False)
    if type(failed) is not bool:
        raise CaptureCheck("result flag")
    return failed


def _shown(body: bytes, inputs: dict, result: dict) -> bytes:
    """The nonempty part of `body` a numbered result shows from its window
    start: a string or a single text block, numbered without gap or repeat."""
    content = result.get("content")
    if isinstance(content, list) and len(content) == 1:
        block = content[0]
        if isinstance(block, dict) and block.get("type") == "text":
            content = block.get("text")
    start = inputs.get("offset", 1)
    data = decode_numbered(content, start) if isinstance(content, str) else None
    if data is None:
        raise CaptureCheck("rendering")
    fields = body.split(b"\n")
    first = sum(len(field) + 1 for field in fields[: start - 1])
    if start > len(fields) or not data or not body.startswith(data, first):
        raise CaptureCheck("content")
    return data


# --------------------------------------------------------------------------- #
# D11: Codex 0.177.4's private rollout trace bundle
# --------------------------------------------------------------------------- #
_UUID = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
_TRACE_NAME = re.compile(rf"trace-({_UUID})-({_UUID})")
_TRACE_TERMINAL = frozenset(
    {"inference_completed", "inference_failed", "inference_cancelled"}
)
# The only items a traced context may hold. Any other may carry a hidden read.
_TRACE_ITEMS = frozenset(
    {"message", "reasoning", "function_call", "function_call_output"}
)
_RECORD = struct.Struct("<HQ")
_PART_DEPTH = 8
# exec_command's model-bound text for a process that exited with code 0.
_EXEC_SUCCESS = re.compile(
    r"(?:Chunk ID: [0-9A-Za-z]+\n)?Wall time: [0-9]+\.[0-9]{4} seconds\n"
    r"Process exited with code 0\n(?:Original token count: [0-9]+\n)?Output:\n"
)


def _observe_codex(execution, by_key, capture, prompt):
    """Each trial `cat` result as Codex sent it to the model (D11).

    Return `(path, bytes)` for every target read in the trace's call order:
    the text after the exact success header of its function_call_output,
    so a shorter result stays short. Only the one bundle in `capture`,
    named for the stream's thread, is opened. Only the encoded requests of
    its completed inferences on that thread establish delivery. Each
    carries the approved Codex model, as its inference does, and, in its
    context, the exact prompt as a user's input text. A request continues
    only the traced success its previous_response_id names, with that
    response's own calls, reasoning and assistant messages, never a tool
    result, or else an untraced warmup by its recorded context, which may
    show the prompt but no call. Each output answers the one earlier
    exec_command call of its ID, every call is answered, and the calls'
    commands are exactly the stream's. A target read is an exact `cat` of
    its absolute path whose item completed with exit code 0. Any other case
    raises CaptureCheck with the check.
    """
    # The live harness and hermetic guards only. The evaluator never imports it.
    from tests.live.test_compact_review_inputs_e2e import REVIEWERS

    thread, commands = _codex_launch(execution)
    names = {key.name for key in by_key}
    try:
        directory = os.open(capture, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except OSError:
        raise CaptureCheck("capture") from None
    opened = [directory]
    try:
        try:
            entries = os.listdir(directory)
        except OSError:
            raise CaptureCheck("capture") from None
        match = _TRACE_NAME.fullmatch(entries[0]) if len(entries) == 1 else None
        if match is None or match[2] != thread:
            raise CaptureCheck("bundle")
        bundle = _capture_dir(directory, entries[0], opened)
        manifest = _capture_json(bundle, "manifest.json")
        if not isinstance(manifest, dict) or any(
            manifest.get(name) != value
            for name, value in (
                ("schema_version", 3),
                ("trace_id", match[1]),
                ("rollout_id", thread),
                ("root_thread_id", thread),
                ("raw_event_log", "trace.jsonl"),
                ("payloads_dir", "payloads"),
            )
        ):
            raise CaptureCheck("manifest")
        events = _capture_json(bundle, "trace.jsonl", lines=True)
        shards = _capture_dir(bundle, "payloads", opened)
        read = _payload_reader(shards, Path(capture, entries[0], "payloads"))
        contexts = _trace_contexts(
            events, thread, match[1], read, REVIEWERS["codex"]["model"]
        )
    finally:
        for handle in opened:
            os.close(handle)
    calls, outputs = _trace_calls(contexts, prompt)
    traced, observed = Counter(), []
    for key, (name, arguments) in calls.items():
        if name != "exec_command" or not isinstance(arguments, str):
            raise CaptureCheck("call")
        inputs = _trace_json(arguments, "call")
        command = inputs.get("cmd") if isinstance(inputs, dict) else None
        stages = _codex_stages(command) if isinstance(command, str) else None
        if not stages:
            raise CaptureCheck("call")
        traced[tuple(map(tuple, stages))] += 1
        target = _codex_target(stages, by_key, names)
        if target is None:
            continue
        output = outputs[key]
        header = _EXEC_SUCCESS.match(output) if isinstance(output, str) else None
        if header is None:
            raise CaptureCheck("output")
        try:
            observed.append((by_key[target].path, output[header.end() :].encode()))
        except UnicodeError:
            raise CaptureCheck("output") from None
    native = Counter()
    for stages, item in commands:
        native[tuple(map(tuple, stages))] += 1
        if _codex_target(stages, by_key, names) is not None and (
            item.get("status") != "completed"
            or type(item.get("exit_code")) is not int
            or item["exit_code"] != 0
        ):
            raise CaptureCheck("read status")
    if native != traced:
        raise CaptureCheck("correlation")
    return tuple(observed)


def _codex_launch(execution):
    """A successful, recognized stream's one thread and each command item's
    words with its completion. Every started command completes once as the
    same command, and no quiet item shares its ID."""
    from heddle.gate.runners.structured import read_native_stream

    if getattr(execution, "cli_exit", None) != 0:
        raise CaptureCheck("launch")
    try:
        stream = read_native_stream(execution.raw_out_path)
        if not stream.raw or stream.fault is not None:
            raise ValueError("no stream")
        events = stream.parse().events
    except (OSError, ValueError, UnicodeError):
        raise CaptureCheck("stream") from None
    threads = [e.get("thread_id") for e in events if e.get("type") == "thread.started"]
    if len(threads) != 1 or not isinstance(threads[0], str):
        raise CaptureCheck("session")
    finals = [i for i, e in enumerate(events) if e.get("type") == "turn.completed"]
    if finals != [len(events) - 1]:
        raise CaptureCheck("terminal")
    starts, ends, quiet = {}, {}, set()
    for event in events:
        kind, item = event.get("type"), event.get("item")
        fields = _CODEX_EVENTS.get(kind) if isinstance(kind, str) else None
        if fields is None or not set(event) <= fields:
            raise CaptureCheck("stream")
        if kind not in {"item.started", "item.completed"}:
            continue
        name = item.get("type") if isinstance(item, dict) else None
        if isinstance(name, str) and name in _CODEX_QUIET and _codex_quiet(item):
            if isinstance(item.get("id"), str):
                quiet.add(item["id"])
            continue
        command = item.get("command") if name == "command_execution" else None
        if isinstance(command, list) and all(isinstance(w, str) for w in command):
            command = shlex.join(command)
        stages = _codex_command(command)
        if (
            not stages
            or not set(item) <= _CODEX_COMMAND_FIELDS
            or any(words[0] not in _CODEX_UNCHANGING for words in stages)
        ):
            raise CaptureCheck("stream")
        key, side = item.get("id"), ends if kind == "item.completed" else starts
        if not isinstance(key, str) or not key or key in side or key in ends:
            raise CaptureCheck("pairing")
        side[key] = (stages, item)
    if any(
        key not in ends or ends[key][0] != stages for key, (stages, _) in starts.items()
    ):
        raise CaptureCheck("pairing")
    if quiet & (starts.keys() | ends.keys()):
        raise CaptureCheck("pairing")
    return threads[0], list(ends.values())


def _codex_target(stages, by_key, names) -> Path | None:
    """The target an exact `cat` of its absolute path reads, or None for a
    command whose readers name no target. Any other such read fails."""
    read = _codex_read(stages, Path("/"))
    if read and read[1] is None and os.path.isabs(read[2]) and read[0] in by_key:
        return read[0]
    if any(
        os.path.basename(word) in names
        for words in stages
        if words[0] in _CODEX_READERS
        for word in words[1:]
    ):
        raise CaptureCheck("read path")
    return None


def _capture_dir(parent: int, name: str, opened: list[int]) -> int:
    """A directory opened by name in `parent` without following a link."""
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    try:
        handle = os.open(name, flags, dir_fd=parent)
    except OSError:
        raise CaptureCheck("bundle") from None
    opened.append(handle)
    return handle


def _trace_json(data, check: str):
    try:
        return _strict_json(data)
    except (ValueError, RecursionError):
        raise CaptureCheck(check) from None


def _decode_trace_shard(path: Path) -> bytes:
    """One sealed payload shard, decompressed in memory by the local zstd
    binary, quietly from a pipe, writing no file."""
    return subprocess.run(
        ["zstd", "-q", "-d", "-c"],
        input=path.read_bytes(),
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        check=True,
        timeout=60,
    ).stdout


def _shard_records(data: object) -> dict[str, bytes]:
    """A sealed shard's records by ID. Each is a little-endian u16 ID length
    and u64 body length, then the ID and the body. No ID repeats and no
    partial record trails."""
    if not isinstance(data, bytes):
        raise CaptureCheck("shard")
    records, at = {}, 0
    while at < len(data):
        if len(data) - at < _RECORD.size:
            raise CaptureCheck("shard")
        named, size = _RECORD.unpack_from(data, at)
        start, end = at + _RECORD.size, at + _RECORD.size + named + size
        if end > len(data):
            raise CaptureCheck("shard")
        try:
            key = data[start : start + named].decode()
        except UnicodeError:
            raise CaptureCheck("shard") from None
        if key in records:
            raise CaptureCheck("shard")
        records[key] = data[start + named : end]
        at = end
    return records


def _payload_reader(shards: int, location: Path):
    """A reader of complete payloads by reference. Each is its record in a
    regular shard file of the bundle, with any parts spliced in."""
    loaded: dict[int, dict[str, bytes]] = {}

    def records(number: int) -> dict[str, bytes]:
        if number not in loaded:
            name = f"{number:06}.zst"
            try:
                info = os.stat(name, dir_fd=shards, follow_symlinks=False)
                if not stat.S_ISREG(info.st_mode) or info.st_size > _CAPTURE_LIMIT:
                    raise ValueError("no regular shard")
                data = _decode_trace_shard(location / name)
            except (OSError, ValueError, subprocess.SubprocessError):
                raise CaptureCheck("shard") from None
            loaded[number] = _shard_records(data)
        return loaded[number]

    def read(ref: object, kind: str | None = None, depth: int = 0) -> bytes:
        if not isinstance(ref, dict) or depth > _PART_DEPTH:
            raise CaptureCheck("payload")
        named, number, sort = (
            ref.get("raw_payload_id"),
            ref.get("shard"),
            ref.get("kind"),
        )
        parts = ref.get("parts") or []
        if (
            ref.get("capture") is not None
            or not isinstance(named, str)
            or type(number) is not int
            or number < 0
            or not isinstance(parts, list)
            or not isinstance(sort, dict)
            or (kind is not None and sort.get("type") != kind)
        ):
            raise CaptureCheck("payload")
        data = records(number).get(named)
        if data is None:
            raise CaptureCheck("payload")
        if not parts:
            return data
        # A split value: its JSON list of literal fragments around the parts.
        fragments = _trace_json(data, "payload")
        if (
            not isinstance(fragments, list)
            or len(fragments) != len(parts) + 1
            or not all(isinstance(fragment, str) for fragment in fragments)
        ):
            raise CaptureCheck("payload")
        try:
            spliced = [fragments[0].encode()]
            for part, after in zip(parts, fragments[1:], strict=True):
                spliced += [read(part, None, depth + 1), after.encode()]
        except UnicodeError:
            raise CaptureCheck("payload") from None
        return b"".join(spliced)

    return read


def _trace_contexts(events, thread: str, trace: str, read, approved) -> list[list]:
    """Each completed inference's model context on `thread`, in start order:
    its inherited items, then its request's own input. Each item is marked
    whether it may bind a call or deliver a result. Every completed
    inference and its request use the `approved` model."""
    if not isinstance(events, list) or not events:
        raise CaptureCheck("trace")
    for n, event in enumerate(events, 1):
        if not (
            isinstance(event, dict)
            and type(event.get("seq")) is int
            and event["seq"] == n
            and event.get("schema_version") == 3
            and event.get("rollout_id") == thread
            and isinstance(event.get("payload"), dict)
        ):
            raise CaptureCheck("trace")
    kinds = [event["payload"].get("type") for event in events]
    first = events[0]["payload"]
    if (
        kinds.count("rollout_started"),
        kinds.count("recording_completed"),
        kinds[-1],
        first.get("type"),
        first.get("trace_id"),
        first.get("root_thread_id"),
    ) != (1, 1, "recording_completed", "rollout_started", trace, thread):
        raise CaptureCheck("trace")
    started, ended = {}, {}
    for position, event in enumerate(events):
        payload = event["payload"]
        kind, key = payload.get("type"), payload.get("inference_call_id")
        turn = (event.get("thread_id"), event.get("codex_turn_id"))
        if kind == "inference_started":
            if not isinstance(key, str) or key in started:
                raise CaptureCheck("trace")
            if turn != (thread, payload.get("codex_turn_id")) or (
                payload.get("thread_id") != thread
            ):
                raise CaptureCheck("thread")
            started[key] = (position, payload, turn)
        elif isinstance(kind, str) and kind in _TRACE_TERMINAL:
            if not isinstance(key, str) or key not in started or key in ended:
                raise CaptureCheck("trace")
            if turn != started[key][2]:
                raise CaptureCheck("thread")
            ended[key] = (position, payload)
    done = [
        key
        for key in started
        if key in ended and ended[key][1].get("type") == "inference_completed"
    ]
    requests, responses = [], {}
    for index, key in enumerate(done):
        payload = started[key][1]
        request = _trace_json(
            read(payload.get("request_payload"), "inference_request"), "request"
        )
        if not isinstance(request, dict):
            raise CaptureCheck("request")
        if not payload.get("model") == request.get("model") == approved:
            raise CaptureCheck("model")
        requests.append(request)
        finished, answer = ended[key]
        response = _trace_json(
            read(answer.get("response_payload"), "inference_response"), "response"
        )
        reply = answer.get("response_id")
        if (
            not isinstance(reply, str)
            or reply in responses
            or not isinstance(response, dict)
            or (response.get("response_id"), response.get("upstream_request_id"))
            != (reply, answer.get("upstream_request_id"))
            or not isinstance(response.get("output_items"), list)
        ):
            raise CaptureCheck("response")
        responses[reply] = (index, finished, response["output_items"])
    contexts: list[list] = []
    for index, (key, request) in enumerate(zip(done, requests, strict=True)):
        position, payload, _ = started[key]
        items = request.get("input")
        if request.get("type", "response.create") != "response.create" or not (
            isinstance(items, list)
        ):
            raise CaptureCheck("request")
        prior = request.get("previous_response_id")
        warmup = payload.get("warmup_context_payload")
        source = responses.get(prior) if isinstance(prior, str) else None
        if prior is None and warmup is None:
            inherited = []
        elif source is not None and warmup is None:
            earlier, finished, output = source
            if earlier >= index or finished > position:
                raise CaptureCheck("linkage")
            # The model's own items only: never a tool result or a user's text.
            if not all(_reply_item(item) for item in output):
                raise CaptureCheck("response")
            inherited = contexts[earlier] + [(item, True) for item in output]
        elif isinstance(prior, str) and source is None and warmup is not None:
            # Only an untraced warmup's recorded context, never a credit.
            context = _trace_json(read(warmup, "warmup_context"), "warmup")
            if isinstance(context, dict):
                context = context.get("input")
            if not isinstance(context, list):
                raise CaptureCheck("warmup")
            inherited = [(item, False) for item in context]
        else:
            raise CaptureCheck("linkage")
        contexts.append(inherited + [(item, True) for item in items])
    return contexts


def _reply_item(item: object) -> bool:
    """Whether a response output item is the model's own: a call, reasoning
    or an assistant message."""
    kind = item.get("type") if isinstance(item, dict) else None
    return kind in ("function_call", "reasoning") or (
        kind == "message" and item.get("role") == "assistant"
    )


def _trace_calls(contexts, prompt: str) -> tuple[dict, dict]:
    """Each call's name and arguments in first-appearance order, and its one
    result. In every context the prompt is a user's input text and each
    result answers the one earlier call of its ID there. Calls and results
    agree wherever they repeat, and every call has a result."""
    calls: dict[str, tuple] = {}
    outputs: dict[str, object] = {}
    for context in contexts:
        bound, answered, prompted = set(), set(), False
        for item, creditable in context:
            kind = item.get("type") if isinstance(item, dict) else None
            if not isinstance(kind, str) or kind not in _TRACE_ITEMS:
                raise CaptureCheck("item")
            if kind == "message":
                prompted = prompted or _prompted(item, prompt)
                continue
            if kind == "reasoning":
                continue
            if not creditable:
                raise CaptureCheck("warmup")
            key = item.get("call_id")
            if not isinstance(key, str) or not key:
                raise CaptureCheck("pairing")
            if kind == "function_call":
                identity = (item.get("name"), item.get("arguments"))
                if key in bound or calls.setdefault(key, identity) != identity:
                    raise CaptureCheck("call")
                bound.add(key)
                continue
            output = item.get("output")
            if key not in bound or key in answered:
                raise CaptureCheck("pairing")
            if outputs.setdefault(key, output) != output:
                raise CaptureCheck("conflict")
            answered.add(key)
        if not prompted:
            raise CaptureCheck("launch")
    if set(calls) != set(outputs):
        raise CaptureCheck("pairing")
    return calls, outputs


def _prompted(message: dict, prompt: str) -> bool:
    """Whether a user message holds the exact prompt as an input text."""
    content = message.get("content")
    return (
        message.get("role") == "user"
        and isinstance(content, list)
        and any(
            isinstance(part, dict)
            and part.get("type") == "input_text"
            and part.get("text") == prompt
            for part in content
        )
    )


def _attach_downstream(pieces, downstream) -> None:
    """Give each piece its ordered independent returns. Another path's, a
    relative name's or an unnormalized spelling's return belongs to no
    piece."""
    if downstream is None:
        return
    by_key = {piece.key: piece for piece in pieces}
    for piece in pieces:
        piece.downstream = []
    for path, data in downstream:
        if not isinstance(data, bytes):
            raise TypeError("a downstream observation carries bytes")
        named = os.fspath(path)
        exact = os.path.isabs(named) and os.path.normpath(named) == named
        piece = by_key.get(Path(named)) if exact else None
        if piece is not None:
            piece.downstream.append(data)


def _verdict(piece: _Piece) -> tuple[str, list[list[int]] | None, str]:
    """The piece's status, its exactly known uncovered ranges and why."""
    if piece.unresolved:
        return "unobserved", None, piece.unresolved
    returns = [(kind, value) for _, kind, value in sorted(piece.returns)]
    if not returns:
        why = "no successful read_file return names it"
        if piece.downstream:
            why += ", yet the model-side observation holds it"
        return "unobserved", None, why
    kinds = [kind for kind, _ in returns]
    seen = piece.downstream
    # Each model-side return is the whole piece, a uniquely placed strict
    # part of it or (None) no evidence about it: a superset, a re-rendering,
    # a same-size substitution or unrelated text proves no shortening.
    parts = [_part(piece.body, data) for data in seen or ()]
    if None in parts:
        why = "a model-side return is neither the piece nor a placed part of it"
        return "unobserved", None, why
    if all(kind in {"range", "short"} for kind in kinds):
        return "incomplete", _gaps(piece, returns), "every tool return is partial"
    if seen and "whole" not in parts:
        if "unknown" in kinds:
            why = "unrecognized tool return; separately, the model got only part"
            return "unobserved", None, why
        return "incomplete", _gaps(piece, returns), "the model received less"
    if seen is None:
        if "whole" not in kinds or "unknown" in kinds:
            # An unrecognized return is never taken for a whole read.
            why = f"unrecognized tool return; separately, {_NO_CHANNEL}"
            return "unobserved", None, why
        return "unobserved", None, _NO_CHANNEL
    if not seen:
        return "unobserved", None, "no downstream return for this path"
    if "whole" not in kinds:
        return "unobserved", None, "no recognized whole tool return"
    paired = len(kinds) == len(parts) and any(
        kind == part == "whole" for kind, part in zip(kinds, parts, strict=True)
    )
    if not paired:
        return "unobserved", None, "tool and downstream returns do not pair"
    return "complete", [], ""


def _part(body: bytes, data: bytes) -> str | tuple[int, int] | None:
    """`data` as "whole", as the one place of a strict nonempty part of
    `body`, or None."""
    if data == body:
        return "whole"
    return _locate(body, data) if 0 < len(data) < len(body) else None


def _gaps(piece: _Piece, returns) -> list[list[int]] | None:
    """Uncovered byte ranges when every return's location is known, else None."""
    seen = piece.downstream
    placed = [_locate(piece.body, data) for data in seen or ()]
    if None in placed:
        return None
    model = None if seen is None else _union(placed)
    if all(kind in {"whole", "range"} for kind, _ in returns):
        cover = _union(value for _, value in returns)
        if model is not None:
            cover = _intersect(cover, model)
    elif model is not None and all(
        kind == "short" and value == sum(b - a for a, b in model)
        for kind, value in returns
    ):
        cover = model
    else:
        return None
    gaps, at = [], 0
    for start, end in cover:
        if at < start:
            gaps.append([at, start])
        at = end
    if at < len(piece.body):
        gaps.append([at, len(piece.body)])
    return gaps


def _locate(body: bytes, data: bytes) -> tuple[int, int] | None:
    """Where `data` sits in `body`, if exactly once."""
    if not data:
        return 0, 0
    at = body.find(data)
    if at < 0 or body.find(data, at + 1) >= 0:
        return None
    return at, at + len(data)


def _union(ranges) -> list[tuple[int, int]]:
    merged: list[tuple[int, int]] = []
    for start, end in sorted(r for r in ranges if r[0] < r[1]):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def _intersect(left, right) -> list[tuple[int, int]]:
    return _union(
        (max(a, c), min(b, d))
        for a, b in left
        for c, d in right
        if max(a, c) < min(b, d)
    )


# --------------------------------------------------------------------------- #
# One series
# --------------------------------------------------------------------------- #
SERIES = ("full", "skip") + tuple(
    f"{size}-{n}" for size in (300000, 600000, 1000000) for n in (1, 2, 3)
)
PROFILE = ("cli", "version", "model", "effort", "route", "shape")
# Each observation's only consistent trial outcome and credit.
OBSERVATIONS = {
    "whole": ("demonstrated", True),
    "omitted": ("insufficient", False),
    "clipped": ("limitation", False),
    "no-channel": ("insufficient", False),
    "timeout": ("insufficient", False),
    "lost": ("insufficient", False),
    "ambiguous": ("insufficient", False),
}
CHANNELS = ("events", "session", "semantics")
STATUSES = frozenset({"downstream", "upstream", "absent", "disabled", "unknown"})
# The launch flag that disables each adapter's session source, as the
# production command builders pass it. Antigravity passes none.
SESSION_FLAGS = {"claude": "--no-session-persistence", "codex": "--ephemeral"}


def summarize_series(*, profile, controls, records, stop, checks):
    """The AC-11 conclusion for one CLI, version, settings and fixture shape.

    The records must be the ordered schedule through `stop`, the first missed
    measurement, and always both probes. A confirmed directed omission is a
    successful probe. Every inconsistency, unresolved channel check, failed
    or missing control and timeout, lost or ambiguous case leaves the series
    pending. Only an all-whole series earns credit. A clipped stop is a
    limitation. An absent channel at the full probe, with both probes and
    every channel check resolved and none downstream, is unverifiable under
    D6 and D10 for this exact profile. The caller binds the controls to the
    current adapter and evaluator revisions.
    """
    pending: list[str] = []
    required = SERIES
    if stop in SERIES:
        required = SERIES[: max(SERIES.index(stop) + 1, 2)]
    elif stop is not None:
        pending.append(f"stop {stop!r} is not a scheduled case")
    if not (
        isinstance(profile, Mapping)
        and sorted(profile) == sorted(PROFILE)
        and all(isinstance(profile[k], str) and profile[k] for k in PROFILE)
    ):
        pending.append(
            "the profile must name cli, version, model, effort, route, shape"
        )
        profile = {}
    if not isinstance(controls, Mapping) or set(controls) != set(range(1, 15)):
        pending.append("controls must report exactly AC-12 rows 1 to 14")
    elif failed := [row for row in sorted(controls) if controls[row] is not True]:
        pending.append(f"AC-12 controls {failed} did not pass")
    rows = [r if isinstance(r, Mapping) else {} for r in records]
    cases = [row.get("case") for row in rows]
    if cases != list(required):
        pending.append(f"cases {cases} are not the required prefix {list(required)}")
    for row in rows:
        pending += _record_problems(row, profile)
    missed = next(
        (
            row.get("case")
            for row in rows
            if row.get("observation")
            != ("omitted" if row.get("case") == "skip" else "whole")
        ),
        None,
    )
    if missed != stop:
        pending.append(f"stop {stop!r} is not the first missed case {missed!r}")
    statuses = _channel_statuses(profile.get("cli"), checks, pending)
    final = next((r.get("observation") for r in rows if r.get("case") == stop), None)
    downstream = "downstream" in statuses
    if any(row.get("observation") == "whole" for row in rows) and not downstream:
        pending.append("a whole observation needs an independent downstream source")
    if final == "no-channel" and downstream:
        pending.append("an available downstream source was not exercised")
    reasons = pending
    if pending:
        outcome = "pending"
    elif stop is None:
        outcome = "demonstrated"
    elif final == "clipped":
        outcome = "limitation"
        reasons = [f"{stop}: a clipped return limits this profile and shape only"]
    elif final == "no-channel":
        outcome = "unverifiable"
        reasons = [
            "D6/D10: no checked source can attest the model request after "
            "shortening for this exact profile",
            *(f"{c['source']} ({c['status']}): {c['evidence']}" for c in checks),
        ]
    else:
        outcome = "pending"
        reasons = [f"{stop}: {final!r} supports no conclusion"]
    return dict(
        outcome=outcome,
        credited=outcome == "demonstrated",
        required=list(required),
        untested=list(SERIES[len(required) :]),
        reasons=reasons,
    )


def _record_problems(row: Mapping, profile: Mapping) -> list[str]:
    case, observation = row.get("case"), row.get("observation")
    problems = [
        f"{case}: {key} differs from the profile"
        for key in PROFILE
        if row.get(key) != profile.get(key)
    ]
    if observation not in OBSERVATIONS:
        return [*problems, f"{case}: unknown observation {observation!r}"]
    if (row.get("outcome"), row.get("credited")) != OBSERVATIONS[observation]:
        problems.append(f"{case}: outcome and credit contradict {observation}")
    if observation in {"timeout", "lost", "ambiguous"}:
        problems.append(f"{case}: {observation}")
    elif (case == "skip") != (observation == "omitted"):
        problems.append(f"{case}: only a directed skip is a confirmed omission")
    elif observation == "no-channel" and case != "full":
        problems.append(f"{case}: an absent channel must stop at the full probe")
    return problems


def _channel_statuses(cli, checks, pending: list[str]) -> set[str]:
    """Each candidate source's status, once each and fully documented."""
    if isinstance(checks, (str, bytes)) or not isinstance(checks, Sequence):
        pending.append("channel checks must be a list")
        return set()
    sources = [c.get("source") if isinstance(c, Mapping) else None for c in checks]
    if sorted(map(str, sources)) != sorted(CHANNELS):
        pending.append(f"channel checks {sources} must cover {list(CHANNELS)} once")
    statuses = set()
    for check in checks:
        if not isinstance(check, Mapping):
            continue
        source, status = check.get("source"), check.get("status")
        flag = check.get("disabled_by")
        expected = SESSION_FLAGS.get(cli) if source == "session" else None
        evidence = check.get("evidence")
        if not isinstance(evidence, str) or not evidence.strip():
            pending.append(f"{source}: the check is undocumented")
        if status in {"unknown", "disabled"} or status not in STATUSES:
            pending.append(f"{source}: status {status!r} leaves the source unresolved")
        elif flag != expected:
            pending.append(f"{source}: disabled_by must be {expected!r}, not {flag!r}")
        elif flag and status == "downstream":
            # As qualification_evidence: a disabled source observes nothing,
            # whatever any other source shows.
            pending.append(f"{source}: disabled by {flag}, it cannot be downstream")
        statuses.add(status)
    return statuses
