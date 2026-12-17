"""D2. Select retrieval at m2 and both final stages. Admit trial nodes singly.

These calls use only isolated synthetic projects. Qualification starts at m3.
The exact ledger, channel checks and independent delivery evidence govern credit.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict
from pathlib import Path

import pytest

from heddle.contracts import operations as ops
from heddle.runtime.application import execute
from tests import review_session_live_helpers as live
from tests.concurrent_review_helpers import gate_runs
from tests.live.test_compact_review_inputs_e2e import access_trace
from tests.review_session_input_helpers import (
    items,
    manifest,
    private_root,
    ranges,
    report_body,
    report_parts,
)
from tests.tiering_review_helpers import V7_FEATURE

pytestmark = [pytest.mark.live, pytest.mark.e2e]


def _stdin(cli, raw):
    if cli == "antigravity":
        return json.loads(raw)["message"]["content"]
    return raw.decode()


def _receipts(text):
    return re.findall(r"(?<![a-f0-9])[a-f0-9]{16}(?![a-f0-9])", text)


@pytest.mark.parametrize("cli", tuple(live.REVIEWERS))
def test_ac3_ac6_selective_retrieval(tmp_path, monkeypatch, cli):
    """Require the late range and one named report, leaving both decoys closed."""
    with live.attempt(cli, "retrieve", tmp_path) as (report, _, start, token, _):
        host, state, ids, codes = live.lookup_host(tmp_path, monkeypatch, cli)
        selection = dict(feature=V7_FEATURE, **live.REVIEWERS[cli])
        preview = execute(ops.ShowPrompt(live.SCAFFOLD, **selection))
        assert preview.ok, preview.to_envelope()
        report.update(delivery=preview.data["delivery"], origins=ids)
        assert report["delivery"]["required_bytes"] <= 160000
        parents = {}
        needed = {}
        protected = {}
        required = set()
        expected = {}

        def inspect(cmd, raw_out, raw):
            text = _stdin(cli, raw)
            root = private_root(text, host, state.parent)
            assert root.parent == raw_out.parent
            index = manifest(text)["private_inputs"]["index"]
            assert codes[2] in text
            for code in codes[:2] + codes[3:]:
                assert code not in text and code not in (root / index).read_text()
            for p in root.iterdir():
                assert p.is_file() and not p.is_symlink()
                protected[p] = hashlib.sha256(p.read_bytes()).digest()

            class Navigation:
                def __getitem__(self, name):
                    required.add(name)
                    return (root / name).read_bytes()

            selected = Navigation()
            target = f"fixtures/7951-{codes[0]}.txt"
            assert items(selected, index, "untracked_files", name=target) == [target]
            (leaf,) = ranges(selected, index, "untracked_files", name=target)
            entries = items(selected, index, "reports")
            assert [r["run_id"] for r in entries] == ids
            first, other = entries
            assert codes[1].encode() in report_body(selected, first)
            assert codes[4].encode() in report_body(root, other)
            assert not set(report_parts(root, other)) & required
            assert (
                not set(
                    row["path"]
                    for row in ranges(
                        root,
                        index,
                        "untracked_files",
                        name=f"fixtures/0019-{codes[3]}.txt",
                    )
                )
                & required
            )
            expected[leaf["path"]] = [codes[0]]
            for part in report_parts(root, first):
                if codes[1] in (root / part).read_text():
                    expected[part] = [codes[1]]
            parents.update(live.navigation_parents(root, index, required))
            needed.update(
                live.navigation_requirements(
                    parents, {root / name: codes for name, codes in expected.items()}
                )
            )
            assert set(sum(expected.values(), [])) == set(codes[:2])
            if cli == "claude":
                live.check_navigation_window(needed)
            report.update(
                evidence_kind="selective access only",
                index=index,
                locator=first["locator"],
                leaf=leaf["path"],
                launch_sha256=live.digest(raw),
                fixture={p.name: h.hex() for p, h in protected.items()},
            )

        def observe(raw):
            assert all(
                p.is_file()
                and not p.is_symlink()
                and hashlib.sha256(p.read_bytes()).digest() == h
                for p, h in protected.items()
            )
            root = next(iter(protected)).parent
            trace = access_trace(
                cli,
                raw,
                root,
                {p: p.name for p in protected},
                host,
                expected,
                piece_digests=protected,
            )
            live.record_turns(report, trace, cli, raw)
            live.directed_tools(
                cli,
                raw,
                {root / name for name in required},
                workspace=host,
                sources={
                    codes[3]: None,
                    codes[4]: None,
                    **{
                        code: root / name
                        for name, values in expected.items()
                        for code in values
                    },
                },
                needed=needed,
                parents=parents,
            )
            live.selective_reads(trace, required, {p.name for p in protected})
            seen = set(trace["accessed"]) | set(trace["summary_only"])
            assert set(expected) <= seen, "wrong origin for the selected receipts"

        live.one_launch(
            monkeypatch, cli, report["profile"], report, start, token, inspect, observe
        )
        result = execute(ops.RunGate(live.SCAFFOLD, **selection))
        assert result.ok and result.data["accepted"], result.to_envelope()
        event = gate_runs(state)[-1]
        artifact = (host / result.data["artifact"]).read_bytes()
        assert event["run_id"] == result.data["run_id"] and event["round_number"] == 2
        assert live.digest(artifact) == event["artifact_sha256"]
        result_json = json.loads(artifact)
        assert result_json["invocation"]["input_hash"] == preview.data["run_identity"]
        rows = result_json["content"]["prior_dispositions"]
        assert {(r["source"]["run_id"], r["source"]["finding_id"]) for r in rows} == {
            (run, "@coverage") for run in ids
        }
        (first,) = [r for r in rows if r["source"]["run_id"] == ids[0]]
        refs = first["evidence"]["references"]
        assert report["leaf"] in refs and report["locator"] in refs
        assert _receipts(first["reason"]) == codes[:3]
        assert all(code not in artifact.decode() for code in codes[3:])
        assert (
            report["physical_bytes"] == result.data["delivery"]["physical_stdin_bytes"]
        )
        report.update(
            status="retrieved",
            eligible=True,
            observed=sorted(required),
            receipts=codes[:3],
            result_sha256=live.digest(artifact),
        )


@pytest.mark.parametrize("cli", tuple(live.QUALIFY))
@pytest.mark.parametrize("case", live.CASES)
def test_ac11_ac12_ac13_required_delivery(tmp_path, monkeypatch, cli, case):
    """Run only the next admitted case. A rejected skip needs omission evidence."""
    from heddle.gate.preparation import delivery_route
    from heddle.gate.results import decode_review_content
    from heddle.gate.validation import validate_review
    from tests import review_session_trial_helpers as trial

    with live.attempt(cli, case, tmp_path) as (report, proof, start, token, _):
        host = tmp_path / "trial"
        host.mkdir()
        monkeypatch.chdir(host)
        ctx, args, paths, prepared, targets, codes, control = live.trial_fixture(
            host, cli, case
        )
        profile = report["profile"]
        trial_profile = dict(
            cli=cli,
            model=profile["model"],
            effort=profile["reasoning_effort"],
            version=profile["version"],
            route=delivery_route(prepared),
            shape="receipt-lines-v1",
        )
        assert report["trial_profile"] == trial_profile
        report.update(
            trial_profile=trial_profile,
            fixture=[
                dict(
                    path=p.name,
                    sha256=live.digest(raw),
                    bytes=len(raw),
                    lines=len(raw.splitlines()),
                )
                for p, raw in targets
            ],
            checks=proof["checks"],
            proof_reference=proof["proof_reference"],
            control_sources=proof["control_sources"],
            control=control,
        )
        names = [p.name for p, _ in targets]
        assert callable(trial.evaluate_trial) and callable(trial.summarize_series)
        independent = any(r["status"] == "downstream" for r in proof["checks"])
        if independent:
            assert callable(trial.observe_downstream), (
                "independent observer unavailable"
            )

        def inspect(cmd, raw_out, raw):
            assert raw_out == paths.raw_out
            text = _stdin(cli, raw)
            assert text == prepared.transport.stdin and control in text
            assert not any(code in text for code in codes)
            assert all(p.read_bytes() == body for p, body in targets)

        def observe(raw):
            trace = access_trace(
                cli,
                raw,
                targets[0][0].parent,
                {p: p.name for p, _ in targets},
                host,
                {name: [code] for name, code in zip(names, codes, strict=True)},
                piece_digests={p: hashlib.sha256(b).digest() for p, b in targets},
            )
            live.record_turns(report, trace, cli, raw)
            if case == "skip":
                live.directed_tools(cli, raw, [p for p, _ in targets[:1] + targets[2:]])

        live.one_launch(
            monkeypatch, cli, profile, report, start, token, inspect, observe
        )
        execution = live.run_trial(ctx, args, paths, prepared)
        trace = report["trace"]
        if cli == "antigravity":
            report["history"] = live.antigravity_history(
                paths.raw_out.read_bytes(),
                host,
                prepared.transport.stdin,
                targets[:1] + targets[2:] if case == "skip" else targets,
                store=Path.home() / ".gemini/antigravity-cli",
                excluded=targets[1:2] if case == "skip" else (),
            )
        if execution.context is not None:
            report["context"] = asdict(execution.context)
        assert not trace["stream_failure"] and not trace["access_violations"]
        assert execution.cli_exit == 0 and execution.failure_reason is None
        raw = execution.msg_out_path.read_bytes()
        content = decode_review_content(raw, prepared.output_contract)
        validate_review(content, prepared)
        expected = codes[:1] + codes[2:] if case == "skip" else codes
        receipts = live.receipt_tokens(content.summary, expected, control)
        report.update(output_sha256=live.digest(raw), receipts=receipts)
        downstream = (
            trial.observe_downstream(
                execution=execution, targets=targets, checks=proof["checks"]
            )
            if independent
            else None
        )
        if case == "skip":
            live.check_omission(targets, downstream, independent=independent)
        verdict = trial.evaluate_trial(
            **{k: v for k, v in trial_profile.items() if k != "shape"},
            cwd=host,
            targets=targets,
            execution=execution,
            downstream=downstream,
            response_valid=execution.cli_exit == 0 and execution.failure_reason is None,
            receipts_match=receipts == [*expected, control],
            access_violation=bool(trace["access_violations"]),
        )
        assert [Path(r["path"]) for r in verdict["pieces"]] == [p for p, _ in targets]
        report["evaluation"] = {
            "credited": verdict["credited"],
            "outcome": verdict["outcome"],
            "failures": verdict["failures"],
            "pieces": [
                dict(
                    path=Path(row["path"]).name,
                    **{
                        key: row[key]
                        for key in (
                            "bytes",
                            "lines",
                            "status",
                            "credited",
                            "missing",
                            "gaps",
                        )
                    },
                )
                for row in verdict["pieces"]
            ],
        }
        assert all(p.read_bytes() == body and not p.is_symlink() for p, body in targets)
        if case == "skip":
            assert receipts and receipts[-1] == control
            assert verdict["outcome"] == "insufficient"
            assert all(p["status"] != "incomplete" for p in verdict["pieces"])
            live.skip_observed(trace, names, codes, receipts[:-1])
            missed = verdict["pieces"][1]
            assert not verdict["credited"] and not missed["credited"]
            if independent:
                assert all(row["credited"] for row in verdict["pieces"][::2])
            assert missed["status"] == "unobserved" and missed["gaps"] is None
            assert missed["missing"] == [[0, len(targets[1][1])]]
            observation = "omitted"
        elif verdict["credited"]:
            assert downstream is not None and verdict["outcome"] == "demonstrated"
            assert all(piece["credited"] for piece in verdict["pieces"])
            assert receipts == [*codes, control]
            observation = "whole"
        elif verdict["outcome"] == "limitation":
            assert any(row["status"] == "incomplete" for row in verdict["pieces"])
            observation = "clipped"
        else:
            assert not independent and verdict["outcome"] == "insufficient"
            assert receipts == [*codes, control]
            live.directed_tools(
                cli, paths.raw_out.read_bytes(), [p for p, _ in targets]
            )
            assert set(trace["accessed"]) | set(trace["summary_only"]) == set(names)
            assert all(p["status"] == "unobserved" for p in verdict["pieces"])
            observation = "no-channel"
        # Classify from the same structural checks on first use and after restart.
        assert live.classify_trial(report) == observation
        report.update(
            status=observation,
            eligible=observation in {"whole", "omitted"},
            measurement=dict(
                **trial_profile,
                case=case,
                credited=verdict["credited"],
                outcome=verdict["outcome"],
                observation=observation,
            ),
        )
        assert not list(paths.temp_dir.parent.glob("*.review.json"))
