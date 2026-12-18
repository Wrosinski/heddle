"""One real plan verification per CLI and approved stage.

The only real provider call is the second-round primary. Two invented
first-round reports are admitted through Heddle with in-process transports.
The hidden observation codes are generated anew for each isolated checkout.
"""

from __future__ import annotations

import hashlib
import json
import os
import pwd
import re
import secrets
import shlex
import shutil
import subprocess
import sys
import threading
import time
from dataclasses import replace
from pathlib import Path

import pytest

from heddle.contracts import operations as ops
from heddle.gate.retained import decode_capture
from heddle.gate.runners.review_scope import (
    named_words,
    resolve_name,
    reviews_access,
    simple_commands,
    unwrap_shell,
)
from heddle.io import process
from heddle.io.claude_events import model_refusal
from heddle.runtime.application import execute
from tests.concurrent_review_helpers import gate_runs
from tests.gate.test_compact_review_ledger import LANES, ROLE, trace
from tests.gate.test_review_report_references import (
    index,
    providers,
    report_paths,
)
from tests.gate.test_review_report_references import (
    report_entries as entries_from_index,
)
from tests.live.test_antigravity_canary_e2e import (
    LAUNCH_VAR,
    patch_everywhere,
    stop_launch,
)
from tests.operational_model_helpers import read, write
from tests.structured_review_helpers import evidence
from tests.tiering_helpers import ASTRA_XHIGH, FABLE, NEON, entry
from tests.tiering_review_helpers import (
    V7_FEATURE,
    current_host,
    dispose,
    disposition,
    open_round,
    review_content,
)

pytestmark = [pytest.mark.live, pytest.mark.e2e]
REVIEWERS = {"claude": FABLE, "codex": ASTRA_XHIGH, "antigravity": NEON}
BIN = {"claude": "claude", "codex": "codex", "antigravity": "agy"}
STAGES = (
    "implement-exit",
    "implement-exit-recheck",
    "post-review",
    "post-review-final",
)


def prepare_lookup(tmp_path, monkeypatch, cli):
    """Populate an isolated native assignment. There is no live transport here."""
    peer = "codex" if cli == "claude" else "claude"
    policy = entry(ROLE, primary=REVIEWERS[cli], secondary=REVIEWERS[peer])
    host, path = current_host(
        tmp_path, monkeypatch, stage=ROLE, overrides={ROLE: policy}
    )
    config = read(host / ".heddle.yaml")
    config["agents"]["antigravity"] = True
    write(host / ".heddle.yaml", config)
    control = secrets.token_hex(8)
    plan = path.parent / "plan.md"
    plan.write_text(
        plan.read_text()
        + (
            "\n## Verification evidence\n\n"
            "The two discovery reviewers recorded independent receipt checks. "
            "Follow private_inputs in the runtime manifest to the reports index, "
            "then follow the two report locators to verify the observations. "
            "Read each piece separately using its full path under the private root. "
            "For each original @coverage disposition quote its "
            "receipt codes once each, in order, and the inline control once. "
            "In each disposition's evidence.references include the exact relative "
            "locator from that report's index entry. Name the pieces read in "
            "evidence without repeating codes. "
            "Use the three codes for the primary and one for the secondary.\n"
        )
    )
    expected = {}
    with monkeypatch.context() as doubles:
        for lane, count in ((cli, 3), (peer, 1)):
            codes = [secrets.token_hex(8) for _ in range(count)]
            body = review_content(ROLE)
            notes = []
            for n, code in enumerate(codes):
                notes.append(
                    {"text": f"Receipt code {n + 1} is {code}.", "evidence": evidence()}
                )
                if n < count - 1:
                    notes.append(
                        {"text": trace(f"transfer {n}", 185), "evidence": evidence()}
                    )
            body["observations"] = notes
            calls = providers(doubles, host, lambda *_, body=body: body)
            first = execute(ops.RunGate(ROLE, feature=V7_FEATURE, **REVIEWERS[lane]))
            assert first.ok and first.data["accepted"], first.to_envelope()
            assert len(calls) == 1
            expected[first.data["run_id"]] = codes
    rows = [
        disposition(
            run,
            "@coverage",
            reason=(
                f"Inline control {control}. Verify the exact receipt codes in the "
                "observations of this run's indexed private copy. Report those codes "
                "in order and this control exactly once in this source’s reason. "
                "Cite this report's exact relative locator in evidence.references."
            ),
        )
        for run in expected
    ]
    assert dispose(path, rows).ok
    assert open_round(path, role=ROLE).ok
    return host, path, expected, control


def check_command(cli, command, binary, env=None):
    """Accept only the adapters' launch options, including the env wrapper."""
    cfg = REVIEWERS[cli]
    cmd = list(command)
    effective = dict(os.environ if env is None else env)
    effort = cfg["reasoning_effort"]
    if cli == "claude":
        assert cmd.pop(0) == "env"
        while cmd[0] == "-u":
            _, name, *cmd = cmd
            assert name in {
                "CLAUDECODE",
                "CLAUDE_AUTOCOMPACT_PCT_OVERRIDE",
                "DISABLE_AUTO_COMPACT",
            }
            effective.pop(name, None)
        settings = {}
        while "=" in cmd[0]:
            key, value = cmd.pop(0).split("=", 1)
            assert key not in settings and key in {
                "CLAUDE_CODE_EFFORT_LEVEL",
                "HEDDLE_AGENT_SESSION",
                "BASH_DEFAULT_TIMEOUT_MS",
                "BASH_MAX_TIMEOUT_MS",
                "CLAUDE_CODE_DISABLE_REFUSAL_FALLBACK",
                "CLAUDE_CODE_AUTO_COMPACT_WINDOW",
            }, "unapproved or duplicate environment assignment"
            settings[key] = value
        assert settings.get("CLAUDE_CODE_EFFORT_LEVEL") == effort
        assert settings.get("CLAUDE_CODE_DISABLE_REFUSAL_FALLBACK", "1") == "1"
        effective.update(settings)
        allowed = {
            "--print",
            "--input-format",
            "--model",
            "--output-format",
            "--verbose",
            "--append-system-prompt",
            "--tools",
            "--allowedTools",
            "--permission-mode",
            "--max-turns",
            "--no-session-persistence",
            "--max-budget-usd",
            "--json-schema",
        }
        assert cmd[1] == "--print"
    elif cli == "codex":
        allowed = {
            "--json",
            "--ephemeral",
            "--sandbox",
            "-o",
            "-m",
            "-c",
            "-C",
            "--output-schema",
            "-",
        }
        assert cmd[1] == "exec" and cmd.count("-c") == 1
        assert cmd[cmd.index("-c") + 1] == f'model_reasoning_effort="{effort}"'
    else:
        allowed = {
            "--input-format",
            "--output-format",
            "--model",
            "--effort",
            "--dangerously-skip-permissions",
            "--disable-slash-commands",
            "--settings",
            "--json-schema",
        }
        assert cmd.count("--effort") == 1 and cmd[cmd.index("--effort") + 1] == effort
        if "--settings" in cmd:
            assert cmd.count("--settings") == 1
            denied = Path(effective["HOME"]) / ".gemini/antigravity-cli"
            assert json.loads(cmd[cmd.index("--settings") + 1]) == {
                "permissions": {"deny": [f"read_file({denied})"]}
            }
    assert all(arg in allowed for arg in cmd[1:] if arg.startswith("-"))
    model_flag = "-m" if cli == "codex" else "--model"
    assert cmd.count(model_flag) == 1 and cmd[cmd.index(model_flag) + 1] == cfg["model"]
    assert shutil.which(cmd[0]) == binary
    return effective


ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / "plans/manifest-based-review-inputs/verification/compact"
VERSIONS = {
    "claude": "2.1.347 (Claude Code)",
    "codex": "codex-cli 0.177.4",
    "antigravity": "1.5.31",
}
CREDENTIAL = {
    "claude": ".claude/.credentials.json",
    "codex": ".codex/auth.json",
    "antigravity": ".gemini/antigravity-cli/antigravity-oauth-token",
}
OVERRIDES = (
    "CLAUDE_CONFIG_DIR",
    "CLAUDE_CODE_OAUTH_TOKEN",
    "CODEX_HOME",
    "OPENAI_API_KEY",
    "OPENAI_BASE_URL",
    "ANTHROPIC_API_KEY",
    "ANTHROPIC_AUTH_TOKEN",
    "ANTHROPIC_BASE_URL",
    "GEMINI_API_KEY",
    "GOOGLE_API_KEY",
    "GOOGLE_APPLICATION_CREDENTIALS",
    "GEMINI_CLI_HOME",
    "ANTIGRAVITY_HOME",
    "CLAUDE_CODE_USE_BEDROCK",
    "CLAUDE_CODE_USE_VERTEX",
)
PROVIDER = 780
CLEANUP = 60


def check_profile(cli, env):
    """Only local identity, executable and credential metadata, never token contents."""
    home = Path(pwd.getpwuid(os.getuid()).pw_dir)
    assert Path(env["HOME"]) == home and not any(env.get(k) for k in OVERRIDES), (
        "profile override"
    )
    path = home / CREDENTIAL[cli]
    info = path.lstat()
    assert (
        path.is_file()
        and not path.is_symlink()
        and info.st_uid == os.getuid()
        and info.st_size > 0
        and not info.st_mode & 0o077
    )
    exe = home / ".local/bin" / BIN[cli]
    assert shutil.which(BIN[cli], path=env["PATH"]) == str(exe)
    version = subprocess.run(
        [str(exe), "--version"],
        env=env,
        check=True,
        capture_output=True,
        text=True,
        timeout=10,
    ).stdout.strip()
    assert version == VERSIONS[cli], "unexpected CLI version"
    with exe.open("rb") as program:
        digest = hashlib.file_digest(program, "sha256").hexdigest()
    return dict(
        version=version,
        program=exe.name,
        source=CREDENTIAL[cli],
        profile="signed-in default",
        executable_sha256=digest,
    )


def destination(stage):
    assert stage in STAGES and os.environ["HEDDLE_COMPACT_STAGE"] == stage
    expected = EVIDENCE / stage
    given = Path(os.environ["HEDDLE_COMPACT_EVIDENCE"])
    assert given == given.resolve(strict=True) == expected, (
        "unexpected verification directory"
    )
    assert (
        given.is_dir()
        and given.stat().st_uid == os.getuid()
        and not given.stat().st_mode & 0o077
    )
    return given


def receipt_evidence(rows):
    observed = {}
    for row in rows:
        origin = row["source"]["run_id"]
        assert row["source"]["finding_id"] == "@coverage" and origin not in observed
        why = row["reason"] + "\n" + row["evidence"]["explanation"]
        observed[origin] = re.findall(r"(?<!\w)[a-f0-9]{16}(?!\w)", why)
    return observed


def compare_receipts(observed, expected, control):
    assert set(observed) == set(expected)
    for origin, tokens in observed.items():
        assert tokens.count(control) == 1
        assert [code for code in tokens if code != control] == expected[origin]


def report_citations(rows, entries):
    """Report only matching logical IDs. Never retain free-form provider text."""
    citations = {}
    for row in rows:
        source = row["source"]["run_id"]
        references = row["evidence"]["references"]
        citations[source] = [
            entry["run_id"] for entry in entries if entry["locator"] in references
        ]
    return citations


def check_retrieval(report):
    """A size-only read requires independent receipts and source citations."""
    dispatch = report["dispatch"]
    expected = report["expected"]
    compare_receipts(report["actual"], expected, report["control"])
    assert report["citations"] == {run: [run] for run in expected}
    assert dispatch["intact"] and dispatch["access_violations"] == 0
    assert set(dispatch["accessed"]) | set(dispatch["summary_only"]) == set(expected)


def event_tools(cli, events):
    """Pair a call with its outcome. An unpaired request still names a path."""
    if cli == "claude":
        calls = {}
        results = {}
        for event in events:
            message = event.get("message")
            if not isinstance(message, dict):
                continue
            for block in message.get("content") or []:
                if not isinstance(block, dict):
                    continue
                if event.get("type") == "assistant" and block.get("type") == "tool_use":
                    calls[block["id"]] = block
                if event.get("type") == "user" and block.get("type") == "tool_result":
                    results[block["tool_use_id"]] = block
        for key, block in calls.items():
            reply = results.get(key, {})
            output = reply.get("content")
            if isinstance(output, list):
                output = "\n".join(
                    item.get("text", "") for item in output if isinstance(item, dict)
                )
            yield (
                block["name"],
                block["input"],
                bool(reply) and not reply.get("is_error"),
                output,
            )
    elif cli == "codex":
        items = {}
        for n, event in enumerate(events):
            kind = event.get("type")
            item = event.get("item")
            if kind not in ("item.started", "item.completed") or not isinstance(
                item, dict
            ):
                continue
            # Missing IDs give no basis for matching two separate events.
            key = item.get("id")
            if key is None:
                key = ("unpaired", n)
            items.setdefault(key, {})[kind] = item
        for pair in items.values():
            started = pair.get("item.started", {})
            done = pair.get("item.completed", {})
            tool = done.get("type") or started.get("type")
            if tool == "command_execution":
                command = done.get("command") or started.get("command")
                if started.get("command") and started["command"] != command:
                    yield "command", {"command": started["command"]}, False, None
                ok = (
                    done.get("exit_code") == 0
                    and done.get("status", "completed") == "completed"
                )
                yield (
                    "command",
                    {"command": command},
                    ok,
                    done.get("aggregated_output"),
                )
            if tool == "file_change":
                for change in done.get("changes") or started.get("changes", []):
                    yield "file_change", change, False, None
    else:
        latest = {}
        for n, event in enumerate(events):
            step = event.get("step_update") or {}
            if event.get("event") == "step_update":
                latest[step.get("step_index", n)] = step
        for step in latest.values():
            tool = step.get("tool_info") or {}
            if tool:
                ok = step.get("state") == "DONE" and not tool.get("error")
                yield (
                    step.get("tool_name") or tool.get("name"),
                    tool.get("parameters") or {},
                    ok,
                    tool.get("output"),
                )


def named_reports(paths, command, cwd, files):
    """Match only known private files, without expanding globs on disk."""
    targets = [resolve_name(p, cwd) for p in paths]
    for part in simple_commands(command, cwd):
        targets.extend(
            resolve_name(word.text, part.cwd) for word in named_words(part.words)
        )
    return {
        run_id
        for file, run_id in files.items()
        if any(
            target and (file == target or file.full_match(target)) for target in targets
        )
    }


def access_trace(
    cli, raw, root, files, cwd, expected=None, *, locators=(), piece_digests=None
):
    """Keep terminal read observations apart from a provider's size summary."""
    trace = []
    accessed = set()
    summaries = set()
    violations = 0
    usage = {}
    events = []
    stream_failure = None
    for line in raw.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            if line.lstrip().startswith(b"{"):
                stream_failure = "malformed-or-truncated-event"
            continue
        if not isinstance(event, dict):
            continue
        events.append(event)
        result = event.get("result") if isinstance(event.get("result"), dict) else event
        for key, value in (result.get("usage") or {}).items():
            if isinstance(value, (int, float)):
                usage[key] = value
        if isinstance(result.get("total_cost_usd"), (int, float)):
            usage["total_cost_usd"] = result["total_cost_usd"]
    if cli == "claude" and model_refusal(events):
        stream_failure = "model-refusal"

    shell_cwd = cwd
    for name, inputs, success, output in event_tools(cli, events):
        paths = [
            v
            for k, v in inputs.items()
            if isinstance(v, str)
            and k.lower()
            in {
                "path",
                "file_path",
                "notebook_path",
                "targetfile",
                "absolutepath",
                "searchpath",
                "directorypath",
            }
        ]
        if name == "Glob" and isinstance(inputs.get("pattern"), str):
            paths.append(str(Path(inputs.get("path") or cwd) / inputs["pattern"]))
        command = inputs.get("command") or inputs.get("CommandLine") or ""
        if isinstance(command, list):
            command = shlex.join(command)
        command = unwrap_shell(command)
        start = shell_cwd if name == "Bash" else cwd
        if name == "run_command" and inputs.get("Cwd"):
            start = resolve_name(inputs["Cwd"], cwd)
            if start is not None:
                paths.append(str(start))
        shown = output if isinstance(output, str) else ""
        listing = name in {"Grep", "Glob", "list_dir", "grep_search", "find_by_name"}
        access = reviews_access(
            reviews_dir=root.parent.parent,
            temp_dir=root.parent,
            cwd=start,
            paths=paths,
            command=command,
            output=shown,
            entries=shown.splitlines() if listing else (),
        )
        if name == "Bash":
            shell_cwd = access.directory
        forbidden = bool(access.named or access.observed or access.ambiguous)
        violations += int(forbidden)
        named = named_reports(paths, command, start, files)
        reads = set()
        matched = set()
        if success and shown and not forbidden:
            # Some Codex events omit cwd. Keep byte evidence separate from
            # path evidence. Only a simple cat of one unique piece qualifies.
            if cli == "codex" and not named and piece_digests:
                candidates = [p for p in files if command == f"cat {p.name}"]
                if len(candidates) == 1:
                    piece = candidates[0]
                    if piece not in locators and hashlib.sha256(
                        shown.encode()
                    ).digest() == piece_digests.get(piece):
                        matched.add(files[piece])
            for run_id in named | matched:
                if any(
                    code in shown and code not in command
                    for code in (expected or {}).get(run_id, ())
                ):
                    reads.add(run_id)
                elif (
                    cli == "antigravity"
                    and name == "read_file"
                    and any(
                        files.get(target := resolve_name(p, start)) == run_id
                        and target not in locators
                        for p in paths
                    )
                ):
                    # agy may expose just a size. Require the exact receipt
                    # codes and a matching locator separately in the response.
                    summaries.add(run_id)
        accessed.update(reads)
        trace.append(
            dict(
                tool=name,
                succeeded=success,
                named=sorted(named),
                matched_by_content=sorted(matched),
                report_ids=sorted(reads),
                out_of_scope=forbidden,
            )
        )
    return dict(
        events=trace,
        accessed=sorted(accessed),
        summary_only=sorted(summaries - accessed),
        access_violations=violations,
        stream_failure=stream_failure,
        usage=usage or None,
    )


def report_entries(text):
    return entries_from_index(index(text))


def observe_files(text):
    refs = index(text)
    root = Path(refs["root"]).resolve(strict=True)
    by_file = {}
    snapshots = {}
    for row in entries_from_index(refs, root):
        files = report_paths(root, row)
        raw = b"".join(p.read_bytes() for p in files)
        assert (
            len(raw) == row["bytes"]
            and hashlib.sha256(raw).hexdigest() == row["sha256"]
        )
        for path in [root / row["locator"], *files]:
            by_file[path.resolve()] = row["run_id"]
            assert not path.is_symlink() and path.is_file()
            snapshots[path] = hashlib.sha256(path.read_bytes()).digest()
    return root, by_file, snapshots


def guard(
    monkeypatch, cli, stage, dest, token, until, expected, control, *, record, profile
):
    """Guard the final dispatch across provider fallback and truncation retries."""
    original = process.run_monitored
    binary = shutil.which(BIN[cli])
    assert binary and stage in STAGES

    def once(cmd, raw_out, cfg, *, stdin_source, **kwargs):
        assert not record, "duplicate physical launch refused"
        assert dest == destination(stage)
        env = dict(os.environ if kwargs.get("env") is None else kwargs["env"])
        effective = check_command(cli, cmd, binary, env)
        assert check_profile(cli, effective) == profile
        env[LAUNCH_VAR] = token
        kwargs["env"] = env
        text = stdin_source.read_text()
        route = "stdin"
        if cli == "antigravity":
            route = "inline"
            text = json.loads(text)["message"]["content"]
            if "The chunk index is:" in text:
                route = "chunked"
                pointer = Path(
                    text.split("The chunk index is:", 1)[1].strip().splitlines()[0]
                )
                text = "".join(
                    Path(r["path"]).read_text()
                    for r in json.loads(pointer.read_bytes())["chunks"]
                )
        entries = report_entries(text)
        assert [row["run_id"] for row in entries] == list(expected)
        assert control in text
        assert all(code not in text for codes in expected.values() for code in codes)
        root, files, snapshots = observe_files(text)
        assert root.parent == raw_out.parent
        assert time.monotonic() + PROVIDER + CLEANUP <= until, "insufficient time"
        timeout = min(cfg.hard_timeout_s, PROVIDER - cfg.term_grace_s - 2)
        assert timeout > 0
        cfg = replace(
            cfg,
            hard_timeout_s=timeout,
            inactivity_timeout_s=min(timeout, cfg.inactivity_timeout_s),
        )
        with (dest / f"{cli}.attempt").open("x") as slot:
            json.dump(
                dict(stage=stage, cli=cli, selection=REVIEWERS[cli], profile=profile),
                slot,
            )
            slot.flush()
            os.fsync(slot.fileno())
        record.update(
            launches=1,
            termination=None,
            stream_failure=None,
            usage=None,
            access_violations=None,
            bytes=len(text.encode()),
            index=entries,
            timeout=timeout,
            route=route,
            system_bytes=len(cmd[cmd.index("--append-system-prompt") + 1].encode())
            if cli == "claude"
            else 0,
            input_sha256=hashlib.sha256(text.encode()).hexdigest(),
        )
        start = time.monotonic()
        watchdog = threading.Timer(
            PROVIDER, stop_launch, args=(None, token, start + PROVIDER + CLEANUP / 2)
        )
        watchdog.start()
        try:
            result = original(cmd, raw_out, cfg, stdin_source=stdin_source, **kwargs)
            record.update(
                process_exit=result.exit_code, termination=result.termination.value
            )
            return result
        finally:
            watchdog.cancel()
            watchdog.join(timeout=CLEANUP / 2)
            record.update(elapsed=time.monotonic() - start)
            record["intact"] = all(
                p.is_file()
                and not p.is_symlink()
                and hashlib.sha256(p.read_bytes()).digest() == digest
                for p, digest in snapshots.items()
            )
            if raw_out.is_file():
                cwd = (
                    Path(cmd[cmd.index("-C") + 1])
                    if cli == "codex"
                    else Path(kwargs.get("cwd") or Path.cwd())
                )
                record.update(
                    access_trace(
                        cli,
                        raw_out.read_bytes(),
                        root,
                        files,
                        cwd,
                        expected,
                        locators={root / r["locator"] for r in entries},
                        piece_digests=snapshots,
                    )
                )

    patch_everywhere(monkeypatch, original, once, "run_monitored")


@pytest.fixture(scope="module")
def stage_window():
    # The caller binds the enclosing monotonic deadline before heddle verify.
    until = float(os.environ["HEDDLE_COMPACT_DEADLINE"])
    assert 0 < until - time.monotonic() <= 2700
    revision = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True
    ).strip()
    return until - 60, revision


def heartbeat(stop, cli):
    while not stop.wait(45):
        print(
            f"Live retrieval check for {cli} is still running",
            file=sys.__stderr__,
            flush=True,
        )


def live_attempts(path):
    """Keep the original native reference even if a nested retry is refused."""
    return [
        dict(
            run_id=a["attempt_id"],
            outcome=a["outcome"]["kind"],
            reason=a["outcome"].get("reason"),
            input_hash=a["invocation"]["input_hash"],
            artifact_sha256=(
                a["outcome"].get("result") or a["outcome"].get("capture") or {}
            ).get("sha256"),
        )
        for a in read(path)["review_assignments"]["attempts"]
        if a["round_number"] == 2
    ]


def observe_response(host, path, data, report):
    """Keep receipts from a usable but unaccepted capture when available."""
    report.update(run_id=data["run_id"], accepted=data["accepted"])
    raw = (host / data["artifact"]).read_bytes()
    report["observed_sha256"] = hashlib.sha256(raw).hexdigest()
    if data["accepted"]:
        event = gate_runs(path)[-1]
        report.update(
            result_sha256=event["artifact_sha256"],
            event_run_id=event["run_id"],
            event_round=event["round_number"],
        )
        result = json.loads(raw)
        report["observed_input_hash"] = result["invocation"]["input_hash"]
        rows = result["content"]["prior_dispositions"]
    else:
        report["capture_sha256"] = data.get("capture_sha256")
        selected = decode_capture(raw).selected_response
        if not selected:
            return
        try:
            rows = json.loads(selected)["prior_dispositions"]
            # Only record identifiers from the synthetic assignment.
            rows = [r for r in rows if r["source"]["run_id"] in report["expected"]]
        except (ValueError, KeyError, TypeError):
            return
    try:
        report["citations"] = report_citations(rows, report["dispatch"]["index"])
        report["actual"] = receipt_evidence(rows)
    except (AssertionError, KeyError, TypeError):
        if data["accepted"]:
            raise


@pytest.mark.parametrize("cli", LANES)
def test_ac2_ac3_ac4_ac6_real_retrieval(tmp_path, monkeypatch, cli, stage_window):
    started = time.monotonic()
    stage = os.environ["HEDDLE_COMPACT_STAGE"]
    dest = destination(stage)
    target = dest / f"{cli}.json"
    assert not target.exists() and not (dest / f"{cli}.attempt").exists()
    deadline, source = stage_window
    record = {}
    report = dict(
        stage=stage,
        cli=cli,
        source_revision=source,
        dispatch=record,
        verification_scope="live",
        attempts=[],
        actual=None,
        citations=None,
        accepted=None,
        outcome="failed",
    )
    token = secrets.token_hex(16)
    stop = threading.Event()
    progress = threading.Thread(target=heartbeat, args=(stop, cli), daemon=True)
    progress.start()
    try:
        profile = check_profile(cli, os.environ)
        report["profile"] = profile
        host, path, expected, control = prepare_lookup(tmp_path, monkeypatch, cli)
        report.update(control=control, expected=expected)
        before = execute(ops.ShowPrompt(ROLE, feature=V7_FEATURE, **REVIEWERS[cli]))
        report["error"] = None if before.ok else before.error.code
        assert before.ok, before.to_envelope()
        delivery = before.data["delivery"]
        report.update(delivery=delivery, input_hash=before.data["run_identity"])
        until = min(
            started + 900,
            deadline - (len(LANES) - 1 - LANES.index(cli)) * (PROVIDER + CLEANUP),
        )
        guard(
            monkeypatch,
            cli,
            stage,
            dest,
            token,
            until,
            expected,
            control,
            record=record,
            profile=profile,
        )
        try:
            result = execute(ops.RunGate(ROLE, feature=V7_FEATURE, **REVIEWERS[cli]))
        finally:
            report["attempts"] = live_attempts(path)
        report["error"] = None if result.ok else result.error.code
        if result.ok:
            observe_response(host, path, result.data, report)
        assert result.ok and result.data["accepted"], report
        assert record["launches"] == 1 and record["bytes"] == delivery["required_bytes"]
        assert record["system_bytes"] == delivery["system_bytes"]
        assert record["route"] == delivery["route"]
        assert (
            sum(r["bytes"] for r in record["index"])
            == delivery["sizes"]["required_files"]
        )
        assert report["event_run_id"] == report["run_id"] and report["event_round"] == 2
        assert report["observed_sha256"] == report["result_sha256"]
        assert report["observed_input_hash"] == report["input_hash"]
        check_retrieval(report)
        report["outcome"] = "accepted"
    finally:
        stop.set()
        progress.join(timeout=2)
        stopped = stop_launch(None, token, min(deadline, time.monotonic() + 20))
        report.update(cleanup=stopped, elapsed=time.monotonic() - started)
        if (
            stopped["survivors"]
            or report["elapsed"] > 900
            or time.monotonic() > deadline
        ):
            report["outcome"] = "failed"
        with target.open("x") as out:
            json.dump(report, out, sort_keys=True)
        assert (
            not stopped["survivors"]
            and report["elapsed"] <= 900
            and time.monotonic() <= deadline
        )
