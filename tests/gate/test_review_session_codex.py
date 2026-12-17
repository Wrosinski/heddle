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
    "conflict", ["metadata", "message", "start", "end", "reversed", "phase"]
)
def test_ac13_conflicting_codex_operations(tmp_path, monkeypatch, conflict):
    """A complete output cannot repair conflicting command observations."""

    def events(root, reads, answer):
        rows = list(_events(root, reads, answer))
        if conflict == "phase":
            rows[2]["item"].update(aggregated_output="", exit_code=None)
            rows[-2]["item"]["phase"] = "final_answer"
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
