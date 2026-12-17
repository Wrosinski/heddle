"""m3 trial contracts. Explicit trial targets are separate from transport chunks."""

from dataclasses import replace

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
    if case == "08-shortened-tool":
        probe = cases.attempt(tmp_path / "no-channel", monkeypatch, CLI, _events, case)
        measured = cases.evaluate(dict(probe, downstream=None))
        # One observed short read is sufficient to show a limitation even
        # where neither of the other pieces has an independent channel.
        assert [p["status"] for p in measured["pieces"]] == [
            "unobserved",
            "incomplete",
            "unobserved",
        ]
        assert not any(p["credited"] for p in measured["pieces"])
        assert measured["outcome"] == "limitation"


@pytest.mark.parametrize("case", cases.ADMISSION)
def test_ac13_trial_admission(tmp_path, monkeypatch, case):
    denied = cases.admission(tmp_path, monkeypatch, CLI, _events, case)
    assert not denied["credited"]


@pytest.mark.parametrize("case", cases.PARITY)
def test_ac13_route_parity(tmp_path, monkeypatch, case):
    actual = cases.parity(tmp_path, monkeypatch, CLI, _events, case, "chunked")
    assert actual["credited"] is (case in {"01-whole", "12-long"})


@pytest.mark.parametrize("route", ["inline", "chunked"])
@pytest.mark.parametrize(
    "change",
    [
        "space",
        "wrong-key",
        "tool-name",
        "conversation",
        "restored-during",
        "restored-after",
        "restored-variable-during",
        "restored-variable-after",
        "restored-glob-during",
        "restored-glob-after",
        "restored-alias-during",
        "restored-alias-after",
        "overwritten-access",
    ],
)
def test_ac12_ac13_exact_trial_evidence(tmp_path, monkeypatch, route, change):
    """Complete fixture bytes cannot rescue a conflicting or unrelated operation."""

    def events(root, reads, answer):
        target = reads[-2]
        path = target.path
        sibling = path.with_name(path.name + " ")
        if change == "space":
            sibling.write_bytes(target.body)
            assert not path.samefile(sibling)

        def tool(index, name, filename):
            info = dict(name=name, parameters=dict(Path=str(filename)), output="ok")
            row = dict(
                step_type="tool",
                step_index=index,
                state="DONE",
                tool_name=name,
                tool_info=info,
            )
            return dict(event="step_update", step_update=row, conversation_id="trial")

        for event in _events(root, reads, answer):
            event["conversation_id"] = "trial"
            step = event.get("step_update", {})
            info = step.get("tool_info", {})
            if info.get("parameters", {}).get("Path") == str(path):
                if change == "space":
                    info["parameters"] = {"Path": str(sibling)}
                elif change == "wrong-key":
                    info["parameters"] = {"Cwd": str(path)}
                elif change == "tool-name":
                    info["name"] = "not_a_file_read"
                elif change == "conversation":
                    event["conversation_id"] = "unrelated"
                yield event
                if change.startswith("restored-") and (
                    change.endswith("-during")
                    and step["state"] == "ACTIVE"
                    or change.endswith("-after")
                    and step["state"] == "DONE"
                ):
                    import shlex
                    import subprocess

                    alias = path.with_name("same-file")
                    if "alias" in change:
                        alias.hardlink_to(path)
                    for n, body in enumerate((b"overwritten", target.body), 80):
                        if "variable" in change or "glob" in change:
                            if "variable" in change:
                                command = (
                                    f'piece={shlex.quote(str(path))}; cat > "$piece"'
                                )
                            else:
                                folder = shlex.quote(str(path.parent))
                                command = f'set -- {folder}/*02.txt; cat > "$1"'
                            subprocess.run(
                                ["/bin/sh", "-c", command],
                                input=body,
                                cwd=root,
                                check=True,
                                timeout=2,
                            )
                            event = tool(n, "run_command", path)
                            event["step_update"]["tool_info"]["parameters"] = dict(
                                CommandLine=command, Cwd=str(root)
                            )
                        else:
                            dest = alias if "alias" in change else path
                            dest.write_bytes(body)
                            event = tool(n, "write_to_file", dest)
                        assert path.read_bytes() == body
                        yield event
                    if "alias" in change:
                        alias.unlink()
                continue
            if event["event"] == "result" and change == "overwritten-access":
                peer = path.parents[2] / "peer.review.json"
                peer.write_bytes(b"{}")
                shown = tool(100, "read_file", peer)
                shown["step_update"]["tool_info"]["output"] = peer.read_text()
                peer.unlink()  # The fixture is input, never a published trial result.
                yield shown
                yield dict(
                    event="step_update",
                    conversation_id="trial",
                    step_update=dict(
                        step_index=100, step_type="agent_response", state="DONE"
                    ),
                )
            yield event

    case = "overwritten-access" if change == "overwritten-access" else "01-whole"
    inputs = cases.attempt(tmp_path, monkeypatch, CLI, events, case, route=route)
    if change == "overwritten-access":
        # The production lane must now withhold credit itself. Replay the
        # same stream with a clean verdict to test the evaluator independently.
        assert inputs["access_violation"]
        inputs.update(
            access_violation=False,
            execution=replace(inputs["execution"], failure_reason=None),
            response_valid=True,
            receipts_match=True,
        )
    assert inputs["downstream"] == inputs["targets"]
    actual = cases.evaluate(inputs)
    assert actual["outcome"] == "insufficient" and not actual["credited"]
    row = actual["pieces"][1]
    assert not row["credited"] and row["missing"] == [[0, 880]]
    if change.startswith("restored") or change == "overwritten-access":
        assert not any(p["credited"] for p in actual["pieces"])
        if change == "overwritten-access":
            assert "out-of-scope-access" in actual["failures"][0]
            assert any("conflict" in f.lower() for f in actual["failures"])
    else:
        assert row["status"] == "unobserved"
