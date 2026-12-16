"""m4 trial contracts. Acknowledging a Read cannot establish its contents."""

import pytest

from tests import review_session_trial_cases as cases

pytestmark = pytest.mark.acceptance
CLI = "claude"
CONTROLS = {
    **cases.CONTROLS,
    "relative": cases.WHOLE,
    "text-block": cases.WHOLE,
    "missing-result": cases.UNSEEN,
    "unpaired": cases.UNSEEN,
    "bad-numbering": cases.UNSEEN,
}


def _events(root, reads, answer):
    yield dict(type="system", subtype="init", model="claude-fable-5-2", cwd=str(root))
    for i, read in enumerate(reads, 1):
        path = str(read.path)
        args = dict(file_path=path)
        name = "Read"
        output = read.body.decode()
        if read.action == "06-first-twenty":
            args.update(offset=1, limit=20)
        if read.action == "last-twenty":
            args.update(offset=21, limit=20)
        if metadata := read.metadata():
            command, output = metadata
            name, args = "Bash", dict(command=f"{command} {path}")
        if read.action == "bad-numbering":
            output = "".join(f"     1→{line}" for line in output.splitlines(True))
        if read.action == "clipping-notice":
            output = read.body[:440].decode() + "[output truncated]"
        if read.action == "13-unknown":
            output = [{"type": "image", "text": output}]
        if read.action == "text-block":
            output = [{"type": "text", "text": output}]
        tool_id = f"toolu_{i}"
        call = dict(type="tool_use", id=tool_id, name=name, input=args)
        yield dict(type="assistant", message=dict(role="assistant", content=[call]))
        if read.action == "missing-result":
            continue
        result = dict(
            type="tool_result",
            tool_use_id="other" if read.action == "unpaired" else tool_id,
            is_error=read.action == "09-error",
            content=output,
        )
        yield dict(type="user", message=dict(role="user", content=[result]))
    yield dict(
        type="result", subtype="success", is_error=False, structured_output=answer
    )


def test_ac13_survivor_native_scope(tmp_path, monkeypatch):
    """Survivor. Trial-only obligations never bypass the adapter access check."""
    reason = cases.scope_control(tmp_path, monkeypatch, CLI, _events)
    assert reason == "out-of-scope-access"


def test_ac11_series():
    assert cases.series(CLI)["no-channel"] == "unverifiable"


@pytest.mark.parametrize("case", CONTROLS)
def test_ac12_controls(tmp_path, monkeypatch, case):
    actual = cases.control(tmp_path, monkeypatch, CLI, _events, case, CONTROLS[case])
    assert actual["credited"] is (
        case in {"01-whole", "12-long", "relative", "text-block"}
    )


@pytest.mark.parametrize("case", (*cases.ADMISSION, "same-size-upstream"))
def test_ac13_trial_admission(tmp_path, monkeypatch, case):
    denied = cases.admission(tmp_path, monkeypatch, CLI, _events, case)
    assert not denied["credited"]
