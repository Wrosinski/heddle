"""m3 trial contracts. Explicit trial targets are separate from transport chunks."""

import pytest

from tests import review_session_trial_cases as cases

pytestmark = pytest.mark.acceptance
CLI = "antigravity"
CONTROLS = {
    **cases.CONTROLS,
    "relative": cases.WHOLE,
    "unknown-window": cases.UNSEEN,
    "active-only": cases.UNSEEN,
}


def _events(root, reads, answer):
    init = dict(
        model="gemini-4-neon", cwd=str(root), tools=["read_file", "run_command"]
    )
    yield dict(event="init", init=init)
    for i, read in enumerate(reads, 1):
        path = str(read.path)
        tool = "read_file"
        args = {"Path": path}
        if read.action == "06-first-twenty":
            args.update(StartLine=1, EndLine=20)
        if read.action == "last-twenty":
            args.update(StartLine=21, EndLine=40)
        if read.action == "unknown-window":
            args.update(ByteOffset=1)
        # agy can report the same total for a ranged and an unrestricted read.
        raw = read.path.read_bytes() if "twenty" in read.action else read.body
        output = f"{len(raw.splitlines())} lines, {len(raw)} bytes"
        if metadata := read.metadata():
            command, output = metadata
            args = {"CommandLine": f"{command} {path}", "Cwd": str(root)}
            tool = "run_command"
        if read.action == "clipping-notice":
            output = "20 lines, 440 bytes, output truncated"
        if read.action == "13-unknown":
            output = {"new-format": output}
        info = dict(name=tool, parameters=args)
        step = dict(step_index=i, step_type="tool", tool_name=tool, tool_info=info)
        yield dict(event="step_update", step_update=dict(step, state="ACTIVE"))
        if read.action == "active-only":
            continue
        done = dict(info, output=output)
        if read.action == "09-error":
            done["error"] = {"type": "tool_error", "message": "read failed"}
        yield dict(
            event="step_update", step_update=dict(step, state="DONE", tool_info=done)
        )
    yield dict(event="result", result=dict(status="SUCCESS", structured_output=answer))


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


@pytest.mark.parametrize("case", cases.ADMISSION)
def test_ac13_trial_admission(tmp_path, monkeypatch, case):
    denied = cases.admission(tmp_path, monkeypatch, CLI, _events, case)
    assert not denied["credited"]


@pytest.mark.parametrize("case", cases.PARITY)
def test_ac13_route_parity(tmp_path, monkeypatch, case):
    actual = cases.parity(tmp_path, monkeypatch, CLI, _events, case, "chunked")
    assert actual["credited"] is (case in {"01-whole", "12-long"})
