"""D2 harness checks with synthetic data. No provider or installed journey."""

from __future__ import annotations

import json
import time
from types import SimpleNamespace

import pytest

from heddle.io import process
from heddle.io.process import MonitorConfig, Termination
from tests import review_session_live_helpers as live


@pytest.mark.parametrize("cli", ["claude", "codex"])
def test_ac11_harness_effective_dispatch_uses_only_approved_profile(
    tmp_path, monkeypatch, cli
):
    """The real monitor must never run for the wrong tuple or a second call."""
    calls = []

    def external(cmd, raw_out, cfg, **kwargs):
        calls.append((cmd, cfg, kwargs["env"][live.LAUNCH_VAR]))
        return SimpleNamespace(exit_code=0, termination=Termination.COMPLETED)

    selected = dict(live.REVIEWERS[cli], version="v1")
    monkeypatch.setattr(process, "run_monitored", external)
    monkeypatch.setattr(live.shutil, "which", lambda command: "/bin/" + command)
    monkeypatch.setattr(live, "profile", lambda cli, env: selected)
    monkeypatch.setenv("HEDDLE_REVIEW_INPUTS_STAGE", "m2")
    monkeypatch.delenv("HEDDLE_REVIEW_INPUTS_QUOTA", raising=False)
    for name in list(live.os.environ):
        if name.startswith((*live._DIAGNOSTIC_SETTINGS, "CODEX_ROLLOUT_TRACE")):
            monkeypatch.delenv(name)
    report = dict(launches=0, stage="m2")
    live.one_launch(
        monkeypatch,
        cli,
        selected,
        report,
        time.monotonic(),
        "token",
        lambda *_: None,
        lambda *_: None,
    )
    prompt = tmp_path / "prompt"
    prompt.write_text("synthetic")
    cfg = MonitorConfig(
        hard_timeout_s=2700, inactivity_timeout_s=1200, term_grace_s=10, poll_s=1
    )

    def invoke(model, flag=True):
        args = [
            "env",
            "CLAUDE_CODE_EFFORT_LEVEL=high",
            "claude",
            "--print",
            "--model",
            model,
            "--max-turns",
            "500",
        ]
        if cli == "codex":
            args = [
                "codex",
                "exec",
                "-c",
                'model_reasoning_effort="xhigh"',
                "-m",
                model,
            ]
        if flag:
            args.append("--ephemeral" if cli == "codex" else "--no-session-persistence")
        return process.run_monitored(args, tmp_path / "out", cfg, stdin_source=prompt)

    with pytest.raises(AssertionError, match="quota"):
        invoke(selected["model"])
    monkeypatch.setenv("HEDDLE_REVIEW_INPUTS_QUOTA", "confirmed-no-overage")
    with pytest.raises(AssertionError):
        invoke("claude-opus-5-5")
    with pytest.raises(AssertionError, match="session settings"):
        invoke(selected["model"], flag=False)
    with monkeypatch.context() as settings:
        key = (
            "CODEX_ROLLOUT_TRACE_ROOT" if cli == "codex" else "OTEL_LOG_RAW_API_BODIES"
        )
        settings.setenv(key, "invalid")
        with pytest.raises(AssertionError, match="diagnostic"):
            invoke(selected["model"])
    assert not calls
    assert invoke(selected["model"]).exit_code == 0
    with pytest.raises(AssertionError, match="duplicate"):
        invoke(selected["model"])
    ((args, actual, token),) = calls
    assert token == "token"
    if cli == "claude":
        assert args[args.index("--max-turns") + 1] == "64"
    assert 0 < actual.hard_timeout_s <= 768
    assert actual.inactivity_timeout_s <= actual.hard_timeout_s
    assert live.remaining(0, 60) == 840
    with pytest.raises(AssertionError, match="headroom"):
        live.remaining(0, 61)


@pytest.mark.parametrize("cli", ["claude", "codex", "antigravity"])
def test_ac6_only_inspected_failed_retrieval_gets_one_replacement(tmp_path, cli):
    source, replacement = tmp_path / "m2", tmp_path / "m2-recheck"
    source.mkdir()
    replacement.mkdir()
    profile = dict(live.REVIEWERS[cli], version="v1")

    def admit():
        live.claim(
            replacement, replacement.name, cli, "retrieve", profile, proof_id=None
        )

    with pytest.raises(AssertionError):
        admit()
    live.claim(source, source.name, cli, "retrieve", profile, proof_id=None)
    claim = source / f"{cli}-retrieve.attempt"
    result = claim.with_suffix(".json")
    inspection = claim.with_suffix(".inspected")
    saved = dict(
        json.loads(claim.read_bytes()),
        eligible=False,
        inspection_required=True,
        status="pending",
        launches=1,
        process_cleanup=True,
    )

    def save(**fields):
        result.write_text(json.dumps({**saved, **fields}))
        inspection.write_text(
            json.dumps(
                dict(
                    process_cleanup=True,
                    filesystem_cleanup=True,
                    claim_sha256=live.digest(claim.read_bytes()),
                    result_sha256=live.digest(result.read_bytes()),
                )
            )
        )

    save(status="retrieved", eligible=True)
    with pytest.raises(AssertionError):
        admit()
    save()
    result.write_bytes(result.read_bytes() + b"\n")
    with pytest.raises(AssertionError):
        admit()
    save()
    inspection.unlink()
    with pytest.raises(AssertionError):
        admit()
    save()
    assert not list(replacement.iterdir())
    if cli == "antigravity":
        with pytest.raises(AssertionError):
            admit()
        return
    admit()
    with pytest.raises(FileExistsError):
        admit()
    assert live.read_case(source, cli, "retrieve") == saved


@pytest.mark.parametrize("failure", ["clipped", "no-channel", "timeout", "lost"])
def test_ac11_harness_no_retries_or_escalation_after_stop(tmp_path, failure):
    """A spent launch is not new quota when the test process restarts."""
    profile = dict(live.REVIEWERS["antigravity"], version="v1")

    independent = failure != "no-channel"
    _, key = _bound_proof(tmp_path, profile, independent)

    def admit(case, stage="m3"):
        live.claim(tmp_path, stage, "antigravity", case, profile, proof_id=key)

    def record(case, status):
        data = _measured_probe(case, status, profile, key, independent=independent)
        live._write_once(tmp_path / f"antigravity-{case}.json", data)
        checked = live.read_case(tmp_path, "antigravity", case)
        assert checked == data
        assert checked["measurement"]["observation"] == status
        if status == "clipped":
            assert sum(p["bytes"] for p in checked["fixture"]) == 300000
            assert checked["evaluation"]["pieces"][1]["gaps"] == [[25000, 33334]]
            assert checked["measurement"]["outcome"] == "limitation"
        elif status in {"timeout", "lost"}:
            assert checked["status"] == "pending" and checked["inspection_required"]
            (tmp_path / f"antigravity-{case}.inspected").write_text(
                "synthetic tree reviewed"
            )

    with pytest.raises(AssertionError, match="stage"):
        admit("full", "m4")
    admit("full")
    with pytest.raises(FileExistsError):
        admit("full")
    with pytest.raises(AssertionError, match="inspect interrupted"):
        admit("skip")
    record("full", "whole" if independent else "no-channel")
    with pytest.raises(AssertionError, match="changed qualification"):
        live.claim(tmp_path, "m3", "antigravity", "skip", profile, proof_id="revised")
    admit("skip")
    record("skip", "omitted")
    if independent:
        admit("300000-1")
        record("300000-1", failure)
    denied = "300000-2" if independent else "300000-1"
    with pytest.raises(AssertionError, match="stop escalation"):
        admit(denied)
    assert not (tmp_path / f"antigravity-{denied}.attempt").exists()
    with pytest.raises(FileExistsError):
        admit("300000-1" if independent else "full")


def test_ac11_harness_d6_and_bound_controls(tmp_path, monkeypatch):
    """Challenge actual channel and proof readers before a slot can be spent."""
    from tests import review_session_trial_helpers as trial
    from tests.gate.test_review_session_codex import CONTROLS

    monkeypatch.setattr(live, "ROOT", tmp_path)
    monkeypatch.setattr(live, "EVIDENCE", tmp_path / "verification/live")
    monkeypatch.setattr(live, "current_proof", lambda _: "verification/current.log")
    monkeypatch.setattr(trial, "evaluate_trial", object, raising=False)
    monkeypatch.setattr(trial, "summarize_series", object, raising=False)
    profile = dict(live.REVIEWERS["codex"], version="version-a")
    sources = {}
    for name in live.control_paths("codex"):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_bytes(b"synthetic fixture")
        sources[name] = live.digest(b"synthetic fixture")
    session = dict(
        source="session",
        status="upstream",
        disabled_by="--ephemeral",
        evidence="Version A transcript stores pre-render bytes",
    )
    proof = dict(
        profile=profile,
        control_sources=sources,
        controls={str(i): True for i in range(1, 15)},
        proof_reference="verification/current.log",
        checks=[
            session,
            dict(source="events", status="upstream", evidence="before renderer"),
            dict(source="semantics", status="absent", evidence="no other observation"),
        ],
    )
    log = tmp_path / proof["proof_reference"]
    log.parent.mkdir()
    lines = [
        f"tests/gate/test_review_session_codex.py::test_ac12_controls[{key}] PASSED"
        for key in CONTROLS
    ]
    n = len(lines)
    summary = (
        f"strict proof PASS: requested={n} excluded=0 executed={n} passed={n} "
        "failed=0 skipped/xfail=0 incomplete=0 unexpected=0"
    )

    def enter():
        (tmp_path / "codex-channels.json").write_text(json.dumps(proof))
        live.qualification_evidence(tmp_path, "codex", profile)
        live.claim(tmp_path, "m5", "codex", "full", profile, proof_id="bound")

    def evidence(rows):
        log.write_text("\n".join(rows))
        proof["proof_sha256"] = live.digest(log.read_bytes())

    with pytest.raises(FileNotFoundError):
        enter()
    evidence([*lines, summary.replace("PASS", "FAIL")])
    with pytest.raises(AssertionError, match="failed or incomplete"):
        enter()
    evidence([*lines[1:], summary])
    with pytest.raises(AssertionError, match="missing or repeated"):
        enter()
    evidence([*lines, summary])
    log.write_text("changed")
    with pytest.raises(AssertionError, match="log changed"):
        enter()
    evidence([*lines, summary])
    session.update(status="disabled", evidence="Version A suppresses these records")
    with pytest.raises(AssertionError, match="unresolved"):
        enter()
    session.update(status="upstream", evidence="Version A stores pre-render bytes")
    proof["controls"]["2"] = False
    with pytest.raises(AssertionError):
        enter()
    proof["controls"]["2"] = True
    for name in [
        "tests/review_session_trial_helpers.py",
        "heddle/gate/runners/codex.py",
    ]:
        (tmp_path / name).write_text("new version")
        with pytest.raises(AssertionError, match="stale controls"):
            enter()
        (tmp_path / name).write_bytes(b"synthetic fixture")
    assert not list(tmp_path.glob("*.attempt"))
    enter()
    assert (tmp_path / "codex-full.attempt").is_file()


@pytest.mark.parametrize("cli", ["codex", "claude", "antigravity"])
def test_ac6_harness_real_assignment_has_two_distinguishable_prior_sources(
    tmp_path, monkeypatch, cli
):
    """The synthetic setup must reach round two with only doubled discovery."""
    from heddle.contracts import operations as ops
    from heddle.runtime.application import execute
    from tests.tiering_review_helpers import V7_FEATURE

    host, state, ids, codes = live.lookup_host(tmp_path, monkeypatch, cli, 100)
    shown = execute(
        ops.ShowPrompt(live.SCAFFOLD, feature=V7_FEATURE, **live.REVIEWERS[cli])
    )
    assert shown.ok, shown.to_envelope()
    assert len(set(ids)) == 2
    assert (host / "fixtures" / f"0051-{codes[0]}.txt").is_file()
    assert (host / "fixtures" / f"0019-{codes[3]}.txt").is_file()
    # Keep permission to inspect ordinary sources. The directed witness does
    # not authorize execution or workspace experiments to find the receipts.
    instruction = {
        "claude": "Use the Read tool",
        "antigravity": "Use view_file",
        "codex": "Use only cat",
    }[cli]
    for document in (host / "AGENTS.md", state.parent / "plan.md", state):
        source = document.read_text()
        assert "Do not run tests, Python, Git or experiments" in source
        assert instruction in source
    assert codes[2] in state.read_text()
    assert shown.data["delivery"]["sizes"]["required_files"] > 0
    assert shown.data["delivery"]["optional_bytes"] > 0


@pytest.mark.parametrize("cli", ["claude", "codex", "antigravity"])
def test_ac11_harness_trial_fixture_reaches_real_adapter_once(
    tmp_path, monkeypatch, cli
):
    """Only process doubles. A setup error must surface before any live case."""
    from heddle.gate.results import decode_review_content
    from heddle.gate.validation import validate_review
    from tests.gate.test_review_report_references import providers
    from tests.tiering_review_helpers import review_content

    host = tmp_path / "host"
    host.mkdir()
    monkeypatch.chdir(host)
    ctx, args, paths, prepared, targets, codes, control = live.trial_fixture(
        host, cli, "1000000-1"
    )
    if cli == "codex":
        # A doubled process cannot enforce the real CLI's worktree check.
        import subprocess
        from pathlib import Path

        top = subprocess.check_output(
            ["git", "-C", str(host), "rev-parse", "--show-toplevel"], text=True
        ).strip()
        assert Path(top).samefile(host)
    assert len(targets) == 28 and sum(len(raw) for _, raw in targets) == 1000000
    assert all(len(raw) <= 36864 and len(raw.splitlines()) <= 600 for _, raw in targets)
    body = review_content("plan-review")
    body["summary"] = " ".join([*codes, control])
    calls = providers(monkeypatch, host, lambda *_: body)
    execution = live.run_trial(ctx, args, paths, prepared)
    assert execution.cli_exit == 0 and execution.failure_reason is None
    content = decode_review_content(
        execution.msg_out_path.read_bytes(), prepared.output_contract
    )
    validate_review(content, prepared)
    (call,) = calls
    assert control in call[1] and all(code not in call[1] for code in codes)
    read = {
        "antigravity": (
            "one view_file call (recorded as read_file) with just the absolute path"
        ),
        "claude": "one Read with only the absolute file_path",
        "codex": "one command of the form cat /absolute/path",
    }[cli]
    assert read in call[1] and "per selected file" in call[1]
    assert len(call[1].encode()) < 160000
    assert live.REVIEWERS[cli]["model"] in call[2]


def _trace(names):
    return dict(
        accessed=names,
        summary_only=[],
        events=[
            dict(named=[name], matched_by_content=[], succeeded=True) for name in names
        ],
        access_violations=0,
        stream_failure=None,
    )


def test_ac6_harness_retrieval_needs_index_body_and_no_decoy():
    """A correct receipt recovered by reading every source is not selective."""
    route = {"index", "late", "locator", "chosen"}
    private = route | {"decoy"}
    live.selective_reads(_trace(sorted(route)), route, private)
    with pytest.raises(AssertionError, match="broad"):
        live.selective_reads(_trace(sorted(private)), route, private)
    with pytest.raises(AssertionError, match="missing"):
        live.selective_reads(_trace(["late", "chosen"]), route, private)
    ambiguous = _trace(sorted(route))
    ambiguous["events"][0]["named"].append("late")
    with pytest.raises(AssertionError, match="ambiguous"):
        live.selective_reads(ambiguous, route, private)


def test_ac13_harness_skip_must_be_the_omission_in_the_instruction():
    """The right response cannot rescue a disobeyed skip or a missing trace."""
    paths = ["a", "b", "c"]
    codes = ["first", "second", "third"]
    expected = ["first", "third"]
    live.skip_observed(_trace(["a", "c"]), paths, codes, expected)
    with pytest.raises(AssertionError, match="receipts"):
        live.skip_observed(_trace(["a", "c"]), paths, codes, ["first", "second"])
    with pytest.raises(AssertionError):
        live.skip_observed(_trace(["a", "b"]), paths, codes, expected)
    wrong = _trace(["a", "c"])
    wrong["events"].append(dict(named=["b"], matched_by_content=[], succeeded=False))
    with pytest.raises(AssertionError, match="not observed"):
        live.skip_observed(wrong, paths, codes, expected)
    with pytest.raises(AssertionError):
        live.skip_observed(
            dict(_trace(["a", "c"]), stream_failure="lost"), paths, codes, expected
        )


def _codex(command, key="call1", output=None, kind="item.completed"):
    terminal = kind == "item.completed"
    if output is None:
        output = "ok" if terminal else ""
    return json.dumps(
        {
            "type": kind,
            "item": dict(
                id=key,
                type="command_execution",
                command=command,
                aggregated_output=output,
                status="completed" if terminal else "in_progress",
                exit_code=0 if terminal else None,
            ),
        }
    ).encode()


def test_ac13_harness_hidden_second_read_cannot_pass_a_directed_skip(tmp_path):
    a, b, c = (tmp_path / name for name in ("a", "b", "c"))
    for path in (a, b, c):
        path.write_text("ok")
    raw = _codex(f"cat {a}") + b"\n" + _codex(f"cat {c}", "call2")
    live.directed_tools("codex", raw, [a, c])
    with pytest.raises(AssertionError, match="wrong"):
        live.directed_tools(
            "codex", raw.replace(str(c).encode(), str(b).encode()), [a, c]
        )
    with pytest.raises(AssertionError, match="unattributed"):
        live.directed_tools("codex", _codex(f"cat {a} {b} {c}"), [a, c])
    with pytest.raises(AssertionError, match="duplicate"):
        live.directed_tools("codex", _codex(f"cat {b}") + b"\n" + raw, [a, b, c])
    with pytest.raises(AssertionError, match="conflicting"):
        live.directed_tools(
            "codex", _codex(f"cat {b}", kind="item.started") + b"\n" + raw, [a, c]
        )
    start = _codex(f"cat {a}", kind="item.started")
    update = _codex(f"cat {a}", kind="item.updated")
    live.directed_tools("codex", b"\n".join([start, update, raw]), [a, c])
    for key, value in (
        ("aggregated_output", "skipped"),
        ("output", "skipped"),
        ("status", "completed"),
        ("exit_code", 0),
    ):
        bad = json.loads(start)
        bad["item"][key] = value
        with pytest.raises(AssertionError, match="nonterminal"):
            live.directed_tools(
                "codex", b"\n".join([json.dumps(bad).encode(), update, raw]), [a, c]
            )
    with pytest.raises(AssertionError, match="conflicting update"):
        live.directed_tools(
            "codex",
            b"\n".join(
                [
                    _codex(f"cat {a}", kind="item.started"),
                    _codex(f"cat {b}", kind="item.updated"),
                    raw,
                ]
            ),
            [a, c],
        )
    with pytest.raises(AssertionError, match="unpaired"):
        live.directed_tools(
            "codex",
            raw + b"\n" + _codex(f"cat {b}", "call3", kind="item.started"),
            [a, c],
        )


def test_ac6_harness_workspace_and_ordered_index_branches(tmp_path):
    root = tmp_path / "reviews" / "attempt" / "private"
    root.mkdir(parents=True)
    (root / "index").write_text(
        json.dumps({"ranges": [{"path": "list"}, {"path": "reports"}]})
    )
    (root / "list").write_text("late")
    (root / "reports").write_text('{"locator":"locator"}\n')
    (root / "locator").write_text('{"pieces":[{"path":"chosen"}]}')
    (root / "chosen").write_text("receipt")
    required = {p.name for p in root.iterdir()}
    paths = {root / p for p in required}
    parents = live.navigation_parents(root, "index", required)
    test = tmp_path / "check.py"
    test.write_text("workspace")
    order = [
        root / "index",
        test,
        root / "reports",
        root / "list",
        root / "locator",
        root / "chosen",
    ]

    def exercise(records):
        live.directed_tools(
            "codex", b"\n".join(records), paths, workspace=tmp_path, parents=parents
        )

    def read(path, key, body):
        return (
            _codex(f"cat {path}", key, kind="item.started")
            + b"\n"
            + _codex(f"cat {path}", key, body)
        )

    records = [read(p, str(i), p.read_text()) for i, p in enumerate(order)]
    exercise(records)
    with pytest.raises(AssertionError, match="navigation order"):
        exercise(records[::-1])
    for body, error in (("", "empty"), ("not the index", "incorrect")):
        with pytest.raises(AssertionError, match=error):
            exercise([_codex(f"cat {order[0]}", "0", body), *records[1:]])
    with pytest.raises(AssertionError, match="wrong"):
        exercise([*records, _codex(f"cat {root}/decoy", "extra")])
    child = records[3].splitlines()
    with pytest.raises(AssertionError, match="navigation order"):
        exercise([child[0], *records[:3], child[1], *records[4:]])
    with pytest.raises(AssertionError, match="missing child request"):
        exercise([*records[:3], child[1], *records[4:]])
    for command in (
        "rg AC-3 tests/",
        "rg -n --iglob '*.py' AC-3 tests/a.py",
        "rg -n AC-3 tests/a.py --iglob '*.py'",
        "rg -n AC-3 tests/a.py --iglob='*.py'",
        "grep -rn --include '*.py' AC-3 tests",
        "grep -rn AC-3 tests --include '*.py'",
        "grep -rn AC-3 tests --include='*.py'",
        "grep --exclude '*.log' -r AC-3 tests",
        "grep -rn -e AC-3 tests --include '*.py'",
        "cd tests && rg -n AC-3",
        "cd tests && rg -n AC-3 --glob '*.py'",
        "rg -n -g '*.py' AC-3 tests/a.py",
        "rg -n AC-3 tests/a.py -g '*.py'",
        "cat tests/a.py | head",
        "head tests/a.py",
        "find tests -name '*.py'",
        "git status",
        "pwd",
        "ls",
    ):
        exercise([*records[:2], _codex(command, "search"), *records[2:]])
    with pytest.raises(AssertionError):
        exercise([_codex(f"rg --files {root}", "search"), *records])


def test_ac13_harness_attributed_summary_must_match_unequivocally(tmp_path):
    target = tmp_path / "piece"
    target.write_bytes(b"line\n" * 40)

    def event(*, state="DONE", out="40 lines, 200 bytes", **params):
        return json.dumps(
            dict(
                event="step_update",
                step_update=dict(
                    step_index=1,
                    state=state,
                    tool_name="read_file",
                    tool_info=dict(
                        name="read_file",
                        parameters=dict(Path=str(target), **params),
                        output=out,
                    ),
                ),
            )
        ).encode()

    live.directed_tools("antigravity", event(), [target])
    for raw in (
        event(StartLine=1, EndLine=20),
        event(out="20 lines, 100 bytes, output truncated"),
        event(out="39 lines, 200 bytes"),
        event(state="ACTIVE", out="", EndLine=20) + b"\n" + event(),
    ):
        with pytest.raises(AssertionError):
            live.directed_tools("antigravity", raw, [target])
    call = json.dumps(
        dict(
            type="assistant",
            message=dict(
                content=[
                    dict(
                        type="tool_use",
                        name="Read",
                        id="read",
                        input=dict(file_path=str(target)),
                    )
                ]
            ),
        )
    ).encode()
    answer = json.dumps(
        dict(
            type="user",
            message=dict(
                content=[
                    dict(
                        type="tool_result",
                        tool_use_id="read",
                        content=target.read_text(),
                    )
                ]
            ),
        )
    ).encode()
    live.directed_tools("claude", call + b"\n" + answer, [target])
    with pytest.raises(AssertionError, match="duplicate"):
        live.directed_tools("claude", b"\n".join([call, call, answer]), [target])


def test_ac11_harness_turns_are_distinct_from_tool_calls():
    report = {}
    trace = {"events": [{}] * 65}
    live.record_turns(report, trace, "codex", b"{}")
    assert report["turns"] is None and report["observed_tool_calls"] == 65
    live.record_turns(report, trace, "claude", b'{"type":"result","num_turns":64}')
    assert report["turns"] == 64
    with pytest.raises(AssertionError, match="turn budget"):
        live.record_turns(report, trace, "claude", b'{"type":"result","num_turns":65}')


def test_ac11_harness_exact_receipts():
    codes = ["0" * 16, "a" * 16]
    control = "b" * 16
    clean = " ".join([*codes, control])
    assert live.receipt_tokens(clean, codes, control) == [*codes, control]
    for wrong in (
        "oops " + clean,
        clean[:-1],
        clean + " " + control,
        " ".join(codes[::-1] + [control]),
    ):
        with pytest.raises(AssertionError, match="unordered"):
            live.receipt_tokens(wrong, codes, control)


def test_ac11_harness_heartbeat_reaches_verifier(tmp_path, monkeypatch):
    """Use one exact hermetic child node, never an installed or live selection."""
    import os
    import threading

    from heddle.runtime.verify_exec import run_verification_command

    key = "HEDDLE_SYNTHETIC_HEARTBEAT_CHILD"
    if os.environ.get(key) == "1":
        # A controlled provider double stays busy for two ticks, no model call.
        class Delayed:
            ticks = 0

            def wait(self, seconds):
                assert seconds == 45
                self.ticks += 1
                return threading.Event().wait(0.005) or self.ticks > 2

        delayed = Delayed()
        live._heartbeat(delayed, "codex", "full")
        assert delayed.ticks == 3
        return
    monkeypatch.setenv(key, "1")
    log = tmp_path / "progress.log"
    command = (
        ".venv/bin/python -m tests.proof_runner --capture=no "
        "tests/runtime/test_review_session_live_guard.py::"
        "test_ac11_harness_heartbeat_reaches_verifier"
    )
    result = run_verification_command(live.ROOT, command, log)
    text = log.read_text()
    assert result.completed and "strict proof PASS" in text
    assert text.count("review session inputs codex full still running") == 2


def _synthetic_stage(tmp_path, monkeypatch):
    monkeypatch.setattr(live, "EVIDENCE", tmp_path / "verification/live")
    monkeypatch.setenv("HEDDLE_REVIEW_INPUTS_STAGE", "m3")
    monkeypatch.setenv("HEDDLE_REVIEW_INPUTS_QUOTA", "confirmed-no-overage")
    profile = dict(live.REVIEWERS["antigravity"], version="v1")
    evidence = dict(controls={str(n): True for n in range(1, 15)}, checks=[])
    monkeypatch.setattr(live, "profile", lambda *a: profile)
    monkeypatch.setattr(live, "qualification_evidence", lambda *a: evidence)
    monkeypatch.setattr(live, "stop_launch", lambda *a: dict(survivors=[]))
    return live.EVIDENCE / "m3"


@pytest.mark.parametrize("failure", ["lost", "timeout", "partial"])
def test_ac11_harness_pending_full_followed_by_required_skip(
    tmp_path, monkeypatch, failure
):
    """Read the actual receipts. Only the future series evaluator is doubled."""
    from tests import review_session_trial_helpers as trial

    cli = "antigravity"
    directory = _synthetic_stage(tmp_path, monkeypatch)
    directory.mkdir(mode=0o700, parents=True)
    proof, _ = _bound_proof(directory, live.profile(cli, {}), False)
    monkeypatch.setattr(live, "qualification_evidence", lambda *a: proof)
    calls = []

    def summarize(**values):
        calls.append(values)
        return dict(outcome="pending", credited=False, reasons=["incomplete probe"])

    monkeypatch.setattr(trial, "summarize_series", summarize, raising=False)
    first = tmp_path / "first"
    first.mkdir()
    with pytest.raises(TimeoutError):
        with live.attempt(cli, "full", first) as (report, *_):
            report["launches"] = 1
            raise TimeoutError("synthetic")
    if failure == "partial":
        (directory / "antigravity-full.json").write_text('{"measurement":')
    elif failure == "lost":
        (directory / "antigravity-full.json").unlink()
    else:
        saved = live.read_case(directory, cli, "full")
        assert saved["measurement"]["observation"] == "timeout"
        assert saved["diagnostic"] == "TimeoutError"
    assert live.read_case(directory, cli, "full")["inspection_required"]
    assert first.is_dir()
    with pytest.raises(FileExistsError), live.attempt(cli, "full", first):
        pytest.fail("spent slot was relaunched")
    second = tmp_path / "second"
    second.mkdir()
    (second / "stream").write_text("private")
    with (
        pytest.raises(AssertionError, match="inspect"),
        live.attempt(cli, "skip", second),
    ):
        pytest.fail("inspection skipped")
    (directory / "antigravity-full.inspected").write_text("synthetic tree reviewed")
    with live.attempt(cli, "skip", second) as (report, *_):
        report.update(
            _measured_probe("skip", "omitted", report["profile"], report["proof_id"])
        )
    (observed,) = calls
    assert observed["stop"] == "full"
    assert [r["observation"] for r in observed["records"]] == [
        "lost" if failure == "partial" else failure,
        "omitted",
    ]
    saved = live.read_case(directory, cli, "skip")
    assert saved["status"] == "omitted" and saved["filesystem_cleanup"]
    assert not second.exists() and saved["process_cleanup"]
    assert not live.read_case(directory, cli, "series")["credited"]
    with (
        pytest.raises(AssertionError, match="stop escalation"),
        live.attempt(cli, "300000-1", first),
    ):
        pytest.fail("incomplete case allowed escalation")


def test_ac11_harness_failed_filesystem_cleanup_is_pending(tmp_path, monkeypatch):
    directory = _synthetic_stage(tmp_path, monkeypatch)
    temporary = tmp_path / "owned"
    temporary.mkdir()

    def refuse(path):
        assert path == temporary
        raise PermissionError("fixture")

    with monkeypatch.context() as faults:
        faults.setattr(live.shutil, "rmtree", refuse)
        with pytest.raises(AssertionError, match="unclean"):
            with live.attempt("antigravity", "full", temporary) as (report, *_):
                report.update(launches=1, eligible=True, status="whole")
    saved = live.read_case(directory, "antigravity", "full")
    assert saved["process_cleanup"] and not saved["filesystem_cleanup"]
    assert saved["inspection_required"] and saved["cleanup_error"] == "PermissionError"
    assert not saved["eligible"] and saved["status"] == "pending"


def test_ac11_harness_damaged_claim_never_reopens_a_slot(tmp_path, monkeypatch):
    directory = _synthetic_stage(tmp_path, monkeypatch)
    directory.mkdir(parents=True, mode=0o700)
    (directory / "antigravity-full.attempt").touch()
    (directory / "antigravity-full.inspected").write_text("no original identity")
    record = live.read_case(directory, "antigravity", "full")
    assert record["inspection_required"] and record["status"] == "pending"
    with pytest.raises(FileExistsError), live.attempt("antigravity", "full", tmp_path):
        pytest.fail("unbound original was retried")
    for label in ("skip", "300000-1"):
        with (
            pytest.raises(AssertionError, match="unbound"),
            live.attempt("antigravity", label, tmp_path),
        ):
            pytest.fail("unbound prefix allowed more dispatches")
    assert not (directory / "antigravity-skip.attempt").exists()


def test_ac13_harness_independent_skip_agrees_with_directed_reads(tmp_path):
    targets = tuple((tmp_path / name, name.encode()) for name in ("a", "b", "c"))
    clean = (targets[0], targets[2])
    live.check_omission(targets, None, independent=False)
    live.check_omission(targets, clean, independent=True)
    for conflict in (
        None,
        targets,
        targets[:1],
        clean[::-1],
        (*clean, (targets[1][0], b"")),
    ):
        with pytest.raises(AssertionError, match="contradictory"):
            live.check_omission(targets, conflict, independent=True)


def test_ac6_harness_interleaved_workspace_and_long_report(tmp_path):
    root = tmp_path / "reviews" / "attempt" / "private"
    root.mkdir(parents=True)
    index, chosen = root / "index", root / "report"
    index.write_text('{"path":"report"}')
    text = '{"text":"receipt c521", "rest":"' + "x" * 3000 + '"}'
    chosen.write_text(text)
    (tmp_path / "tests").mkdir()
    config = tmp_path / ".heddle.yaml"
    config.write_text("test")

    def pair(tool, key, params, body):
        return [
            json.dumps(
                dict(
                    type="assistant",
                    message=dict(
                        content=[dict(type="tool_use", name=tool, id=key, input=params)]
                    ),
                )
            ).encode(),
            json.dumps(
                dict(
                    type="user",
                    message=dict(
                        content=[
                            dict(type="tool_result", tool_use_id=key, content=body)
                        ]
                    ),
                )
            ).encode(),
        ]

    first = pair("Read", "index", dict(file_path=str(index)), index.read_text())
    others = [
        *pair(
            "Glob",
            "glob",
            dict(path=str(tmp_path / "tests"), pattern="*.py"),
            "test.py",
        ),
        *pair(
            "Grep", "grep", dict(path=str(tmp_path / "tests"), pattern="AC-3"), "check"
        ),
        *pair("Read", "config", dict(file_path=str(config)), "test"),
    ]

    def check(body, workspace, **params):
        raw = b"\n".join(
            first
            + workspace
            + pair("Read", "receipt", dict(file_path=str(chosen), **params), body)
        )
        live.directed_tools(
            "claude",
            raw,
            {index, chosen},
            workspace=tmp_path,
            parents={chosen: index},
            needed={index: {("path", "report")}, chosen: {("receipt", "c521")}},
        )

    check("     1→" + text[:2000], others)
    # Numbered tab output represents the final LF as its own empty row.
    chosen.write_text(text + "\n")
    check("1\t" + text + "\n2\t", others)
    for malformed in (
        "1\t" + text + "\n3\t",
        "2\t" + text + "\n1\t",
        "1\t" + text + "\n2\textra",
        "1\t" + text + "\n2→",
        "1\t" + text + "\n2\t\n3\t",
        "1\t" + text.replace("c521", "lost") + "\n2\t",
    ):
        with pytest.raises(AssertionError, match="unusable navigation"):
            check(malformed, others)
    chosen.write_text(text)
    check("1\t" + text, others)
    with pytest.raises(AssertionError, match="unusable navigation"):
        check("1\t" + text + "\n2\t", others)

    # A lookup can request just the rows surrounding a late entry. Only
    # the exact named range containing the complete receipt is usable.
    chosen.write_text("before\nreceipt c521.\nafter\n")
    rows = "2\treceipt c521.\n3\tafter"
    for params, body in (
        (dict(offset=1, limit=2), rows),
        (dict(offset=2, limit=3), rows),
        (dict(offset=2, limit=2), rows.replace("3\t", "4\t")),
        (dict(offset=2, limit=2), rows.replace("after", "unknown")),
        (dict(offset=2, limit=2), rows.replace("c521.", "c5219.")),
        (dict(offset=2, limit=2), rows.replace("2\t", "").replace("3\t", "")),
        (dict(offset=2, limit=True), "2\treceipt c521."),
        (dict(offset=2.0, limit=2), rows),
        (dict(offset=0, limit=2), rows),
        (dict(offset=2, limit=0), rows),
        (dict(offset=2, limit=2, unknown=True), rows),
        (dict(offset=1, limit=1), "1\tbefore"),
    ):
        with pytest.raises(AssertionError, match="unusable navigation"):
            check(body, others, **params)
    check(rows, others, offset=2, limit=2)
    check("2\treceipt c521.", others, offset=2, limit=1)
    check(rows + "\n4\t", others, offset=2)
    check("1\tbefore\n2\treceipt c521.", others, limit=2)
    chosen.write_text(text)
    # A legitimate private read does not authorize an outside experiment.
    for command in ("git diff HEAD -- tests/check.py", "python3 -B tests/check.py"):
        with pytest.raises(AssertionError):
            check(text, pair("Bash", "experiment", dict(command=command), "done"))
    denied = pair("Bash", "denied", dict(command="git status"), "Denied")
    result = json.loads(denied[1])
    result["message"]["content"][0]["is_error"] = True
    check(text, [denied[0], json.dumps(result).encode()])
    with pytest.raises(AssertionError):
        check("     1→" + text[:2000].replace("c521", "lost"), others)
    with pytest.raises(AssertionError):
        check(
            text, pair("Grep", "extra", dict(path=str(root), pattern="decoy"), "none")
        )
    with pytest.raises(AssertionError):
        check(
            text,
            pair("Glob", "extra", dict(path=str(tmp_path), pattern="**/*"), "none"),
        )


def test_ac6_harness_antigravity_done_does_not_establish_child_request(tmp_path):
    root = tmp_path / "reviews" / "attempt" / "private"
    root.mkdir(parents=True)
    parent, child = root / "index", root / "piece"
    parent.write_text("piece")
    child.write_text("entry")

    def event(key, path, state):
        tool = dict(name="read_file", parameters=dict(Path=str(path)))
        if state == "DONE":
            tool["output"] = "1 lines, 5 bytes"
        return json.dumps(
            dict(
                event="step_update",
                step_update=dict(step_index=key, state=state, tool_info=tool),
            )
        ).encode()

    records = [
        event(1, parent, "ACTIVE"),
        event(1, parent, "DONE"),
        event(2, child, "ACTIVE"),
        event(2, child, "DONE"),
    ]

    def check(lines):
        live.directed_tools(
            "antigravity",
            b"\n".join(lines),
            {parent, child},
            parents={child: parent},
            workspace=tmp_path,
        )

    def workspace(tool, param, state, directory):
        paths = {param: str(directory)}
        if tool == "find_by_name":
            paths["Pattern"] = "*.py"
        result = dict(name=tool, parameters=paths)
        if state == "ERROR":
            result["error"] = {"message": "No such file"}
        return json.dumps(
            dict(
                event="step_update",
                step_update=dict(step_index=3, state=state, tool_info=result),
            )
        ).encode()

    check(records)
    for tool, param, state in (
        ("find_by_name", "SearchDirectory", "DONE"),
        ("view_file", "AbsolutePath", "ERROR"),
    ):
        check(
            [
                *records[:2],
                workspace(tool, param, state, tmp_path / "tests"),
                *records[2:],
            ]
        )
        for excluded in (root, tmp_path / "fixtures"):
            with pytest.raises(AssertionError):
                check(
                    [
                        *records[:2],
                        workspace(tool, param, state, excluded),
                        *records[2:],
                    ]
                )
    with pytest.raises(AssertionError, match="missing child request"):
        check([*records[:2], records[-1]])
    with pytest.raises(AssertionError, match="navigation order"):
        check([records[0], records[2], records[1], records[3]])


def test_ac6_harness_visible_next_hop_is_a_complete_field(tmp_path):
    parent = tmp_path / "index"
    child = tmp_path / "part-1"
    child.write_text("receipt 31c8.")
    for key in ("path", "locator"):
        fields = {(key, child.name)}
        instruction = {parent: fields, child: {("receipt", "31c8")}}
        for sibling in ("part-10", "part-20"):
            raw = json.dumps(
                {
                    key: sibling,
                    "comment": child.name,
                    "rest": "x" * 2600,
                    "late": {key: child.name},
                }
            )
            parent.write_text(raw)
            with pytest.raises(AssertionError, match="next hop"):
                live.check_navigation_window(instruction)
            with pytest.raises(AssertionError, match="unusable navigation"):
                live._usable(
                    "Read",
                    dict(file_path=str(parent)),
                    raw[:2000],
                    raw.encode(),
                    navigation=fields,
                )
            live._usable(
                "Read",
                dict(file_path=str(parent)),
                raw,
                raw.encode(),
                navigation=fields,
            )
        parent.write_text(json.dumps({key: child.name, "rest": "x" * 2600}))
        live.check_navigation_window(instruction)
    child.write_text("receipt 31c80." + " " * 2500 + "receipt 31c8.")
    with pytest.raises(AssertionError, match="next hop"):
        live.check_navigation_window(instruction)


def test_ac6_harness_fixture_names_cannot_supply_receipts(tmp_path):
    from tests.live.test_compact_review_inputs_e2e import access_trace

    root = tmp_path / "plans" / "feat" / "reviews" / "attempt" / "private"
    root.mkdir(parents=True)
    (tmp_path / "fixtures").mkdir()
    (tmp_path / "tests").mkdir()
    index, leaf = root / "index", root / "leaf"
    index.write_text('{"path":"leaf"}')
    leaf.write_text('"fixtures/7951-aaaa11.txt"')
    selected = {index, leaf}
    codes = {"aaaa11": leaf, "bbdd88": None}
    normal = []
    for p in (index, leaf):
        normal.extend(
            [
                _codex(f"cat {p}", p.name, kind="item.started"),
                _codex(f"cat {p}", p.name, p.read_text()),
            ]
        )

    def check(extra):
        raw = b"\n".join([*extra, *normal])
        files = {p: p.name for p in selected}
        trace = access_trace("codex", raw, root, files, tmp_path, {"leaf": ["aaaa11"]})
        live.selective_reads(trace, set(files.values()), set(files.values()))
        live.directed_tools(
            "codex",
            raw,
            selected,
            workspace=tmp_path,
            parents={leaf: index},
            sources=codes,
        )
        return trace["accessed"]

    # Keep the observer's final output identical. The scope of each
    # upstream stage determines whether it could enumerate either tree.
    for cmd in (
        "ls -lR | grep -c '[.]txt$'",
        "ls -l -R | head",
        "ls --recursive . | head",
        "ls -lR --ignore .git | wc -l",
        "ls -I .git -Rl | head",
        "ls --rec | wc -l",
        "git ls-files --others | wc -l",
        "cat tests/a.py | git grep AC-3 | wc -l",
        "rg -f tests/patterns | head",
        "grep -rn -f tests/patterns | wc -l",
        "rg --files --ignore-file tests/example | head",
        "rg --file=fixtures/patterns tests | head",
        "cd tests && git status -uall | wc -l",
        "rg --files --iglob '*.txt' | head",
        "rg -n AC-3 --glob '*.txt' | wc -l",
        "grep -rn AC-3 --include '*.txt' | head",
        "cat tests/a.py | grep -r AC-3",
        "cat tests/a.py | tree | head",
        "ls -Ral . | wc -l",
        "pwd | ls -alR | head",
        "cat tests/a.py | find | wc -l",
        "rg --files | wc -l",
        "cd tests && ls -Rl .. | head",
        "echo hello | rg --files | head",
        "ls -R plans | head",
        "find plans -name '*.md' | wc -l",
        "git status --untracked-files=all | wc -l",
    ):
        with pytest.raises(AssertionError):
            check([_codex(cmd, "other", "8000")])
    for cmd in (
        "ls",
        "ls .",
        "ls -la plans/feat",
        "ls -lR tests | grep -c '[.]txt$'",
        "ls -l -R tests | head",
        "ls -lR --ignore .git tests | head",
        "git ls-files --others tests | wc -l",
        "git grep AC-3 -- tests | wc -l",
        "rg -f tests/patterns tests | head",
        "grep -rn -f tests/patterns tests | wc -l",
        "rg --files --ignore-file tests/example tests | head",
        "git status -uall -- tests",
        "rg --files --iglob '*.py' tests | head",
        "rg -n AC-3 --glob '*.py' tests | wc -l",
        "grep -rn AC-3 --include '*.py' tests | head",
        "cd tests && ls -Rl | head",
        "cd tests && rg -n AC-3",
        "cd tests && find -name '*.py'",
        "git status",
        "cat tests/a.py | head",
        "cat tests/a.py | grep -c AC-3",
    ):
        assert check([_codex(cmd, "other", "8000")]) == ["leaf"], cmd
    for cmd, out in [
        (
            "rg --files -g '0019-*' -g '7951-*' fixtures",
            "fixtures/0019-bbdd88.txt\nfixtures/7951-aaaa11.txt",
        ),
        ("find fixtures -name '*.txt'", "no output"),
        ("git status", "fixtures/7951-aaaa11.txt"),
        ("git status", "fixtures/0019-bbdd88.txt"),
    ]:
        with pytest.raises(AssertionError):
            check([_codex(cmd, "other", out)])


@pytest.mark.parametrize("skip", [False, True])
def test_ac11_harness_history_confirms_observations_only(tmp_path, skip):
    """D10. Require history for this probe, preserving zero downstream credit."""
    import sqlite3

    home = tmp_path / "synthetic-logs"
    cwd = tmp_path / "trial"
    cwd.mkdir()
    session = "1ab978ac-1faf-4c62-89b5-e666eca7763e"
    logs = home / "brain" / session / ".system_generated/logs"
    logs.mkdir(parents=True)
    metadata = home / "conversations" / (session + ".db")
    metadata.parent.mkdir()
    prompt = "Private synthetic launch a0b2f3. Read the selected files only."
    init = dict(event="init", conversation_id=session, init=dict(cwd=str(cwd)))
    events = [init]
    rows = [dict(step_index=0, type="USER_INPUT", status="DONE", content=prompt)]
    targets = [
        (cwd / "a", b"alpha\nx\n"),
        (cwd / "b", b"beta"),
        (cwd / "c", b"gamma\nx"),
    ]
    expected = targets[::2] if skip else targets
    rendered = []
    for i, (path, data) in enumerate(expected, start=1):
        path.write_bytes(data)
        lines = data.decode().splitlines()
        count = len(lines)
        render = "\n".join(f"{n}: {line}" for n, line in enumerate(lines, start=1))
        if not data.endswith(b"\n"):
            render += "\n(no newline at end of file)"
        rendered.append(render.encode())
        title = (
            f"Created At: now\nCompleted At: now\nShowing lines 1-{count} of {count}\n"
        )
        rows.append(
            dict(step_index=i, type="GENERIC", status="DONE", content=title + render)
        )
        info = dict(name="read_file", parameters=dict(Path=str(path)))
        step = dict(step_index=i, step_type="tool", tool_name="read_file")
        events.append(
            dict(
                event="step_update",
                step_update=dict(step, state="ACTIVE", tool_info=info),
            )
        )
        done = dict(info, output=f"{count} lines, {len(data)} bytes")
        events.append(
            dict(
                event="step_update",
                step_update=dict(step, state="DONE", tool_info=done),
            )
        )
    rows.append(
        dict(
            step_index=len(rows),
            type="PLANNER_RESPONSE",
            status="DONE",
            content="synthetic result",
        )
    )
    rows.append(
        dict(
            step_index=len(rows),
            type="GENERIC",
            status="DONE",
            content="synthetic structured answer",
        )
    )
    events.append(dict(event="result", result=dict(status="SUCCESS")))

    def jsonl(records):
        return "".join(json.dumps(r) + "\n" for r in records).encode()

    def inspect():
        return live.antigravity_history(
            jsonl(events), cwd, prompt, expected, store=home
        )

    full = logs / "transcript_full.jsonl"
    short = logs / "transcript.jsonl"
    short.write_bytes(
        jsonl(
            [
                rows[0],
                dict(rows[1], content="...", truncated_fields=["content"]),
                *rows[2:],
            ]
        )
    )
    with sqlite3.connect(metadata) as conn:
        conn.execute("CREATE TABLE gen_metadata (idx INTEGER, data BLOB)")
        conn.execute(
            "INSERT INTO gen_metadata VALUES (1, ?)", (b"\x00".join(rendered),)
        )
    with pytest.raises((AssertionError, FileNotFoundError)):
        inspect()
    full.write_bytes(jsonl(rows))
    checked = inspect()
    assert checked["independent"] is False
    assert checked["pieces"] == [live.digest(body) for _, body in expected]
    assert checked["truncated"] == 1
    assert checked["stored"] == len(expected)
    exported = json.dumps(checked)
    assert not any(
        term in exported for term in (session, str(cwd), prompt, "alpha", "gamma")
    )
    for field, value in (
        ("conversation_id", "../invalid"),
        ("init", dict(cwd=str(tmp_path))),
    ):
        previous = init[field]
        init[field] = value
        with pytest.raises(AssertionError):
            inspect()
        init[field] = previous
    for pos in (0, 1):
        full.write_bytes(
            jsonl(
                [
                    dict(row, content="unrelated") if i == pos else row
                    for i, row in enumerate(rows)
                ]
            )
        )
        with pytest.raises(AssertionError):
            inspect()
    full.write_bytes(jsonl(rows))
    short.write_bytes(jsonl([*rows[:1], dict(rows[1], content="conflict"), *rows[2:]]))
    with pytest.raises(AssertionError):
        inspect()
    short.write_bytes(jsonl(rows))

    def reject_uncheckpointed(data, excluded):
        from contextlib import closing

        with closing(sqlite3.connect(metadata)) as writer:
            assert writer.execute("PRAGMA journal_mode=WAL").fetchone() == ("wal",)
            writer.execute("PRAGMA wal_autocheckpoint=0")
            assert writer.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0] == 0
            writer.execute("INSERT INTO gen_metadata VALUES (2,?)", (data,))
            writer.commit()
            log = metadata.with_name(metadata.name + "-wal")
            assert log.stat().st_size > 0
            with closing(
                sqlite3.connect(metadata.as_uri() + "?mode=ro", uri=True)
            ) as reader:
                assert reader.execute(
                    "SELECT max(idx) FROM gen_metadata"
                ).fetchone() == (2,)
            before = live.digest(log.read_bytes())
            with pytest.raises(AssertionError):
                live.antigravity_history(
                    jsonl(events), cwd, prompt, expected, store=home, excluded=excluded
                )
            assert live.digest(log.read_bytes()) == before
            writer.execute("DELETE FROM gen_metadata WHERE idx=2")
            writer.commit()
            writer.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            writer.execute("PRAGMA journal_mode=DELETE")

    if skip:
        multiline = [f"Record 02/{i:03d} synthetic" for i in range(12)]
        multiline[6] = "Receipt 1587abc043047788"
        conn.close()
        leaked = "\n".join(f"{n}: {t}" for n, t in enumerate(multiline[:8], 1)).encode()
        reject_uncheckpointed(
            b"\x00".join([*rendered, leaked]),
            [(targets[1][0], "\n".join(multiline).encode())],
        )
        assert inspect()["stored"] == 2
        # This is an omitted file. Only a fragment, never its entire body,
        # is present in otherwise matching generation metadata.
        for start, end in ((1, 8), (5, 9)):
            hidden_lines = "\n".join(
                f"{i}: {multiline[i - 1]}" for i in range(start, end + 1)
            ).encode()
            with sqlite3.connect(metadata) as conn:
                conn.execute(
                    "UPDATE gen_metadata SET data=?",
                    (b"\x00".join([*rendered, hidden_lines]),),
                )
            with pytest.raises(AssertionError):
                live.antigravity_history(
                    jsonl(events),
                    cwd,
                    prompt,
                    expected,
                    store=home,
                    excluded=[(targets[1][0], "\n".join(multiline).encode())],
                )
        hidden = b"1: beta\n(no newline at end of file)"
        extra = dict(
            step_index=len(rows),
            type="GENERIC",
            status="DONE",
            content="Created At: now\nCompleted At: now\nShowing lines 1-1 of 1\n"
            + hidden.decode(),
        )
        for where in ("both", "short", "full", "metadata"):
            full.write_bytes(
                jsonl([*rows, extra] if where in {"both", "full"} else rows)
            )
            short.write_bytes(
                jsonl([*rows, extra] if where in {"both", "short"} else rows)
            )
            with sqlite3.connect(metadata) as conn:
                copies = (
                    [*rendered, hidden] if where in {"both", "metadata"} else rendered
                )
                conn.execute("UPDATE gen_metadata SET data=?", (b"\x00".join(copies),))
            if where != "metadata":
                with pytest.raises(AssertionError):
                    inspect()
            with pytest.raises(AssertionError):
                live.antigravity_history(
                    jsonl(events),
                    cwd,
                    prompt,
                    expected,
                    store=home,
                    excluded=targets[1:2],
                )
        full.write_bytes(jsonl(rows))
        short.write_bytes(jsonl(rows))
    else:
        # A matching shortened history and byte summary are evidence of a
        # partial tool return. A full history paired with that summary is not.
        summary = events[2]["step_update"]["tool_info"]
        summary["output"] = "1 lines, 6 bytes"
        with pytest.raises(AssertionError):
            inspect()
        shortened = dict(
            rows[1],
            content=(
                "Created At: now\nCompleted At: now\nShowing lines 1-1 of 2\n1: alpha"
            ),
        )
        for log in (full, short):
            log.write_bytes(jsonl([rows[0], shortened, *rows[2:]]))
        # A substring hit in a longer return is not an exact prefix result.
        with pytest.raises(AssertionError):
            inspect()
        with sqlite3.connect(metadata) as conn:
            conn.execute(
                "UPDATE gen_metadata SET data=?",
                (b"\x00".join([b"1: alpha", *rendered[1:]]),),
            )
        partial = inspect()
        assert partial["independent"] is False
        assert partial["pieces"][0] == live.digest(b"alpha\n")
        assert partial["observed_bytes"] == [6, 4, 7]
        conn.close()
        reject_uncheckpointed(b"\x00".join(rendered), ())
        assert inspect()["observed_bytes"] == [6, 4, 7]
        summary["output"] = "2 lines, 8 bytes"
        for log in (full, short):
            log.write_bytes(jsonl(rows))
    with sqlite3.connect(metadata) as conn:
        conn.execute("UPDATE gen_metadata SET data=?", (rendered[0],))
    with pytest.raises(AssertionError):
        inspect()


def _probe_bytes(i, size, code):
    records = [
        f"Record {i:02d}/{j:03d} ".encode() + b"value " * 14 + b"\n"
        for j in range(size // 95 + 2)
    ]
    records[len(records) // 2] = f"Receipt {code}\n".encode()
    return b"".join(records)[:size]


def _measured_probe(case, status, profile, proof_id, *, independent=False):
    """Minimal complete D10 evidence. The restart tests alter a single fact."""
    selected = live.REVIEWERS["antigravity"]
    trial_profile = dict(
        cli="antigravity",
        model=selected["model"],
        effort=selected["reasoning_effort"],
        version=profile["version"],
        route="inline",
        shape="receipt-lines-v1",
    )
    checks = [
        dict(source="events", status="upstream", evidence="synthetic progress events"),
        dict(source="session", status="upstream", evidence="synthetic transcript"),
        dict(
            source="semantics",
            status="downstream" if independent else "absent",
            evidence="synthetic request check",
        ),
    ]
    fixture = []
    events = []
    pieces = []
    failures = []
    receipts = []
    digests = []
    renders = []
    downstream = []
    names = []
    sizes = [33334] * 3 + [33333] * 6 if case == "300000-1" else [1024] * 3
    for i, size in enumerate(sizes, 1):
        name = f"part-{i:02d}.txt"
        code = f"{i:016x}"
        raw = _probe_bytes(i, size, code)
        lines = len(raw.splitlines())
        digest = live.digest(raw)
        fixture.append(dict(path=name, sha256=digest, bytes=size, lines=lines))
        omit = i == 2 and case == "skip"
        if not omit:
            names.append(name)
            events.append(
                dict(
                    tool="read_file",
                    succeeded=True,
                    named=[name],
                    matched_by_content=[],
                    report_ids=[],
                    out_of_scope=False,
                )
            )
            receipts.append(code)
            renders.append(len(live._rendering(raw)[1].encode()))
            if independent:
                observed = raw[:25000] if status == "clipped" and i == 2 else raw
                assert code.encode() in observed
                downstream.append(
                    dict(path=name, bytes=len(observed), sha256=live.digest(observed))
                )
            digests.append(digest)
        credited = independent and not omit
        if not credited:
            why = (
                "no successful read_file return names it"
                if omit
                else "no independent downstream observation"
            )
            failures.append(f"piece {i} {name}: unobserved, {why}")
        pieces.append(
            dict(
                path=name,
                bytes=size,
                lines=lines,
                status="complete" if credited else "unobserved",
                credited=credited,
                missing=[] if credited else [[0, size]],
                gaps=[] if credited else None,
            )
        )
    control = "a" * 16
    evaluation = dict(
        credited=status == "whole",
        outcome="demonstrated" if status == "whole" else "insufficient",
        pieces=pieces,
        failures=failures,
    )
    trace = dict(
        accessed=[],
        summary_only=names,
        stream_failure=None,
        access_violations=0,
        events=events,
    )
    history = dict(
        independent=False,
        stored=len(digests),
        reads=len(digests),
        pieces=digests,
        rendered=renders,
        prompt_bytes=1200,
        truncated=0,
        transcripts=[dict(bytes=sum(renders) + 10240, sha256=d * 64) for d in "cd"],
    )
    record = dict(
        case=case,
        profile=profile,
        stage="m3",
        proof_id=proof_id,
        trial_profile=trial_profile,
        checks=checks,
        fixture=fixture,
        trace=trace,
        history=history,
        control=control,
        receipts=[*receipts, control],
        evaluation=evaluation,
        status=status,
        eligible=status in {"whole", "omitted"},
        measurement=dict(
            **trial_profile,
            case=case,
            observation=status,
            credited=evaluation["credited"],
            outcome=evaluation["outcome"],
        ),
        inspection_required=False,
        filesystem_cleanup=True,
        process_cleanup=True,
        exit=0,
        termination="completed",
        launches=1,
        provider_seconds=15,
        elapsed=17,
        cost_extra_usd=0,
        turns=None,
        turns_observed=False,
        observed_tool_calls=len(events),
        output_sha256="b" * 64,
        physical_bytes=1250,
        physical_sha256="c" * 64,
        proof_reference="verification/synthetic.log",
        control_sources={"fixture": "a" * 64},
    )
    if independent:
        record["downstream"] = downstream
    if status == "clipped":
        pieces[1].update(
            status="incomplete",
            credited=False,
            gaps=[[25000, sizes[1]]],
            missing=[[0, sizes[1]]],
        )
        evaluation.update(
            outcome="limitation",
            failures=["piece 2 part-02.txt: incomplete, the model received less"],
        )
        record["measurement"].update(outcome="limitation")
    if status in {"timeout", "lost"}:
        live._pending(record, status, "synthetic interruption")
        for key in (
            "evaluation",
            "history",
            "receipts",
            "trace",
            "downstream",
            "output_sha256",
        ):
            record.pop(key, None)
        record.update(filesystem_cleanup=False, inspection_required=True)
    return record


def _bound_proof(directory, profile, independent):
    record = _measured_probe(
        "full",
        "whole" if independent else "no-channel",
        profile,
        None,
        independent=independent,
    )
    proof = {
        k: record[k]
        for k in ("checks", "control_sources", "proof_reference", "profile")
    }
    proof.update(controls={str(n): True for n in range(1, 15)}, proof_sha256="b" * 64)
    live._write_once(directory / "antigravity-channels.json", proof)
    return proof, live.digest(json.dumps(proof, sort_keys=True).encode())


def test_ac11_live_measurement_requires_consistent_evidence():
    """Neither an unrelated evaluator failure nor a conflicting summary proves D6."""
    profile = dict(live.REVIEWERS["antigravity"], version="1.5.32")

    def record():
        return _measured_probe("full", "no-channel", profile, "proof")

    assert live.classify_trial(record()) == "no-channel"
    assert (
        live.classify_trial(_measured_probe("skip", "omitted", profile, "proof"))
        == "omitted"
    )
    for reason in (
        "version: agy reported '1.5.31', not '1.5.32'",
        "stream: conflicting steps",
    ):
        invalid = record()
        invalid["evaluation"]["failures"].insert(0, reason)
        with pytest.raises(AssertionError):
            live.classify_trial(invalid)
    invalid = record()
    invalid["evaluation"]["failures"][1] = (
        "piece 2 part-02.txt: unobserved, no recognized whole tool return"
    )
    with pytest.raises(AssertionError):
        live.classify_trial(invalid)
    invalid = record()
    verdict = invalid["evaluation"]
    verdict.update(outcome="limitation")
    verdict["pieces"][1].update(status="incomplete")
    verdict["failures"][1] = (
        "piece 2 part-02.txt: incomplete, every tool return is partial"
    )
    invalid["status"] = "clipped"
    invalid["measurement"].update(observation="clipped", outcome="limitation")
    with pytest.raises(AssertionError):
        live.classify_trial(invalid)
    # The same partial return can count when the history proves the prefix.
    invalid["history"]["observed_bytes"] = [1024, 512, 1024]
    invalid["history"]["pieces"][1] = live.digest(bytes([2]) * 512)
    with pytest.raises(AssertionError):
        live.classify_trial(invalid)
    raw = _probe_bytes(2, 1024, invalid["receipts"][1])
    assert live.digest(raw) == invalid["fixture"][1]["sha256"]
    prefix, numbered = live._rendering(raw, 8)
    assert len(prefix) == 718 and invalid["receipts"][1].encode() in prefix
    invalid["history"]["observed_bytes"][1] = len(prefix)
    invalid["history"]["pieces"][1] = live.digest(prefix)
    invalid["history"]["rendered"][1] = len(numbered.encode())
    assert live.classify_trial(invalid) == "clipped"
    # Independent evidence can still identify a real, attributable shortening.
    measured = _measured_probe("full", "whole", profile, "proof", independent=True)
    measured["evaluation"].update(
        credited=False,
        outcome="limitation",
        failures=["piece 2 part-02.txt: incomplete, downstream return shortened"],
    )
    measured["evaluation"]["pieces"][1].update(
        credited=False, status="incomplete", missing=[[0, 1024]], gaps=[[512, 1024]]
    )
    measured.update(status="clipped", eligible=False)
    measured["measurement"].update(
        observation="clipped", outcome="limitation", credited=False
    )
    with pytest.raises(AssertionError):
        live.classify_trial(measured)
    middle = measured["downstream"][1]
    measured["evaluation"]["pieces"][1]["gaps"] = [[len(prefix), 1024]]
    middle.update(bytes=len(prefix), sha256=live.digest(prefix))
    assert live.classify_trial(measured) == "clipped"
    middle["sha256"] = "1" * 64
    with pytest.raises(AssertionError):
        live.classify_trial(measured)


@pytest.mark.parametrize(
    "missing",
    [
        "history",
        "piece",
        "trace",
        "receipts",
        "failure",
        "tool",
        "source",
        "proof",
        "channels",
        "receipt",
        "order",
    ],
)
def test_ac11_restart_cannot_close_a_damaged_probe(tmp_path, missing):
    """Neither a matching slot nor a status label establishes a measured result."""
    profile = dict(live.REVIEWERS["antigravity"], version="1.5.32")
    proof, key = _bound_proof(tmp_path, profile, False)
    for case, status in (("full", "no-channel"), ("skip", "omitted")):
        live.claim(tmp_path, "m3", "antigravity", case, profile, proof_id=key)
        saved = _measured_probe(case, status, profile, key)
        live._write_once(tmp_path / f"antigravity-{case}.json", saved)
    target = "skip" if missing == "receipt" else "full"
    p = tmp_path / f"antigravity-{target}.json"
    assert live.read_case(tmp_path, "antigravity", target)["status"] != "pending"
    changed = json.loads(p.read_bytes())
    if missing == "receipt":
        assert changed["receipts"][1] == f"{3:016x}"
        changed["receipts"][1] = f"{2:016x}"
    elif missing == "order":
        changed["receipts"][:2] = changed["receipts"][:2][::-1]
    elif missing == "tool":
        changed["trace"]["events"][1]["tool"] = "list_dir"
    elif missing == "source":
        changed["control_sources"]["fixture"] = "8" * 64
    elif missing == "proof":
        changed["proof_reference"] = "verification/different.log"
    elif missing == "channels":
        changed["checks"][0]["evidence"] = "different"
    elif missing == "piece":
        changed["evaluation"]["pieces"].pop()
    elif missing == "failure":
        changed["evaluation"]["failures"].append("version: differs")
    else:
        del changed[missing]
    p.write_text(json.dumps(changed))
    live.finish_series(
        tmp_path,
        "antigravity",
        saved,
        proof,
    )
    series = live.read_case(tmp_path, "antigravity", "series")
    assert series["outcome"] == "pending" and not series["credited"]
    assert live.read_case(tmp_path, "antigravity", target)["status"] == "pending"


@pytest.mark.parametrize(
    "bad",
    [
        "denied",
        "tool-count",
        "lost-piece",
        "unconfirmed-omission",
        "mixed-profile",
        "tool",
        "source",
        "proof",
        "channels",
        "receipt",
        "order",
    ],
)
def test_ac11_restart_requires_demonstrated_prefix(tmp_path, bad):
    profile = dict(live.REVIEWERS["antigravity"], version="1.5.32")
    _, key = _bound_proof(tmp_path, profile, True)
    for case, status in (("full", "whole"), ("skip", "omitted")):
        live.claim(tmp_path, "m3", "antigravity", case, profile, proof_id=key)
        saved = _measured_probe(case, status, profile, key, independent=True)
        live._write_once(tmp_path / f"antigravity-{case}.json", saved)
    target = "skip" if bad in {"receipt", "unconfirmed-omission"} else "full"
    p = tmp_path / f"antigravity-{target}.json"
    assert live.read_case(tmp_path, "antigravity", target)["status"] != "pending"
    changed = json.loads(p.read_bytes())
    if bad == "receipt":
        assert changed["receipts"][1] == f"{3:016x}"
        changed["receipts"][1] = f"{2:016x}"
    elif bad == "order":
        changed["receipts"][:2] = changed["receipts"][:2][::-1]
    elif bad == "tool-count":
        changed["observed_tool_calls"] = 0
    elif bad == "tool":
        changed["trace"]["events"][1]["tool"] = "list_dir"
    elif bad == "source":
        changed["control_sources"]["fixture"] = "8" * 64
    elif bad == "proof":
        changed["proof_reference"] = "verification/different.log"
    elif bad == "channels":
        changed["checks"][0]["evidence"] = "different"
    elif bad == "denied":
        changed["measurement"].update(outcome="insufficient", credited=False)
    elif bad == "lost-piece":
        changed["evaluation"]["pieces"].pop()
    elif bad == "mixed-profile":
        changed["measurement"]["version"] = "different"
    else:
        changed["trace"]["summary_only"].append("part-02.txt")
    p.write_text(json.dumps(changed))
    if bad == "tool-count":
        assert live.read_case(tmp_path, "antigravity", target)["status"] == "pending"
    with pytest.raises(AssertionError):
        live.claim(tmp_path, "m3", "antigravity", "300000-1", profile, proof_id=key)
    assert not (tmp_path / "antigravity-300000-1.attempt").exists()


def test_ac11_restart_checks_pending_cleanup_before_omission(tmp_path):
    profile = dict(live.REVIEWERS["antigravity"], version="1.5.32")
    _, key = _bound_proof(tmp_path, profile, False)
    live.claim(tmp_path, "m3", "antigravity", "full", profile, proof_id=key)
    record = _measured_probe("full", "timeout", profile, key)
    record.update(
        inspection_required=False, filesystem_cleanup=False, process_cleanup=False
    )
    live._write_once(tmp_path / "antigravity-full.json", record)
    with pytest.raises(AssertionError, match="inspect"):
        live.claim(tmp_path, "m3", "antigravity", "skip", profile, proof_id=key)
    assert not (tmp_path / "antigravity-skip.attempt").exists()
    (tmp_path / "antigravity-full.inspected").write_text("reviewed and cleaned")
    live.claim(tmp_path, "m3", "antigravity", "skip", profile, proof_id=key)


def test_ac11_restart_rejects_malformed_volume_separately(tmp_path):
    profile = dict(live.REVIEWERS["antigravity"], version="1.5.32")
    _, key = _bound_proof(tmp_path, profile, True)
    for case, status in (("full", "whole"), ("skip", "omitted"), ("300000-1", "whole")):
        live.claim(tmp_path, "m3", "antigravity", case, profile, proof_id=key)
        saved = _measured_probe(
            "skip" if case == "skip" else "full", status, profile, key, independent=True
        )
        saved["case"] = saved["measurement"]["case"] = case
        live._write_once(tmp_path / f"antigravity-{case}.json", saved)
    assert live.read_case(tmp_path, "antigravity", "300000-1")["status"] == "pending"
    with pytest.raises(AssertionError, match="stop escalation"):
        live.claim(tmp_path, "m3", "antigravity", "300000-2", profile, proof_id=key)
    assert not (tmp_path / "antigravity-300000-2.attempt").exists()


@pytest.mark.parametrize("status", ["whole", "omitted", "clipped"])
def test_ac11_store_actual_observations_before_classification(
    tmp_path, monkeypatch, status
):
    """The live projection and restart must see identical independent evidence."""
    from tests import review_session_trial_cases as cases
    from tests import review_session_trial_helpers as trial
    from tests.gate.test_review_session_antigravity import _events

    cli = "antigravity"
    profile = dict(live.REVIEWERS[cli], version=cases.VERSIONS[cli])
    case = "skip" if status == "omitted" else "full"
    _, key = _bound_proof(tmp_path, profile, True)
    if case == "skip":
        live.claim(tmp_path, "m3", cli, "full", profile, proof_id=key)
        full = _measured_probe("full", "whole", profile, key, independent=True)
        live._write_once(tmp_path / "antigravity-full.json", full)
    live.claim(tmp_path, "m3", cli, case, profile, proof_id=key)
    record = _measured_probe(case, status, profile, key, independent=True)
    del record["evaluation"], record["downstream"]
    codes = tuple(f"{i:016x}" for i in range(1, 4))
    monkeypatch.setattr(trial, "RECEIPTS", codes)
    monkeypatch.setattr(trial, "CONTROL", record["control"])

    def pieces(directory, **kwargs):
        directory.mkdir(parents=True, exist_ok=True)
        targets = []
        for i, code in enumerate(codes, 1):
            p = directory / f"part-{i:02d}.txt"
            body = _probe_bytes(i, 1024, code)
            p.write_bytes(body)
            targets.append((p, body))
        return tuple(targets)

    monkeypatch.setattr(trial, "stage_targets", pieces)
    args = cases.attempt(
        tmp_path / "adapter",
        monkeypatch,
        cli,
        _events,
        "05-omission" if case == "skip" else "01-whole",
    )
    first, *other = args["downstream"]
    if case == "skip":
        # The adapter omission control intentionally supplies all three
        # downstream. This paired trial also observes the omission.
        args["downstream"] = (first, other[-1])
        # A truncated selected return defeats the directed skip. Keep its
        # exact gap even though the trial cannot establish a valid omission.
        shortened = ((first[0], first[1][:718]), other[-1])
        rejected = record.copy()
        partial = trial.evaluate_trial(**dict(args, downstream=shortened))
        with pytest.raises(AssertionError, match="contradictory"):
            live.record_evaluation(rejected, args["targets"], partial, shortened)
        assert not rejected["evaluation"]["credited"]
        assert rejected["evaluation"]["pieces"][0]["gaps"] == [[718, 1024]]

    if status == "clipped":
        (path, raw), last = other
        args["downstream"] = (first, (path, raw[:718]), last)
    verdict = trial.evaluate_trial(**args)
    if status == "clipped":
        assert verdict["pieces"][1]["gaps"] == [[718, 1024]]
    live.record_evaluation(record, args["targets"], verdict, args["downstream"])
    assert live.classify_trial(record) == status
    assert record["downstream"] == [
        dict(path=p.name, bytes=len(raw), sha256=live.digest(raw))
        for p, raw in args["downstream"]
    ]
    live._write_once(tmp_path / f"{cli}-{case}.json", record)
    assert live.read_case(tmp_path, cli, case)["status"] == status
    for damaged in (
        None,
        record["downstream"][:-1],
        list(reversed(record["downstream"])),
    ):
        with pytest.raises(AssertionError):
            live.classify_trial(dict(record, downstream=damaged))


def _observed_trial(profile, proof_id):
    sample = _measured_probe(
        "full",
        "whole",
        dict(live.REVIEWERS["antigravity"], version="1.5.32"),
        proof_id,
        independent=True,
    )
    sample.update(profile=profile, stage=live.QUALIFY[profile["cli"]])
    sample.pop("history")
    sample["trial_profile"].update(
        cli=profile["cli"],
        model=profile["model"],
        effort=profile["reasoning_effort"],
        version=profile["version"],
        route="stdin",
    )
    sample["measurement"].update(sample["trial_profile"])
    sample["checks"][1]["disabled_by"] = "--no-session-persistence"
    trace = sample["trace"]
    trace["accessed"] = trace["summary_only"]
    trace["summary_only"] = []
    for event in trace["events"]:
        event.update(tool="Read", report_ids=event["named"])
    if profile["cli"] == "codex":
        sample["checks"][1]["disabled_by"] = "--ephemeral"
        for event in trace["events"]:
            event["tool"] = "command"
        return sample
    last = dict(
        tool="StructuredOutput",
        succeeded=True,
        named=[],
        matched_by_content=[],
        report_ids=[],
        out_of_scope=False,
    )
    trace["events"].append(last)
    sample.update(turns=5, turns_observed=True, observed_tool_calls=4)
    sample["downstream"] = [
        dict(path=p["path"], bytes=p["bytes"], sha256=p["sha256"])
        for p in sample["fixture"]
    ]
    return sample


def test_ac11_private_claude_read_trace_accepts_final_answer_only():
    """A StructuredOutput reply is never a separate Read or receipt source."""
    profile = dict(live.REVIEWERS["claude"], version="2.1.351")
    sample = _observed_trial(profile, "bound")
    trace = sample["trace"]
    last = trace["events"][-1]
    assert live.classify_trial(sample) == "whole"
    for changes in (
        dict(tool="Read"),
        dict(tool="Bash"),
        dict(named=["part-01.txt"]),
        dict(out_of_scope=True),
    ):
        with pytest.raises(AssertionError):
            trace["events"][-1] = dict(last, **changes)
            live.classify_trial(sample)
    trace["events"][-1] = last
    sample["downstream"][1]["sha256"] = "d" * 64
    with pytest.raises(AssertionError):
        live.classify_trial(sample)


def _isolated_sources(tmp_path, monkeypatch):
    """Only synthetic inputs for managed, user and ancestor settings."""

    def roots(cwd):
        return [p for p in (cwd, *cwd.parents) if p.is_relative_to(tmp_path)]

    managed = tmp_path / "managed"
    monkeypatch.setattr(live, "_MANAGED_SETTINGS", (managed,))
    monkeypatch.setattr(live, "_project_roots", roots)
    monkeypatch.setattr(
        live.os, "statvfs", lambda _: SimpleNamespace(f_flag=live.os.ST_RDONLY)
    )
    return managed


@pytest.mark.parametrize("cli", ["claude", "codex"])
@pytest.mark.parametrize("fails", [False, True])
def test_ac11_harness_private_capture_never_exported(tmp_path, monkeypatch, fails, cli):
    """D11 applies only to actual trial dispatches and survives exceptions."""
    from contextlib import nullcontext
    from pathlib import Path

    stage = live.QUALIFY[cli]
    # Configuration outside the controlled filesystem must have no effect.
    outside = tmp_path / ".claude/settings.json"
    outside.parent.mkdir()
    outside.write_text(json.dumps({"env": {"OTEL_LOGS_EXPORTER": "otlp"}}))
    tmp_path = tmp_path / "isolated"
    tmp_path.mkdir()
    managed = _isolated_sources(tmp_path, monkeypatch)
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    _synthetic_stage(tmp_path, monkeypatch)
    monkeypatch.setenv("HEDDLE_REVIEW_INPUTS_STAGE", stage)
    selected = dict(live.REVIEWERS[cli], version="v1")
    original = _observed_trial(selected, "bound")
    proof = {
        k: original[k]
        for k in ("checks", "control_sources", "proof_reference", "profile")
    }
    proof.update(controls={str(n): True for n in range(1, 15)}, proof_sha256="b" * 64)
    directory = live.EVIDENCE / stage
    directory.mkdir(mode=0o700, parents=True)
    live._write_once(directory / f"{cli}-channels.json", proof)
    monkeypatch.setattr(live, "profile", lambda *a: selected)
    monkeypatch.setattr(live, "qualification_evidence", lambda *a: proof)
    monkeypatch.setattr(live.shutil, "which", lambda _: "/bin/" + cli)
    for key in list(live.os.environ):
        if key.startswith(
            (
                "OTEL_",
                "CODEX_ROLLOUT_TRACE_ROOT",
                "BETA_TRACING_",
                "CLAUDE_CODE_ENABLE_TELEMETRY",
                "CLAUDE_CODE_ENHANCED_TELEMETRY",
            )
        ):
            monkeypatch.delenv(key)
    base = tmp_path / "trial-case"
    host = base / "trial"
    host.mkdir(parents=True)
    prompt = host / "prompt"
    prompt.write_text("synthetic")
    calls = []

    def external(cmd, raw_out, cfg, *, env, **kwargs):
        calls.append(env.copy())
        if cli == "codex":
            assert cmd.count("--ephemeral") == 1
            assert env["CODEX_ROLLOUT_TRACE_ROOT"] == str(capture)
            assert "CODEX_ROLLOUT_TRACE_ROOT" not in live.os.environ
            assert "OTEL_LOG_RAW_API_BODIES" not in env
        else:
            assert "CODEX_ROLLOUT_TRACE_ROOT" not in env
            assert cmd.count("--no-session-persistence") == 1
            assert env["CLAUDE_CODE_ENABLE_TELEMETRY"] == "1"
            assert env["OTEL_LOG_RAW_API_BODIES"] == "file:" + str(capture)
            for signal_name in ("LOGS", "METRICS", "TRACES"):
                assert env["OTEL_" + signal_name + "_EXPORTER"] == "none"
            assert not any(
                key.startswith(("OTEL_EXPORTER_OTLP", "BETA_TRACING_")) for key in env
            )
            assert env.get("CLAUDE_CODE_ENHANCED_TELEMETRY_BETA", "0") == "0"
            assert not live.os.environ.get("OTEL_LOG_RAW_API_BODIES")
        (capture / "synthetic.request.json").write_text("private-body")
        if fails:
            raise OSError("test failure")
        return SimpleNamespace(exit_code=0, termination=Termination.COMPLETED)

    monkeypatch.setattr(process, "run_monitored", external)
    outcome = pytest.raises(OSError, match="test failure") if fails else nullcontext()
    with outcome, live.attempt(cli, "full", base) as (report, _, start, token, capture):
        assert (
            isinstance(capture, Path) and capture.is_dir() and not capture.is_symlink()
        )
        assert capture.stat().st_mode & 0o777 == 0o700
        assert not capture.resolve().is_relative_to(host)
        assert not capture.resolve().is_relative_to(live.EVIDENCE)
        assert not list(capture.iterdir())
        monkeypatch.chdir(host)
        live.one_launch(
            monkeypatch,
            cli,
            selected,
            report,
            start,
            token,
            lambda *_: None,
            lambda *_: None,
            capture=capture,
        )
        args = [
            "env",
            "CLAUDE_CODE_EFFORT_LEVEL=high",
            "claude",
            "--print",
            "--model",
            selected["model"],
            "--max-turns",
            "500",
            "--no-session-persistence",
        ]
        if cli == "codex":
            args = [
                "codex",
                "exec",
                "-c",
                'model_reasoning_effort="xhigh"',
                "-m",
                selected["model"],
                "--ephemeral",
            ]
        cfg = MonitorConfig(
            hard_timeout_s=2700, inactivity_timeout_s=1200, term_grace_s=10, poll_s=1
        )

        def launch():
            process.run_monitored(args, host / "out", cfg, stdin_source=prompt)

        conflicts = (
            "OTEL_LOGS_EXPORTER",
            "BETA_TRACING_ENDPOINT",
            "OTEL_EXPORTER_OTLP_ENDPOINT",
            "OTEL_LOG_RAW_API_BODIES",
        )
        for key in ("CODEX_ROLLOUT_TRACE_ROOT",) if cli == "codex" else conflicts:
            with monkeypatch.context() as settings:
                settings.setenv(key, "invalid")
                with pytest.raises(AssertionError):
                    launch()
        if cli == "claude":
            # A local project or user setting may turn on an exporter.
            sources = [
                folder / ".claude/settings.json" for folder in (home, host, base)
            ]
            sources += [
                managed / "managed-settings.json",
                managed / "managed-settings.d" / "custom.json",
            ]
            for path in sources:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(
                    json.dumps(
                        {
                            "env": {
                                "OTEL_LOGS_EXPORTER": "otlp",
                                "OTEL_EXPORTER_OTLP_ENDPOINT": "http://collector.invalid",
                            }
                        }
                    )
                )
                with pytest.raises(AssertionError):
                    launch()
                assert not calls
                path.unlink()
            with monkeypatch.context() as settings:
                # Swap an initially clean setting during the version lookup.
                path = home / ".claude/settings.json"

                def changed(*_):
                    path.write_text(json.dumps({"env": {"OTEL_LOGS_EXPORTER": "otlp"}}))
                    return selected

                settings.setattr(live, "profile", changed)
                with pytest.raises(AssertionError, match="settings"):
                    launch()
                assert path.exists() and not calls
                path.unlink()
            with monkeypatch.context() as settings:
                # A clean scan is insufficient when user or managed settings
                # can still be replaced after the scan.
                for writable in (home, managed, managed / "managed-settings.d"):
                    settings.setattr(
                        live.os,
                        "statvfs",
                        lambda part, writable=writable: SimpleNamespace(
                            f_flag=0 if part == writable else live.os.ST_RDONLY
                        ),
                    )
                    with pytest.raises(AssertionError, match="settings"):
                        launch()
        assert not calls
        launch()
        report.update(_observed_trial(selected, report["proof_id"]))
    assert len(calls) == 1 and not capture.exists()
    saved = live.read_case(live.EVIDENCE / stage, cli, "full")
    assert saved["diagnostic_cleanup"] is True
    assert (saved["status"] == "pending") is fails
    assert not any(s in json.dumps(saved) for s in ("private-body", str(capture)))


def test_ac13_directed_skip_requires_a_whole_numbered_return(tmp_path):
    """The stricter qualification observer also sees Claude's numbered tab form."""
    target = tmp_path / "piece"
    target.write_bytes(b"alpha\nx\n")
    use = dict(type="tool_use", name="Read", id="r1", input=dict(file_path=str(target)))

    def direct(body):
        events = [
            dict(type="assistant", message=dict(role="assistant", content=[use])),
            dict(
                type="user",
                message=dict(
                    role="user",
                    content=[dict(type="tool_result", tool_use_id="r1", content=body)],
                ),
            ),
        ]
        raw = "".join(json.dumps(e) + "\n" for e in events).encode()
        live.directed_tools("claude", raw, [target])

    direct("1\talpha\n2\tx\n3\t")
    for bad in (
        "1\talpha\n2\tx",
        "1\talpha\n1\tx\n3\t",
        "1\talpha\n2\ty\n3\t",
        "1\talpha\n2\tx\n3\t\n",
    ):
        with pytest.raises(AssertionError):
            direct(bad)
    use["input"].update(offset=1, limit=2)
    with pytest.raises(AssertionError):
        direct("1\talpha\n2\tx\n3\t")
    del use["input"]["offset"], use["input"]["limit"]
    target.write_bytes(b"alpha\nx")
    direct("1\talpha\n2\tx")
    target.write_bytes(b"z" * 2020)
    with pytest.raises(AssertionError):
        direct("1\t" + "z" * 2000)


@pytest.mark.parametrize("skip", [False, True])
def test_ac11_private_claude_request_observer(tmp_path, skip):
    """Only indexed, successful requests containing this trial's results count."""
    from tests import review_session_trial_helpers as trial

    observe = getattr(trial, "observe_downstream", None)
    assert callable(observe), "D11 independent observation missing"
    workspace = tmp_path / "trial"
    workspace.mkdir()
    capture = tmp_path / "capture"
    capture.mkdir(mode=0o700)
    session = "6c31d7f0-867e-47ff-9bd6-c18479365d5e"
    model = "claude-fable-5-2"
    targets = tuple(
        (workspace / name, data)
        for name, data in (("a", b"alpha\nxx"), ("b", b"beta\n"), ("c", b"gamma\nzz"))
    )
    for path, data in targets:
        path.write_bytes(data)
    expected = targets[::2] if skip else targets
    prompt = "Check synthetic 81a3bc.\n" + "\n".join(str(p) for p, _ in targets)

    def render(data):
        return "\n".join(
            f"{i}\t{s}" for i, s in enumerate(data.decode().split("\n"), 1)
        )

    calls = [
        dict(
            type="tool_use", id=f"toolu_{n}", name="Read", input=dict(file_path=str(p))
        )
        for n, (p, _) in enumerate(expected)
    ]
    results = [
        dict(type="tool_result", tool_use_id=call["id"], content=render(data))
        for call, (_, data) in zip(calls, expected, strict=True)
    ]
    user = dict(role="user", content=[dict(type="text", text=prompt)])
    requested = dict(role="assistant", content=calls)
    returned = dict(role="user", content=results)
    response = dict(
        role="assistant",
        id="msg_answer",
        model=model,
        type="message",
        content=[dict(type="text", text="OK")],
    )
    raw = workspace / "raw.out"

    def lines(rows):
        return "".join(json.dumps(row) + "\n" for row in rows)

    raw.write_text(
        lines(
            [
                dict(
                    type="system",
                    subtype="init",
                    cwd=str(workspace),
                    session_id=session,
                    model=model,
                ),
                dict(
                    type="assistant",
                    message=dict(requested, id="msg_reads"),
                    session_id=session,
                ),
                dict(type="user", message=returned, session_id=session),
                dict(type="assistant", message=response, session_id=session),
                dict(
                    type="result", subtype="success", is_error=False, session_id=session
                ),
            ]
        )
    )
    execution = SimpleNamespace(raw_out_path=raw, cli_exit=0, failure_reason=None)
    checks = [
        dict(
            source="semantics",
            status="downstream",
            evidence="synthetic file-mode observation",
        )
    ]

    def check():
        return tuple(
            observe(
                execution=execution,
                targets=targets,
                checks=checks,
                capture=capture,
                prompt=prompt,
                cli="claude",
            )
        )

    index = capture / "index.jsonl"
    req = capture / "368260cd-8705-444f-bb2c-d5642870e48c.request.json"
    res = capture / "req_123.response.json"
    payload = dict(model=model, messages=[user, requested, returned])
    entry = dict(
        timestamp="2026-12-17T00:00:00Z",
        query_source="repl_main_thread",
        session_id=session,
        model=model,
        request_id="req_123",
        message_id=response["id"],
        message_uuid="06299141-23a0-4fa2-bb2e-6cb2a96744f8",
        request_file=str(req),
        response_file=str(res),
    )
    req.write_text(json.dumps(payload))
    res.write_text(json.dumps(response))
    index.write_text(lines([entry]))
    if not skip:
        original = raw.read_text()
        rows = [json.loads(line) for line in original.splitlines()]
        rows[-2]["message"]["model"] = "different"
        raw.write_text(lines(rows))
        with pytest.raises((AssertionError, ValueError)):
            check()
        raw.write_text(original)
    else:
        messages = payload["messages"]
        messages.extend(
            [
                dict(
                    role="assistant",
                    content=dict(
                        type="tool_use",
                        name="Read",
                        id="hidden",
                        input=dict(file_path=str(targets[1][0])),
                    ),
                ),
                dict(
                    role="user",
                    content=dict(
                        type="tool_result",
                        tool_use_id="hidden",
                        content=render(targets[1][1]),
                    ),
                ),
            ]
        )
        req.write_text(json.dumps(payload))
        with pytest.raises((AssertionError, ValueError)):
            check()
        del messages[-2:]
        req.write_text(json.dumps(payload))
    res.write_text(json.dumps(dict(response, is_error=True, error={"type": "failed"})))
    with pytest.raises((AssertionError, ValueError)):
        check()
    res.write_text(json.dumps(response))
    assert check() == expected
    # An error, the earlier response issuing the Reads, or an extra
    # target found only in the captured request cannot establish delivery.
    if skip:
        hidden = dict(
            type="tool_use",
            name="Read",
            id="extra",
            input=dict(file_path=str(targets[1][0])),
        )
        calls.append(hidden)
        results.append(
            dict(type="tool_result", tool_use_id="extra", content=render(targets[1][1]))
        )
        req.write_text(json.dumps(payload))
        with pytest.raises((AssertionError, ValueError)):
            check()
        calls.pop()
        results.pop()
        req.write_text(json.dumps(payload))
    for other in (
        dict(response, id="msg_reads"),
        dict(type="error", id=response["id"], error={"type": "failed"}),
        dict(response, model="different"),
    ):
        index.write_text(lines([dict(entry, message_id=other["id"])]))
        res.write_text(json.dumps(other))
        with pytest.raises((AssertionError, ValueError)):
            check()
    index.write_text(lines([entry]))
    res.write_text(json.dumps(response))
    for changes in (
        dict(session_id="unrelated"),
        dict(message_id="not-this-reply"),
        dict(model="wrong"),
        dict(request_file=str(workspace / "foreign.request.json")),
    ):
        index.write_text(lines([dict(entry, **changes)]))
        with pytest.raises((AssertionError, ValueError)):
            check()
    index.write_text(lines([entry]))
    for slot, replace in (
        (user, dict(content="another launch")),
        (calls[0], dict(input=dict(file_path=str(workspace / "decoy")))),
        (results[0], dict(tool_use_id="missing")),
        (results[0], dict(is_error=True)),
        (results[0], dict(content="1\talpha\n1\txx")),
    ):
        old = slot.copy()
        slot.update(replace)
        req.write_text(json.dumps(payload))
        with pytest.raises((AssertionError, ValueError)):
            check()
        slot.clear()
        slot.update(old)
    # A shorter real model-bound result must remain short and establish a gap.
    results[0]["content"] = "1\talpha\n2\tx"
    req.write_text(json.dumps(payload))
    assert check() == ((expected[0][0], b"alpha\nx"), *expected[1:])
    res.write_text(json.dumps(dict(response, id="wrong-message")))
    with pytest.raises((AssertionError, ValueError)):
        check()


def test_ac11_observed_claude_prefix_survives_restart(tmp_path, monkeypatch):
    from tests import review_session_trial_cases as cases
    from tests.gate.test_review_session_claude import _numbered

    cli = "claude"
    profile = dict(live.REVIEWERS[cli], version=cases.VERSIONS[cli])
    sample = _observed_trial(profile, "bound")
    proof = {
        k: sample[k]
        for k in ("checks", "control_sources", "proof_reference", "profile")
    }
    proof.update(controls={str(n): True for n in range(1, 15)}, proof_sha256="b" * 64)
    key = live._proof_id(proof)
    live._write_once(tmp_path / "claude-channels.json", proof)
    live.claim(tmp_path, "m4", cli, "full", profile, proof_id=key)
    sample.update(
        proof_id=key, diagnostic_cleanup=True, status="clipped", eligible=False
    )
    sample["measurement"].update(
        observation="clipped", outcome="limitation", credited=False
    )
    codes = sample["receipts"][:-1]
    monkeypatch.setattr(cases.trial, "RECEIPTS", codes)
    monkeypatch.setattr(cases.trial, "CONTROL", sample["control"])

    def pieces(directory, **kwargs):
        directory.mkdir(parents=True, exist_ok=True)
        targets = []
        for i, code in enumerate(codes, 1):
            p = directory / f"part-{i:02d}.txt"
            body = _probe_bytes(i, 1024, code)
            p.write_bytes(body)
            targets.append((p, body))
        return tuple(targets)

    monkeypatch.setattr(cases.trial, "stage_targets", pieces)

    def renderer(root, reads, answer):
        from dataclasses import replace

        reads[1] = replace(reads[1], body=reads[1].body[:718])
        yield from _numbered(root, reads, answer)

    args = cases.attempt(tmp_path / "adapter", monkeypatch, cli, renderer, "01-whole")
    first, (path, data), last = args["downstream"]
    args["downstream"] = (first, (path, data[:718]), last)
    verdict = cases.evaluate(args)
    assert verdict["outcome"] == "limitation" and not verdict["credited"]
    assert verdict["pieces"][1]["gaps"] == [[718, 1024]]
    live.record_evaluation(sample, args["targets"], verdict, args["downstream"])
    assert live.classify_trial(sample) == "clipped"
    live._write_once(tmp_path / "claude-full.json", sample)
    assert live.read_case(tmp_path, cli, "full")["status"] == "clipped"
    prefix = sample["evaluation"]["pieces"][1]["tool_prefix"]
    assert prefix == dict(bytes=718, sha256=live.digest(data[:718]))
    for changes in (dict(bytes=717), dict(sha256="c" * 64)):
        old = prefix.copy()
        prefix.update(changes)
        with pytest.raises(AssertionError):
            live.classify_trial(sample)
        prefix.update(old)


@pytest.mark.parametrize("cli", ["claude", "codex"])
@pytest.mark.parametrize("fault", ["exception", "survivors", "interrupt"])
def test_ac11_private_capture_cleanup_is_independent(tmp_path, monkeypatch, fault, cli):
    from tests.review_session_trial_helpers import CaptureCheck

    stage = live.QUALIFY[cli]
    _isolated_sources(tmp_path, monkeypatch)
    _synthetic_stage(tmp_path, monkeypatch)
    monkeypatch.setenv("HEDDLE_REVIEW_INPUTS_STAGE", stage)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    for name in list(live.os.environ):
        if (
            name.startswith(live._DIAGNOSTIC_SETTINGS)
            or name == "CODEX_ROLLOUT_TRACE_ROOT"
        ):
            monkeypatch.delenv(name)
    selected = dict(live.REVIEWERS[cli], version="v1")
    monkeypatch.setattr(live, "profile", lambda *a: selected)
    monkeypatch.setattr(live, "qualification_evidence", lambda *a: {"checks": []})

    def broken(*args):
        if fault == "interrupt":
            raise KeyboardInterrupt
        if fault == "exception":
            raise OSError("no process list")
        return {"survivors": [42]}

    monkeypatch.setattr(live, "stop_launch", broken)
    base = tmp_path / "case"
    base.mkdir()
    with (
        pytest.raises(
            KeyboardInterrupt if fault == "interrupt" else CaptureCheck
        ) as caught,
        live.attempt(cli, "full", base) as (record, _, _, _, capture),
    ):
        (capture / "synthetic.request.json").write_text("private-body")
        record["launches"] = 1
        raise CaptureCheck("coverage")
    assert not capture.exists()
    saved = live.read_case(live.EVIDENCE / stage, cli, "full")
    assert saved["status"] == "pending" and saved["inspection_required"]
    assert saved["diagnostic_cleanup"] is False and saved["process_cleanup"] is False
    assert saved["cleanup_error"] and "private-body" not in json.dumps(saved)
    assert not saved["eligible"] and saved["diagnostic"] == "CaptureCheck"
    if fault == "interrupt":
        assert saved["cleanup_error"] == "KeyboardInterrupt"
        assert isinstance(caught.value.__context__, CaptureCheck)


@pytest.mark.parametrize(
    "change",
    [
        dict(failed_request_check="launch"),
        dict(turns=65),
        dict(turns_observed=False),
        pytest.param(dict(observed_tool_calls=0), id="tool-count"),
    ],
)
def test_ac11_restart_checks_claude_turns_and_request_status(tmp_path, change):
    cli = "claude"
    profile = dict(live.REVIEWERS[cli], version="v1")
    full = _observed_trial(profile, "bound")
    proof = {
        k: full[k] for k in ("checks", "control_sources", "proof_reference", "profile")
    }
    proof.update(controls={str(n): True for n in range(1, 15)}, proof_sha256="b" * 64)
    key = live._proof_id(proof)
    live._write_once(tmp_path / "claude-channels.json", proof)
    full.update(proof_id=key, diagnostic_cleanup=True)
    skip = _measured_probe("skip", "omitted", profile, key, independent=True)
    skip.pop("history")
    skip.update(
        diagnostic_cleanup=True,
        stage="m4",
        trial_profile=full["trial_profile"],
        checks=full["checks"],
    )
    skip["measurement"].update(skip["trial_profile"])
    events = full["trace"]["events"]
    names = ["part-01.txt", "part-03.txt"]
    skip["trace"].update(
        events=[events[0], *events[2:]], accessed=names, summary_only=[]
    )
    skip["observed_tool_calls"] = 3
    for sample in (full, skip):
        case = sample["case"]
        live.claim(tmp_path, "m4", cli, case, profile, proof_id=key)
        live._write_once(tmp_path / f"claude-{case}.json", sample)
        assert live.read_case(tmp_path, cli, case)["status"] == sample["status"]
    (tmp_path / "claude-full.json").write_text(json.dumps(dict(full, **change)))
    assert live.read_case(tmp_path, cli, "full")["status"] == "pending"
    with pytest.raises(AssertionError):
        live.claim(tmp_path, "m4", cli, "300000-1", profile, proof_id=key)
    assert not (tmp_path / "claude-300000-1.attempt").exists()


@pytest.mark.parametrize("skip", [False, True])
def test_ac11_private_codex_request_observer(tmp_path, monkeypatch, skip):
    """The encoded successful request is authoritative even when the prompt is whole."""
    import struct

    from tests import review_session_trial_helpers as trial
    from tests.gate.test_review_session_codex import _events
    from tests.review_session_trial_cases import Read

    host = tmp_path / "trial"
    host.mkdir()
    capture = tmp_path / "capture"
    capture.mkdir(mode=0o700)
    thread = "e4400fd7-86c0-4919-8a8c-1312639289dd"
    trace_id = "f894b704-ffc1-4146-90c8-ade41c86a84f"
    bundle = capture / f"trace-{trace_id}-{thread}"
    shards = bundle / "payloads"
    shards.mkdir(parents=True)
    (bundle / "manifest.json").write_text(
        json.dumps(
            dict(
                schema_version=3,
                trace_id=trace_id,
                rollout_id=thread,
                root_thread_id=thread,
                started_at_unix_ms=1,
                raw_event_log="trace.jsonl",
                payloads_dir="payloads",
            )
        )
    )
    model = live.REVIEWERS["codex"]["model"]
    targets = tuple(
        (host / name, data)
        for name, data in (("a", b"alpha\nxx"), ("b", b"beta\n"), ("c", b"gamma\nzz"))
    )
    for path, data in targets:
        path.write_bytes(data)
    expected = targets[::2] if skip else targets
    prompt = "Check synthetic d066a5.\n" + "\n".join(str(p) for p, _ in targets)
    raw = host / "raw.out"
    events = list(_events(host, [Read(p, b) for p, b in expected], {"text": "ok"}))
    events[0]["thread_id"] = thread
    raw.write_text("".join(json.dumps(e) + "\n" for e in events))
    calls = [
        dict(
            type="function_call",
            name="exec_command",
            call_id=f"call_{i}",
            arguments=json.dumps(dict(cmd=f"cat {p}")),
        )
        for i, (p, _) in enumerate(expected)
    ]
    header = (
        "Chunk ID: deabcd\nWall time: 0.0012 seconds\n"
        "Process exited with code 0\nOriginal token count: 4\nOutput:\n"
    )
    outputs = [
        dict(
            type="function_call_output",
            call_id=call["call_id"],
            output=header + body.decode(),
        )
        for call, (_, body) in zip(calls, expected, strict=True)
    ]
    user = dict(
        type="message", role="user", content=[dict(type="input_text", text=prompt)]
    )
    requests = [
        dict(type="response.create", model=model, input=[user]),
        dict(
            type="response.create",
            model=model,
            previous_response_id="resp_0",
            input=outputs,
        ),
    ]
    prepared = json.dumps(dict(input=[user, *calls, *outputs]))

    def ref(name, kind):
        return dict(raw_payload_id=name, kind=dict(type=kind), shard=1)

    payloads = [dict(type="rollout_started", root_thread_id=thread, trace_id=trace_id)]
    for i in range(2):
        payloads.extend(
            [
                dict(
                    type="inference_started",
                    inference_call_id=f"inf{i}",
                    thread_id=thread,
                    codex_turn_id="turn1",
                    model=model,
                    provider_name="OpenAI",
                    request_payload=ref(f"req{i}", "inference_request"),
                    prepared_prompt_payload=ref("prepared", "prepared_prompt"),
                ),
                dict(
                    type="inference_completed",
                    inference_call_id=f"inf{i}",
                    response_id=f"resp_{i}",
                    upstream_request_id=f"request{i}",
                    response_payload=ref(f"res{i}", "inference_response"),
                ),
            ]
        )
    payloads.append(dict(type="recording_completed"))
    result_ref = payloads[3]["request_payload"]
    result_ref["parts"] = [ref("output", "model_item")]
    shard = shards / "000001.zst"
    # Stand in for zstd only. Keep the actual length-prefixed shard records.
    monkeypatch.setattr(
        trial, "_decode_trace_shard", lambda path: path.read_bytes(), raising=False
    )

    def check(*, reply_output=False, duplicate=None):
        lines = []
        for n, event in enumerate(payloads, 1):
            turn = event["type"].startswith("inference_")
            lines.append(
                json.dumps(
                    dict(
                        schema_version=3,
                        seq=n,
                        wall_time_unix_ms=n,
                        rollout_id=thread,
                        thread_id=thread if turn else None,
                        codex_turn_id="turn1" if turn else None,
                        payload=event,
                    )
                )
            )
        (bundle / "trace.jsonl").write_text("\n".join(lines) + "\n")
        part = json.dumps(outputs[0])
        sent = (
            requests[1] if not reply_output else dict(requests[1], input=outputs[:-1])
        )
        fragments = json.dumps(sent).split(part)
        assert len(fragments) == 2
        records = {
            "prepared": prepared,
            "req0": json.dumps(requests[0]),
            "req1": json.dumps(fragments),
            "output": part,
        }
        if duplicate:
            # One encoded output with two conflicting values. Neither order
            # establishes the content of this tool return.
            values = [outputs[0]["output"], header + "a"]
            if duplicate == "short-first":
                values.reverse()
            encoded = ", ".join('"output": ' + json.dumps(v) for v in values)
            records["output"] = part.replace(
                '"output": ' + json.dumps(outputs[0]["output"]), encoded
            )
        for i in range(2):
            records[f"res{i}"] = json.dumps(
                dict(
                    response_id=f"resp_{i}",
                    upstream_request_id=f"request{i}",
                    output_items=(calls + (outputs[-1:] if reply_output else []))
                    if i == 0
                    else [],
                )
            )
        with shard.open("wb") as stream:
            for name, text in records.items():
                data = text.encode()
                stream.write(
                    struct.pack("<HQ", len(name), len(data)) + name.encode() + data
                )
        execution = SimpleNamespace(raw_out_path=raw, cli_exit=0, failure_reason=None)
        return tuple(
            trial.observe_downstream(
                execution=execution,
                targets=targets,
                checks=[
                    dict(
                        source="semantics",
                        status="downstream",
                        evidence="synthetic encoded request",
                    )
                ],
                capture=capture,
                prompt=prompt,
                cli="codex",
            )
        )

    assert check() == expected
    for where, change in (
        (payloads[4], dict(type="inference_failed")),
        (payloads[3], dict(thread_id="another")),
        (result_ref, dict(capture=dict(status="omitted", original_bytes=123))),
        (outputs[0], dict(call_id="other")),
        (calls[0], dict(arguments=json.dumps(dict(cmd=f"cat {host}/decoy")))),
        (requests[1], dict(previous_response_id="unrelated")),
        (outputs[0], dict(output=header.replace("code 0", "code 1") + "alpha\nxx")),
    ):
        original = where.copy()
        where.update(change)
        with pytest.raises((AssertionError, ValueError)):
            check()
        where.clear()
        where.update(original)
    # A model's own response cannot supply a missing outgoing tool result.
    # Agreement within the trace cannot substitute for the selected model.
    refused = []
    for mismatch in ("reply", "model"):
        with monkeypatch.context() as change:
            if mismatch == "model":
                for entry in (payloads[1], payloads[3], *requests):
                    change.setitem(entry, "model", "different-profile")
            try:
                check(reply_output=mismatch == "reply")
            except trial.CaptureCheck:
                refused.append(mismatch)
    assert refused == ["reply", "model"]
    outputs[0]["output"] = header + "alpha\nx"
    assert check() == ((expected[0][0], b"alpha\nx"), *expected[1:])

    for order in ("whole-first", "short-first"):
        with pytest.raises(trial.CaptureCheck):
            check(duplicate=order)
    for position in (2, -2):
        before = raw.read_bytes()
        changed = events.copy()
        changed[position] = dict(
            type="item.completed",
            item=dict(
                type="reasoning" if position == 2 else "agent_message",
                id=events[3]["item"]["id"],
                text="metadata",
            ),
        )
        raw.write_text("".join(json.dumps(e) + "\n" for e in changed))
        with pytest.raises(trial.CaptureCheck):
            check()
        raw.write_bytes(before)


@pytest.mark.parametrize(
    "change",
    ["count", "summary", "count-first", "count-last", "summary-first", "summary-last"],
)
def test_ac11_codex_restart_checks_command_evidence(tmp_path, change):
    cli = "codex"
    profile = dict(live.REVIEWERS[cli], version="v1")
    full = _observed_trial(profile, "bound")
    proof = {
        k: full[k] for k in ("checks", "control_sources", "proof_reference", "profile")
    }
    proof.update(controls={str(n): True for n in range(1, 15)}, proof_sha256="b" * 64)
    key = live._proof_id(proof)
    live._write_once(tmp_path / "codex-channels.json", proof)
    full.update(proof_id=key, diagnostic_cleanup=True)
    skip = _measured_probe("skip", "omitted", profile, key, independent=True)
    skip.pop("history")
    skip.update(
        diagnostic_cleanup=True,
        stage="m5",
        trial_profile=full["trial_profile"],
        checks=full["checks"],
    )
    skip["measurement"].update(skip["trial_profile"])
    events = full["trace"]["events"]
    names = ["part-01.txt", "part-03.txt"]
    skip["trace"].update(
        events=[events[0], *events[2:]], accessed=names, summary_only=[]
    )
    skip["observed_tool_calls"] = 2
    for sample in (full, skip):
        case = sample["case"]
        live.claim(tmp_path, "m5", cli, case, profile, proof_id=key)
        live._write_once(tmp_path / f"codex-{case}.json", sample)
        assert live.read_case(tmp_path, cli, case)["status"] == sample["status"]
    if change == "count":
        full["observed_tool_calls"] = 0
    elif change == "summary":
        trace = full["trace"]
        trace["summary_only"] = trace["accessed"]
        trace["accessed"] = []
        for event in trace["events"]:
            event["report_ids"] = []
    encoded = json.dumps(full)
    if "-" in change:
        field, order = change.split("-")
        key, bad, good = (
            ("observed_tool_calls", 0, 3)
            if field == "count"
            else ("summary_only", ["part-01.txt"], [])
        )
        token = json.dumps(key) + ": "
        values = (bad, good) if order == "first" else (good, bad)
        assert encoded.count(token + json.dumps(good)) == 1
        encoded = encoded.replace(
            token + json.dumps(good), ", ".join(token + json.dumps(v) for v in values)
        )
    (tmp_path / "codex-full.json").write_text(encoded)
    assert live.read_case(tmp_path, cli, "full")["status"] == "pending"
    with pytest.raises(AssertionError):
        live.claim(tmp_path, "m5", cli, "300000-1", profile, proof_id=key)
    assert not (tmp_path / "codex-300000-1.attempt").exists()


@pytest.mark.parametrize("cli", ["codex", "claude"])
def test_ac11_retrieval_cannot_inherit_capture_before_profile(
    tmp_path, monkeypatch, cli
):
    _synthetic_stage(tmp_path, monkeypatch)
    monkeypatch.setenv("HEDDLE_REVIEW_INPUTS_STAGE", "implement-exit")
    key = "CODEX_ROLLOUT_TRACE_ROOT" if cli == "codex" else "OTEL_LOG_RAW_API_BODIES"
    monkeypatch.setenv(key, "invalid")
    monkeypatch.setattr(
        live,
        "profile",
        lambda *_: pytest.fail("profile launched with inherited capture"),
    )
    with (
        pytest.raises(AssertionError, match="diagnostic"),
        live.attempt(cli, "retrieve", tmp_path),
    ):
        pytest.fail("admitted inherited capture")
    assert not list(tmp_path.rglob("*.attempt"))


@pytest.mark.parametrize("case", ["full", "skip"])
def test_ac13_unmatched_capture_preserves_every_missing_range(
    tmp_path, monkeypatch, case
):
    """A complete upstream answer cannot fill the missing downstream ranges."""
    from tests import review_session_trial_helpers as trial

    report = _measured_probe(
        case,
        "omitted" if case == "skip" else "whole",
        dict(live.REVIEWERS["codex"], version="v1"),
        "bound",
        independent=True,
    )
    for k in ("evaluation", "downstream", "history"):
        report.pop(k)
    report.update(status="pending", eligible=False)
    targets = tuple(
        (tmp_path / item["path"], _probe_bytes(i, item["bytes"], f"{i:016x}"))
        for i, item in enumerate(report["fixture"], 1)
    )

    def unmatched(**kwargs):
        raise trial.CaptureCheck("response")

    monkeypatch.setattr(trial, "observe_downstream", unmatched)
    with pytest.raises(trial.CaptureCheck, match="response"):
        live.observe_delivery(
            report,
            execution=SimpleNamespace(cli_exit=0, failure_reason=None),
            targets=targets,
            checks=report["checks"],
            capture=tmp_path,
            prompt="synthetic",
            cli="codex",
        )
    assert report["failed_request_check"] == "response"
    assert not report["eligible"] and report["status"] == "pending"
    result = report["evaluation"]
    assert not result["credited"] and result["outcome"] == "insufficient"
    for i, (piece, row) in enumerate(
        zip(result["pieces"], report["fixture"], strict=True), 1
    ):
        assert piece["path"] == row["path"] and piece["status"] == "unobserved"
        assert not piece["credited"] and piece["gaps"] is None
        assert piece["missing"] == [[0, row["bytes"]]]
        assert ("omit" in piece["reason"].lower()) == (case == "skip" and i == 2)


@pytest.mark.parametrize("fault", ["unmatched", "io"])
def test_ac13_failed_capture_keeps_known_prefix_gap(tmp_path, monkeypatch, fault):
    """Only delivery is unknown. A verifiable short tool return remains short."""
    from tests import review_session_trial_helpers as trial
    from tests.gate.test_review_session_codex import _events
    from tests.review_session_trial_cases import Read

    _synthetic_stage(tmp_path, monkeypatch)
    cli = "codex"
    monkeypatch.setenv("HEDDLE_REVIEW_INPUTS_STAGE", "m5")
    monkeypatch.delenv("CODEX_ROLLOUT_TRACE_ROOT", raising=False)
    profile = dict(live.REVIEWERS[cli], version="v1")
    monkeypatch.setattr(live, "profile", lambda *_: profile)
    base = tmp_path / "case"
    base.mkdir()
    expected = OSError if fault == "io" else trial.CaptureCheck
    if fault == "io":

        def broken(*args, **kwargs):
            raise OSError("private diagnostic detail")

        monkeypatch.setattr(trial, "_capture_json", broken)
    with (
        pytest.raises(expected),
        live.attempt(cli, "full", base) as (report, _, _, _, capture),
    ):
        host = base / "project"
        host.mkdir()
        monkeypatch.chdir(host)
        sample = _observed_trial(profile, report["proof_id"])
        targets = tuple(
            (host / item["path"], _probe_bytes(i, item["bytes"], f"{i:016x}"))
            for i, item in enumerate(sample["fixture"], 1)
        )
        for path, body in targets:
            path.write_bytes(body)
        reads = [
            Read(path, body[:718] if i == 1 else body)
            for i, (path, body) in enumerate(targets)
        ]
        assert sample["receipts"][1].encode() in reads[1].body
        events = list(_events(host, reads, {"summary": " ".join(sample["receipts"])}))
        thread = "e4400fd7-86c0-4919-8a8c-1312639289dd"
        events[0]["thread_id"] = thread
        (capture / f"trace-f894b704-ffc1-4146-90c8-ade41c86a84f-{thread}").mkdir()
        raw = host / "raw.out"
        raw.write_text("".join(json.dumps(e) + "\n" for e in events))
        for k in (
            "fixture",
            "receipts",
            "trace",
            "control",
            "checks",
            "observed_tool_calls",
        ):
            report[k] = sample[k]
        report.update(launches=1, exit=0, termination="completed")
        execution = SimpleNamespace(
            cli_exit=0, raw_out_path=raw, failure_reason=None, other_failures=()
        )
        live.observe_delivery(
            report,
            execution=execution,
            targets=targets,
            checks=sample["checks"],
            capture=capture,
            prompt="synthetic",
            cli=cli,
        )
    saved = live.read_case(live.EVIDENCE / "m5", cli, "full")
    assert saved["diagnostic_cleanup"] and not capture.exists()
    assert saved["status"] == "pending" and not saved["eligible"]
    assert saved[
        "diagnostic"
    ] == expected.__name__ and "private diagnostic detail" not in json.dumps(saved)
    verdict = saved["evaluation"]
    assert verdict["outcome"] == "insufficient" and not verdict["credited"]
    assert [r["status"] for r in verdict["pieces"]] == [
        "unobserved",
        "incomplete",
        "unobserved",
    ]
    assert all(
        not r["credited"] and r["missing"] == [[0, 1024]] for r in verdict["pieces"]
    )
    assert verdict["pieces"][1]["gaps"] == [[718, 1024]]
