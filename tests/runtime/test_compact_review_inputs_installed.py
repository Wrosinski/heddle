"""Installed plan reruns. Only the three external CLI binaries are doubled."""

from __future__ import annotations

import hashlib
import inspect
import json
import os
import shutil
import subprocess
import time
from dataclasses import replace
from pathlib import Path

import pytest
import yaml

from tests.gate.test_compact_review_ledger import (
    LANES,
    ROLE,
    SLOTS,
    check_history,
    check_workload,
    origins,
    plan_response,
    reason,
)
from tests.gate.test_review_report_references import answer, index
from tests.runtime.test_review_retention import interpretation
from tests.runtime.wheel_harness import write_executable
from tests.secondary_rounds_helpers import windowed
from tests.tiering_helpers import ASTRA_XHIGH, FABLE, NEON, entry
from tests.tiering_installed_helpers import admit, all_off, author_value, journey
from tests.tiering_review_helpers import disposition

pytestmark = [pytest.mark.acceptance, pytest.mark.e2e, pytest.mark.toolchain]
REVIEWERS = {"codex": ASTRA_XHIGH, "claude": FABLE, "antigravity": NEON}


@pytest.fixture(scope="module")
def stage_directory():
    root = Path(os.environ["HEDDLE_COMPACT_EVIDENCE"]).resolve(strict=True)
    assert root.name in {
        "m2",
        "m3",
        "implement-exit",
        "implement-exit-recheck",
        "post-review",
        "post-review-final",
    }
    assert root.is_dir() and root.is_absolute() and not root.stat().st_mode & 0o077
    dest = root / "installed"
    dest.mkdir(mode=0o700)
    return dest


@pytest.fixture(scope="module")
def compact_wheel(stage_directory, request, tmp_path_factory):
    # Resolve the shared session build only after the stage prerequisite.
    install_wheel = request.getfixturevalue("install_wheel")
    return install_wheel(tmp_path_factory.mktemp("compact-wheel"))


def external_cli():
    """Copied as a standalone standard-library program into an isolated PATH."""
    import hashlib
    import json
    import sys
    from pathlib import Path

    program = Path(sys.argv[0])
    directory = program.parent
    cli = {"agy": "antigravity"}.get(program.name, program.name)
    if "--version" in sys.argv:
        print("1.5.31")
        return
    control = json.loads((directory / f"{cli}.json").read_bytes())
    label = control["label"]
    out = directory / f"{label}-{cli}.call"
    out.touch(exist_ok=False)
    text = sys.stdin.read()
    events = []
    peer_sha256 = None
    route = "stdin"
    system_size = (
        len(sys.argv[sys.argv.index("--append-system-prompt") + 1].encode())
        if cli == "claude"
        else 0
    )

    def emit(**fields):
        print(json.dumps(fields))

    def read(path, *, failed=False):
        tool = {"name": "read_file", "parameters": {"Path": str(path)}}
        step = dict(
            conversation_id="synthetic",
            step_index=len(events) + 1,
            step_type="tool",
            tool_name="read_file",
        )
        events.append(dict(step, tool_info=dict(tool), state="ACTIVE"))
        if failed:
            tool["error"] = {"type": "tool_error", "message": "read failed"}
        else:
            tool["output"] = "File read"
        events.append(dict(step, tool_info=tool, state="ERROR" if failed else "DONE"))

    if cli == "antigravity":
        text = json.loads(text)["message"]["content"]
        route = "inline"
        if "The chunk index is:" in text:
            route = "chunked"
            pointer = Path(
                text.split("The chunk index is:", 1)[1].strip().splitlines()[0]
            )
            read(pointer)
            parts = []
            for row in json.loads(pointer.read_bytes())["chunks"]:
                path = Path(row["path"])
                read(path, failed=label == "failed-read" and not parts)
                parts.append(path.read_bytes())
            text = b"".join(parts).decode()
        if label == "peer":
            peer = Path.cwd() / control["peer"]
            peer_sha256 = hashlib.sha256(peer.read_bytes()).hexdigest()
            read(peer)
    from page_reader import items, manifest, report_parts

    ref = manifest(text)["private_inputs"]
    entries = []
    if ref:
        root = Path(ref["root"])
        entries = items(root, ref["index"], "reports")
    recovered = {}
    if label in ("retrieve", "damage", "failed-read"):
        assert entries
        for row in entries:
            read(root / row["locator"])
            data = []
            for name in report_parts(root, row):
                piece = root / name
                read(piece)
                data.append(piece.read_bytes())
            recovered[row["run_id"]] = hashlib.sha256(b"".join(data)).hexdigest()
        if label == "damage":
            piece.write_bytes(b"edited")
    out.write_text(
        json.dumps(
            dict(
                text=text,
                entries=entries,
                recovered=recovered,
                route=route,
                system_bytes=system_size,
                touched=len(events) // 2,
                peer_sha256=peer_sha256,
                damaged=piece.name if label == "damage" else None,
            )
        )
    )
    body = control["body"]
    if cli == "antigravity":
        emit(
            event="init",
            conversation_id="synthetic",
            init=dict(
                model="gemini-4-neon",
                cwd=str(Path.cwd()),
                tools=["read_file"],
                permission_mode="always-proceed",
            ),
        )
        for step in events:
            emit(event="step_update", step_update=step)
        emit(
            event="result",
            result=dict(
                conversation_id="synthetic",
                status="SUCCESS",
                response="",
                structured_output=body,
            ),
        )
    elif cli == "codex":
        value = json.dumps(body)
        Path(sys.argv[sys.argv.index("-o") + 1]).write_text(value)
        emit(type="item.completed", item={"type": "agent_message", "text": value})
        emit(type="turn.completed", usage={})
    else:
        emit(type="result", subtype="success", is_error=False, structured_output=body)


def install_providers(case, root):
    root.mkdir()
    shutil.copyfile(
        Path(__file__).parents[1] / "review_session_input_helpers.py",
        root / "page_reader.py",
    )
    program = (
        "#!/usr/bin/env python3\n"
        + inspect.getsource(external_cli)
        + "\nexternal_cli()\n"
    )
    for binary in ("claude", "codex", "agy"):
        write_executable(root / binary, program)
    case.env["PATH"] = f"{root}:{case.env['PATH']}"


def respond(root, cli, label, body, **options):
    (root / f"{cli}.json").write_text(
        json.dumps(dict(label=label, body=body, **options))
    )


def call(root, cli, label):
    return json.loads((root / f"{label}-{cli}.call").read_bytes())


def state(case):
    return yaml.safe_load(case.state.read_bytes())


def change(case, op, payload):
    result = case.run(
        "review",
        op,
        "--input-json",
        case.payload(f"{op}.json", payload),
        "--expect-revision",
        str(state(case)["revision"]),
        expected=(0, 4),
    )
    assert result["ok"], result


def account(case, ids, *, old=False):
    path = case.state.parent.relative_to(case.root) / "plan.md"
    rows = [
        disposition(
            run,
            item,
            status="settled"
            if item == "@coverage"
            else "retained"
            if old
            else "addressed",
            reason=reason(run, item, old=old),
            references=[str(path)],
        )
        for run, item in origins(ids)
    ]
    change(
        case,
        "disposition",
        dict(schema="heddle.review-disposition-input/v1", dispositions=rows),
    )

    return rows


def selection(cli):
    reviewer = REVIEWERS[cli]
    return (
        "--cli",
        cli,
        "--model",
        reviewer["model"],
        "--reasoning-effort",
        reviewer["reasoning_effort"],
    )


def accepted_sources(case):
    return [
        a["source"]["run_id"]
        for a in state(case)["review_assignments"]["attempts"]
        if a["source"] is not None
    ]


def attempts(case):
    return [
        dict(
            run_id=a["attempt_id"],
            cli=a["invocation"]["cli"],
            slot=a["reviewer_slot"],
            round=a["round_number"],
            outcome=a["outcome"]["kind"],
            reason=a["outcome"].get("reason"),
            input_hash=a["invocation"]["input_hash"],
        )
        for a in state(case).get("review_assignments", {}).get("attempts", [])
    ]


def historical_rounds(case, bin_dir, lanes):
    ids = []
    expected = []
    issued = []
    for number in (1, 2):
        label = f"round{number}"
        for cli, slot in zip(lanes, SLOTS, strict=True):
            body = plan_response(number, slot, origins(ids))
            expected.append(body)
            respond(bin_dir, cli, label, body)
        result = case.run("run-gates", expected=(4,))
        assert result["ok"], result
        members = result["data"]["members"]
        assert [m["reviewer_slot"] for m in members] == list(SLOTS)
        for cli in lanes:
            entries = call(bin_dir, cli, label)["entries"]
            assert [r["run_id"] for r in entries] == ids
        ids.extend(m["run_id"] for m in members)
        issued.extend(account(case, ids, old=number == 1))
        change(
            case,
            "round-open",
            dict(
                schema="heddle.review-round-input/v1",
                role=ROLE,
                scope="feature",
                purpose="verification",
                reason="Check the revised receipt ordering",
            ),
        )
    return ids, expected, issued


def failure_cases(case, bin_dir, tmp_path, body, faults):
    """Fork the same ready round. Each attempt gets its own host and ledger."""
    prior = accepted_sources(case)
    assert len(prior) == 4
    for label in ("damage", "peer", "failed-read", "overflow"):
        expected = prior.copy()
        fault = faults[label] = dict(expected=expected, outcome="failed")
        fork = replace(
            case,
            root=shutil.copytree(case.root, tmp_path / label),
            transcript=[],
            evidence=tmp_path / f"{label}.json",
        )
        peer_path = None
        if label == "peer":
            # A real secondary in this round, distinct from all four archives.
            respond(bin_dir, "codex", "known-peer", body)
            peer = fork.run("run-gate", ROLE, *selection("codex"), expected=(0, 4))
            fault["attempts"] = attempts(fork)
            assert peer["ok"] and peer["data"]["accepted"], peer
            peer_id = peer["data"]["run_id"]
            expected.append(peer_id)
            source = next(
                r
                for g in state(fork)["gates"]
                if g["gate"] == ROLE
                for r in g["runs"]
                if r["run_id"] == peer_id
            )
            peer_path = fork.state.parent.relative_to(fork.root) / source["artifact"]
            invocation = json.loads((fork.root / peer_path).read_bytes())["invocation"]
            fault.update(
                peer_run=peer_id,
                peer_sha256=source["artifact_sha256"],
                peer_slot=invocation["reviewer_slot"],
                peer_cli=invocation["execution"]["cli"],
                peer_round=invocation["round_number"],
            )
            assert (fault["peer_round"], fault["peer_slot"], fault["peer_cli"]) == (
                3,
                "secondary",
                "codex",
            )
            assert peer_id not in prior and accepted_sources(fork) == expected
        if label in ("overflow", "failed-read"):
            template = fork.root / ".heddle/overrides/plan-review.prompt.md"
            template.parent.mkdir(parents=True, exist_ok=True)
            template.write_text(
                "Check all obligations.\n" * 12000
                if label == "overflow"
                else "Verify all receipts \u200b again.\n"
            )
        respond(
            bin_dir,
            "antigravity",
            label,
            body,
            peer=str(peer_path) if peer_path else None,
        )
        if label == "overflow":
            respond(bin_dir, "codex", label, body)
            command = ("run-gates",)
        else:
            command = ("run-gate", ROLE, *selection("antigravity"))
        try:
            result = fork.run(*command, expected=(0, 1, 2, 3, 4, 5))
        finally:
            fault.update(
                attempts=attempts(fork),
                launches=len(list(bin_dir.glob(f"{label}-*.call"))),
                accepted=accepted_sources(fork),
            )
        fault.update(
            error=result.get("error", {}).get("code"),
            ok=result["ok"],
            exit=fork.transcript[-1]["exit"],
        )
        diagnostic = json.dumps(result).lower()
        if label == "overflow":
            assert result["ok"]
            assert fault["launches"] == 2
        else:
            assert (bin_dir / f"{label}-antigravity.call").stat().st_size > 0
            invocation = call(bin_dir, "antigravity", label)
            if label == "peer":
                fault["observed_sha256"] = invocation["peer_sha256"]
                assert fault["observed_sha256"] == fault["peer_sha256"]
                assert (
                    hashlib.sha256((fork.root / peer_path).read_bytes()).hexdigest()
                    == fault["peer_sha256"]
                )
            assert {
                "peer": "out-of-scope-access",
                "failed-read": "antigravity-incomplete-coverage",
                "damage": "retry",
            }[label] in diagnostic
            if label == "damage":
                assert "integrity" in diagnostic and (
                    invocation["damaged"].lower() in diagnostic
                    or expected[-1] in diagnostic
                )
        assert not result["ok"] and fault["exit"] in (1, 2, 3, 4, 5)
        assert fault["accepted"] == expected
        fault["outcome"] = "refused"


def write_installed_report(directory, target, report):
    """Keep earlier observations and the original failure after a partial write."""
    events = report["events"] = []
    for path in sorted(directory.glob("*.call")):
        event = dict(call=path.name)
        events.append(event)
        try:
            raw = path.read_bytes()
        except OSError:
            event["decode"] = "unreadable"
            continue
        if not raw:
            event["decode"] = "empty"
            continue
        try:
            item = json.loads(raw)
            size = len(item["text"].encode())
        except (ValueError, KeyError, TypeError, AttributeError):
            event["decode"] = "malformed"
            continue
        event.update(
            decode="complete",
            route=item.get("route"),
            reads=item.get("touched"),
            bytes=size,
            recovered=item.get("recovered"),
            peer_sha256=item.get("peer_sha256"),
        )
        if (
            path.name == f"retrieve-{report['cli']}.call"
            and event["recovered"] is not None
        ):
            report["actual"] = event["recovered"]
    if any(event["decode"] != "complete" for event in events):
        report["outcome"] = "failed"
    with target.open("x") as f:
        json.dump(report, f, sort_keys=True)


@pytest.mark.parametrize("cli", LANES)
def test_ac1_to_ac9_installed_third_round(
    compact_wheel, tmp_path, cli, stage_directory
):
    started = time.monotonic()
    report = dict(
        stage=stage_directory.parent.name,
        cli=cli,
        outcome="failed",
        expected=None,
        actual=None,
        faults={},
        wheel_sha256=hashlib.sha256(compact_wheel.wheel.read_bytes()).hexdigest(),
        usage=None,
    )
    case = None
    try:
        report["source_revision"] = subprocess.check_output(
            ["git", "rev-parse", "HEAD"],
            cwd=Path(__file__).resolve().parents[2],
            text=True,
        ).strip()
        case = journey(compact_wheel, tmp_path)
        verify_journey(case, tmp_path, cli, report)
        report["outcome"] = "passed"
    finally:
        report["elapsed"] = time.monotonic() - started
        if case is not None and case.state.is_file():
            report["attempts"] = attempts(case)
        write_installed_report(
            tmp_path / "doubles", stage_directory / f"{cli}.json", report
        )
    assert report["outcome"] == "passed", report["events"]


def verify_journey(case, tmp_path, cli, report):
    """Real admissions, publication, history delivery, replay and closure."""
    (case.root / ".heddle.yaml").write_text(
        "agents: {claude: true, codex: true, antigravity: true}\n"
        "autopilot:\n  test_command: python3 tests/check.py\n"
        "checkpoints:\n  specification: false\n  review_changes: false\n"
    )
    binaries = tmp_path / "doubles"
    install_providers(case, binaries)
    lanes = (cli, "claude" if cli == "codex" else "codex")
    chosen = all_off()
    chosen[ROLE] = windowed(
        entry(ROLE, limit=3, primary=REVIEWERS[cli], secondary=REVIEWERS[lanes[1]]),
        "all",
    )
    admit(case, overrides=chosen)
    author_value(case)
    for _ in range(2):
        if state(case)["stage"] == ROLE:
            break
        case.run("phase-exit", "--through", "complete", expected=(0, 4))
    assert state(case)["stage"] == ROLE
    ids, expected, issued = historical_rounds(case, binaries, lanes)
    report.update(prior_runs=ids, expected_obligations=origins(ids))
    assert len(set(ids)) == 4
    before = state(case)
    rows = before["review_assignments"]["dispositions"]
    assert len(rows) == len(issued) == 51
    for actual, requested in zip(rows, issued, strict=True):
        assert {k: actual[k] for k in requested if k != "references"} == {
            k: v for k, v in requested.items() if k != "references"
        }
        assert [p for p, digest in actual["references"]] == requested["references"]
        assert actual["requires_inspection"] is False
    assert accepted_sources(case) == ids
    sources = next(g["runs"] for g in before["gates"] if g["gate"] == ROLE)
    assert [r["run_id"] for r in sources] == ids
    raw = [(case.state.parent / r["artifact"]).read_bytes() for r in sources]
    report.update(
        required_files=sum(map(len, raw)),
        expected={
            run: hashlib.sha256(data).hexdigest()
            for run, data in zip(ids, raw, strict=True)
        },
        targets=origins(ids)[-3:],
    )
    check_workload(raw, rows)
    assert [json.loads(b)["content"] for b in raw] == expected
    targets = report["targets"]
    body = answer(targets)
    if cli == "antigravity":
        failure_cases(case, binaries, tmp_path, body, report["faults"])
    preview = case.run("show-prompt", ROLE, *selection(cli))["data"]
    delivery = preview["delivery"]
    report.update(identity=preview["run_identity"], delivery=delivery)
    respond(
        binaries, cli, "retrieve", dict(body, extra_note="Keep this synthetic capture")
    )
    response = case.run("run-gate", ROLE, *selection(cli), expected=(4,))["data"]
    arrived = call(binaries, cli, "retrieve")
    text = arrived["text"]
    report.update(
        actual=arrived["recovered"],
        verified_capture=response.get("run_id"),
        capture_sha256=response.get("capture_sha256"),
        accepted_capture=response.get("accepted"),
        input_sha256=hashlib.sha256(text.encode()).hexdigest(),
    )
    assert not response["accepted"] and response["capture_sha256"]
    assert len(text.encode()) <= 250_000
    check_history(text, ids, expected, rows[24:], targets)
    assert report["actual"] == report["expected"]
    assert [(case.state.parent / r["artifact"]).read_bytes() for r in sources] == raw
    assert delivery["required_bytes"] == len(text.encode())
    assert delivery["system_bytes"] == arrived["system_bytes"]
    assert delivery["route"] == arrived["route"]
    assert delivery["sizes"]["required_files"] == report["required_files"]
    assert delivery["optional_bytes"] == 0
    assert index(text)["root"] not in json.dumps(
        preview
    ) and "Optional trace" not in json.dumps(preview)
    capture = json.loads((case.root / response["artifact"]).read_bytes())
    assert preview["run_identity"] == capture["invocation"]["input_hash"]
    root = case.root / index(text)["root"]
    assert root.resolve().is_relative_to((case.state.parent / "reviews").resolve())
    if root.exists():
        shutil.rmtree(root)
    count = len(list(binaries.glob("*.call")))
    case.run(
        "review",
        "interpret",
        "--input-json",
        case.payload("interpret.json", interpretation(response, body)),
        expected=(0, 4),
    )
    assert len(list(binaries.glob("*.call"))) == count
    peer = lanes[1]
    respond(binaries, peer, "unopened", body)
    other = case.run("run-gate", ROLE, *selection(peer), expected=(0, 4))["data"]
    untouched = call(binaries, peer, "unopened")
    report.update(
        peer=other.get("run_id"), peer_optional_reads=len(untouched["recovered"])
    )
    assert other["accepted"]
    assert untouched["recovered"] == {}
    assert untouched["entries"] == arrived["entries"]
    duties = [
        disposition(
            r,
            "@coverage",
            references=[str(case.state.parent.relative_to(case.root) / "plan.md")],
        )
        for r in (response["run_id"], other["run_id"])
    ]
    change(
        case,
        "disposition",
        dict(schema="heddle.review-disposition-input/v1", dispositions=duties),
    )
    orient = case.run("status")["data"]
    check = next(
        r for r in orient["review_closure"]["assignments"] if r["role"] == ROLE
    )
    report.update(
        closure=check["closed"],
        open_refs=check["open_refs"],
        accepted=accepted_sources(case),
    )
    assert check["closed"] and not check["open_refs"]
    assert report["accepted"] == ids + [response["run_id"], other["run_id"]]
    report["integrity"] = "verified"
