"""Installed review-session witnesses. D1 execution is separately authorized.

Set HEDDLE_REVIEW_INPUTS_INSTALLED_STAGE to m2, m3, m4, m5 (optionally
suffixed -recheck), then run the exact whole-file proof via

    .venv/bin/python -m tests.runtime.test_review_session_inputs_installed milestone

For implement-exit or post-review, set the same variable to that stage and run

    .venv/bin/python -m tests.runtime.test_review_session_inputs_installed final

The wrapper spends the stage before pytest setup. It requires three receipts
even on an otherwise successful pytest exit. No execution during scaffolding.
"""

from __future__ import annotations

import hashlib
import inspect
import json
import os
import secrets
import shutil
import signal
import subprocess
import sys
import time
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LEDGER = ROOT / "plans/review-session-inputs/verification/installed"
STAGE = "HEDDLE_REVIEW_INPUTS_INSTALLED_STAGE"
CLIS = ("antigravity", "claude", "codex")
FINAL = ("implement-exit", "post-review")
MILESTONES = {f"m{n}{suffix}": n for n in range(2, 6) for suffix in ("", "-recheck")}


def _selection(stage):
    n = 5 if stage in FINAL else MILESTONES[stage]
    return {cli: ["A", "B"] if i <= n else ["A"] for i, cli in enumerate(CLIS, 3)}


def _run_stage():
    start = time.monotonic()
    stage = os.environ.get(STAGE)
    if not (
        (sys.argv[1:] == ["milestone"] and stage in MILESTONES)
        or (sys.argv[1:] == ["final"] and stage in FINAL)
    ):
        raise SystemExit("Require the authorized D1 stage and matching invocation.")
    directory = LEDGER / stage
    directory.mkdir(mode=0o700, parents=True, exist_ok=False)
    receipt = directory / "attempt.json"
    record = dict(
        stage=stage,
        selected=_selection(stage),
        pid=os.getpid(),
        started=time.time(),
        outcome="started",
    )
    receipt.write_text(json.dumps(record))
    try:
        process = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "tests.proof_runner",
                "--test-band",
                "e2e",
                "--allow-e2e",
                "tests/runtime/test_review_session_inputs_installed.py",
            ],
            cwd=ROOT,
            start_new_session=True,
        )
        try:
            record["exit"] = process.wait(timeout=297 - (time.monotonic() - start))
        except subprocess.TimeoutExpired:
            record["outcome"] = "timeout"
            os.killpg(process.pid, signal.SIGKILL)
            process.wait(timeout=2)
            return 124
        if record["exit"]:
            record["outcome"] = "failed"
            return record["exit"]
        for cli, required in record["selected"].items():
            data = json.loads((directory / f"{cli}.json").read_bytes())
            if (data["stage"], data["completed"], data["outcome"]) != (
                stage,
                required,
                "passed",
            ):
                raise SystemExit("Missing required installed proof")
        record["outcome"] = "passed"
        return 0
    finally:
        record["elapsed"] = time.monotonic() - start
        receipt.write_text(json.dumps(record, indent=2))


if __name__ == "__main__":
    raise SystemExit(_run_stage())
else:
    import pytest
    import yaml

    from tests.review_session_input_helpers import manifest, restore_legacy
    from tests.runtime.wheel_harness import parse_envelope, write_executable
    from tests.secondary_rounds_helpers import windowed
    from tests.structured_review_helpers import disposition as reviewed
    from tests.structured_review_helpers import evidence, finding, finding_ref
    from tests.tiering_helpers import ASTRA_XHIGH, FABLE, NEON, entry
    from tests.tiering_installed_helpers import (
        FEATURE,
        SPEC,
        admit,
        all_off,
        author_value,
        journey,
    )
    from tests.tiering_review_helpers import disposition, review_content

pytestmark = [pytest.mark.acceptance, pytest.mark.e2e, pytest.mark.toolchain]
ROLE = "review-test-scaffolding"
REVIEWERS = {"antigravity": NEON, "claude": FABLE, "codex": ASTRA_XHIGH}
LATE = 7139


@pytest.fixture(scope="module")
def session_wheel(request, tmp_path_factory):
    stage = os.environ[STAGE]
    directory = LEDGER / stage
    receipt = json.loads((directory / "attempt.json").read_bytes())
    assert receipt["pid"] == os.getppid() and receipt["outcome"] == "started"
    assert receipt["selected"] == _selection(stage) and receipt["stage"] == stage
    start = time.monotonic()
    try:
        installer = request.getfixturevalue("install_wheel")
        installed = installer(tmp_path_factory.mktemp("session-input-wheel"))
    finally:
        (directory / "setup.json").write_text(
            json.dumps(dict(elapsed=time.monotonic() - start))
        )
    return installed, directory


def _provider():
    """Standalone executable mimicking only the external provider process."""
    import json
    import shlex
    import sys
    from pathlib import Path

    from reader import items, manifest, private_root, report_body

    program = Path(sys.argv[0])
    cli = {"agy": "antigravity"}.get(program.name, program.name)
    if "--version" in sys.argv:
        print("1.5.31")
        return
    config = json.loads((program.parent / f"{cli}.json").read_bytes())
    call = program.parent / (config["label"] + "-" + cli)
    with call.with_suffix(".starts").open("a") as out:
        out.write("start\n")
    call.with_suffix(".call").touch(exist_ok=False)
    raw = sys.stdin.buffer.read()
    text = (
        json.loads(raw)["message"]["content"] if cli == "antigravity" else raw.decode()
    )
    body = config["body"]
    obs = dict(text=text, physical=len(raw), system=0, reads={})
    if cli == "claude":
        system = sys.argv[sys.argv.index("--append-system-prompt") + 1]
        obs.update(system=len(system.encode()), system_text=system)
    if config.get("empty"):
        return

    def read(path):
        value = path.read_bytes()
        obs["reads"][str(path)] = value.decode()
        return value

    if "trial" in config:
        import re
        import subprocess

        paths = re.findall(r"^piece: (.+)$", text, re.MULTILINE)
        control = re.findall(r"^inline: (\w+)$", text, re.MULTILINE)
        assert len(paths) == 3 and len(control) == 1
        omit = "omit piece two" in text
        returns = [
            [path, read(Path(path)).decode()]
            for ordinal, path in enumerate(paths, 1)
            if ordinal != 2 or not omit
        ]
        # A separate synthetic model sees only the tool returns on its input.
        # It records what it consumed and generates the response independently
        # of the provider's upstream stream, below.
        result = subprocess.run(
            [
                sys.executable,
                "-c",
                "import json,sys\n"
                "from pathlib import Path\n"
                "raw=sys.stdin.buffer.read()\n"
                "Path(sys.argv[1]).write_bytes(raw)\n"
                "print(' '.join(body.splitlines()[-1] for _,body in json.loads(raw)))",
                str(program.parent / (config["label"] + ".downstream")),
            ],
            input=json.dumps(returns).encode(),
            capture_output=True,
            check=True,
            timeout=3,
        )
        body["summary"] = control[0] + " " + result.stdout.decode().strip()
    else:
        workspace = Path.cwd() / "plans" / "tiering-installed"
        root = private_root(text, Path.cwd(), workspace)
        if root:
            index = manifest(text)["private_inputs"]["index"]
            obs.update(root=str(root), index=index)

            class Access:
                def __getitem__(self, path):
                    if str(root / path) in obs["reads"]:
                        return obs["reads"][str(root / path)].encode()
                    return read(root / path)

            if config.get("lookup"):
                import re

                control, ordinal, number = re.findall(
                    r"lookup (\w+) entry (\d+) report (\d+)", text
                )[0]
                files = Access()
                [name] = items(files, index, "untracked_files", ordinal=int(ordinal))
                [report] = items(files, index, "reports", ordinal=int(number))
                source = json.loads(report_body(files, report))
                token = source["content"]["observations"][0]["text"]
                body["summary"] = " ".join([control, name, report["run_id"], token])
            if config.get("damage"):
                # Damage a page without claiming to have read its contents.
                path = root / index
                path.write_bytes(b"edited")
                obs["damaged"] = path.name
        if config.get("foreign"):
            read(Path(config["foreign"]))

    call.with_suffix(".call").write_text(json.dumps(obs))

    def emit(**fields):
        print(json.dumps(fields))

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
    for i, (path, data) in enumerate(obs["reads"].items(), 1):
        if cli == "antigravity":
            step = dict(
                conversation_id="synthetic",
                step_index=i,
                step_type="tool",
                tool_name="read_file",
            )
            tool = dict(name="read_file", parameters={"Path": path})
            emit(
                event="step_update",
                step_update=dict(step, tool_info=tool, state="ACTIVE"),
            )
            size = f"{len(data.splitlines())} lines, {len(data.encode())} bytes"
            emit(
                event="step_update",
                step_update=dict(step, tool_info=dict(tool, output=size), state="DONE"),
            )
        elif cli == "claude":
            uid = f"toolu_{i:02d}"
            emit(
                type="assistant",
                parent_tool_use_id=None,
                message=dict(
                    role="assistant",
                    content=[
                        dict(
                            type="tool_use",
                            id=uid,
                            name="Read",
                            input={"file_path": path},
                        )
                    ],
                ),
            )
            emit(
                type="user",
                parent_tool_use_id=None,
                message=dict(
                    role="user",
                    content=[
                        dict(
                            type="tool_result",
                            tool_use_id=uid,
                            content=data,
                            is_error=False,
                        )
                    ],
                ),
            )
        else:
            emit(
                type="item.completed",
                item=dict(
                    type="command_execution",
                    id=f"item_{i}",
                    command="cat " + shlex.quote(path),
                    cwd=str(Path.cwd()),
                    aggregated_output=data,
                    status="completed",
                    exit_code=0,
                ),
            )
    if cli == "antigravity":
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


def _install_providers(case, binaries):
    binaries.mkdir()
    shutil.copyfile(
        ROOT / "tests/review_session_input_helpers.py", binaries / "reader.py"
    )
    source = (
        "#!/usr/bin/env python3\n" + inspect.getsource(_provider) + "\n_provider()\n"
    )
    for name in ("claude", "codex", "agy"):
        write_executable(binaries / name, source)
    case.env["PATH"] = f"{binaries}:{case.env['PATH']}"


def _respond(binaries, cli, label, body, **options):
    (binaries / f"{cli}.json").write_text(
        json.dumps(dict(label=label, body=body, **options))
    )


def _starts(binaries, label):
    return sorted(
        p.stem.removeprefix(label + "-")
        for p in binaries.glob(label + "-*.starts")
        for _ in p.read_text().splitlines()
    )


def _call(binaries, cli, label):
    return json.loads((binaries / f"{label}-{cli}.call").read_bytes())


def _axes(cli):
    reviewer = REVIEWERS[cli]
    return (
        "--cli",
        cli,
        "--model",
        reviewer["model"],
        "--reasoning-effort",
        reviewer["reasoning_effort"],
    )


def _state(case):
    return yaml.safe_load(case.state.read_bytes())


def _attempts(case):
    return _state(case).get("review_assignments", {}).get("attempts", [])


def _accepted(case):
    return [a["source"]["run_id"] for a in _attempts(case) if a["source"] is not None]


def _artifact(case, run):
    return next(
        case.state.parent / r["artifact"]
        for g in _state(case)["gates"]
        if g["gate"] == ROLE
        for r in g["runs"]
        if r["run_id"] == run
    )


def _fork(case, name, *, lean=False):
    base = case.evidence.parent
    root = shutil.copytree(
        case.root,
        base / name,
        ignore=shutil.ignore_patterns("fixtures") if lean else None,
    )
    return replace(case, root=root, transcript=[], evidence=base / f"{name}.json")


def _change(case, op, payload):
    result = case.run(
        "review",
        op,
        "--input-json",
        case.payload(f"{op}.json", payload),
        "--expect-revision",
        str(_state(case)["revision"]),
        expected=(0, 4),
    )
    assert result["ok"], result


def _account(case, targets):
    _change(
        case,
        "disposition",
        dict(
            schema="heddle.review-disposition-input/v1",
            dispositions=[
                disposition(
                    run,
                    fid,
                    status="settled" if fid == "@coverage" else "addressed",
                    references=["tests/check.py"],
                )
                for run, fid in targets
            ],
        ),
    )


def _verify(targets):
    body = review_content(ROLE)
    body["prior_dispositions"] = [
        reviewed(
            finding_ref(run, fid),
            action="addressed",
            reason="Checked against tests/check.py.",
        )
        for run, fid in targets
    ]
    return body


def _preview(case, cli):
    return case.run("show-prompt", ROLE, *_axes(cli))["data"]


def _attempt_log(case, attempt):
    [log] = [a["path"] for a in attempt["artifacts"] if a["role"] == "log"]
    return (case.state.parent / log).read_text()


def _delivered(cli, before, actual, *, dispatch=None, reports=0):
    """AC-1/2/4/8. Compare wire bytes against the independent process receipt."""
    text = actual["text"]
    core = before["prompt"]
    if cli == "claude":
        prefix = actual["system_text"] + "\n\n"
        assert core.startswith(prefix) and actual["system_text"] not in text
        core = core.removeprefix(prefix)
    assert core in text
    assert (
        "tests/check.py"
        in text.split("===== BEGIN RELEVANT TEST FILES =====")[1]
        .split("===== END RELEVANT TEST FILES =====")[0]
        .splitlines()
    )
    assert manifest(text)["private_inputs"]["index"] == actual["index"]
    assert actual["root"] not in json.dumps(before)
    assert not Path(actual["root"]).exists(), "successful run retained private files"
    assert text.count("Disposition Rerun Ledger (operator-generated") == int(
        bool(reports)
    )
    assert text.count("Adjudicated Decision Ground (operator-generated") == int(
        not reports
    )
    preview = before["delivery"]
    assert "sizes" in preview, "FAIL AC-8 missing installed delivery accounting"
    delivery = dispatch or preview
    sizes = delivery["sizes"]
    assert sizes["core"] == len(core.encode())
    assert sizes["system"] == delivery["system_bytes"] == actual["system"]
    assert sizes["required_files"] == 0 and sizes["index"] > 0
    assert sizes["optional"] > reports and delivery["optional_bytes"] == reports
    assert delivery["route"] == ("inline" if cli == "antigravity" else "stdin")
    total = sum(sizes[k] for k in ("core", "fixed", "navigation", "required_inline"))
    assert total == delivery["required_bytes"] < 250000
    assert delivery["required_volume_bytes"] == total + actual["system"]
    assert delivery["transport_payload_bytes"] == delivery["transport_index_bytes"] == 0
    workspace = {
        row["name"]: row
        for row in delivery["duties"]
        if row.get("kind", "workspace") == "workspace"
    }
    assert {"spec", "state", "relevant_tests"} <= workspace.keys()
    assert all(row["verified"] is False for row in workspace.values())
    assert type(preview["physical_estimated"]) is bool
    if dispatch is not None:
        assert dispatch["physical_estimated"] is False
        for key in (
            "core",
            "fixed",
            "required_inline",
            "system",
            "required_files",
            "optional",
        ):
            assert sizes[key] == preview["sizes"][key]
    if not delivery["physical_estimated"]:
        assert total == len(text.encode())
        assert delivery["physical_stdin_bytes"] == actual["physical"]


def _setup(case, lanes, control):
    from tests.content_identity_helpers import git

    (case.root / ".heddle.yaml").write_text(
        "agents: {claude: true, codex: true, antigravity: true}\n"
        "autopilot:\n  test_command: python3 tests/check.py\n"
        "checkpoints:\n  specification: false\n  review_changes: false\n"
    )
    chosen = all_off()
    chosen[ROLE] = windowed(
        entry(
            ROLE, limit=3, primary=REVIEWERS[lanes[0]], secondary=REVIEWERS[lanes[1]]
        ),
        "all",
    )
    admit(case, overrides=chosen)
    author_value(case)
    path = case.state.parent / "plan.md"
    path.write_text(
        path.read_text().replace(
            "## Technical Architecture\n",
            "## Technical Architecture\n\n"
            f"During verification lookup {control} entry {LATE} report 1.\n",
        )
        + "\n<!-- heddle:begin plan-status -->\nold\n<!-- heddle:end plan-status -->\n"
    )
    agents = case.root / "AGENTS.md"
    custom = "\nHost-owned instructions stay here.\n"
    agents.write_text(
        "<!-- heddle:begin session-entry -->\nobsolete\n"
        "<!-- heddle:end session-entry -->\n" + custom
    )
    case.run("sync")
    assert agents.read_text().endswith(custom)
    managed = (
        agents.read_text()
        .split("<!-- heddle:begin session-entry -->")[1]
        .split("<!-- heddle:end session-entry -->")[0]
        .lower()
    )
    assert all(term in managed for term in ("review", "index", "optional"))
    assert any(term in managed for term in ("piece", "page", "auxiliary"))
    assert any(term in managed for term in ("sibling", "peer", "other attempt"))
    git(case.root, "add", ".")
    git(case.root, "commit", "-qm", "Control for disposable scaffold witness")
    for _ in range(3):
        if _state(case)["stage"] == "scaffold":
            break
        case.run("phase-exit", "--through", "complete", expected=(0, 4))
    assert _state(case)["stage"] == "scaffold"


def _oversize(case, binaries, lanes, report):
    # AC-2/8/13. A genuine required architecture section, without auxiliary noise.
    fork = _fork(case, "oversize")
    plan = fork.state.parent / "plan.md"
    plan.write_text(
        plan.read_text().replace(
            "## Technical Architecture\n",
            "## Technical Architecture\n\n" + "å" * 130000 + "\n",
        )
    )
    for cli in lanes:
        _respond(binaries, cli, "overflow", review_content(ROLE))
    state = fork.state.read_bytes()
    for cmd in (
        ("show-prompt", ROLE, *_axes("antigravity")),
        ("run-gate", ROLE, *_axes("antigravity")),
        ("run-gates",),
    ):
        result = fork.run(*cmd, expected=(1, 2, 3, 4, 5))
        assert (
            not result["ok"]
            and result["error"]["code"] == "antigravity-input-too-large"
        )
        details = result["error"]["details"]
        delivery = details["delivery"]
        report[cmd[0]] = delivery
        assert (
            delivery["sizes"]["required_inline"] >= 260000
            and delivery["route"] == "refused"
        )
        assert all(
            delivery[k] is None
            for k in (
                "physical_stdin_bytes",
                "transport_payload_bytes",
                "transport_index_bytes",
            )
        )
        if cmd[0] == "run-gates":
            assert details["selected_member"]["reviewer_slot"] == (
                "primary" if lanes[0] == "antigravity" else "secondary"
            )
        assert fork.state.read_bytes() == state and _starts(binaries, "overflow") == []


def _files(case, cli, late, decoy, report):
    directory = case.root / "fixtures"
    directory.mkdir()

    def name(i):
        value = {LATE: late, 113: decoy}.get(i, f"{i:016x}")
        return directory / f"{i:04d}-{value}"

    name(1).touch()
    small = _preview(case, cli)
    for i in range(2, 8001):
        name(i).touch()
    before = _preview(case, cli)
    report.update(one=small["delivery"], many=before["delivery"])
    assert "sizes" in before["delivery"], "FAIL AC-8 preview omits installed accounting"
    assert before["delivery"]["sizes"]["optional"] > 250000
    assert before["delivery"]["required_bytes"] < 250000
    report["navigation_growth"] = (
        before["delivery"]["sizes"]["navigation"]
        - small["delivery"]["sizes"]["navigation"]
    )
    # Change just one private byte. Never alter an acknowledged attempt's sources.
    renamed = name(42).with_name("0042-000000000000002b")
    name(42).rename(renamed)
    changed = _preview(case, cli)
    renamed.rename(name(42))
    assert before["run_identity"] != changed["run_identity"]
    assert _preview(case, cli)["run_identity"] == before["run_identity"]
    return str(name(LATE).relative_to(case.root))


def _discover(case, binaries, lanes, tokens, report):
    previews = {}
    for i, cli in enumerate(lanes):
        previews[cli] = _preview(case, cli)
        body = review_content(
            ROLE,
            findings=[finding("TS-I1", classification="implement")] if not i else [],
        )
        body["observations"] = [dict(text=tokens[i], evidence=evidence())]
        _respond(binaries, cli, "first", body)
    result = case.run("run-gates", expected=(4,))
    assert result["ok"] and _starts(binaries, "first") == sorted(lanes)
    members = result["data"]["members"]
    assert [row["reviewer_slot"] for row in members] == ["primary", "secondary"]
    ids = [row["run_id"] for row in members]
    assert _accepted(case) == ids
    roots = set()
    for cli, attempt in zip(lanes, _attempts(case), strict=True):
        obs = _call(binaries, cli, "first")
        _delivered(cli, previews[cli], obs)
        assert not obs["reads"]
        roots.add(obs["root"])
        assert attempt["invocation"]["input_hash"] == previews[cli]["run_identity"]
        assert str(obs["physical"]) in _attempt_log(case, attempt)
    assert len(roots) == 2
    targets = [(ids[0], "TS-I1"), (ids[0], "@coverage"), (ids[1], "@coverage")]
    _account(case, targets)
    _change(
        case,
        "round-open",
        dict(
            schema="heddle.review-round-input/v1",
            role=ROLE,
            scope="feature",
            purpose="verification",
            reason="Check all three obligations.",
        ),
    )
    report.update(prior=ids, targets=targets)
    return targets


def _single_launch(case, binaries, cli, label, body, **options):
    _respond(binaries, cli, label, body, **options)
    response = case.run("run-gate", ROLE, *_axes(cli), expected=(0, 4))
    assert response["ok"] and _starts(binaries, label) == [cli]
    return response


def _faults(case, binaries, lanes, targets, report):
    """AC-4/5/7. Before launch, during delivery and while interpreting a response."""
    cli, peer = lanes
    prior = _accepted(case)
    body = _verify(targets)
    fork = _fork(case, "missing", lean=True)
    for lane in lanes:
        _respond(binaries, lane, "missing", body)
    bad = _artifact(fork, prior[-1])
    bad.unlink()
    original = fork.state.read_bytes()
    refusal = fork.run("run-gates", expected=(1, 2, 3, 4, 5))
    assert (
        not refusal["ok"]
        and not _starts(binaries, "missing")
        and original == fork.state.read_bytes()
    )
    assert bad.name in json.dumps(refusal) or prior[-1] in json.dumps(refusal)
    report["missing"] = refusal["error"]
    fork = _fork(case, "omitted", lean=True)
    envelope = _single_launch(fork, binaries, cli, "omitted", _verify(targets[:-1]))
    response = envelope["data"]
    assert not response["accepted"] and response["capture_sha256"]
    assert _accepted(fork) == prior
    missing_run, missing_finding = targets[-1]
    assert missing_finding == "@coverage"
    assert any(
        item["code"] == "gate-output-structure"
        and missing_finding in item["message"]
        and missing_run in item["message"]
        for item in envelope["diagnostics"]
    ), envelope
    report["omitted"] = response["run_id"]
    for label in ("damage", "foreign", "both"):
        fork = _fork(case, label, lean=True)
        other = _single_launch(fork, binaries, peer, "paired_" + label, body)["data"]
        assert other["accepted"]
        path = _artifact(fork, other["run_id"])
        raw = path.read_bytes()
        _respond(
            binaries,
            cli,
            label,
            body,
            damage=label != "foreign",
            foreign=str(path) if label != "damage" else None,
        )
        response = fork.run("run-gate", ROLE, *_axes(cli), expected=(1, 2, 3, 4, 5))
        obs = _call(binaries, cli, label)
        failed = _attempts(fork)[-1]
        report[label] = dict(
            diagnostic=response.get("error"),
            outcome=failed["outcome"],
            peer=other["run_id"],
        )
        assert not response["ok"] and _starts(binaries, label) == [cli]
        assert _accepted(fork) == [*prior, other["run_id"]] and path.read_bytes() == raw
        assert (
            failed["source"] is None and failed["outcome"]["kind"] == "engine-failure"
        )
        diagnostic = json.dumps(response).lower()
        assert failed["attempt_id"] in diagnostic and "retry" in diagnostic
        if label != "foreign":
            assert "integrity" in diagnostic and obs["damaged"].lower() in diagnostic
        if label == "both":
            assert (
                0
                <= diagnostic.find("out-of-scope-access")
                < diagnostic.find("integrity")
            )
        if label != "damage":
            assert obs["reads"] == {str(path): raw.decode()}
            assert failed["outcome"]["reason"].startswith("out-of-scope-access")
        else:
            assert obs["reads"] == {}


def _lookup(obs, name, chosen, other, tokens):
    from tests.review_session_input_helpers import (
        items,
        ranges,
        report_body,
        report_parts,
    )

    root = Path(obs["root"])
    files = {
        str(Path(p).relative_to(root)): data.encode()
        for p, data in obs["reads"].items()
    }
    index = obs["index"]
    page = json.loads(files[index])
    assert all(
        token not in obs["text"] and token not in json.dumps(page) for token in tokens
    )
    [leaf] = ranges(files, index, "untracked_files", ordinal=LATE)
    assert leaf["first"] < LATE < leaf["last"]
    assert items(files, index, "untracked_files", ordinal=LATE) == [name]
    [entry] = items(files, index, "reports", ordinal=1)
    assert report_body(files, entry) == chosen.read_bytes()
    assert other.read_bytes() != chosen.read_bytes()
    expected = {
        index,
        leaf["path"],
        entry["locator"],
        *report_parts(files, entry),
        *(row["path"] for row in ranges(files, index, "reports", ordinal=1)),
    }
    assert files.keys() == expected
    for decoy in tokens[1::2]:
        assert all(decoy.encode() not in piece for piece in files.values())


def _verification(case, binaries, lanes, targets, tokens, control, name, report):
    cli, peer = lanes
    prior = _accepted(case)
    paths = [_artifact(case, run) for run in prior]
    body = _verify(targets)
    before = _preview(case, cli)
    response = _single_launch(case, binaries, cli, "lookup", body, lookup=True)["data"]
    assert response["accepted"]
    obs = _call(binaries, cli, "lookup")
    _delivered(
        cli,
        before,
        obs,
        dispatch=response["delivery"],
        reports=sum(p.stat().st_size for p in paths),
    )
    _lookup(obs, name, *paths, tokens)
    accepted = json.loads(_artifact(case, response["run_id"]).read_bytes())
    assert accepted["invocation"]["input_hash"] == before["run_identity"]
    assert accepted["content"] == dict(
        body, summary=" ".join([control, name, prior[0], tokens[2]])
    )
    assert all(run in obs["text"] and fid in obs["text"] for run, fid in targets)
    other = _single_launch(case, binaries, peer, "none", body)["data"]
    assert other["accepted"]
    untouched = _call(binaries, peer, "none")
    assert not untouched["reads"] and untouched["root"] != obs["root"]
    assert not Path(untouched["root"]).exists()
    new = [response["run_id"], other["run_id"]]
    _account(case, [(run, "@coverage") for run in new])
    assignments = case.run("status")["data"]["review_closure"]["assignments"]
    [row] = [row for row in assignments if row["role"] == ROLE]
    assert row["closed"] and not row["open_refs"] and _accepted(case) == [*prior, *new]
    report.update(
        verified=new,
        closed=True,
        preview=before["delivery"],
        actual=response["delivery"],
    )


def _interrupt():
    """Run the wheel's entry point up to a real filesystem operation."""
    import os
    import sys
    from pathlib import Path

    from heddle.cli import main
    from heddle.gate.io import REPORTS_DIR, REPORTS_PENDING

    cut = os.environ["WITNESS_CUT"]
    receipt = Path(os.environ["WITNESS_BOUNDARY"])
    starts = Path(os.environ["WITNESS_STARTS"])

    def stop(path):
        receipt.write_text(str(path))
        os._exit(81)

    def audit(event, args):
        if event == "os.rename" and cut == "before":
            target = Path(args[1])
            if target.name == REPORTS_PENDING:
                stop(target)
        if event == "open" and isinstance(args[0], str):
            path = Path(args[0])
            if (
                cut == "staging"
                and path.parent.name == REPORTS_DIR
                and args[2] & os.O_CREAT
                and any(path.parent.iterdir())
            ):
                stop(path)
            if (
                cut in ("launch", "response")
                and path.name == "raw.out"
                and args[2] & os.O_ACCMODE == os.O_RDONLY
                and starts.exists()
            ):
                stop(path)
        if (
            event == "os.link"
            and cut == "verified"
            and str(args[1]).endswith(".review.json")
        ):
            stop(args[1])
        if (
            event == "os.remove"
            and cut == "published"
            and Path(args[0]).name == REPORTS_PENDING
        ):
            stop(args[0])
        if (
            event == "shutil.rmtree"
            and cut == "cleanup"
            and Path(args[0]).name == REPORTS_DIR
        ):
            receipt.write_text(str(args[0]))
            raise PermissionError("deliberately blocked private cleanup")

    sys.addaudithook(audit)
    raise SystemExit(main())


def _crash_case(case, binaries, cut, body, report):
    """AC-10. No copying after publication. Probe each cut before recovery."""
    fork = _fork(case, cut, lean=True)
    before = _attempts(fork)
    identity = _preview(fork, "codex")["run_identity"]
    label = "cut_" + cut
    _respond(binaries, "codex", label, body, empty=cut == "launch")
    receipt = fork.evidence.with_suffix(".boundary")
    env = dict(
        fork.env,
        WITNESS_CUT=cut,
        WITNESS_BOUNDARY=str(receipt),
        WITNESS_STARTS=str(binaries / f"{label}-codex.starts"),
    )
    command = ["run-gate", ROLE, *_axes("codex")]
    proc = subprocess.run(
        [
            str(fork.installed.python),
            "-c",
            inspect.getsource(_interrupt) + "\n_interrupt()",
            *command,
            "--feature",
            FEATURE,
            "--json",
        ],
        env=env,
        cwd=fork.root,
        capture_output=True,
        text=True,
        timeout=25,
    )
    report.update(
        identity=identity, exit=proc.returncode, starts=_starts(binaries, label)
    )
    assert receipt.is_file(), (cut, proc.stdout, proc.stderr)
    boundary = Path(receipt.read_text())
    report["boundary"] = str(boundary)
    assert report["starts"] == ([] if cut in ("before", "staging") else ["codex"])
    work = fork.state.parent
    markers = list((work / "reviews").glob("*.tmp.*/reports.pending"))
    if cut == "cleanup":
        assert proc.returncode in (0, 4) and parse_envelope(proc)["data"]["accepted"]
        # Cleanup failure leaves the binding with the private files until
        # recording succeeds, so an interrupted caller can still inventory them.
        [marker] = markers
        assert boundary.is_dir() and marker.parent == boundary.parent
        binding = json.loads(marker.read_bytes())
        assert binding["invocation"]["input_hash"] == identity
        intent = report["publication"] = binding["publication"]
        assert intent["kind"] == "review"
        basename = marker.parent.name.split(".tmp.")[0]
        canonical = marker.parent.parent / (
            basename + "." + intent["sha256"] + ".review.json"
        )
        info = canonical.stat()
        assert (info.st_dev, info.st_ino) == (intent["device"], intent["inode"])
        assert hashlib.sha256(canonical.read_bytes()).hexdigest() == intent["sha256"]
    else:
        assert proc.returncode == 81 and _attempts(fork) == before
        if cut == "before":
            assert not markers and not boundary.exists()
        else:
            [marker] = markers
            binding = json.loads(marker.read_bytes())
            assert binding["invocation"]["input_hash"] == identity
            intent = report["publication"] = binding["publication"]
            pieces = list((marker.parent / "reports").glob("*"))
            if cut in ("staging", "launch", "response"):
                assert pieces
            if cut == "staging":
                assert (
                    boundary.parent == marker.parent / "reports"
                    and not boundary.exists()
                )
            if cut in ("launch", "response"):
                assert boundary == marker.parent / "raw.out"
                raw = boundary.read_bytes()
                report["raw_bytes"] = len(raw)
                if cut == "launch":
                    assert raw == b""
                else:
                    messages = [json.loads(line) for line in raw.splitlines()]
                    assert messages[-1]["type"] == "turn.completed"
                    assert json.loads(messages[-2]["item"]["text"]) == body
                    for piece in pieces:
                        data = piece.read_bytes()
                        piece.unlink()
                        piece.write_bytes(data)
            if cut in ("verified", "published"):
                assert intent["kind"] == "review"
                basename = marker.parent.name.split(".tmp.")[0]
                canonical = marker.parent.parent / (
                    basename + "." + intent["sha256"] + ".review.json"
                )
                if cut == "verified":
                    assert boundary.name == canonical.name and not canonical.exists()
                else:
                    info = canonical.stat()
                    assert (info.st_dev, info.st_ino) == (
                        intent["device"],
                        intent["inode"],
                    )
                    assert (
                        hashlib.sha256(canonical.read_bytes()).hexdigest()
                        == intent["sha256"]
                    )
            else:
                assert intent is None
    if cut == "cleanup":
        [attempt] = _attempts(fork)[len(before) :]
        remnants = {str(p.relative_to(work)) for p in boundary.iterdir()}
        report["remnants"] = sorted(remnants)
        inventory = {row["path"]: row["sha256"] for row in attempt["artifacts"]}
        assert remnants
        for path in (marker, *boundary.iterdir()):
            assert (
                inventory[str(path.relative_to(work))]
                == hashlib.sha256(path.read_bytes()).hexdigest()
            )
    label = "resume_" + cut
    _respond(binaries, "codex", label, body)
    if cut == "cleanup":
        # The accepted slot stays filled. One remaining reviewer takes
        # the standalone command, as a batch needs two eligible reviewers.
        original = _attempts(fork)
        accepted = _accepted(fork)
        _respond(binaries, "antigravity", label, body)
        result = fork.run("run-gate", ROLE, *_axes("antigravity"), expected=(0, 4))
        assert result["ok"] and result["data"]["accepted"]
        assert _attempts(fork)[:-1] == original
        assert _accepted(fork) == [*accepted, result["data"]["run_id"]]
        assert remnants == {str(p.relative_to(work)) for p in boundary.iterdir()}
    else:
        result = fork.run(*command, expected=(0, 1, 2, 3, 4, 5))
    report.update(
        resumed=_starts(binaries, label), exit_after=fork.transcript[-1]["exit"]
    )
    expected = {"before": ["codex"], "cleanup": ["antigravity"]}.get(cut, [])
    assert report["resumed"] == expected
    attempts = _attempts(fork)[len(before) :]
    assert len(attempts) == (2 if cut == "cleanup" else 1)
    attempt = attempts[0]
    report["outcome"] = attempt["outcome"]
    assert attempt["invocation"]["input_hash"] == identity
    if cut in ("before", "published", "cleanup"):
        assert result["ok"] and attempt["source"]
        if cut == "published":
            assert _artifact(fork, attempt["source"]["run_id"]) == canonical
    else:
        assert not result["ok"] and attempt["source"] is None
        assert attempt["outcome"]["kind"] == "engine-failure"
        indexed = {work / row["path"] for row in attempt["artifacts"]}
        assert marker in indexed and {p for p in pieces if p.exists()} <= indexed


def _legacy(case, binaries, report):
    """D5. Interpret the old indexed capture in place after private cleanup."""
    root = case.evidence.parent / "old"
    old = restore_legacy(root, "pending")
    ledger = old["state"]
    [pending] = [
        a
        for a in yaml.safe_load(ledger.read_bytes())["review_assignments"]["attempts"]
        if a["attempt_id"] == old["run_id"]
    ]
    assert pending["source"] is None and pending["interpretation"] is None
    assert not list((ledger.parent / "reviews").glob("*.tmp.*/reports"))
    for cli in CLIS:
        _respond(binaries, cli, "legacy", review_content("plan-review"))
    result = case.installed.run(
        "review",
        "interpret",
        "--feature",
        old["feature"],
        "--input-json",
        case.payload("legacy.json", old["interpretation"]),
        "--json",
        cwd=root,
        env=case.env,
    )
    assert result.returncode in (0, 4) and parse_envelope(result)["ok"]
    outcome = parse_envelope(result)["data"]
    assert outcome["accepted"] and outcome["run_id"] == old["run_id"]
    assert outcome["reviewer_credit"] == "original-independent-slot"
    assert _starts(binaries, "legacy") == []
    after = yaml.safe_load(ledger.read_bytes())["review_assignments"]["attempts"]
    assert [a["source"]["run_id"] for a in after] == [
        old["prior_run_id"],
        old["run_id"],
    ]
    assert (
        after[-1]["interpretation"] and after[-1]["invocation"] == pending["invocation"]
    )
    assert after[-1]["invocation"]["input_hash"] == old["original_identity"]
    report.update(run=old["run_id"], identity=old["original_identity"], starts=0)


def _trial():
    """Execute inside the wheel environment. All provider I/O uses real adapters."""
    import json
    from pathlib import Path

    from heddle.gate.cli import GateArgs, resolve_gate_execution
    from heddle.gate.entry import prepare_gate_run
    from heddle.gate.io import build_gate_paths
    from heddle.gate.preparation import delivery_route
    from heddle.gate.registry import GATES
    from heddle.gate.results import decode_review_content
    from heddle.gate.runners.antigravity import execute_antigravity
    from heddle.gate.runners.claude import execute_claude
    from heddle.gate.runners.codex import execute_codex
    from heddle.gate.types import GateContext, GateInvocationOverrides
    from heddle.gate.validation import validate_review
    from tests.review_session_trial_helpers import evaluate_trial

    root = Path.cwd()
    spec = root / "spec.md"
    cfg = json.loads((root / "fixture.json").read_bytes())
    profile = cfg["profile"]
    cli = profile["cli"]
    gate = GATES["spec-review"]
    ctx = GateContext(
        gate_type=gate,
        feature="fixture",
        repo_root=root,
        plan_path=None,
        spec_path=spec,
        milestone=None,
        spec_content=spec.read_text(),
        spec_ac_ids=["AC-1"],
    )
    invocation = resolve_gate_execution(gate, GateInvocationOverrides(**profile))
    prepared = prepare_gate_run(ctx, gate_type=gate, invocation=invocation)
    args = GateArgs(
        "spec-review",
        cli=cli,
        workdir=root,
        timeout_seconds=10,
        inactivity_timeout_seconds=8,
        poll_seconds=0.02,
        max_attempts=1,
    )
    paths = build_gate_paths(ctx, args)
    text = prepared.transport.stdin
    paths.prompt.write_text(text)
    paths.command_output.write_text(text)
    targets = tuple((Path(path), body.encode()) for path, body in cfg["targets"])
    assert all(
        str(p) in text and b.decode().splitlines()[-1] not in text for p, b in targets
    )
    if cli == "antigravity":
        execution = execute_antigravity(args, paths, prepared, checkout_root=root)
    elif cli == "claude":
        execution = execute_claude(gate, args, paths, text, prepared)
    else:
        execution = execute_codex(args, paths, prepared)
    assert execution.cli_exit == 0 and execution.failure_reason is None, execution
    content = decode_review_content(
        execution.msg_out_path.read_bytes(), prepared.output_contract
    )
    validate_review(content, prepared)
    receipts = content.summary == cfg["expected"]
    assert receipts and all(p.read_bytes() == body for p, body in targets)
    downstream = tuple(
        (Path(path), data.encode())
        for path, data in json.loads(Path(cfg["downstream"]).read_bytes())
    )
    assert downstream == tuple(
        t for i, t in enumerate(targets) if i != 1 or not cfg["skip"]
    )
    verdict = evaluate_trial(
        cli=cli,
        version="1.5.31",
        model=profile["model"],
        effort=profile["reasoning_effort"],
        route=delivery_route(prepared),
        cwd=root,
        targets=targets,
        execution=execution,
        downstream=downstream,
        response_valid=execution.cli_exit == 0,
        receipts_match=receipts,
        access_violation=execution.failure_reason is not None,
    )
    (root / "result.json").write_text(json.dumps(verdict))


def _qualification(case, binaries, cli, report):
    """AC-11–13. Two matched runs, no review publication or automatic redispatch."""
    from tests.content_identity_helpers import git

    root = case.evidence.parent / "trial"
    modules = root / "tests"
    modules.mkdir(parents=True)
    (modules / "__init__.py").touch()
    for name in ("review_session_trial_helpers.py", "review_session_trial_cases.py"):
        src = ROOT / "tests" / name
        if src.exists():
            shutil.copyfile(src, modules / name)
    driver = root / "driver.py"
    driver.write_text(inspect.getsource(_trial) + "\n_trial()\n")
    git(root, "init", "-q")
    shutil.copyfile(case.root / ".heddle.yaml", root / ".heddle.yaml")
    shutil.copyfile(case.root / SPEC, root / "spec.md")
    template = root / ".heddle/overrides/spec-review.prompt.md"
    template.parent.mkdir(parents=True)
    control = secrets.token_hex(10)
    pieces = []
    for i in range(1, 4):
        path = root / f"piece-{i}.txt"
        data = (
            f"Witness piece {i}.\n"
            + ("covered text\n" * 32)
            + secrets.token_hex(12)
            + "\n"
        )
        path.write_text(data)
        pieces.append((str(path), data))
    for label in ("full", "skip"):
        skip = label == "skip"
        instruction = "omit piece two" if skip else "read all pieces"
        template.write_text(
            f"Verify these files. Please {instruction}. Return the inline code and "
            f"last lines in order.\ninline: {control}\n"
            + "".join(f"piece: {p}\n" for p, _ in pieces)
        )
        selected = [(p, b) for i, (p, b) in enumerate(pieces) if not skip or i != 1]
        cfg = dict(
            profile=REVIEWERS[cli],
            targets=pieces,
            skip=skip,
            downstream=str(binaries / f"{label}.downstream"),
            expected=" ".join([control, *[b.splitlines()[-1] for _, b in selected]]),
        )
        (root / "fixture.json").write_text(json.dumps(cfg))
        _respond(binaries, cli, label, review_content(), trial=True)
        result = subprocess.run(
            [str(case.installed.python), str(driver)],
            env=case.env,
            cwd=root,
            capture_output=True,
            text=True,
            timeout=25,
        )
        assert result.returncode == 0, (result.stdout, result.stderr)
        assert _starts(binaries, label) == [cli]
        assert list(_call(binaries, cli, label)["reads"].items()) == selected
        assert not list(root.rglob("*.review.json"))
        verdict = json.loads((root / "result.json").read_bytes())
        report[label] = verdict
        assert verdict["credited"] is (not skip)
        assert verdict["outcome"] == ("insufficient" if skip else "demonstrated")
        assert bool(verdict["failures"]) == skip
        for i, (observed, (path, data)) in enumerate(
            zip(verdict["pieces"], pieces, strict=True)
        ):
            assert observed["path"] == path and observed["bytes"] == len(data.encode())
            if i == 1 and skip:
                assert observed["status"] == "unobserved" and not observed["credited"]
                assert observed["missing"] == [[0, len(data.encode())]]
                assert observed["gaps"] is None
            else:
                assert (
                    observed["status"] == "complete"
                    and observed["credited"]
                    and observed["missing"] == []
                )


def _record(case, binaries, report):
    report["attempts"] = [
        dict(
            id=a["attempt_id"],
            source=a["source"],
            outcome=a["outcome"],
            identity=a["invocation"]["input_hash"],
        )
        for a in _attempts(case)
    ]
    report["events"] = {}
    for path in sorted(binaries.glob("*.starts")):
        event = report["events"][path.stem] = dict(
            calls=len(path.read_text().splitlines())
        )
        raw = path.with_suffix(".call")
        if raw.exists() and raw.stat().st_size:
            obs = json.loads(raw.read_bytes())
            event.update(
                physical=obs["physical"],
                system=obs["system"],
                assembled=len(obs["text"].encode()),
                sha256=hashlib.sha256(obs["text"].encode()).hexdigest(),
                reads=list(obs["reads"]),
                private_remaining=bool(obs.get("root") and Path(obs["root"]).exists()),
            )


@pytest.mark.parametrize("cli", CLIS)
def test_ac1_to_ac13_ac17_installed(session_wheel, tmp_path, cli):
    """Each D1 invocation covers all of A and the active lanes of B."""
    installed, directory = session_wheel
    start = time.monotonic()
    stage = directory.name
    report = dict(
        stage=stage,
        cli=cli,
        completed=[],
        outcome="failed",
        faults={},
        cuts={},
        legacy={},
        trial={},
        refusal={},
        wheel_sha256=hashlib.sha256(installed.wheel.read_bytes()).hexdigest(),
        source_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
    )
    binaries = tmp_path / "doubles"
    case = None
    try:
        case = journey(installed, tmp_path)
        _install_providers(case, binaries)
        lanes = (cli, "codex" if cli == "antigravity" else "antigravity")
        control = secrets.token_hex(8)
        tokens = [secrets.token_hex(8) for _ in range(4)]
        _setup(case, lanes, control)
        before = _preview(case, cli)
        if "B" in _selection(stage)[cli]:
            _qualification(case, binaries, cli, report["trial"])
            assert _preview(case, cli)["delivery"] == before["delivery"]
        _oversize(case, binaries, lanes, report["refusal"])
        name = _files(case, cli, *tokens[:2], report)
        targets = _discover(case, binaries, lanes, tokens[2:], report)
        _faults(case, binaries, lanes, targets, report["faults"])
        if cli == "codex":
            # The crash table and historical format are common runtime behavior.
            for cut in (
                "before",
                "staging",
                "launch",
                "response",
                "verified",
                "published",
                "cleanup",
            ):
                _crash_case(
                    case,
                    binaries,
                    cut,
                    _verify(targets),
                    report["cuts"].setdefault(cut, {}),
                )
            _legacy(case, binaries, report["legacy"])
        _verification(case, binaries, lanes, targets, tokens, control, name, report)
        assert (
            not installed.forbidden_log.exists() and not installed.network_log.exists()
        )
        report["completed"] = ["A"] + (["B"] if report["trial"] else [])
        report["outcome"] = "passed"
    finally:
        try:
            if case and case.state.exists():
                _record(case, binaries, report)
        finally:
            report["elapsed"] = time.monotonic() - start
            (directory / f"{cli}.json").write_text(
                json.dumps(report, indent=2, default=str)
            )
