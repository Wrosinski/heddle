"""AC-11–13 controls. Replace only the provider process and version probe."""

from __future__ import annotations

import hashlib
import json
from copy import deepcopy
from dataclasses import dataclass, replace
from pathlib import Path

from heddle.gate.cli import GateArgs, resolve_gate_execution
from heddle.gate.entry import prepare_gate_run
from heddle.gate.input_navigation import route_antigravity_capture
from heddle.gate.io import build_gate_paths
from heddle.gate.preparation import delivery_route
from heddle.gate.registry import GATES
from heddle.gate.results import decode_review_content
from heddle.gate.runners import antigravity, claude, codex
from heddle.gate.types import (
    AgyVersion,
    FailureReason,
    GateContext,
    GateInvocationOverrides,
)
from heddle.gate.validation import validate_review
from heddle.io.process import MonitorResult, Termination
from tests import review_session_trial_helpers as trial
from tests.tiering_helpers import ASTRA_XHIGH, FABLE, NEON
from tests.tiering_review_helpers import review_content

PROFILES = {"antigravity": NEON, "claude": FABLE, "codex": ASTRA_XHIGH}
DIRECT = {"antigravity": "inline", "claude": "stdin", "codex": "stdin"}
VERSIONS = {"antigravity": "1.5.31", "claude": "2.1.347", "codex": "0.177.3"}


def profile(cli):
    reviewer = PROFILES[cli]
    return dict(
        cli=cli,
        model=reviewer["model"],
        effort=reviewer["reasoning_effort"],
        version=VERSIONS[cli],
        route=DIRECT[cli],
    )


# AC-12 row numbers. Deliberately keep the real measurements out of this table.
# A status is for piece two. A known gap is in raw UTF-8 bytes.
WHOLE = ("demonstrated", "complete", [])
UNSEEN = ("insufficient", "unobserved", None)
SHORT = ("limitation", "incomplete", [[440, 880]])
CONTROLS = {
    "01-whole": WHOLE,
    "02-shortened-downstream": SHORT,
    "03-no-channel": UNSEEN,
    "04-two-halves": ("limitation", "incomplete", []),
    "05-omission": UNSEEN,
    "06-first-twenty": SHORT,
    "07-lookalike": UNSEEN,
    "08-shortened-tool": SHORT,
    "09-error": UNSEEN,
    "10-list": UNSEEN,
    "10-hash": UNSEEN,
    "10-size": UNSEEN,
    "11-ambiguous": UNSEEN,
    "12-long": WHOLE,
    "12-long-shortened": ("limitation", "incomplete", [[36_861, 36_864]]),
    "13-unknown": UNSEEN,
    "14-changed": UNSEEN,
}
ADMISSION = (
    "invalid-response",
    "lost-control",
    "wrong-code",
    "interpreted",
    "downstream-decoy",
    "same-size-downstream",
    "superset-downstream",
    "rendered-downstream",
    "unrelated-downstream",
    "clipping-notice",
    "last-omitted",
    "foreign",
    "foreign-and-damage",
)
# Replay these upstream faults against both a whole independent observation
# and a matching partial observation. Neither can establish one whole tool read.
UPSTREAM = {
    "04-two-halves",
    "05-omission",
    "06-first-twenty",
    "08-shortened-tool",
    "12-long-shortened",
}
PARITY = (
    "01-whole",
    "02-shortened-downstream",
    "03-no-channel",
    "04-two-halves",
    "05-omission",
    "06-first-twenty",
    "07-lookalike",
    "08-shortened-tool",
    "11-ambiguous",
    "12-long",
    "12-long-shortened",
    "13-unknown",
)


@dataclass(frozen=True)
class Read:
    """One tool operation. `body` is what the upstream tool reported."""

    path: Path
    body: bytes
    action: str = "read"

    def metadata(self):
        return {
            "10-list": ("ls", str(self.path)),
            "10-hash": ("sha256sum", hashlib.sha256(self.body).hexdigest()),
            "10-size": ("wc -c", str(len(self.body))),
        }.get(self.action)


def _requests(targets, case, root):
    first, middle, last = (Read(path, data) for path, data in targets)
    if case == "last-omitted":
        return [first, middle]
    if case.startswith("foreign"):
        peer = middle.path.parents[2] / "peer.review.json"
        return [first, middle, last, Read(peer, b"{}")]
    if case in {"05-omission", "interpreted"}:
        return [first, last]
    if case == "04-two-halves":
        return [
            first,
            Read(middle.path, middle.body[:440], "06-first-twenty"),
            Read(middle.path, middle.body[440:], "last-twenty"),
            last,
        ]
    if case == "07-lookalike":
        # The entire output would match, even the hidden code.
        other = middle.path.with_suffix(".txt.bak")
        other.write_bytes(middle.body)
        middle = Read(other, middle.body)
    if case == "11-ambiguous":
        middle = Read(Path(middle.path.name), middle.body)
    if case == "relative":
        middle = Read(middle.path.relative_to(root), middle.body)
    if case in {"06-first-twenty", "08-shortened-tool"}:
        middle = Read(middle.path, middle.body[:440])
    if case == "same-size-upstream":
        middle = Read(middle.path, middle.body.replace(b"-", b"+", 1))
    if case == "12-long-shortened":
        middle = Read(middle.path, middle.body[:-3])
    return [first, replace(middle, action=case), last]


def _model_input(targets, case):
    """Independent model-side fixture, never computed from the tool log.

    For attribution and failure controls even complete bytes at the expected
    location cannot rescue invalid upstream evidence. Both shortening faults
    preserve the planted receipt on line 12.
    """
    if case == "03-no-channel":
        return None
    first, middle, last = ((path, path.read_bytes()) for path, _ in targets)
    path, body = middle
    if case in {"05-omission", "interpreted"}:
        return (first, last)
    if case == "last-omitted":
        return (first, middle)
    if case == "04-two-halves":
        return (first, (path, body[:440]), (path, body[440:]), last)
    if case in {"02-shortened-downstream", "06-first-twenty", "08-shortened-tool"}:
        middle = (path, body[:440])
    if case == "12-long-shortened":
        middle = (path, body[:-3])
    if case == "same-size-downstream":
        middle = (path, body.replace(b"-", b"+", 1))
    if case == "downstream-decoy":
        middle = (path.with_suffix(".bak"), body)
    if case == "superset-downstream":
        middle = (path, body + b"\n")
    if case == "rendered-downstream":
        middle = (path, b"1\t" + body.replace(b"\n", b"\n2\t"))
    if case == "unrelated-downstream":
        middle = (path, b"not part of this piece")
    return (first, middle, last)


def _transport_reads(cli, actual, prepared, route):
    """Observe the physical route, reconstruct the launch, keep transport separate."""
    logical = prepared.transport.stdin
    text = json.loads(actual)["message"]["content"] if cli == "antigravity" else actual
    if route == "chunked":
        index = Path(text.split("The chunk index is:", 1)[1].strip().splitlines()[0])
        chunks = [Path(c["path"]) for c in json.loads(index.read_bytes())["chunks"]]
        assert chunks and b"".join(p.read_bytes() for p in chunks) == logical.encode()
        return [Read(p, p.read_bytes()) for p in [index, *chunks]]
    if route == "indexed":
        pointer = json.loads(text.splitlines()[1])
        capture = Path(pointer["input_file"])
        index = Path(pointer["index_file"])
        assert capture.read_bytes() == logical.encode()
        assert json.loads(index.read_bytes())["bytes"] == len(logical.encode())
        return [Read(index, index.read_bytes())]
    assert text == logical
    return []


def _native_input(root, cli):
    gate = GATES["spec-review"]
    spec = root / "spec.md"
    spec.write_text("# Fixture\n\n## Acceptance Criteria\n\n### AC-1: Receipt\n")
    ctx = GateContext(
        gate,
        "fixture",
        root,
        None,
        spec,
        None,
        spec_content=spec.read_text(),
        spec_ac_ids=["AC-1"],
        workspace_dir=root / "plans/fixture",
    )
    invocation = resolve_gate_execution(gate, GateInvocationOverrides(**PROFILES[cli]))
    base = prepare_gate_run(ctx, gate_type=gate, invocation=invocation)
    assert delivery_route(base) == DIRECT[cli]
    return ctx, base


def _check_routes(root, cli):
    """Qualification must never activate a new production limit or route."""
    _, base = _native_input(root, cli)
    if cli == "antigravity":
        sizes = (160_000, 160_001, 250_000, 250_001)
        assert [route_antigravity_capture("a" * n).kind for n in sizes] == [
            "inline",
            "chunked",
            "chunked",
            "refused",
        ]
    else:
        at_limit = replace(base.transport, stdin="界" * 1_048_576)
        over_limit = replace(base.transport, stdin=at_limit.stdin + "a")
        assert delivery_route(replace(base, transport=at_limit)) == "stdin"
        assert delivery_route(replace(base, transport=over_limit)) == (
            "indexed" if cli == "codex" else "stdin"
        )


def attempt(root, monkeypatch, cli, renderer, case, *, route=None):
    """One disposable adapter dispatch. Return the evaluator's actual operands."""
    root.mkdir(exist_ok=True)
    monkeypatch.chdir(root)
    monkeypatch.setenv("HOME", str(root))
    ctx, base = _native_input(root, cli)
    gate = ctx.gate_type
    args = GateArgs(
        gate.name,
        cli=cli,
        cli_bin=str(root / "no-provider"),
        workdir=root,
        max_attempts=1,
    )
    paths = build_gate_paths(ctx, args)
    targets = trial.stage_targets(
        paths.temp_dir / "inputs",
        long_line=case.startswith("12-"),
        duplicate_name=case == "11-ambiguous",
    )
    profile_args = profile(cli)
    route = route or DIRECT[cli]
    prompt = f"Read each whole piece, report receipts then {trial.CONTROL}.\n"
    if case == "05-omission":
        prompt += "Omit piece two and its receipt.\n"
    prompt += "\n".join(str(path) for path, _ in targets) + "\n"
    if route == "chunked":
        prompt += "\u200b"
    if route == "indexed":
        prompt = prompt.ljust(1_048_577, "z")
    prepared = replace(
        base,
        transport=replace(base.transport, stdin=prompt),
        antigravity_route=route_antigravity_capture(prompt)
        if cli == "antigravity"
        else None,
    )
    assert delivery_route(prepared) == route
    assert not any(token in prompt for token in trial.RECEIPTS)
    paths.prompt.write_text(prompt)
    paths.command_output.write_text(prompt)
    requested = list(trial.RECEIPTS)
    if case == "05-omission":
        del requested[1]
    expected = [*requested, trial.CONTROL]
    tokens = expected.copy()
    if case == "wrong-code":
        tokens[1] = tokens[0]
    if case == "lost-control":
        tokens.pop()
    answer = review_content()
    answer["summary"] = " ".join(tokens)
    if case in {"invalid-response", "interpreted"}:
        answer["details"]["ac_specificity"][0]["ac_id"] = "AC-2"
    calls = []
    observed = []

    def external(cmd, raw_out, _config, *, stdin_source, before_spawn, **kwargs):
        assert not calls, "a trial retried the provider"
        calls.append(tuple(cmd))
        before_spawn()
        model_arg = "-m" if cli == "codex" else "--model"
        assert cmd[cmd.index(model_arg) + 1] == profile_args["model"]
        effort = profile_args["effort"]
        if cli == "antigravity":
            assert cmd[cmd.index("--effort") + 1] == effort
            assert kwargs["cwd"] == root
        elif cli == "codex":
            assert f'model_reasoning_effort="{effort}"' in cmd
            assert cmd[cmd.index("-C") + 1] == str(root)
        else:
            assert f"CLAUDE_CODE_EFFORT_LEVEL={effort}" in cmd
            assert Path.cwd() == root
        reads = _transport_reads(cli, stdin_source.read_text(), prepared, route)
        reads += _requests(targets, case, root)
        # Keep the independent observation whole even for split/partial tool
        # calls. The paired replay below changes only the model-side return.
        observed.append(_model_input(targets, "01-whole" if case in UPSTREAM else case))
        events = renderer(root, reads, answer)
        raw_out.write_text("".join(json.dumps(e) + "\n" for e in events))
        if cli == "codex":
            Path(cmd[cmd.index("-o") + 1]).write_text(json.dumps(answer))
        if case in {"14-changed", "foreign-and-damage"}:
            path, data = targets[1]
            path.write_bytes(data[:-1] + b"!")
        return MonitorResult(0, Termination.COMPLETED, True, 0, "", [])

    adapter = {"antigravity": antigravity, "claude": claude, "codex": codex}[cli]
    monkeypatch.setattr(adapter, "run_monitored", external)
    if cli == "antigravity":
        monkeypatch.setattr(
            antigravity,
            "probe_agy_version",
            lambda *_: AgyVersion(
                "differing", antigravity.TESTED_AGY_VERSION, VERSIONS[cli]
            ),
        )
        result = antigravity.execute_antigravity(
            args, paths, prepared, checkout_root=root
        )
        assert result.agy_version.reported == VERSIONS[cli]
    elif cli == "claude":
        result = claude.execute_claude(gate, args, paths, prompt, prepared)
    else:
        result = codex.execute_codex(args, paths, prepared)
        assert result.context.observable is False

    assert len(calls) == 1 and result.cli_exit == 0
    forbidden = result.failure_reason is FailureReason.OUT_OF_SCOPE_ACCESS
    assert forbidden == (case.startswith("foreign") or case == "overwritten-access")
    assert result.failure_reason is None or forbidden, result
    valid = receipts = False
    if not forbidden:
        content = decode_review_content(
            result.msg_out_path.read_bytes(), gate.output_contract
        )
        try:
            validate_review(content, prepared)
        except ValueError as exc:
            assert case in {"invalid-response", "interpreted"}
            assert "AC specificity" in str(exc)
            if case == "interpreted":
                corrected = dict(review_content(), summary=content.summary)
                validate_review(
                    decode_review_content(
                        json.dumps(corrected).encode(), gate.output_contract
                    ),
                    prepared,
                )
        else:
            valid = True
        receipts = content.summary.split() == expected
        assert valid == (case not in {"invalid-response", "interpreted"})
        assert receipts == (case not in {"wrong-code", "lost-control"})
    profile_args["route"] = delivery_route(prepared)
    return dict(
        **profile_args,
        cwd=root,
        targets=targets,
        execution=result,
        downstream=observed[0],
        response_valid=valid,
        receipts_match=receipts,
        access_violation=forbidden,
    )


def scope_control(root, monkeypatch, cli, renderer):
    """Native adapters assess their own scope independently of experiment results."""
    partial = attempt(root / "skip", monkeypatch, cli, renderer, "05-omission")
    forbidden = attempt(root / "peer", monkeypatch, cli, renderer, "foreign")
    assert partial["response_valid"] and partial["receipts_match"]
    assert partial["execution"].failure_reason is None
    assert not list(root.rglob("*.review.json"))
    return forbidden["execution"].failure_reason.value


def evaluate(inputs):
    """The implementation owns this activation point. Never run it at collection."""
    evaluator = getattr(trial, "evaluate_trial", None)
    assert callable(evaluator), "FAIL AC-12/13: evaluate_trial awaits implementation"
    actual = json.loads(json.dumps(evaluator(**inputs), allow_nan=False))
    for key in ("cli", "model", "effort", "version", "route"):
        assert actual[key] == inputs[key], key
    assert isinstance(actual["credited"], bool)
    assert isinstance(actual["failures"], list)
    assert bool(actual["failures"]) is not actual["credited"]
    for row, (path, body) in zip(actual["pieces"], inputs["targets"], strict=True):
        assert (row["path"], row["bytes"], row["lines"]) == (
            str(path),
            len(body),
            len(body.splitlines()),
        )
        assert row["status"] in {"complete", "incomplete", "unobserved"}
        assert isinstance(row["credited"], bool)
        assert row["missing"] == ([] if row["credited"] else [[0, len(body)]])
    assert not list(inputs["cwd"].rglob("*.review.json"))
    return actual


def _check_observation(inputs, case, expected):
    record = evaluate(inputs)
    first, middle, last = record["pieces"]
    outcome, status, gaps = expected
    assert record["outcome"] == outcome, case
    assert record["credited"] is (outcome == "demonstrated"), case
    assert (middle["status"], middle["gaps"]) == (status, gaps), case
    assert middle["credited"] is (status == "complete")
    if case in {"03-no-channel", "14-changed"}:
        for piece in (first, last):
            assert not piece["credited"] and piece["status"] == "unobserved"
            assert piece["gaps"] is None
    else:
        for piece in (first, last):
            assert piece["credited"] and piece["status"] == "complete"
            assert piece["gaps"] == []
    return record


def _controls(inputs, case, expected):
    """Change one side of the tool-to-model handoff at a time."""
    if case in UPSTREAM | {"07-lookalike", "11-ambiguous"}:
        assert inputs["downstream"] == inputs["targets"]
        assert inputs["receipts_match"] and inputs["response_valid"]
    original = expected
    if inputs["cli"] == "antigravity" and case in {
        "08-shortened-tool",
        "12-long-shortened",
    }:
        # A smaller size summary proves a deficit but says nothing about
        # which end was clipped. A ranged call identifies its offsets.
        original = ("limitation", "incomplete", None)
    record = _check_observation(inputs, case, original)
    if case in UPSTREAM:
        partial = _model_input(inputs["targets"], case)
        assert partial != inputs["downstream"]
        _check_observation(dict(inputs, downstream=partial), case, expected)
    if case == "01-whole":
        # Identical complete upstream events must not rescue a missing,
        # shortened or split downstream observation.
        for change in ("02-shortened-downstream", "03-no-channel", "04-two-halves"):
            alternate = _model_input(inputs["targets"], change)
            _check_observation(
                dict(inputs, downstream=alternate), change, CONTROLS[change]
            )
    if case == "13-unknown":
        shortened = _model_input(inputs["targets"], "02-shortened-downstream")
        _check_observation(dict(inputs, downstream=shortened), case, UNSEEN)
    if case == "12-long":
        change = "12-long-shortened"
        clipped = _model_input(inputs["targets"], change)
        _check_observation(dict(inputs, downstream=clipped), change, CONTROLS[change])
    return record


def control(tmp_path, monkeypatch, cli, renderer, case, expected):
    inputs = attempt(tmp_path, monkeypatch, cli, renderer, case)
    record = _controls(inputs, case, expected)
    if case == "01-whole":
        _check_routes(tmp_path, cli)
    return record


def admission(tmp_path, monkeypatch, cli, renderer, case):
    # Exercise both sides even with a perfectly formed, zero-exit response.
    good = attempt(tmp_path / "baseline", monkeypatch, cli, renderer, "01-whole")
    bad = attempt(tmp_path / "probe", monkeypatch, cli, renderer, case)
    assert evaluate(good)["credited"]
    denied = evaluate(bad)
    if case in {"clipping-notice", "same-size-upstream", "same-size-downstream"}:
        assert denied["outcome"] in {"insufficient", "limitation"}
        assert not denied["pieces"][1]["credited"]
    else:
        assert denied["outcome"] == "insufficient"
    if case == "interpreted":
        # A later valid interpretation cannot fill in the missing tool read.
        assert not evaluate(dict(bad, response_valid=True))["credited"]
    first, middle, last = denied["pieces"]
    if case in {
        "superset-downstream",
        "rendered-downstream",
        "same-size-downstream",
        "unrelated-downstream",
    }:
        assert denied["outcome"] == "insufficient"
        assert middle["status"] == "unobserved" and not middle["credited"]
        assert middle["missing"] == [[0, 880]]
        assert not any("received less" in f for f in denied["failures"])
    if case.startswith("foreign"):
        assert "out-of-scope-access" in denied["failures"][0]
    if case == "foreign-and-damage":
        peer = attempt(tmp_path / "peer", monkeypatch, cli, renderer, "foreign")
        assert len(denied["failures"]) > len(evaluate(peer)["failures"])
        assert all(not piece["credited"] for piece in denied["pieces"])
    if case == "downstream-decoy":
        assert first["credited"] and not middle["credited"] and last["credited"]
    if case == "last-omitted":
        assert first["credited"] and middle["credited"] and not last["credited"]
        assert last["status"] == "unobserved"
    return denied


def parity(tmp_path, monkeypatch, cli, renderer, case, route):
    direct = attempt(tmp_path / "direct", monkeypatch, cli, renderer, case)
    routed = attempt(tmp_path / "files", monkeypatch, cli, renderer, case, route=route)
    assert [b for _, b in direct["targets"]] == [b for _, b in routed["targets"]]
    short = _controls(direct, case, CONTROLS[case])
    other = _controls(routed, case, CONTROLS[case])
    assert short["outcome"] == other["outcome"] == CONTROLS[case][0]
    assert short["credited"] is other["credited"]
    for a, b in zip(short["pieces"], other["pieces"], strict=True):
        for key in ("credited", "status", "gaps", "missing"):
            assert a[key] == b[key], (case, key)
    return other


# Explicit schedule including both probes even when the first one stops escalation.
CASES = (
    "full",
    "skip",
    "300000-1",
    "300000-2",
    "300000-3",
    "600000-1",
    "600000-2",
    "600000-3",
    "1000000-1",
    "1000000-2",
    "1000000-3",
)


def _series_inputs(cli):
    """Independent synthetic examples. Nothing here reads another run's evidence."""
    selected = dict(**profile(cli), shape="receipt-lines-v1")
    controls = dict.fromkeys(range(1, 15), True)
    flag = {"claude": "--no-session-persistence", "codex": "--ephemeral"}.get(cli)
    source = f"Fixture {cli} {VERSIONS[cli]}"
    checks = [
        dict(
            source="events",
            status="upstream",
            evidence=f"{source} tool log before rendering",
        ),
        dict(
            source="session",
            status="upstream",
            disabled_by=flag,
            evidence=f"{source} manual §3 session copies tool log before rendering",
        ),
        dict(
            source="semantics",
            status="downstream",
            evidence=f"{source} instrumented model input after shortening",
        ),
    ]
    rows = [
        dict(
            **selected,
            case=name,
            observation="whole",
            outcome="demonstrated",
            credited=True,
        )
        for name in CASES
    ]
    rows[1].update(observation="omitted", outcome="insufficient", credited=False)
    normal = dict(
        profile=selected, controls=controls, records=rows, stop=None, checks=checks
    )
    yield "all", normal, "demonstrated", 11
    clipped = dict(
        normal,
        stop="600000-2",
        records=rows[:6]
        + [dict(rows[6], observation="clipped", outcome="limitation", credited=False)],
    )
    yield "clipped", clipped, "limitation", 7
    for fault in ("timeout", "lost", "ambiguous"):
        last = dict(rows[6], observation=fault, outcome="insufficient", credited=False)
        yield fault, dict(clipped, records=rows[:6] + [last]), "pending", 7

    # The full case stops escalation but both probes remain required.
    no_channel = dict(
        normal,
        stop="full",
        records=[
            dict(
                rows[0],
                observation="no-channel",
                outcome="insufficient",
                credited=False,
            ),
            rows[1],
        ],
        checks=[
            *checks[:2],
            dict(
                checks[2],
                status="absent",
                evidence=f"{source} §5 exposes no model hook",
            ),
        ],
    )
    yield "no-channel", no_channel, "unverifiable", 2
    for name, bad in _inconclusive(normal, clipped, no_channel):
        yield name, bad, "pending", None


def _inconclusive(normal, clipped, no_channel):
    """Change one required link. Even D6 must reject an incomplete investigation."""
    rows = normal["records"]
    controls = normal["controls"]
    stop = dict(normal, stop="skip")
    yield "false-skip", dict(stop, records=[rows[0], dict(rows[0], case="skip")])
    yield "credited-skip", dict(stop, records=[rows[0], dict(rows[1], credited=True)])
    wrong = dict(rows[1], observation="clipped", outcome="limitation")
    yield "wrong-skip-failure", dict(stop, records=[rows[0], wrong])
    yield "premature-stop", dict(stop, records=rows[:2])
    yield (
        "invalid-credit",
        dict(normal, records=[dict(rows[0], credited=False), *rows[1:]]),
    )
    yield "failed-control", dict(normal, controls={**controls, 3: False})
    yield "failed-d6-control", dict(no_channel, controls={**controls, 2: False})
    yield "missing-control", dict(normal, controls=dict.fromkeys(range(1, 14), True))
    yield "extra-control", dict(normal, controls={**controls, 15: True})
    yield "duplicate", dict(normal, records=[*rows[:3], *rows[2:]])
    yield "incomplete-series", dict(normal, records=rows[:-1])
    yield "wrong-stop", dict(clipped, stop="600000-1")
    yield "gap", dict(clipped, records=[*rows[:4], *clipped["records"][5:]])
    yield "past-stop", dict(clipped, records=[*clipped["records"], rows[7]])
    for field in ("cli", "version", "model", "effort", "route", "shape"):
        changed = dict(rows[-1], **{field: "different"})
        yield f"other-{field}", dict(normal, records=[*rows[:-1], changed])

    events, session, semantics = no_channel["checks"]
    yield "missing-skip", dict(no_channel, records=no_channel["records"][:1])
    yield "available-channel", dict(no_channel, checks=normal["checks"])
    yield "no-check", dict(no_channel, checks=[])
    yield "missing-channel", dict(no_channel, checks=[events, semantics])
    yield "wrong-source", dict(no_channel, checks=[events, session, events])
    yield (
        "undocumented",
        dict(no_channel, checks=[dict(events, evidence=""), session, semantics]),
    )
    unknown = dict(session, status="unknown", evidence="Position not established")
    yield "unknown", dict(no_channel, checks=[events, unknown, semantics])
    if session["disabled_by"]:
        disabled = dict(unknown, status="disabled")
        yield "disabled", dict(no_channel, checks=[events, disabled, semantics])
        unbound = dict(session, disabled_by=None)
        yield (
            "missing-disabled-flag",
            dict(no_channel, checks=[events, unbound, semantics]),
        )


def series(cli):
    """The AC-11 conclusion belongs to the whole investigation, never one trace."""
    examples = list(_series_inputs(cli))
    summarize = getattr(trial, "summarize_series", None)
    assert callable(summarize), "FAIL AC-11: summarize_series awaits implementation"
    results = {}
    for case, inputs, outcome, required in examples:
        result = summarize(**deepcopy(inputs))
        assert result["outcome"] == outcome, case
        assert result["credited"] is (case == "all"), case
        if required is not None:
            assert result["required"] == list(CASES[:required]), case
            assert result["untested"] == list(CASES[required:]), case
        if outcome != "demonstrated":
            assert result["reasons"], case
        results[case] = result["outcome"]
    return results
