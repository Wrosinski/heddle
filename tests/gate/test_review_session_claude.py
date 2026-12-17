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


def _numbered(root, reads, answer):
    from tests.review_session_trial_helpers import render_numbered

    for event in _events(root, reads, answer):
        if event["type"] == "user":
            block = event["message"]["content"][0]
            key = block["tool_use_id"]
            if key != "other":
                read = reads[int(key.split("_")[1]) - 1]
                if not read.metadata() and read.action not in {
                    "13-unknown",
                    "bad-numbering",
                    "clipping-notice",
                }:
                    start = 21 if read.action == "last-twenty" else 1
                    text = render_numbered(read.body, start)
                    if read.action == "text-block":
                        block["content"][0]["text"] = text
                    else:
                        block["content"] = text
        yield event


@pytest.mark.parametrize("case", CONTROLS)
def test_ac12_numbered(tmp_path, monkeypatch, case):
    cases.control(tmp_path, monkeypatch, CLI, _numbered, case, CONTROLS[case])


def _change_stream(args, change):
    import json

    raw = args["execution"].raw_out_path
    events = [json.loads(line) for line in raw.read_bytes().splitlines()]
    change(events)
    raw.write_text("".join(json.dumps(e) + "\n" for e in events))


def test_ac12_numbered_missing_empty_field(tmp_path, monkeypatch):
    args = cases.attempt(tmp_path, monkeypatch, CLI, _numbered, "01-whole")

    def shorten(events):
        result = events[4]["message"]["content"][0]
        assert result["content"].endswith("\n41\t")
        result["content"] = result["content"][:-4]

    _change_stream(args, shorten)
    verdict = cases.evaluate(args)
    assert not verdict["credited"] and verdict["pieces"][1]["gaps"] == [[879, 880]]


@pytest.mark.parametrize(
    "shape", ["unknown", "container", "block", "not-dict", "init", "result"]
)
def test_ac13_unrecognized_claude_operations(tmp_path, monkeypatch, shape):
    args = cases.attempt(tmp_path, monkeypatch, CLI, _numbered, "01-whole")
    path = args["targets"][1][0]
    call = dict(
        type="tool_use",
        id="write",
        name="Write",
        input=dict(file_path=str(path), content="x"),
    )
    bad = dict(type="assistant", message=dict(role="assistant", content=call))
    if shape == "unknown":
        bad = dict(type="mystery")
    elif shape == "block":
        bad["message"]["content"] = [dict(call, type="unknown_operation")]
    elif shape == "not-dict":
        bad["message"]["content"] = [False]

    def corrupt(events):
        if shape in {"init", "result"}:
            events[0 if shape == "init" else -1]["message"] = dict(
                role="assistant", content=[call]
            )
        else:
            events.insert(-1, bad)

    _change_stream(args, corrupt)
    verdict = cases.evaluate(args)
    assert not verdict["credited"] and verdict["outcome"] == "insufficient"
    assert any("stream:" in f for f in verdict["failures"])


@pytest.mark.parametrize("together", [False, True])
@pytest.mark.parametrize("whole_pair", [False, True])
def test_ac12_delayed_read_keeps_its_own_result(
    tmp_path, monkeypatch, together, whole_pair
):
    """A is whole upstream. Its own downstream return decides its credit."""
    from copy import deepcopy

    args = cases.attempt(tmp_path, monkeypatch, CLI, _events, "01-whole")
    first, (path, data), last = args["downstream"]

    def reorder(events):
        call, returned = events[3:5]
        second = deepcopy(call)
        second["message"]["content"][0]["id"] = "extra"
        result = deepcopy(returned)
        block = result["message"]["content"][0]
        block.update(tool_use_id="extra", content=data[:440].decode())
        events[3:5] = [call, second, result]
        if together:
            result["message"]["content"].extend(returned["message"]["content"])
        else:
            events.insert(6, returned)

    _change_stream(args, reorder)
    a, b = (data, data[:440]) if whole_pair else (data[:440], data)
    args["downstream"] = (first, (path, a), (path, b), last)
    verdict = cases.evaluate(args)
    assert verdict["credited"] is whole_pair
    assert verdict["pieces"][1]["missing"] == ([] if whole_pair else [[0, 880]])


def test_ac11_disabled_source_cannot_establish_delivery():
    from tests.review_session_trial_helpers import summarize_series

    _, sample, _, _ = next(cases._series_inputs(CLI))
    sample["checks"][1]["status"] = "downstream"
    sample["checks"][2]["status"] = "absent"
    verdict = summarize_series(**sample)
    assert verdict["outcome"] == "pending" and not verdict["credited"]
    assert verdict["reasons"]


def test_ac13_quiet_events_cannot_hide_a_message(tmp_path, monkeypatch):
    args = cases.attempt(tmp_path, monkeypatch, CLI, _numbered, "01-whole")
    quiet = [
        dict(type="rate_limit_event", rate_limit_info={"status": "allowed"}),
        dict(
            type="system",
            subtype="thinking_tokens",
            estimated_tokens=12,
            estimated_tokens_delta=3,
        ),
    ]

    def with_metadata(events):
        events[1:1] = quiet

    _change_stream(args, with_metadata)
    assert cases.evaluate(args)["credited"]
    _change_stream(args, lambda events: events[1].update(message=events[3]["message"]))
    assert not cases.evaluate(args)["credited"]


@pytest.mark.parametrize("outage", [5, None], ids=["transient", "persistent"])
@pytest.mark.parametrize("turn_limit", [False, True])
def test_ac13_assigned_access_survives_log_outage(
    tmp_path, monkeypatch, capsys, outage, turn_limit
):
    """An assigned call keeps all known failure causes during a log outage."""
    from pathlib import Path

    import yaml

    from heddle.gate.runners import claude
    from tests.gate import test_claude_runner as shim

    original_append = claude.append_log
    original_open = Path.open
    gate_log = None
    launches = 0

    def append(path, text):
        nonlocal gate_log, launches
        if text.startswith("ClaudeCmd:"):
            launches += 1
        if text.startswith("ReviewScope: out-of-scope"):
            gate_log = path
        return original_append(path, text)

    def opened(path, mode="r", *args, **kwargs):
        nonlocal outage
        if path == gate_log and mode == "a" and outage != 0:
            if outage is not None:
                outage -= 1
            raise OSError("test log outage")
        return original_open(path, mode, *args, **kwargs)

    monkeypatch.setattr(claude, "append_log", append)
    monkeypatch.setattr(Path, "open", opened)
    if turn_limit:
        finish = shim.ClaudeStream.finish

        def limited(stream):
            rows = finish(stream)
            rows[-1].update(subtype="error_max_turns", is_error=True)
            return rows

        monkeypatch.setattr(shim.ClaudeStream, "finish", limited)
    state_path, code, response = shim._assigned_claude_run(
        tmp_path,
        monkeypatch,
        capsys,
        lambda layout: [
            shim._tool("Read", "1\t# Sibling review", file_path=str(layout.sibling))
        ],
    )
    assert launches == 1 and gate_log is not None
    assert code == 3 and not response["ok"], response
    [attempt] = yaml.safe_load(state_path.read_text())["review_assignments"]["attempts"]
    assert attempt["source"] is None and attempt["interpretation"] is None
    assert not list((state_path.parent / "reviews").glob("*.capture.json"))
    reason = attempt["outcome"]["reason"]
    assert reason.startswith("out-of-scope-access") and "execution-failure" in reason
    assert ("max-turns" in reason) == turn_limit
