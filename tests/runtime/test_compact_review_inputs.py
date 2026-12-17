"""Fast public checks for AC-1 through AC-5 and AC-7 through AC-9.

Disposable hosts. The physical CLI transports are replaced before execution.
The markers written by the doubles are visible to the parent after fork.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import sys
from pathlib import Path

import pytest

from heddle.contracts import operations as ops
from heddle.gate.results import canonical_json, review_output_contract
from heddle.gate.retained import decode_capture, interpret_capture
from heddle.runtime.application import execute
from tests.concurrent_review_helpers import (
    PRIMARY,
    SECONDARY,
    SLOT_REVIEWERS,
    execute_batch,
    gate_runs,
    reach_round_two,
    run_slot,
    same_gate_host,
)
from tests.gate.test_compact_review_ledger import (
    ROLE,
    RUNS,
    context,
    history,
    origins,
    prepare,
)
from tests.gate.test_review_report_references import (
    answer,
    index,
    providers,
    report_entries,
    run,
)
from tests.runtime.test_review_retention import interpretation
from tests.tiering_review_helpers import (
    V7_FEATURE,
    dispose,
    disposition,
    provider_transport,
    review_content,
    review_status,
)


def test_ac8_survivor_pre_feature_capture():
    """Recorded at 9bdda07 using serialize_capture on an invented response.

    The schema is the sole substitution, covered by both frozen digests.
    No current encoder generates the expected capture.
    """
    wire = {
        "completion": {"exit_code": 0, "termination": "completed"},
        "invocation": {
            "assignment_id": "assignment-1",
            "effective_prompt_sha256": "a" * 64,
            "execution": {
                "cli": "codex",
                "model": "gpt-6-astra",
                "reasoning_effort": "high",
                "sandbox": "danger-full-access",
            },
            "feature": "example",
            "gate": "plan-review",
            "input_hash": "c" * 64,
            "output_contract_sha256": (
                "b8b316a85600285c169368e5e1b331197aacb54086325c6330e8fab4bea4b083"
            ),
            "output_contract_version": "heddle.review-content/v3",
            "prompt_version": "authored-test",
            "review_basis_hash": "b" * 64,
            "review_policy_id": None,
            "reviewer_slot": "primary",
            "round_number": 1,
            "scope": "feature",
        },
        "overridden_axes": [],
        "prompt": {"stdin": "Original request", "system": None},
        "response": {
            "channel": "codex.native-selected-response",
            "raw_stream": {
                "base64": "b2xkIHJlc3BvbnNl",
                "bytes": 12,
                "sha256": (
                    "4062dfad5864176af297386494967cd68a690bfefd97dc8e3b379a0fe72505b5"
                ),
            },
            "selected_response": None,
        },
        "schema": "heddle.retained-review/v1",
        "schema_json": review_output_contract(ROLE).schema_json,
        "validation": {
            "ac_ids": ["AC-1"],
            "active_rules": None,
            "prior_reviews": [],
            "required_prior_references": [],
            "review_decisions": [],
        },
        "warnings": ["Incomplete answer"],
    }
    raw = canonical_json(wire, newline=True)
    assert hashlib.sha256(raw).hexdigest() == (
        "a0d26cafd0687b45f9ba413a18ae035820dcf7b4ceacb3d73eb1b900930b4acc"
    )
    decoded = decode_capture(raw)
    assert decoded.raw_stream == b"old response"
    assert (
        interpret_capture(decoded, review_content(ROLE)).invocation.input_hash
        == "c" * 64
    )


def rerun(tmp_path, monkeypatch):
    host, state = same_gate_host(tmp_path, monkeypatch, role=ROLE, window="all")
    ids = reach_round_two(state, monkeypatch, role=ROLE)
    rows = gate_runs(state)
    assert [r["run_id"] for r in rows] == ids
    return host, state, rows, answer([(run, "@coverage") for run in ids])


def preview():
    obj = execute(
        ops.ShowPrompt(ROLE, feature=V7_FEATURE, **SLOT_REVIEWERS[ROLE][PRIMARY])
    )
    assert obj.ok, obj.to_envelope()
    return obj.data


def observe_entries(observed, response):
    """The monitor remembers the delivery without asking the model to read it."""

    def capture(cli, text):
        observed.append(report_entries(index(text)))
        return response

    return capture


def test_ac1_ac3_ac8_public_preview_replay_and_zero_read_closure(tmp_path, monkeypatch):
    host, state, rows, body = rerun(tmp_path, monkeypatch)
    shown = preview()
    assert "delivery" in shown, "FAIL AC-8: show-prompt has no delivery totals"
    sizes = shown["delivery"]
    assert sizes["route"] == "stdin"
    assert sizes["optional_bytes"] == sum(
        (state.parent / row["artifact"]).stat().st_size for row in rows
    )
    assert "The implementation is one constant." not in json.dumps(shown)
    assert str(state.parent / "reviews") not in json.dumps(shown)
    observed = []
    calls = provider_transport(
        monkeypatch,
        observe_entries(observed, dict(body, extra_note="Keep this response")),
    )
    first = run_slot(ROLE, PRIMARY)
    assert first.ok and not first.data["accepted"], first.to_envelope()
    assert len(calls) == 1
    text = calls[0][1]
    assert sizes["required_bytes"] == len(text.encode())
    refs = index(text)
    assert refs["root"] not in json.dumps(shown)
    assert [r["run_id"] for r in observed[0]] == [r["run_id"] for r in rows]
    frozen = decode_capture((host / first.data["artifact"]).read_bytes())
    assert shown["run_identity"] == frozen.invocation.input_hash
    directory = host / refs["root"]
    assert directory.resolve().is_relative_to((state.parent / "reviews").resolve())
    if directory.exists():
        shutil.rmtree(directory)
    prior = state.parent / rows[0]["artifact"]
    before = prior.read_bytes()
    prior.write_bytes(b"later mutation")
    try:
        assert interpret_capture(frozen, body).invocation == frozen.invocation
    finally:
        prior.write_bytes(before)
    accepted = execute(ops.InterpretReview(payload=interpretation(first.data, body)))
    assert accepted.ok, accepted.to_envelope()
    assert len(calls) == 1
    secondary = provider_transport(monkeypatch, observe_entries(observed, body))
    other = run_slot(ROLE, SECONDARY)
    assert other.ok and other.data["accepted"], other.to_envelope()
    peer = index(secondary[0][1])
    assert peer["root"] != refs["root"]
    assert observed[1] == observed[0]
    assert first.data["run_id"] not in secondary[0][1]
    duties = [disposition(r["run_id"], "@coverage") for r in gate_runs(state)[2:]]
    assert len(duties) == 2
    assert dispose(state, duties).ok
    assert review_status(state, role=ROLE)["closed"]


@pytest.mark.parametrize("damage", ["missing", "digest", "unsupported"])
def test_ac7_source_damage_refuses_entire_batch(tmp_path, monkeypatch, damage):
    """Survivors for missing sources and unsupported envelopes protect refusal.
    Only the digest case lacks restore advice before this change.
    """
    _, state, rows, body = rerun(tmp_path, monkeypatch)
    path = state.parent / rows[1]["artifact"]
    if damage == "missing":
        path.unlink()
    elif damage == "digest":
        path.write_bytes(path.read_bytes() + b" ")
    else:
        from heddle.gate import entry

        # A future envelope reaches the unmodified decoder after digest
        # verification. Preserve the host's immutable event bindings.
        decode = entry.decode_review_result
        original = path.read_bytes()

        seen = []

        def future(raw):
            if raw == original:
                seen.append(True)
                raw = canonical_json(dict(json.loads(raw), schema="unsupported"))
            return decode(raw)

        monkeypatch.setattr(entry, "decode_review_result", future)
    marker = tmp_path / "launched"

    def respond(cli, text):
        marker.touch()
        return body

    provider_transport(monkeypatch, respond)
    r = execute_batch()
    assert not r.ok and not marker.exists()
    if damage == "unsupported":
        assert seen
    assert gate_runs(state)[-1]["run_id"] == rows[1]["run_id"]
    detail = json.dumps(r.to_envelope())
    assert path.name in detail or rows[1]["run_id"] in detail
    assert any(word in detail.lower() for word in ("restore", "retry", "repair")), (
        detail
    )


def deny_private_access(faults, folder):
    """Refuse the directory open, cleanup and enumeration, also as root."""

    def protected(original):
        def access(path, *args, **kwargs):
            if isinstance(path, (str, Path)) and Path(path) == folder:
                raise PermissionError(f"unreadable private directory {path}")
            return original(path, *args, **kwargs)

        return access

    faults.setattr(os, "open", protected(os.open))
    faults.setattr(os, "supports_dir_fd", {*os.supports_dir_fd, os.open})
    faults.setattr(os, "scandir", protected(os.scandir))


@pytest.mark.parametrize("fault", ["create", "verify", "inaccessible"])
def test_ac7_peer_record_survives_private_publication_failure(
    tmp_path, monkeypatch, fault
):
    from tests.gate.test_review_report_references import report_paths

    host, state, rows, body = rerun(tmp_path, monkeypatch)
    marker = tmp_path / "calls"

    def respond(cli, text):
        if cli == "codex":
            refs = index(text)
            for entry, row in zip(report_entries(refs), rows, strict=True):
                files = report_paths(host / refs["root"], entry)
                assert (
                    b"".join(p.read_bytes() for p in files)
                    == (state.parent / row["artifact"]).read_bytes()
                )
        with marker.open("a") as out:
            out.write(json.dumps([cli, text, report_entries(index(text))]) + "\n")
        return body

    provider_transport(monkeypatch, respond)
    import heddle.gate.runner as runner
    from heddle.gate.runners import claude, codex

    # Count entry before reading a prompt, pointer or piece. In-memory
    # counters are private to each forked worker.
    def counted(lane, monitor):
        def observe(*args, **kwargs):
            with (tmp_path / "spawns").open("a") as out:
                print(lane, file=out)
            return monitor(*args, **kwargs)

        return observe

    for lane, adapter in (("claude", claude), ("codex", codex)):
        monkeypatch.setattr(
            adapter, "run_monitored", counted(lane, adapter.run_monitored)
        )

    # Inject the fault at the private file publication boundary.
    publish = getattr(runner, "publish_optional_reports", None)
    assert publish is not None, "FAIL AC-7: no private publication boundary"

    def fail_primary(paths, prepared):
        primary = prepared.invocation.exec_config.cli == "codex"
        if primary and fault == "create":
            raise OSError("private file creation failed")
        result = publish(paths, prepared)
        if primary:
            entry = report_entries(
                index(prepared.transport.stdin), prepared.review_inputs.files
            )[0]
            (pointer,) = paths.temp_dir.rglob(entry["locator"])
            if fault == "inaccessible":
                deny_private_access(faults, pointer.parent)
            else:
                pointer.write_bytes(b"corrupted before launch")
        return result

    with monkeypatch.context() as faults:
        faults.setattr(runner, "publish_optional_reports", fail_primary)
        r = execute_batch()
    assert not r.ok
    assert (tmp_path / "spawns").read_text().splitlines() == ["claude"]
    assert [
        (m["reviewer_slot"], m["publication"]) for m in r.error.details["members"]
    ] == [(PRIMARY, "recorded-error"), (SECONDARY, "recorded")]
    diagnostic = json.dumps(r.to_envelope())
    if fault == "create":
        assert "private file creation failed" in diagnostic
    elif fault == "inaccessible":
        assert "unreadable private directory" in diagnostic
        assert gate_runs(state)[-2]["verdict"]["status"] == "error"
    else:
        assert rows[0]["run_id"] in diagnostic
    assert "retry" in diagnostic.lower()
    peer = gate_runs(state)[-1]
    assert peer["reviewer_slot"] == SECONDARY and peer["verdict"]["status"] == "pass"
    retry = run_slot(ROLE, PRIMARY)
    assert retry.ok and retry.data["accepted"], retry.to_envelope()
    assert gate_runs(state)[-2] == peer
    assert (tmp_path / "spawns").read_text().splitlines() == ["claude", "codex"]
    calls = [json.loads(line) for line in marker.read_text().splitlines()]
    assert [cli for cli, _, _ in calls] == ["claude", "codex"]
    refs = [index(text) for _, text, _ in calls]
    assert refs[0]["root"] != refs[1]["root"]
    assert [r["run_id"] for r in calls[1][2]] == [r["run_id"] for r in rows]


@pytest.mark.parametrize("number", [4, 5])
@pytest.mark.parametrize("overflow", [False, True])
def test_ac4_ac5_later_histories_are_measured_independently(
    tmp_path, monkeypatch, number, overflow
):
    from heddle.kernel.project_config import KernelError
    from tests.gate.test_compact_review_ledger import artifact

    reports, rows = history()
    added = 0
    for previous in range(3, number):
        start = len(reports)
        refs = (
            origins(RUNS)[-3:]
            if previous == 3
            else [(r.run_id, "@coverage") for r in reports[-2:]]
        )
        for slot in ("primary", "secondary"):
            body = answer(refs)
            if overflow:
                # The long text is required, contains no JSON escapes and is
                # independently measurable against the paired short history.
                extra = "Unresolved transfer across racks. " * 4000
                body["limitations"][0]["text"] += extra
                added += len(extra.encode())

            reports += (artifact(f"history-{previous}-{slot}", body, previous, slot),)
        assert len(reports) == start + 2
    targets = [(r.run_id, "@coverage") for r in reports[-2:]]
    ctx = context(tmp_path, reports, rows, number=number, targets=targets)
    calls = providers(monkeypatch, tmp_path, lambda *_: answer(targets))
    if overflow:
        from dataclasses import replace

        short = list(reports[:4])
        for r in reports[4:]:
            item = json.loads(r.content)
            b = item["content"]
            b["limitations"][0]["text"] = b["limitations"][0]["text"].removesuffix(
                extra
            )
            b["observations"][0]["text"] += extra
            meta = item["invocation"]
            short.append(
                artifact(r.run_id, b, meta["round_number"], meta["reviewer_slot"])
            )
        small = replace(ctx, prior_review_artifacts=tuple(short))
        base = prepare(small, "antigravity")
        # Move the long text to optional observations for the comparison.
        # Both sets of original reports have identical sizes, so the index
        # widths stay fixed. Measure the marked section in the short input.
        assert [len(r.content.encode()) for r in short] == [
            len(r.content.encode()) for r in reports
        ]
        raw = base.transport.stdin.encode()
        begin = raw.index(b"===== BEGIN DISPOSITION RERUN LEDGER =====")
        end = b"===== END DISPOSITION RERUN LEDGER ====="
        ledger = raw.index(end, begin) + len(end) - begin + added
        total = len(raw) + added

        with pytest.raises(KernelError) as caught:
            prepare(ctx, "antigravity")
        err = caught.value
        assert err.code == "antigravity-input-too-large"
        assert ROLE in err.message and "250,000" in err.message
        message = err.message.lower().replace(",", "")
        assert str(total) in message
        assert re.search(rf"ledger\D{{0,15}}{ledger}\b", message)
        assert str(total - ledger) in message
        assert all(w in err.hint.lower() for w in ("amend", "polic", "lane"))
        assert not calls
        log_delivery(number, "refused", total, err.message + " " + err.hint)
        return
    prepared = prepare(ctx, "antigravity")
    route = prepared.antigravity_route
    assert route.size == len(prepared.transport.stdin.encode()) <= 250_000
    assert run(ctx, prepared).review_result is not None
    assert len(calls) == 1
    assert len(calls[0][1].encode()) == route.size
    log_delivery(number, route.kind, route.size, "launched")


def log_delivery(number, route, size, outcome):
    print(
        f"Round {number}, {route}, {size} UTF-8 bytes, {outcome}",
        file=sys.__stderr__,
        flush=True,
    )


def test_ac8_lost_copies_leave_readable_uncredited_response(tmp_path, monkeypatch):
    """Interrupt between the CLI's return and the original integrity check."""
    import yaml

    from heddle.gate import runner

    host, state, rows, body = rerun(tmp_path, monkeypatch)
    execute_original = runner.GateRunner._execute
    deleted = []

    def interrupt(self, paths, *args, **kwargs):
        result = execute_original(self, paths, *args, **kwargs)
        refs = index(paths.prompt.read_text())
        folder = host / refs["root"]
        assert folder.resolve().is_relative_to(paths.temp_dir)
        assert folder.resolve() != paths.temp_dir
        shutil.rmtree(folder)
        deleted.append(folder)
        return result

    calls = provider_transport(
        monkeypatch, dict(body, extra_note="Inspect this original")
    )
    assert "delivery" in preview(), "FAIL AC-8: no retrievable history"
    with monkeypatch.context() as faults:
        faults.setattr(runner.GateRunner, "_execute", interrupt)
        failed = run_slot(ROLE, PRIMARY)
    assert not failed.ok and len(calls) == len(deleted) == 1
    assert not deleted[0].exists()
    diagnostic = json.dumps(failed.to_envelope())
    attempt = yaml.safe_load(state.read_bytes())["review_assignments"]["attempts"][-1]
    assert attempt["attempt_id"] in diagnostic and "retry" in diagnostic.lower()
    assert gate_runs(state)[-1]["verdict"]["status"] == "error"
    raw = [
        state.parent / item["path"]
        for item in attempt["artifacts"]
        if item["role"] == "temporary"
    ]
    original = next(p for p in raw if b"Inspect this original" in p.read_bytes())
    original_bytes = original.read_bytes()
    observed = []
    retry = provider_transport(monkeypatch, observe_entries(observed, body))
    accepted = run_slot(ROLE, PRIMARY)
    assert accepted.ok and accepted.data["accepted"] and len(retry) == 1
    assert accepted.data["run_id"] != attempt["attempt_id"]
    retry_text = retry[0][1]
    assert [r["run_id"] for r in observed[0]] == [row["run_id"] for row in rows]
    assert attempt["attempt_id"] not in retry_text
    assert "Inspect this original" not in retry_text and str(original) not in retry_text
    assert original.read_bytes() == original_bytes
    assert [r["verdict"]["status"] for r in gate_runs(state)[len(rows) :]] == [
        "error",
        "pass",
    ]


def test_live_receipt_oracle_rejects_reordering_duplication_and_wrong_origins():
    from tests.live.test_compact_review_inputs_e2e import (
        compare_receipts,
        receipt_evidence,
    )

    a, b, c, d, control = [f"{n:016x}" for n in range(5)]
    expected = {"A": [a, b, c], "B": [d]}

    def check(primary, secondary):
        rows = [
            dict(
                source=dict(run_id=origin, finding_id="@coverage"),
                reason=" ".join(values + [control]),
                evidence={"explanation": "Read the supplied pieces"},
            )
            for origin, values in (("A", primary), ("B", secondary))
        ]
        compare_receipts(receipt_evidence(rows), expected, control)

    check([a, b, c], [d])
    for bad in (
        [c, b, a],
        [a, b, b, c],
        ["z" + a, b, c],
        [a, b],
        [a, b, d],
        [a, b, c, d],
    ):
        with pytest.raises(AssertionError):
            check(bad, [d])


@pytest.mark.parametrize("cli", ["codex", "claude", "antigravity"])
def test_live_dispatch_guard_uses_only_doubles(tmp_path, monkeypatch, cli):
    """Infrastructure. Validate the final launch and persistent attempt claim."""
    from types import SimpleNamespace

    from heddle.io import process
    from tests.gate.test_review_report_references import MARKER
    from tests.live import test_compact_review_inputs_e2e as live

    calls = []

    def fake(*args, **kwargs):
        calls.append(args[0])
        return process.MonitorResult(1, process.Termination.TIMEOUT, False, 0, "", [])

    monkeypatch.setattr(live, "time", SimpleNamespace(monotonic=lambda: 10))
    monkeypatch.setattr(shutil, "which", lambda name: f"/fake/{name}")
    monkeypatch.setattr(process, "run_monitored", fake)
    monkeypatch.setattr(live, "EVIDENCE", tmp_path)
    monkeypatch.setenv("HEDDLE_COMPACT_STAGE", "implement-exit")
    dest = tmp_path / "implement-exit"
    dest.mkdir(mode=0o700)
    monkeypatch.setenv("HEDDLE_COMPACT_EVIDENCE", str(tmp_path))
    with pytest.raises(AssertionError, match="verification directory"):
        live.destination("implement-exit")
    monkeypatch.setenv("HEDDLE_COMPACT_EVIDENCE", str(dest))
    profile = {"profile": "signed-in"}
    monkeypatch.setattr(live, "check_profile", lambda cli, env: profile)
    cmd = {
        "codex": [
            "codex",
            "exec",
            "-m",
            "gpt-6.3-astra",
            "-c",
            'model_reasoning_effort="xhigh"',
            "-C",
            str(tmp_path),
        ],
        "claude": [
            "env",
            "CLAUDE_CODE_EFFORT_LEVEL=high",
            "claude",
            "--print",
            "--model",
            "claude-fable-5-2",
            "--append-system-prompt",
            "rules",
        ],
        "antigravity": ["agy", "--model", "gemini-4-neon", "--effort", "high"],
    }[cli]
    root = tmp_path / "reports"
    root.mkdir()
    (root / "0.json").write_text(json.dumps({"pieces": [{"path": "p"}]}))
    (root / "p").write_bytes(b"hidden")
    row = dict(
        run_id="source",
        locator="0.json",
        bytes=6,
        sha256=hashlib.sha256(b"hidden").hexdigest(),
    )
    (root / "entries").write_text(json.dumps(row) + "\n")
    (root / "index").write_text(
        json.dumps(
            {
                "ranges": [
                    dict(
                        collection="reports",
                        first=1,
                        last=1,
                        path="entries",
                        kind="piece",
                    )
                ]
            }
        )
    )
    sample = (
        "inline-1\n"
        + MARKER
        + json.dumps({"private_inputs": {"root": str(root), "index": "index"}})
        + "\n===== END GATE RUNTIME MANIFEST ====="
    )
    stdin = tmp_path / "stdin"
    stdin.write_text(
        sample if cli != "antigravity" else json.dumps({"message": {"content": sample}})
    )

    def install(remaining, want=profile):
        monkeypatch.setattr(process, "run_monitored", fake)
        record = {}
        live.guard(
            monkeypatch,
            cli,
            "implement-exit",
            dest,
            "simulated",
            10 + remaining,
            {"source": ["hidden"]},
            "inline-1",
            record=record,
            profile=want,
        )
        return record

    def dispatch(args):
        return process.run_monitored(
            args, tmp_path / "raw", process.MonitorConfig(900, 900), stdin_source=stdin
        )

    install(840, {"profile": "other"})
    with pytest.raises(AssertionError):
        dispatch(cmd)
    install(839)
    with pytest.raises(AssertionError, match="insufficient time"):
        dispatch(cmd)
    record = install(840)
    with pytest.raises(AssertionError):
        dispatch(["other" if p in ("codex", "agy", "claude") else p for p in cmd])
    with pytest.raises(AssertionError):
        dispatch(["other" if p == live.REVIEWERS[cli]["model"] else p for p in cmd])
    assert not calls and not list(dest.iterdir())
    assert dispatch(cmd).exit_code == 1
    assert record["termination"] == "timeout" and record["intact"]
    with pytest.raises(AssertionError, match="duplicate"):
        dispatch(cmd)
    install(840)
    with pytest.raises(FileExistsError):
        dispatch(cmd)
    assert calls == [cmd]


@pytest.mark.parametrize("failure", ["refusal", "timeout", "truncation"])
def test_live_guard_at_real_adapter_fallback(tmp_path, monkeypatch, failure):
    """Infrastructure. Route real Fable and Codex calls into a fake OS monitor."""
    from heddle.io import process
    from tests.live import test_compact_review_inputs_e2e as live
    from tests.live.test_antigravity_canary_e2e import patch_everywhere
    from tests.tiering_helpers import entry
    from tests.tiering_review_helpers import current_host

    cli = "claude" if failure != "truncation" else "codex"
    config = live.REVIEWERS[cli]
    _, path = current_host(
        tmp_path, monkeypatch, stage=ROLE, overrides={ROLE: entry(ROLE, primary=config)}
    )
    calls = []

    def external(cmd, raw_out, cfg, **kwargs):
        calls.append(cmd)
        if failure == "refusal":
            stream = [
                dict(
                    type="assistant",
                    parent_tool_use_id=None,
                    message={"model": config["model"], "stop_reason": "refusal"},
                ),
                dict(
                    type="system",
                    subtype="model_refusal_no_fallback",
                    original_model=config["model"],
                    api_refusal_category="other",
                ),
                dict(type="result", subtype="success", is_error=False),
            ]
            raw_out.write_text("".join(json.dumps(e) + "\n" for e in stream))
        else:
            raw_out.write_text('{"type":')
        kind = (
            process.Termination.TIMEOUT
            if failure == "timeout"
            else process.Termination.COMPLETED
        )
        return process.MonitorResult(0, kind, True, 0, "", [])

    patch_everywhere(monkeypatch, process.run_monitored, external, "run_monitored")
    monkeypatch.setattr("heddle.gate.runner._binary_available", lambda _: True)
    monkeypatch.setattr(shutil, "which", lambda name, **kw: f"/fake/{name}")
    monkeypatch.setattr(live, "check_profile", lambda *_: {})
    monkeypatch.setattr(live, "destination", lambda _: tmp_path)
    # This first-round assignment has no earlier reports. Isolate that
    # prerequisite while exercising dispatch with the real provider argv.
    monkeypatch.setattr(live, "report_entries", lambda _: [])

    def files(text):
        (prompt,) = list((path.parent / "reviews").glob("*.tmp.*/prompt.md"))
        return prompt.parent / "reports", {}, {}

    monkeypatch.setattr(live, "observe_files", files)
    record = {}
    live.guard(
        monkeypatch,
        cli,
        "implement-exit",
        tmp_path,
        "fake",
        live.time.monotonic() + 900,
        {},
        ROLE,
        record=record,
        profile={},
    )
    try:
        result = execute(ops.RunGate(ROLE, feature=V7_FEATURE, **config))
    except AssertionError as error:
        assert "duplicate physical launch" in str(error)
    else:
        assert not result.ok, result.to_envelope()
    assert len(calls) == record["launches"] == 1
    assert record["termination"] == ("timeout" if failure == "timeout" else "completed")
    assert record["stream_failure"] == (
        "model-refusal" if failure == "refusal" else "malformed-or-truncated-event"
    )
    assert all(r["verdict"]["status"] == "error" for r in gate_runs(path))


@pytest.mark.parametrize("cli", ["codex", "claude", "antigravity"])
def test_synthetic_discovery_is_ready_without_a_live_call(tmp_path, monkeypatch, cli):
    """First-round setup only, with both external processes doubled."""
    from tests.live.test_compact_review_inputs_e2e import prepare_lookup

    host, path, expected, control = prepare_lookup(tmp_path, monkeypatch, cli)
    assert len(control) == 16
    events = gate_runs(path)
    assert [r["run_id"] for r in events] == list(expected)
    assert [r["round_number"] for r in events] == [1, 1]
    assert [len(codes) for codes in expected.values()] == [3, 1]
    for row in events:
        report = json.loads((path.parent / row["artifact"]).read_bytes())
        notes = json.dumps(report["content"]["observations"])
        assert all(code in notes for code in expected[row["run_id"]])


def test_ac7_concurrent_copies_stay_independent(tmp_path, monkeypatch):
    """Both real workers enter their monitors before either can finish."""
    import multiprocessing

    from tests.gate.test_review_report_references import report_paths

    host, state, rows, body = rerun(tmp_path, monkeypatch)
    originals = [(state.parent / r["artifact"]).read_bytes() for r in rows]
    together = multiprocessing.get_context("fork").Barrier(2, timeout=8)

    def inspect(cli, text):
        refs = index(text)
        root = host / refs["root"]
        paths = [report_paths(root, entry) for entry in report_entries(refs, root)]

        def observe():
            assert [b"".join(p.read_bytes() for p in ps) for ps in paths] == originals

        observe()
        (tmp_path / cli).write_text(str(root.resolve()))
        together.wait()
        if cli == "codex":
            paths[0][0].unlink()
        together.wait()
        if cli == "claude":
            observe()
        return body

    provider_transport(monkeypatch, inspect)
    assert "delivery" in preview()
    batch = execute_batch()
    assert not batch.ok
    assert (tmp_path / "codex").read_text() != (tmp_path / "claude").read_text()
    assert [r["verdict"]["status"] for r in gate_runs(state)[2:]] == ["error", "pass"]
    assert gate_runs(state)[-1]["reviewer_slot"] == SECONDARY


@pytest.mark.parametrize("change", ["unchanged", "edited", "inaccessible"])
def test_ac8_crash_after_response_cannot_recover_unverified_attempt(
    tmp_path, monkeypatch, change
):
    """A dead worker leaves no normal return, capture, or error publication."""
    import multiprocessing

    from heddle.gate import runner

    host, state, rows, body = rerun(tmp_path, monkeypatch)
    original = runner.GateRunner._execute
    marker = tmp_path / "interrupted"

    def crash(self, paths, *args, **kwargs):
        original(self, paths, *args, **kwargs)
        directory = host / index(paths.prompt.read_text())["root"]
        assert (
            directory.resolve().is_relative_to(paths.temp_dir)
            and directory.resolve() != paths.temp_dir
        )
        assert b"Unverified receipt" in paths.raw_out.read_bytes()
        if change != "inaccessible":
            shutil.rmtree(directory)
        marker.write_text(str(paths.raw_out))
        os._exit(73)

    launch = preview()
    assert "delivery" in launch
    with monkeypatch.context() as faults:
        provider_transport(faults, dict(body, extra_note="Unverified receipt"))
        faults.setattr(runner.GateRunner, "_execute", crash)
        child = multiprocessing.get_context("fork").Process(
            target=run_slot, args=(ROLE, PRIMARY)
        )
        child.start()
        child.join(timeout=10)
        if child.is_alive():
            child.kill()
            child.join()
        assert child.exitcode == 73
    raw = Path(marker.read_text())
    before = raw.read_bytes()
    assert gate_runs(state) == rows
    assert not list(raw.parent.glob("*.capture.json"))
    if change == "edited":
        with (state.parent / "plan.md").open("a") as out:
            out.write("\nRequire two witnesses for each receipt.\n")
        assert preview()["run_identity"] != launch["run_identity"]
    calls = provider_transport(monkeypatch, body)
    with monkeypatch.context() as faults:
        if change == "inaccessible":
            from heddle.gate.io import REPORTS_DIR

            deny_private_access(faults, raw.parent / REPORTS_DIR)
        recovery = run_slot(ROLE, PRIMARY)
    assert not recovery.ok and not calls
    if change == "inaccessible":
        assert "unreadable private directory" in json.dumps(recovery.to_envelope())
    description = json.dumps(recovery.to_envelope())
    assert raw.parent.name in description and "retry" in description.lower()
    assert raw.read_bytes() == before
    from heddle.kernel.review_assignments import retained_responses
    from heddle.kernel.state import read_state_file
    from tests.operational_model_helpers import read

    (interrupted,) = gate_runs(state)[2:]
    assert interrupted["verdict"]["status"] == "error"
    assert interrupted["input_hash"] == launch["run_identity"]
    failed_id = interrupted["run_id"]
    attempt = read(state)["review_assignments"]["attempts"][-1]
    assert attempt["attempt_id"] == failed_id
    assert attempt["source"] is None and attempt["interpretation"] is None
    assert attempt["outcome"]["kind"] == "engine-failure"
    assert all(a["role"] not in ("capture", "canonical") for a in attempt["artifacts"])
    assert any(
        state.parent / a["path"] == raw
        and a["sha256"] == hashlib.sha256(before).hexdigest()
        for a in attempt["artifacts"]
    )
    assert failed_id not in {
        r.run_id for r in retained_responses(read_state_file(state))
    }
    # There is no capture identity to submit. A distinct retry that
    # completes its verification must expose a real interpretation route.
    observed = []
    calls = provider_transport(
        monkeypatch,
        observe_entries(observed, dict(body, extra_note="New verified attempt")),
    )

    retry = run_slot(ROLE, PRIMARY)
    assert retry.ok and not retry.data["accepted"] and len(calls) == 1
    assert retry.data["run_id"] != failed_id
    (verified,) = retained_responses(read_state_file(state))
    assert (
        verified.run_id == retry.data["run_id"]
        and verified.artifact_sha256 == retry.data["capture_sha256"]
    )
    accepted = execute(
        ops.InterpretReview(
            feature=V7_FEATURE, payload=interpretation(retry.data, body)
        )
    )
    assert accepted.ok and len(calls) == 1
    assert (
        gate_runs(state)[-1]["run_id"] == verified.run_id
        and read(state)["review_assignments"]["attempts"][-2] == attempt
    )
    assert raw.read_bytes() == before
    assert "Unverified receipt" not in calls[0][1]
    assert [r["run_id"] for r in observed[0]] == [r["run_id"] for r in rows]


@pytest.mark.parametrize("cli", ["codex", "antigravity", "claude"])
@pytest.mark.parametrize("shown", ["full", "path", "size", "truncated"])
def test_ac9_survivor_workspace_credit_requires_affirmative_evidence(
    tmp_path, monkeypatch, cli, shown
):
    """Survivor. Verify the retained evidence with the same claim on every lane.

    Admission validates well-formed reviewer claims. The lead assessing the
    claim has the retained tool results. The only automated path credit in
    production is for registered Antigravity chunks, tested separately.
    """
    from heddle.gate.retained import serialize_capture
    from heddle.gate.types import GateUsableReviewCapture
    from tests.gate.test_review_report_references import read_event

    role = "behavior-review"
    ctx = context(tmp_path, (), [], targets=(), role=role, number=1)
    workspace = tmp_path / "receipt.txt"
    contents = "".join(f"Receipt {n}\n" for n in range(1, 901))
    workspace.write_text(contents)
    # The truncated result includes the last row, which alone
    # cannot prove the rest of the file reached the reviewer.
    output = {
        "full": contents,
        "path": str(workspace),
        "size": str(workspace.stat().st_size),
        "truncated": contents[:200] + contents[-200:],
    }[shown]
    command = f"wc -c {workspace}" if shown == "size" else None

    def events(lane, text, stream):
        return read_event(lane, stream, workspace, command=command, output=output)

    candidate = review_content(role)
    row = candidate["details"]["ac_coverage"][0]
    row["tests"] = ["receipt.txt"]
    row["evidence"] = dict(
        kind="trace",
        references=["receipt.txt"],
        explanation="Checked every receipt, lines 1 through 900.",
    )
    calls = providers(
        monkeypatch,
        tmp_path,
        lambda *_: dict(candidate, extra_note="Keep original trace"),
        event=events,
    )
    outcome = run(ctx, prepare(ctx, cli))
    assert len(calls) == 1 and isinstance(outcome, GateUsableReviewCapture), outcome
    # Read only retained events after the workspace file is gone. Neither
    # the fixture's reply nor its tool-output variable is the evidence.
    workspace.unlink()
    frozen = decode_capture(serialize_capture(outcome.capture))
    claim = interpret_capture(frozen, candidate).content.details.ac_coverage[0]
    assert claim.coverage == "full" and claim.evidence.kind == "trace"
    returned = retained_receipt_output(cli, frozen.raw_stream)
    assert returned == output

    # Lead assessment of the twelve synthetic traces. Bind each ruling to
    # the exact returned evidence. Only the temporary path prefix varies.
    normalized = workspace.name if returned == str(workspace) else returned
    digest = hashlib.sha256(normalized.encode()).hexdigest()
    assessment = {
        "ae5f20ac7e8a036f3042c1fdef5897e8bc8bdb5e31afd357584669ea77955d19": "credit",
        "665649bdb80aab9c2be25d82c9bdde26344ca489249fe6fa0dbde14ed7061582": "path only",
        "6f38c72ad9c5e1e250b8f01f8db02c5a238a1da470f1e52a09d97b52cd0e6ae9": "size only",
        "3e87529f900c36f353aee41d31f2e279b1c4bf4d51611fedf74885aee4aee6ef": "partial",
    }[digest]
    assert (
        assessment
        == {
            "full": "credit",
            "path": "path only",
            "size": "size only",
            "truncated": "partial",
        }[shown]
    )
    assert (assessment == "credit") == (returned == contents)


def retained_receipt_output(cli, raw):
    """The isolated trace has a single workspace tool. Never use model prose."""
    events = [json.loads(line) for line in raw.splitlines()]
    if cli == "codex":
        (item,) = [
            e["item"]
            for e in events
            if e.get("type") == "item.completed"
            and e["item"]["type"] == "command_execution"
        ]
        assert item["exit_code"] == 0 and item["status"] == "completed"
        return item["aggregated_output"]
    if cli == "claude":
        (tool,) = [
            b
            for e in events
            if e.get("type") == "user"
            for b in e["message"]["content"]
            if b["type"] == "tool_result"
        ]
        assert not tool.get("is_error")
        return tool["content"]
    (step,) = [
        e["step_update"]
        for e in events
        if e.get("event") == "step_update"
        and e["step_update"].get("state") == "DONE"
        and e["step_update"].get("tool_name") in ("read_file", "run_command")
    ]
    assert "error" not in step["tool_info"]
    return step["tool_info"]["output"]


@pytest.mark.parametrize(
    ("cli", "route"),
    [
        ("claude", "stdin"),
        ("codex", "indexed"),
        ("antigravity", "inline"),
        ("antigravity", "chunked"),
    ],
)
def test_ac8_preview_and_launch_transport_agree(tmp_path, monkeypatch, cli, route):
    from tests.gate.test_review_report_references import read_event
    from tests.live.test_compact_review_inputs_e2e import REVIEWERS, prepare_lookup

    host, state, expected, control = prepare_lookup(tmp_path, monkeypatch, cli)
    rows = gate_runs(state)
    if route in {"indexed", "chunked"}:
        template = host / ".heddle/overrides/plan-review.prompt.md"
        template.parent.mkdir(parents=True, exist_ok=True)
        template.write_text(
            "Read the transfer examples.\n" * 40000
            if route == "indexed"
            else "Check examples \u200b again."
        )
    config = REVIEWERS[cli]
    before = execute(ops.ShowPrompt(ROLE, feature=V7_FEATURE, **config))
    assert before.ok, before.to_envelope()
    shown = before.data
    assert "delivery" in shown, "FAIL AC-8: show-prompt has no delivery totals"
    sizes = shown["delivery"]
    workspace = host / "receipt-journal.txt"
    workspace.write_text("transfer complete\n" * 900)
    observed = []

    delivered = []

    def inspect(lane, text, stream):
        if lane == "codex":
            binding = json.loads(text.splitlines()[1])
            raw = Path(binding["input_file"]).read_bytes()
            assert (
                len(raw) == binding["bytes"]
                and hashlib.sha256(raw).hexdigest() == binding["sha256"]
            )
            delivered.append(raw.decode())
        else:
            delivered.append(text)
        return read_event(lane, stream, workspace, output=workspace.read_text())

    body = answer([(r, "@coverage") for r in expected])
    calls = providers(
        monkeypatch, host, lambda *_: body, event=inspect, routes=observed
    )
    launched = execute(ops.RunGate(ROLE, feature=V7_FEATURE, **config))
    assert launched.ok and launched.data["accepted"], launched.to_envelope()
    event = gate_runs(state)[-1]
    result = json.loads((state.parent / event["artifact"]).read_bytes())
    assert result["invocation"]["input_hash"] == shown["run_identity"]
    ((lane, text, command),) = calls
    assert lane == cli
    if cli == "codex":
        info = json.loads(text.splitlines()[1])
        assert info["bytes"] > 1048576
        observed.append("indexed")
        assert sizes["required_bytes"] == info["bytes"]
        assert info["input_file"] not in json.dumps(shown)
    else:
        if cli == "claude":
            observed.append("stdin")
    (capture,) = delivered
    assert index(capture)["root"] not in json.dumps(shown)
    assert control in capture and sizes["required_bytes"] == len(capture.encode())
    system = (
        command[command.index("--append-system-prompt") + 1] if cli == "claude" else ""
    )
    assert sizes["system_bytes"] == len(system.encode())
    assert [sizes["route"]] == observed == [route]
    assert sizes["optional_bytes"] == sum(
        (state.parent / r["artifact"]).stat().st_size for r in rows
    )
    assert all(c not in json.dumps(shown) for codes in expected.values() for c in codes)


def test_live_effective_profile_before_dispatch(tmp_path, monkeypatch):
    for cli in ("claude", "codex", "antigravity"):
        with monkeypatch.context() as patch:
            _synthetic_dispatch(tmp_path / cli, patch, cli)


def _synthetic_dispatch(tmp_path, monkeypatch, cli):
    """Use actual adapter argv and env with synthetic accounts and monitors."""
    import hashlib
    import os
    from types import SimpleNamespace

    import pytest

    from heddle.contracts import operations as ops
    from heddle.gate.runners import antigravity, claude, codex
    from heddle.io import process
    from heddle.runtime.application import execute
    from tests.gate.test_compact_review_ledger import ROLE
    from tests.gate.test_review_report_references import providers
    from tests.live import test_compact_review_inputs_e2e as live
    from tests.operational_model_helpers import read, write
    from tests.tiering_helpers import entry
    from tests.tiering_review_helpers import V7_FEATURE, current_host, review_content

    tmp_path.mkdir()
    selection = live.REVIEWERS[cli]
    host, _ = current_host(
        tmp_path,
        monkeypatch,
        stage=ROLE,
        overrides={ROLE: entry(ROLE, primary=selection)},
    )
    config = read(host / ".heddle.yaml")
    config["agents"]["antigravity"] = True
    write(host / ".heddle.yaml", config)
    home = tmp_path / "home"
    account = home / live.CREDENTIAL[cli]
    account.parent.mkdir(parents=True)
    account.write_bytes(b"synthetic")
    account.chmod(0o600)
    exe = home / ".local/bin" / live.BIN[cli]
    exe.parent.mkdir(parents=True)
    exe.write_text(
        f"#!/bin/sh\n[ \"$1\" = --version ] || exit 1\necho '{live.VERSIONS[cli]}'\n"
    )
    exe.chmod(0o700)
    monkeypatch.setattr(
        live,
        "pwd",
        SimpleNamespace(getpwuid=lambda _: SimpleNamespace(pw_dir=str(home))),
    )
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("PATH", str(exe.parent), prepend=os.pathsep)
    for key in live.OVERRIDES:
        monkeypatch.delenv(key, raising=False)
    profile = live.check_profile(cli, os.environ)
    assert profile["executable_sha256"] == hashlib.sha256(exe.read_bytes()).hexdigest()
    calls = providers(monkeypatch, host, lambda *_: review_content(ROLE))
    adapter = {"claude": claude, "codex": codex, "antigravity": antigravity}[cli]
    monkeypatch.setattr(process, "run_monitored", adapter.run_monitored)
    monkeypatch.setattr(live, "destination", lambda _: tmp_path)
    monkeypatch.setattr(live, "report_entries", lambda _: [])
    record = {}
    live.guard(
        monkeypatch,
        cli,
        "implement-exit",
        tmp_path,
        "synthetic",
        live.time.monotonic() + 900,
        {},
        ROLE,
        record=record,
        profile=profile,
    )
    guarded = adapter.run_monitored

    def dispatch(cmd, raw_out, cfg, **kwargs):
        monkeypatch.setattr(
            live, "observe_files", lambda _: (raw_out.parent / "reports", {}, {})
        )
        env = dict(kwargs.get("env") or os.environ)
        override = {
            "claude": "ANTHROPIC_BASE_URL",
            "codex": "CODEX_HOME",
            "antigravity": "ANTIGRAVITY_HOME",
        }[cli]
        with pytest.raises(AssertionError, match="profile override"):
            guarded(cmd, raw_out, cfg, **{**kwargs, "env": {**env, override: "/other"}})
        if cli == "claude":
            at = cmd.index("claude")
            for assignment in (
                "CLAUDE_CONFIG_DIR=/temporary/other",
                "ANTHROPIC_BASE_URL=/other",
                "CLAUDE_CODE_EFFORT_LEVEL=low",
            ):
                with pytest.raises(AssertionError):
                    guarded([*cmd[:at], assignment, *cmd[at:]], raw_out, cfg, **kwargs)
        extra = {
            "claude": ["--settings", "/other"],
            "codex": ["-c", 'model_reasoning_effort="low"'],
            "antigravity": ["--effort", "low"],
        }[cli]
        with pytest.raises(AssertionError):
            guarded(cmd + extra, raw_out, cfg, **kwargs)
        assert not calls and not record and not list(tmp_path.glob("*.attempt"))
        return guarded(cmd, raw_out, cfg, **kwargs)

    monkeypatch.setattr(adapter, "run_monitored", dispatch)
    result = execute(ops.RunGate(ROLE, feature=V7_FEATURE, **selection))
    assert result.ok and result.data["accepted"], result.to_envelope()
    assert len(calls) == record["launches"] == 1


def test_live_retrieval_requires_evidence_and_respects_scope(tmp_path):
    import hashlib
    import json

    import pytest

    from tests.live import test_compact_review_inputs_e2e as live

    root = tmp_path / "plans/demo/reviews/run.tmp.1/reports"
    locator = root / "index.json"
    piece = root / "piece-1"
    files = {locator: "source", piece: "source"}
    expected = {"source": ["abcdef1234567890"]}
    code = expected["source"][0]
    control = "1122334455667788"
    peer = "plans/demo/reviews/other.review.json"
    rows = [
        dict(
            source=dict(run_id="source", finding_id="@coverage"),
            reason=f"{code} {control}",
            evidence=dict(explanation="Read piece-1", references=[locator.name]),
        )
    ]
    entries = [
        dict(run_id="source", locator=locator.name),
        dict(run_id="peer", locator="other.json"),
    ]
    report = dict(
        expected=expected,
        control=control,
        actual=live.receipt_evidence(rows),
        citations=live.report_citations(rows, entries),
    )

    def observe(cli, *, output=code, ok=True, command=None, path=piece, pending=False):
        if cli == "claude":
            block = dict(
                type="tool_use",
                id="call",
                name="Bash" if command else "Read",
                input={"command": command} if command else {"file_path": str(path)},
            )
            result = dict(
                type="tool_result", tool_use_id="call", content=output, is_error=not ok
            )
            records = [dict(type="assistant", message={"content": [block]})]
            if not pending:
                records.append(dict(type="user", message={"content": [result]}))
        elif cli == "codex":
            item = dict(
                type="command_execution",
                command=command or f"cat {path}",
                exit_code=0 if ok else 1,
                aggregated_output=output,
            )
            records = [
                dict(type="item.started" if pending else "item.completed", item=item)
            ]
        else:
            tool = dict(
                parameters={"CommandLine": command} if command else {"Path": str(path)},
                output=output,
            )
            step = dict(
                step_index=1,
                state="ACTIVE" if pending else "DONE" if ok else "ERROR",
                tool_name="run_command" if command else "read_file",
                tool_info=tool,
            )
            records = [dict(event="step_update", step_update=step)]
        raw = "\n".join(map(json.dumps, records)).encode()
        return dict(
            intact=True,
            **live.access_trace(
                cli,
                raw,
                root,
                files,
                tmp_path,
                expected,
                locators={locator},
                piece_digests={
                    key: hashlib.sha256(body.encode()).digest() for key in files
                },
            ),
        )

    # A Codex command event may omit the working directory. Only an exact
    # match to a uniquely named private piece can then establish the read.
    body = f"receipt {code}\n"
    bare = "/usr/bin/zsh -lc 'cat piece-1'"
    complete = observe("codex", command=bare, output=body)
    assert complete["accessed"] == ["source"]
    live.check_retrieval(dict(report, dispatch=complete))
    for failure in (
        observe("codex", command=bare, output=body, ok=False),
        observe("codex", command=bare, output=body, pending=True),
        observe("codex", command=bare, output=code),
        observe("codex", command=bare, output=body + "extra"),
        observe("codex", command="cat index.json", output=body),
        observe("codex", command="cat ../foreign/piece-1", output=body),
        observe("codex", command="cat piece-*", output=body),
        observe("codex", command="cat unrelated", output=body),
        observe("codex", command=f"echo {code}", output=body),
    ):
        assert not failure["accessed"]
    duplicate = root / "elsewhere" / piece.name
    files[duplicate] = "peer"
    assert not observe("codex", command=bare, output=body)["accessed"]
    del files[duplicate]

    for cli in ("claude", "codex", "antigravity"):
        success = observe(cli)
        assert success["accessed"] == ["source"] and code not in json.dumps(success)
        live.check_retrieval(dict(report, dispatch=success))
        for failure in (
            observe(cli, ok=False),
            observe(cli, pending=True),
            observe(cli, command=f"wc -c {piece}", output=f"2048 {piece}"),
        ):
            assert not failure["accessed"] and not failure["summary_only"]
            with pytest.raises(AssertionError):
                live.check_retrieval(dict(report, dispatch=failure))
        assert (
            observe(cli, command="rg --files plans", output=peer)["access_violations"]
            == 1
        )
        assert observe(cli, path=tmp_path / peer, ok=False)["access_violations"] == 1
    assert observe(
        "codex", command=f"bash -lc 'cd {root.relative_to(tmp_path)} && cat piece-*'"
    )["accessed"] == ["source"]
    assert observe("codex", command=f"python3 recover.py {locator}")["accessed"] == [
        "source"
    ]
    assert not observe("antigravity", path=locator, output="File read")["summary_only"]
    summary = observe("antigravity", output="File read (2048 bytes)")
    assert not summary["accessed"] and summary["summary_only"] == ["source"]
    report["dispatch"] = summary
    live.check_retrieval(report)
    with pytest.raises(AssertionError):
        live.check_retrieval(dict(report, actual={"source": [control]}))
    for references in ([], ["other.json"]):
        rows[0]["evidence"]["references"] = references
        with pytest.raises(AssertionError):
            live.check_retrieval(
                dict(report, citations=live.report_citations(rows, entries))
            )


def test_interrupted_call_keeps_original_failure_and_redacted_evidence(tmp_path):
    import json

    import pytest

    from tests.runtime.test_compact_review_inputs_installed import (
        write_installed_report,
    )

    (tmp_path / "damage-antigravity.call").write_bytes(b'{"text":"private partial')
    (tmp_path / "peer-antigravity.call").touch()
    recovered = {"source": "a" * 64}
    (tmp_path / "retrieve-antigravity.call").write_text(
        json.dumps(
            dict(text="private input", recovered=recovered, route="inline", touched=2)
        )
    )
    target = tmp_path / "report.json"
    report = dict(
        cli="antigravity", outcome="failed", attempts=[{"run_id": "original"}]
    )
    with pytest.raises(RuntimeError, match="first failure"):
        try:
            raise RuntimeError("first failure")
        finally:
            write_installed_report(tmp_path, target, report)
    assert "private" not in target.read_text()
    saved = json.loads(target.read_bytes())
    assert saved["outcome"] == "failed" and saved["attempts"] == [
        {"run_id": "original"}
    ]
    assert saved["actual"] == recovered
    assert {e["call"]: e["decode"] for e in saved["events"]} == {
        "damage-antigravity.call": "malformed",
        "peer-antigravity.call": "empty",
        "retrieve-antigravity.call": "complete",
    }
    assert saved["events"][-1]["reads"] == 2


def test_unfinished_codex_peer_command_denies_otherwise_valid_retrieval(tmp_path):
    import json

    import pytest

    from tests.live.test_compact_review_inputs_e2e import access_trace, check_retrieval

    root = tmp_path / "plans/demo/reviews/run.tmp.1/reports"
    piece = root / "piece"
    code, control = "0123456789abcdef", "fedcba9876543210"
    report = dict(
        expected={"A": [code]},
        actual={"A": [code, control]},
        citations={"A": ["A"]},
        control=control,
    )

    def trace(*events):
        raw = "\n".join(map(json.dumps, events)).encode()
        return dict(
            intact=True,
            **access_trace(
                "codex", raw, root, {piece: "A"}, tmp_path, report["expected"]
            ),
        )

    request = dict(type="command_execution", command=f"cat {piece}")
    response = dict(exit_code=0, status="completed", aggregated_output=code)
    start = dict(type="item.started", item=dict(request, id="read"))
    done = dict(
        type="item.completed", item=dict(response, type="command_execution", id="read")
    )
    peer = dict(
        type="item.started",
        item=dict(
            type="command_execution",
            id="peer",
            command="cat plans/demo/reviews/peer.json",
        ),
    )
    paired = trace(start, done)
    assert len(paired["events"]) == 1
    check_retrieval(dict(report, dispatch=paired))
    standalone = trace(dict(type="item.completed", item={**request, **response}))
    check_retrieval(dict(report, dispatch=standalone))
    unfinished = trace(dict(type="item.started", item={**request, **response}))
    assert unfinished["events"][0]["named"] == ["A"] and not unfinished["accessed"]
    mixed = trace(start, peer, done)
    assert mixed["accessed"] == ["A"] and mixed["access_violations"] == 1
    assert len(mixed["events"]) == 2
    with pytest.raises(AssertionError):
        check_retrieval(dict(report, dispatch=mixed))


def test_ac2_recheck_coverage_when_plan_changes_after_round_open(tmp_path, monkeypatch):
    """The assignment's earlier snapshot cannot hide a subsequently stale duty."""
    from tests.gate.test_compact_review_ledger import ledger_data
    from tests.tiering_helpers import ASTRA, entry
    from tests.tiering_review_helpers import current_host, open_round

    _, path = current_host(
        tmp_path, monkeypatch, stage=ROLE, overrides={ROLE: entry(ROLE)}
    )
    body = review_content(ROLE)
    mapping = body["details"]["ac_mapping"][0]
    mapping["evidence"]["explanation"] = "Replay obeys the reservation journal."
    calls = provider_transport(monkeypatch, body)
    first = execute(ops.RunGate(ROLE, feature=V7_FEATURE, **ASTRA))
    assert first.ok and first.data["accepted"], first.to_envelope()
    run = first.data["run_id"]
    assert dispose(path, [disposition(run, "@coverage")]).ok
    assert open_round(path, role=ROLE).ok
    assert review_status(path, role=ROLE)["open_refs"] == []
    with (path.parent / "plan.md").open("a") as out:
        out.write("\nChange replay to issue two receipts.\n")
    assert review_status(path, role=ROLE)["open_refs"] == [[run, "@coverage"]]
    shown = execute(ops.ShowPrompt(ROLE, feature=V7_FEATURE, **ASTRA))
    assert shown.ok, shown.to_envelope()
    body.clear()
    body.update(answer([(run, "@coverage")]))
    result = execute(ops.RunGate(ROLE, feature=V7_FEATURE, **ASTRA))
    assert result.ok and result.data["accepted"], result.to_envelope()
    assert len(calls) == 2
    assert shown.data["run_identity"] == gate_runs(path)[-1]["input_hash"]
    history = ledger_data(calls[-1][1])
    assert history["before_open"] == []
    assert history["required_prior_references"] == [[run, "@coverage"]]
    (only,) = history["reports"]
    assert only["run_id"] == run and only["coverage"]["ac_mapping"] == [mapping]


@pytest.mark.parametrize("fault", ["cleanup", "pointer"])
def test_ac7_cleanup_preserves_returned_access_violation(tmp_path, monkeypatch, fault):
    from heddle.gate import runner
    from tests.gate.test_review_report_references import read_event
    from tests.operational_model_helpers import read

    host, state, rows, body = rerun(tmp_path, monkeypatch)
    forbidden = state.parent / rows[0]["artifact"]

    def prior(cli, text, stream):
        return read_event(cli, stream, forbidden)

    def blocked(directory):
        raise PermissionError("private collection cleanup denied")

    calls = providers(monkeypatch, host, lambda *_: body, event=prior)
    if fault == "cleanup":
        monkeypatch.setattr(runner, "discard_optional_reports", blocked)
    else:
        from heddle.gate.runners import codex

        template = host / ".heddle/overrides/plan-review.prompt.md"
        template.parent.mkdir(parents=True, exist_ok=True)
        template.write_text("Read the transfer examples.\n" * 40000)
        monitor = codex.run_monitored

        def damaged(command, raw_out, cfg, *, stdin_source, before_spawn, **kwargs):
            before_spawn()
            result = monitor(command, raw_out, cfg, stdin_source=stdin_source, **kwargs)
            assert str(forbidden) in raw_out.read_text()
            raw = stdin_source.read_bytes()
            name = Path(json.loads(raw.splitlines()[1])["input_file"]).name.encode()
            assert raw.count(name) == 1
            stdin_source.write_bytes(raw.replace(name, b"absent.md"))
            return result

        monkeypatch.setattr(codex, "run_monitored", damaged)
    result = run_slot(ROLE, PRIMARY)
    assert not result.ok and int(result.exit_code) == 3 and len(calls) == 1
    attempt = read(state)["review_assignments"]["attempts"][-1]
    assert attempt["outcome"]["kind"] == "engine-failure"
    assert attempt["source"] is None and attempt["interpretation"] is None
    (log,) = [
        state.parent / a["path"] for a in attempt["artifacts"] if a["role"] == "log"
    ]
    for info in (
        json.dumps(result.to_envelope()),
        json.dumps(attempt["outcome"]),
        log.read_text(),
    ):
        assert "out-of-scope-access" in info
        if fault == "cleanup":
            assert "private collection cleanup denied" in info
        else:
            assert "launch" in info.lower() and "pointer" in info.lower()
    if fault == "pointer":
        assert "ReviewScope:" in log.read_text()
        assert attempt["outcome"]["reason"].startswith("out-of-scope-access")
        assert "investigate" in attempt["outcome"]["detail"].lower()


def test_ac8_preview_excludes_private_paths_in_accepted_references(
    tmp_path, monkeypatch
):
    from tests.structured_review_helpers import evidence, finding

    _, _, _, body = rerun(tmp_path, monkeypatch)

    def respond(cli, text):
        refs = index(text)
        name = str(Path(refs["root"]) / report_entries(refs)[0]["locator"])
        response = review_content(
            ROLE, findings=[finding(name, classification="implement")]
        )
        response["prior_dispositions"] = body["prior_dispositions"]
        response["regressions"] = [dict(finding_id=name, evidence=evidence())]
        return response

    calls = provider_transport(monkeypatch, respond)
    recorded = run_slot(ROLE, PRIMARY)
    assert recorded.ok and recorded.data["accepted"]
    root = index(calls[0][1])["root"]
    shown = execute(
        ops.ShowPrompt(ROLE, feature=V7_FEATURE, **SLOT_REVIEWERS[ROLE][PRIMARY])
    )
    assert shown.ok and shown.data["delivery"]["optional_bytes"] > 0
    assert root not in json.dumps(shown.to_envelope())
    closure = shown.data["review_closure"]
    assignment = next(row for row in closure["assignments"] if row["role"] == ROLE)
    assert closure["open_ref_count"] >= assignment["open_ref_count"] > 0
    assert not assignment["closed"]


@pytest.mark.parametrize("command", ["show-prompt", "run-gate", "run-gates"])
def test_earlier_reports_decode_once_before_dispatch(tmp_path, monkeypatch, command):
    """Count only the two canonical inputs, stopping before publication."""
    from collections import Counter

    from heddle.gate import entry, results, retained
    from heddle.runtime import gate_run

    _, state, rows, body = rerun(tmp_path, monkeypatch)
    originals = {
        (state.parent / row["artifact"]).read_bytes(): row["run_id"] for row in rows
    }
    assert len(originals) == len(rows) == 2
    counts = Counter()
    decode = entry.decode_review_result

    def observe(raw):
        if raw in originals:
            counts[originals[raw]] += 1
        return decode(raw)

    for module in (entry, results, retained):
        monkeypatch.setattr(module, "decode_review_result", observe)

    snapshots = []
    workers = gate_run._execute_batch_workers

    def before_fork(*args, **kwargs):
        snapshots.append(dict(counts))
        return workers(*args, **kwargs)

    monkeypatch.setattr(gate_run, "_execute_batch_workers", before_fork)
    launches = tmp_path / "launches"

    def respond(cli, text):
        # The workers inherit the pre-fork counts. Save each worker's own
        # snapshot before returning a response can trigger publication.
        with launches.open("a") as out:
            out.write(json.dumps([cli, counts]) + "\n")
        return body

    provider_transport(monkeypatch, respond)
    if command == "show-prompt":
        assert preview()["delivery"]["optional_bytes"] == sum(map(len, originals))
        assert not launches.exists()
        snapshots.append(dict(counts))
    else:
        batch = command == "run-gates"
        outcome = execute_batch() if batch else run_slot(ROLE, PRIMARY)
        assert outcome.ok, outcome.to_envelope()
        calls = [json.loads(line) for line in launches.read_text().splitlines()]
        assert sorted(cli for cli, _ in calls) == (
            ["claude", "codex"] if batch else ["codex"]
        )
        assert len(snapshots) == int(batch)
        snapshots.extend(observed for _, observed in calls)
    expected = {row["run_id"]: 1 for row in rows}
    assert snapshots == [expected] * len(snapshots)


def test_ac7_previous_preview_cannot_mask_changed_report(tmp_path, monkeypatch):
    _, state, rows, body = rerun(tmp_path, monkeypatch)
    marker = tmp_path / "launched"

    def respond(cli, text):
        marker.touch()
        return body

    provider_transport(monkeypatch, respond)
    preview()
    path = state.parent / rows[1]["artifact"]
    # Equivalent JSON, different bytes. The event and revision are unchanged.
    path.write_bytes(path.read_bytes() + b" ")
    selection = SLOT_REVIEWERS[ROLE][PRIMARY]
    for operation in (
        ops.ShowPrompt(ROLE, feature=V7_FEATURE, **selection),
        ops.RunGate(ROLE, feature=V7_FEATURE, **selection),
        ops.RunGates(feature=V7_FEATURE),
    ):
        result = execute(operation)
        assert not result.ok and not marker.exists()
        detail = json.dumps(result.to_envelope())
        assert rows[1]["run_id"] in detail or path.name in detail
    assert gate_runs(state) == rows


@pytest.mark.parametrize("change", ["model", "cli"])
def test_ac8_recover_interruption_before_changing_reviewers(
    tmp_path, monkeypatch, change
):
    """A readable physical attempt cannot move to another reviewer."""
    import multiprocessing

    from heddle.gate import runner
    from tests.concurrent_review_helpers import trace_gate_locks
    from tests.operational_model_helpers import read
    from tests.tiering_helpers import OPUS, SOL, entry, wire_policy
    from tests.tiering_review_helpers import amend, current_host, open_round

    role = "spec-review"
    host, state = current_host(tmp_path, monkeypatch, overrides={role: entry(role)})
    body = review_content(role)
    locks = trace_gate_locks(monkeypatch)
    calls = provider_transport(monkeypatch, body)
    first = run_slot(role, PRIMARY)
    assert first.ok and first.data["accepted"] and len(calls) == 1
    run_id = first.data["run_id"]
    assert dispose(state, [disposition(run_id, "@coverage")]).ok
    assert open_round(state).ok
    # A worker may hold this lock before its marker becomes visible.
    from heddle.gate.io import gate_lock

    selection = entry(role, primary=SOL if change == "model" else OPUS)
    before_launch = state.read_bytes()
    with gate_lock(locks[0][1]):
        active = amend(state, selection, revision=2)
    assert not active.ok and state.read_bytes() == before_launch
    assert "retry" in json.dumps(active.to_envelope()).lower()
    body["prior_dispositions"] = answer([(run_id, "@coverage")])["prior_dispositions"]
    original = runner.GateRunner._execute
    mark = tmp_path / "response"

    def crash(self, paths, *args, **kwargs):
        original(self, paths, *args, **kwargs)
        directory = host / index(paths.prompt.read_text())["root"]
        assert directory.resolve().is_relative_to(paths.temp_dir)
        shutil.rmtree(directory)
        mark.write_text(str(paths.raw_out))
        os._exit(73)

    with monkeypatch.context() as faults:
        provider_transport(
            faults, dict(body, extra_note="Original interrupted receipt")
        )
        faults.setattr(runner.GateRunner, "_execute", crash)
        child = multiprocessing.get_context("fork").Process(
            target=run_slot, args=(role, PRIMARY)
        )
        child.start()
        child.join(timeout=10)
        if child.is_alive():
            child.kill()
            child.join()
        assert child.exitcode == 73
    raw = Path(mark.read_text())
    preserved = raw.read_bytes()
    assert b"Original interrupted receipt" in preserved
    before = state.read_bytes()
    calls = provider_transport(monkeypatch, body)
    proposal = wire_policy(revision=2, overrides={role: selection})
    for dry_run in (True, False):
        refusal = execute(
            ops.FeaturePolicy(
                slug=V7_FEATURE,
                payload=proposal,
                expect_revision=read(state)["revision"],
                dry_run=dry_run,
            )
        )
        assert not refusal.ok and state.read_bytes() == before
        why = json.dumps(refusal.to_envelope())
        assert raw.parent.name in why and "retry" in why.lower()
    recovery = run_slot(role, PRIMARY)
    assert not recovery.ok and not calls
    description = json.dumps(recovery.to_envelope())
    assert raw.parent.name in description and "retry" in description.lower()
    attempt = read(state)["review_assignments"]["attempts"][-1]
    assert attempt["outcome"]["kind"] == "engine-failure"
    assert attempt["source"] is None and attempt["interpretation"] is None
    assert any(state.parent / a["path"] == raw for a in attempt["artifacts"])
    # The recorded attempt freezes the original reviewer even after amendment.
    assert amend(state, selection, revision=2).ok
    retry = run_slot(role, PRIMARY)
    assert retry.ok and retry.data["accepted"] and len(calls) == 1
    assert calls[0][0] == "codex" and raw.read_bytes() == preserved
    assert retry.data["run_id"] != attempt["attempt_id"]


@pytest.mark.parametrize("mistake", ["source", "key"])
def test_ac8_preview_keeps_pending_status_without_echoing_private_input(
    tmp_path, monkeypatch, mistake
):
    _, _, _, body = rerun(tmp_path, monkeypatch)
    shown = preview()

    def malformed(cli, text):
        refs = index(text)
        path = str(Path(refs["root"]) / report_entries(refs)[0]["locator"])
        if mistake == "source":
            body["prior_dispositions"][0]["source"]["run_id"] = path
        else:
            body["private observation in response key"] = "extra"
        return body

    calls = provider_transport(monkeypatch, malformed)
    pending = run_slot(ROLE, PRIMARY)
    assert pending.ok and not pending.data["accepted"]
    after = preview()
    assert after["delivery"] == shown["delivery"]
    assert after["run_identity"] == shown["run_identity"]
    assert pending.data["run_id"] in json.dumps(after["review_closure"])
    assert index(calls[0][1])["root"] not in json.dumps(after)
    assert "private observation in response key" not in json.dumps(after)


def test_ac7_non_regular_source_refuses_without_waiting_for_a_writer(
    tmp_path, monkeypatch
):
    import signal

    _, state, rows, body = rerun(tmp_path, monkeypatch)
    path = state.parent / rows[0]["artifact"]
    path.unlink()
    os.mkfifo(path)
    before = state.read_bytes()
    marker = tmp_path / "launched"

    def respond(cli, text):
        marker.touch()
        return body

    def blocked(*_):
        pytest.fail("Preparation blocked while opening the unsupported source")

    provider_transport(monkeypatch, respond)
    previous = signal.signal(signal.SIGALRM, blocked)
    try:
        for attempt in (lambda: run_slot(ROLE, PRIMARY), execute_batch):
            signal.alarm(5)
            refused = attempt()
            signal.alarm(0)
            assert (
                not refused.ok and not marker.exists() and state.read_bytes() == before
            )
            detail = json.dumps(refused.to_envelope())
            assert path.name in detail and "restore" in detail.lower()
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, previous)


@pytest.mark.parametrize("readable", [True, False])
@pytest.mark.parametrize("retained", [False, True])
def test_ac8_recover_verified_response_before_changing_reviewers(
    tmp_path, monkeypatch, retained, readable
):
    from heddle.runtime import gate_run
    from tests.operational_model_helpers import read
    from tests.tiering_helpers import OPUS, entry, wire_policy
    from tests.tiering_review_helpers import current_host, open_round

    role = "spec-review"
    _, state = current_host(tmp_path, monkeypatch, overrides={role: entry(role)})
    body = review_content(role)
    provider_transport(monkeypatch, body)
    first = run_slot(role, PRIMARY)
    origin = first.data["run_id"]
    assert (
        dispose(state, [disposition(origin, "@coverage")]).ok and open_round(state).ok
    )
    body["prior_dispositions"] = answer([(origin, "@coverage")])["prior_dispositions"]
    reply = dict(body, extra_note="Preserve me") if retained else body
    calls = provider_transport(monkeypatch, reply)

    def interrupt(resolved, member, revision):
        assert member.completion.gate_exit == 0
        raise SystemExit(73)

    with monkeypatch.context() as faults:
        faults.setattr(gate_run, "_record_batch_member", interrupt)
        with pytest.raises(SystemExit):
            run_slot(role, PRIMARY)
    assert len(calls) == 1
    before = state.read_bytes()
    proposal = wire_policy(revision=2, overrides={role: entry(role, primary=OPUS)})
    folder = (state.parent / gate_runs(state)[0]["artifact"]).parent
    scandir = os.scandir

    def inaccessible(path):
        if isinstance(path, (Path, str)) and Path(path) == folder:
            raise PermissionError("directory enumeration denied")
        return scandir(path)

    mode = folder.stat().st_mode & 0o777
    try:
        with monkeypatch.context() as faults:
            if not readable:
                folder.chmod(0o300)
                # Privileged test users can still enumerate mode 0300.
                if os.access(folder, os.R_OK):
                    faults.setattr(os, "scandir", inaccessible)
                with pytest.raises(PermissionError):
                    list(os.scandir(folder))
            for dry_run in (True, False):
                refusal = execute(
                    ops.FeaturePolicy(
                        slug=V7_FEATURE,
                        payload=proposal,
                        expect_revision=read(state)["revision"],
                        dry_run=dry_run,
                    )
                )
                assert not refusal.ok and state.read_bytes() == before
                detail = json.dumps(refusal.to_envelope()).lower()
                assert "retry" in detail
                if not readable:
                    assert "access" in detail or "permission" in detail
            if not readable:
                refused = run_slot(role, PRIMARY)
                assert (
                    not refused.ok and len(calls) == 1 and state.read_bytes() == before
                )
    finally:
        folder.chmod(mode)

    recovered = run_slot(role, PRIMARY)
    assert (
        recovered.ok and recovered.data["accepted"] is not retained and len(calls) == 1
    )
    if retained:
        accepted = execute(
            ops.InterpretReview(payload=interpretation(recovered.data, body))
        )
        assert accepted.ok and len(calls) == 1
    (recorded,) = gate_runs(state)[1:]
    assert recorded["run_id"] == recovered.data["run_id"]


def test_ac5_ac8_oversized_new_launch_cannot_hide_interrupted_response(
    tmp_path, monkeypatch
):
    from heddle.gate import runner
    from tests.live.test_compact_review_inputs_e2e import REVIEWERS, prepare_lookup

    host, state, expected, _ = prepare_lookup(tmp_path, monkeypatch, "antigravity")
    body = answer([(run, "@coverage") for run in expected])
    calls = providers(
        monkeypatch, host, lambda *_: dict(body, extra_note="Original receipt")
    )
    selection = REVIEWERS["antigravity"]
    op = ops.RunGate(ROLE, feature=V7_FEATURE, **selection)
    shown = execute(ops.ShowPrompt(ROLE, feature=V7_FEATURE, **selection))
    original = runner.GateRunner._execute

    def stop(*args, **kwargs):
        original(*args, **kwargs)
        raise SystemExit(73)

    with monkeypatch.context() as faults:
        faults.setattr(runner.GateRunner, "_execute", stop)
        with pytest.raises(SystemExit):
            execute(op)
    folder = host / index(calls[0][1])["root"]
    raw = folder.parent / "raw.out"
    assert not folder.exists() and b"Original receipt" in raw.read_bytes()
    template = host / ".heddle/overrides/plan-review.prompt.md"
    template.parent.mkdir(parents=True, exist_ok=True)
    template.write_text("Check all obligations.\n" * 12000)
    recovery = execute(op)
    assert not recovery.ok and len(calls) == 1
    detail = json.dumps(recovery.to_envelope())
    assert folder.parent.name in detail and "retry" in detail.lower()
    (failed,) = gate_runs(state)[2:]
    assert failed["input_hash"] == shown.data["run_identity"]
    assert failed["verdict"]["status"] == "error"
    assert b"Original receipt" in raw.read_bytes()
    refusal = execute(op)
    assert not refusal.ok and len(calls) == 1
    assert gate_runs(state)[2:] == [failed]
    reason = json.dumps(refusal.to_envelope()).lower()
    assert "250,000" in reason and any(
        word in reason for word in ("reduce", "shorten", "shrink")
    )


@pytest.mark.parametrize(
    "slot,indexed", [(PRIMARY, False), (SECONDARY, False), (PRIMARY, True)]
)
@pytest.mark.parametrize("after", [False, True])
def test_ac7_staged_manifest_must_bind_the_delivered_locator(
    tmp_path, monkeypatch, slot, indexed, after
):
    from heddle.gate.runners import claude, codex

    host, state, rows, body = rerun(tmp_path, monkeypatch)
    if indexed:
        template = host / ".heddle/overrides/plan-review.prompt.md"
        template.parent.mkdir(parents=True, exist_ok=True)
        template.write_text("Read the transfer examples.\n" * 40000)
    calls = provider_transport(monkeypatch, body)
    adapter = codex if slot == PRIMARY else claude
    monitor = adapter.run_monitored
    damaged = []

    def damage(command, raw_out, cfg, *, stdin_source, before_spawn, **kwargs):
        raw = stdin_source.read_bytes()
        if indexed:
            locator = Path(json.loads(raw.splitlines()[1])["input_file"]).name.encode()
            invalid = b"absent.md"
        else:
            locator = index(raw.decode())["index"].encode()
            invalid = b"X" * len(locator)
        assert (
            raw.count(locator) == 1
            and len(locator) == len(invalid)
            and locator != invalid
        )
        if after:
            before_spawn()
            completed = monitor(
                command, raw_out, cfg, stdin_source=stdin_source, **kwargs
            )
        stdin_source.write_bytes(raw.replace(locator, invalid))
        damaged.append(True)
        if after:
            return completed
        before_spawn()
        return monitor(command, raw_out, cfg, stdin_source=stdin_source, **kwargs)

    monkeypatch.setattr(adapter, "run_monitored", damage)
    result = run_slot(ROLE, slot)
    assert damaged and len(calls) == int(after) and not result.ok
    detail = json.dumps(result.to_envelope()).lower()
    assert "retry" in detail and ("prompt" in detail or "input" in detail)
    (failed,) = gate_runs(state)[len(rows) :]
    assert failed["verdict"]["status"] == "error"
    from tests.operational_model_helpers import read

    attempt = read(state)["review_assignments"]["attempts"][-1]
    assert attempt["source"] is None and attempt["interpretation"] is None


@pytest.mark.parametrize("cli", ["claude", "codex", "antigravity"])
def test_ac5_ac6_long_checkout_preserves_delivery_and_retrieval(
    tmp_path, monkeypatch, cli
):
    from tests.gate.test_review_report_references import report_paths
    from tests.live.test_compact_review_inputs_e2e import REVIEWERS, prepare_lookup

    checkout = tmp_path / ("山" * 60) / ("森" * 60) / ("川" * 60)
    checkout.mkdir(parents=True)
    host, state, expected, _ = prepare_lookup(checkout, monkeypatch, cli)
    selection = REVIEWERS[cli]
    before = execute(ops.ShowPrompt(ROLE, feature=V7_FEATURE, **selection))
    assert before.ok
    shown = before.data
    rows = gate_runs(state)

    def verify(lane, text):
        refs = index(text)
        entries = report_entries(refs, host / refs["root"])
        assert [e["run_id"] for e in entries] == list(expected)
        if not Path(refs["root"]).is_absolute():
            assert "checkout" in refs["root_base"]
        root = host / refs["root"]
        assert root.resolve(strict=True).is_relative_to(
            (state.parent / "reviews").resolve()
        )
        for row, item in zip(rows, entries, strict=True):
            raw = b"".join(p.read_bytes() for p in report_paths(root, item))
            assert raw == (state.parent / row["artifact"]).read_bytes()
        return answer([(run, "@coverage") for run in expected])

    calls = providers(monkeypatch, host, verify)
    result = execute(ops.RunGate(ROLE, feature=V7_FEATURE, **selection))
    assert result.ok and result.data["accepted"], result.to_envelope()
    ((lane, text, _),) = calls
    assert lane == cli and len(text.encode()) == shown["delivery"]["required_bytes"]
    assert gate_runs(state)[-1]["input_hash"] == shown["run_identity"]
