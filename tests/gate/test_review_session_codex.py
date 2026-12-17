"""m5 trial contracts. Command origin and exact returned content both matter."""

import json
import shlex

import pytest

from tests import review_session_trial_cases as cases

pytestmark = pytest.mark.acceptance
CLI = "codex"
CONTROLS = {
    **cases.CONTROLS,
    "relative": cases.WHOLE,
    "started-only": cases.UNSEEN,
    "empty": cases.UNSEEN,
    "unknown-cwd": cases.UNSEEN,
    "echo": cases.UNSEEN,
}


def _events(root, reads, answer):
    yield {"type": "thread.started", "thread_id": "trial"}
    yield {"type": "turn.started"}
    for i, read in enumerate(reads, 1):
        path = shlex.quote(str(read.path))
        command = f"cat {path}"
        body = read.body.decode()
        if read.action == "06-first-twenty":
            command = f"head -n 20 {path}"
        if read.action == "last-twenty":
            command = f"tail -n 20 {path}"
        if metadata := read.metadata():
            tool, body = metadata
            command = f"{tool} {path}"
        if read.action == "clipping-notice":
            body = read.body[:440].decode() + "[output truncated]"
        if read.action == "empty":
            body = ""
        if read.action == "unknown-cwd":
            command = f'cd "$UNKNOWN" && cat {read.path.name}'
        if read.action == "echo":
            command = f"printf %s {shlex.quote(body)}"
        item = dict(
            id=f"item_{i}",
            type="command_execution",
            command=shlex.join(["/bin/bash", "-lc", command]),
        )
        yield {"type": "item.started", "item": dict(item, status="in_progress")}
        if read.action == "started-only":
            continue
        done = dict(
            item,
            status="completed",
            exit_code=int(read.action == "09-error"),
            aggregated_output=body,
        )
        if read.action == "13-unknown":
            done["output"] = done.pop("aggregated_output")
        yield {"type": "item.completed", "item": done}
    yield {
        "type": "item.completed",
        "item": dict(id="final", type="agent_message", text=json.dumps(answer)),
    }
    yield {"type": "turn.completed", "usage": {}}


def test_ac13_survivor_native_scope(tmp_path, monkeypatch):
    """Survivor. Trial-only obligations never bypass the adapter access check."""
    reason = cases.scope_control(tmp_path, monkeypatch, CLI, _events)
    assert reason == "out-of-scope-access"


def test_ac11_series():
    assert cases.series(CLI)["no-channel"] == "unverifiable"


@pytest.mark.parametrize("case", CONTROLS)
def test_ac12_controls(tmp_path, monkeypatch, case):
    actual = cases.control(tmp_path, monkeypatch, CLI, _events, case, CONTROLS[case])
    assert actual["credited"] is (case in {"01-whole", "12-long", "relative"})


@pytest.mark.parametrize("case", (*cases.ADMISSION, "same-size-upstream"))
def test_ac13_trial_admission(tmp_path, monkeypatch, case):
    denied = cases.admission(tmp_path, monkeypatch, CLI, _events, case)
    assert not denied["credited"]


@pytest.mark.parametrize("case", cases.PARITY)
def test_ac13_route_parity(tmp_path, monkeypatch, case):
    actual = cases.parity(tmp_path, monkeypatch, CLI, _events, case, "indexed")
    assert actual["credited"] is (case in {"01-whole", "12-long"})


@pytest.mark.parametrize(
    "conflict",
    [
        "metadata",
        "message",
        "start",
        "end",
        "reversed",
        "phase",
        "quiet-first",
        "quiet-last",
    ],
)
def test_ac13_conflicting_codex_operations(tmp_path, monkeypatch, conflict):
    """A complete output cannot repair conflicting command observations."""

    def events(root, reads, answer):
        rows = list(_events(root, reads, answer))
        if conflict == "phase":
            rows[2]["item"].update(aggregated_output="", exit_code=None)
            rows[-2]["item"]["phase"] = "final_answer"
        elif conflict == "quiet-first":
            rows[4]["item"] = dict(
                type="reasoning", id=rows[5]["item"]["id"], text="plan"
            )
        elif conflict == "quiet-last":
            rows[-2]["item"]["id"] = rows[5]["item"]["id"]
        elif conflict == "metadata":
            rows[-1]["item"] = rows[2]["item"]
        elif conflict == "message":
            rows[-2]["item"]["command"] = rows[2]["item"]["command"]
        elif conflict == "start":
            rows[2]["item"].update(exit_code=1, status="failed")
        elif conflict == "end":
            rows[3]["item"]["error"] = "interrupted"
        else:
            rows[2], rows[3] = rows[3], rows[2]
        return rows

    args = cases.attempt(tmp_path, monkeypatch, CLI, events, "01-whole")
    result = cases.evaluate(args)
    if conflict == "phase":
        assert result["credited"]
    else:
        assert not result["credited"] and result["outcome"] == "insufficient"


def test_ac13_peer_start_without_completion(tmp_path, monkeypatch):
    """The named peer is already visible at the start of the command."""

    def events(root, reads, answer):
        rows = list(_events(root, reads, answer))
        lost = rows.pop(-3)
        assert (
            lost["type"] == "item.completed"
            and "peer.review.json" in lost["item"]["command"]
        )
        return rows

    args = cases.attempt(tmp_path, monkeypatch, CLI, events, "foreign")
    assert args["execution"].failure_reason.value == "out-of-scope-access"
    assert not cases.evaluate(args)["credited"]


def test_ac12_literal_carriage_return_in_command_operand(tmp_path, monkeypatch):
    """Bash treats the trailing carriage return as part of the filename."""
    import subprocess
    from pathlib import Path

    def events(root, reads, answer):
        rows = list(_events(root, reads, answer))
        middle = reads[1]
        decoy = Path(str(middle.path) + "\r")
        decoy.write_bytes(middle.body)
        script = f"cat {shlex.quote(str(middle.path))}\r"
        result = subprocess.check_output(
            ["/bin/bash", "--noprofile", "--norc", "-c", script], timeout=5
        )
        assert result == middle.body and not decoy.samefile(middle.path)
        for row in rows[4:6]:
            row["item"]["command"] = shlex.join(["/bin/bash", "-lc", script])
        rows[5]["item"]["aggregated_output"] = result.decode()
        return rows

    args = cases.attempt(tmp_path, monkeypatch, CLI, events, "01-whole")
    result = cases.evaluate(args)
    piece = result["pieces"][1]
    assert not result["credited"] and piece["status"] == "unobserved"
    assert piece["missing"] == [[0, piece["bytes"]]]


@pytest.mark.parametrize("outage", ["after-audit", "persistent"])
@pytest.mark.parametrize("cause", ["missing-turn-completed", "exit"])
def test_ac13_assigned_access_keeps_codex_failure(
    tmp_path, monkeypatch, capsys, outage, cause
):
    """Cover every log writer, including the final context and status lines."""
    from pathlib import Path

    import yaml

    from heddle.gate.runners import codex
    from tests.gate import test_codex_runner as shim

    original = shim._replaying_codex
    launches = []

    monitor = codex.run_monitored

    def counted(*args, **kwargs):
        launches.append(1)
        return monitor(*args, **kwargs)

    monkeypatch.setattr(codex, "run_monitored", counted)

    def replay(path, steps):
        result = original(path, steps)
        if cause == "exit":
            with path.open("a") as source:
                source.write("\nsys.exit(1)\n")
        return result

    monkeypatch.setattr(shim, "_replaying_codex", replay)
    if cause == "missing-turn-completed":
        events = shim._codex_events

        def incomplete(steps, text):
            return [e for e in events(steps, text) if e["type"] != "turn.completed"]

        monkeypatch.setattr(shim, "_codex_events", incomplete)

    gate_log = None
    append = codex.append_log
    original_open = Path.open
    writes = []

    def armed(path, text):
        nonlocal gate_log
        if text.startswith("ReviewScope: out-of-scope"):
            gate_log = path
        return append(path, text)

    def opened(path, mode="r", *args, **kwargs):
        if mode == "a" and path == gate_log:
            writes.append(path)
            if outage == "persistent" or len(writes) > 1:
                raise OSError("test log outage")
        return original_open(path, mode, *args, **kwargs)

    monkeypatch.setattr(codex, "append_log", armed)
    monkeypatch.setattr(Path, "open", opened)
    state_path, code, response = shim._assigned_codex_run(
        tmp_path,
        monkeypatch,
        capsys,
        [shim._run("cat reviews/peer-review.md", "# Sibling review\n")],
    )
    assert len(launches) == 1 and len(writes) > 1
    assert code == 3 and not response["ok"]
    [attempt] = yaml.safe_load(state_path.read_text())["review_assignments"]["attempts"]
    reason = attempt["outcome"]["reason"]
    assert reason.startswith("out-of-scope-access") and "execution-failure" in reason
    assert cause in reason
    assert attempt["source"] is None and attempt["interpretation"] is None
    assert not list((state_path.parent / "reviews").glob("*.capture.json"))


@pytest.mark.parametrize("before", [False, True])
@pytest.mark.parametrize("bad_type", [[], {}], ids=["list", "object"])
def test_ac13_peer_access_survives_malformed_event(
    tmp_path, monkeypatch, before, bad_type
):
    """Malformed metadata cannot hide a peer named earlier or later."""
    from heddle.gate.types import FailureReason

    def events(root, reads, answer):
        rows = list(_events(root, reads, answer))
        rows.insert(2 if before else -2, {"type": bad_type})
        return rows

    args = cases.attempt(tmp_path, monkeypatch, CLI, events, "foreign")
    assert args["execution"].failure_reason is FailureReason.OUT_OF_SCOPE_ACCESS
    assert FailureReason.EXECUTION_FAILURE in args["execution"].other_failures
    assert not cases.evaluate(args)["credited"]
