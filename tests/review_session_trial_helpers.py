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
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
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
    # (terminal event position, kind, value): kind is whole or range with a
    # byte window, short with the reported byte total, or unknown.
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

    A piece is complete only when one recognized whole read_file return of
    its exact `Path`, as written, pairs in order with an independent
    model-side return of its exact bytes and the return counts agree. Every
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
    recorded as supplied: the stream shows neither.
    """
    if cli != "antigravity":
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
    causes = _read_antigravity(pieces, Path(cwd), execution, model, version, access)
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
        rows.append(
            dict(
                path=str(piece.path),
                bytes=len(piece.body),
                lines=len(piece.body.splitlines()),
                status=status,
                credited=credited,
                missing=[] if credited else [[0, len(piece.body)]],
                gaps=gaps,
            )
        )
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
        statuses.add(status)
    return statuses
