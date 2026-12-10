"""AC-10 real final-proof/acceptance boundaries with every reviewer optional."""

import hashlib
import io
import json
import os
import stat
import tarfile
from pathlib import Path

import pytest
import yaml

from heddle.contracts import operations as ops
from heddle.runtime.application import execute
from tests.operational_model_helpers import FEATURE, read, write
from tests.readiness_helpers import current_readiness, verify
from tests.tiering_completion_helpers import final_host, prior_proof_host
from tests.tiering_helpers import ROLES, entry, invoke, snapshot, wire_policy


def _session(next_steps: str = "continue the historical implementation") -> dict:
    return {
        "started_at": "2026-09-17T10:00Z",
        "ended_at": "2026-09-17T10:30Z",
        "completed": ["recorded historical handoff"],
        "started": [],
        "key_context": "terminal handoff fixture",
        "next_steps": next_steps,
        "blockers": [],
        "stage": "complete",
    }


def _add_session_and_refresh(
    host, next_steps: str = "continue the historical implementation"
):
    value = read(host.state)
    value["sessions"].append(_session(next_steps))
    write(host.state, value)
    verify(host.state, "m1", "m2", "acceptance", "smoke")


def _assert_terminal_effect_repair_reads_are_invariant(host, effect: str) -> None:
    accepted_state = host.state.read_bytes()
    state = read(host.state)
    verification_facts = state["verifications"]
    review_attempts = state["review_assignments"]["attempts"]
    close_calls = tuple(host.suite_calls())
    before = snapshot(host.root)

    for operation in (
        ops.Status(feature=FEATURE),
        ops.Orient(feature=FEATURE),
        ops.Kickoff(feature=FEATURE),
    ):
        observed = execute(operation)
        assert observed.ok, observed.to_envelope()
        assert observed.data["effects"][effect]["status"] == "conflict"
        assert [action.reason for action in observed.next_actions] == [
            f"repair accepted {effect} effect",
            "retry pending effects of accepted completion",
        ]
        current = read(host.state)
        assert current["verifications"] == verification_facts
        assert current["review_assignments"]["attempts"] == review_attempts
        assert host.state.read_bytes() == accepted_state
        assert tuple(host.suite_calls()) == close_calls
        assert snapshot(host.root) == before


def test_terminal_orient_keeps_session_history_out_of_current_guidance(
    tmp_path, monkeypatch
) -> None:
    """AC-1 red: accepted history stays visible without becoming current advice."""
    host = prior_proof_host(tmp_path, monkeypatch)
    historical = "continue the historical implementation"
    _add_session_and_refresh(host, historical)
    completed = host.complete()
    assert completed.ok, completed.to_envelope()

    orient = execute(ops.Orient(feature=FEATURE))

    assert orient.ok, orient.to_envelope()
    assert orient.data["next_steps"] is None
    assert orient.data["latest_session"]["next_steps"] == historical


def test_terminal_orient_preserves_pending_effect_repair_actions(
    tmp_path, monkeypatch, run_cli
) -> None:
    """AC-2 red: suppress stale prose while retaining typed repair routing."""
    host = prior_proof_host(tmp_path, monkeypatch)
    _add_session_and_refresh(host)
    original_replace = os.replace

    def fail_stamp(source, target, *args, **kwargs):
        if Path(target) == host.spec:
            raise OSError("injected accepted stamp publication failure")
        return original_replace(source, target, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(os, "replace", fail_stamp)
        accepted = host.complete()
    assert accepted.ok and accepted.data["effects"]["stamp"]["status"] == "conflict"
    assert accepted.data["retained_evidence"] == {
        "status": "pending",
        "workspace": f"plans/{FEATURE}/",
        "archive": f"docs/gate-trajectories/.raw/{FEATURE}/completion.tar.gz",
        "artifacts": [],
    }
    accepted_state = host.state.read_bytes()
    before = snapshot(host.root)
    close_calls = tuple(host.suite_calls())

    for operation in (
        ops.Status(feature=FEATURE),
        ops.Orient(feature=FEATURE),
        ops.Kickoff(feature=FEATURE),
    ):
        observed = execute(operation)
        assert observed.ok, observed.to_envelope()
        if isinstance(operation, ops.Orient):
            assert observed.data["next_steps"] is None
            assert (
                observed.data["latest_session"]["next_steps"]
                == _session()["next_steps"]
            )
        assert observed.data["retained_evidence"]["status"] == "pending"
        assert any(
            action.reason == "retry pending effects of accepted completion"
            for action in observed.next_actions
        )
        assert snapshot(host.root) == before
        assert tuple(host.suite_calls()) == close_calls
        assert host.state.read_bytes() == accepted_state

    for command in ("status", "orient", "kickoff"):
        code, stdout, stderr = run_cli([command, "--feature", FEATURE])
        rendered = stdout + stderr
        assert code == 0
        if command == "orient":
            assert _session()["next_steps"] not in rendered
        assert "retry pending effects" in rendered
        assert snapshot(host.root) == before


def test_complete_stage_without_acceptance_keeps_existing_orientation_contract(
    tmp_path, monkeypatch
) -> None:
    """AC-1 survivor pin: display stage alone is not terminal authority."""
    host = prior_proof_host(tmp_path, monkeypatch)
    historical = "finish the still-current completion work"
    _add_session_and_refresh(host, historical)

    orient = execute(ops.Orient(feature=FEATURE))

    assert orient.ok, orient.to_envelope()
    assert read(host.state)["completion"] is None
    assert orient.data["next_steps"] == historical
    assert orient.data["latest_session"]["next_steps"] == historical


def test_terminal_orient_without_sessions_has_no_current_handoff(
    tmp_path, monkeypatch
) -> None:
    """AC-1 survivor pin: an accepted sessionless feature remains readable."""
    host = prior_proof_host(tmp_path, monkeypatch)
    assert host.complete().ok

    orient = execute(ops.Orient(feature=FEATURE))

    assert orient.ok, orient.to_envelope()
    assert orient.data["next_steps"] is None
    assert orient.data["latest_session"] is None


def test_completion_reports_retained_and_unknown_files_in_distinct_classes(
    tmp_path, monkeypatch
) -> None:
    """AC-3/AC-5 red: selected evidence and operator files never share a class."""
    host = prior_proof_host(tmp_path, monkeypatch)
    accepted = host.complete()
    assert accepted.ok, accepted.to_envelope()
    host.commit_retention()
    unknown = host.state.parent / "operator-notes.bin"
    unknown.write_bytes(b"operator-owned\x00notes\n")

    completed = host.complete()

    report = completed.data["retained_evidence"]
    assert report["status"] == "archive-bound"
    assert report["workspace"] == f"plans/{FEATURE}/"
    assert report["archive"].endswith(f"/{FEATURE}/completion.tar.gz")
    paths = [row["path"] for row in report["artifacts"]]
    assert paths == sorted(set(paths))
    assert "state.yaml" in paths
    assert "operator-notes.bin" not in paths
    assert "operator-notes.bin" in completed.data["effects"]["cleanup"]["preserved"]
    ledger = next(row for row in report["artifacts"] if row["path"] == "state.yaml")
    assert ledger["roles"] == ["accepted-ledger"]
    assert ledger["archive_member"] == "state.yaml"


def test_completion_preview_reports_pending_retention_without_writes(
    tmp_path, monkeypatch
) -> None:
    """AC-3/AC-4 red: preview exposes validated local identity without binding."""
    host = prior_proof_host(tmp_path, monkeypatch)
    before = snapshot(host.root)

    preview = host.complete(dry_run=True)

    report = preview.data["retained_evidence"]
    assert report["status"] == "pending"
    assert report["artifacts"]
    assert all("archive_member" not in row for row in report["artifacts"])
    ledger = next(row for row in report["artifacts"] if row["path"] == "state.yaml")
    assert ledger["roles"] == ["ledger"]
    assert ledger["kind"] == "file"
    assert ledger["sha256"] == hashlib.sha256(host.state.read_bytes()).hexdigest()
    assert ledger["mode"] == stat.S_IMODE(host.state.stat().st_mode)
    assert snapshot(host.root) == before


@pytest.mark.parametrize("damage", ["archive", "retained-file"])
def test_completion_retention_report_does_not_claim_damaged_archive_binding(
    tmp_path, monkeypatch, damage
) -> None:
    """AC-4 red: damaged retained bytes clear every unchecked member claim."""
    host = final_host(tmp_path, monkeypatch)
    assert host.complete().ok
    if damage == "archive":
        host.archive.write_bytes(host.archive.read_bytes() + b"corrupt")
        effect = "archive"
    else:
        value = read(host.state)
        retained = host.state.parent / value["verifications"][0]["log"]
        retained.write_bytes(retained.read_bytes() + b"corrupt")
        effect = "archive"

    retry = host.complete()

    assert retry.data["effects"][effect]["status"] == "conflict"
    report = retry.data["retained_evidence"]
    assert report["status"] == "conflict"
    assert all("archive_member" not in row for row in report["artifacts"])
    _assert_terminal_effect_repair_reads_are_invariant(host, effect)


def test_terminal_reads_type_cross_attempt_identity_conflict(
    tmp_path, monkeypatch
) -> None:
    """AC-2/AC-4: damaged accepted ledgers retain typed repair routing."""
    from dataclasses import replace

    from heddle.contracts.review_assignments import review_attempt_document

    host = final_host(tmp_path, monkeypatch)
    assert host.complete().ok
    relative = "reviews/conflicting-evidence.json"
    evidence = host.state.parent / relative
    evidence.parent.mkdir(exist_ok=True)
    evidence.write_bytes(b"first retained identity\n")
    mode = stat.S_IMODE(evidence.stat().st_mode)
    template = _temporary_attempt(relative, evidence.read_bytes(), mode)
    first_reference = replace(template.artifacts[0], role="evidence")
    first = replace(template, artifacts=(first_reference,))
    second = replace(
        first,
        attempt_id="00000000-0000-4000-8000-000000000778",
        artifacts=(replace(first_reference, sha256="f" * 64),),
    )
    value = read(host.state)
    value["review_assignments"]["attempts"].extend(
        [review_attempt_document(first), review_attempt_document(second)]
    )
    write(host.state, value)
    accepted_state = host.state.read_bytes()
    before = snapshot(host.root)

    for operation in (
        ops.Status(feature=FEATURE),
        ops.Orient(feature=FEATURE),
        ops.Kickoff(feature=FEATURE),
        ops.FeatureComplete(feature=FEATURE),
    ):
        observed = execute(operation)
        assert observed.ok, observed.to_envelope()
        assert observed.data["effects"]["archive"]["status"] == "conflict"
        assert (
            "artifact identity conflict" in observed.data["effects"]["archive"]["error"]
        )
        assert observed.data["retained_evidence"] == {
            "status": "conflict",
            "workspace": f"plans/{FEATURE}/",
            "archive": (f"docs/gate-trajectories/.raw/{FEATURE}/completion.tar.gz"),
            "artifacts": [],
        }
        assert [action.reason for action in observed.next_actions] == [
            "repair accepted archive effect",
            "retry pending effects of accepted completion",
        ]
        assert host.state.read_bytes() == accepted_state
        assert snapshot(host.root) == before


@pytest.mark.parametrize("failure", ["candidate", "archive-revalidation"])
def test_completion_retention_report_keeps_effect_failures_distinct(
    tmp_path, monkeypatch, failure
) -> None:
    """AC-4 red: typed cleanup failures preserve or revoke binding correctly."""
    host, candidate, relative, _content = _local_cleanup_fixture(tmp_path, monkeypatch)
    from heddle.runtime import completion

    original_publish = completion._publish_archive
    original_read = completion._read_archive
    reads = 0

    def inject_failure(*args, **kwargs):
        entries = original_publish(*args, **kwargs)
        if failure == "candidate":
            candidate.write_bytes(b"changed after archive\n")
        return entries

    def read_archive(*args, **kwargs):
        nonlocal reads
        reads += 1
        if failure == "archive-revalidation" and reads == 3:
            raise ValueError("injected cleanup archive revalidation failure")
        return original_read(*args, **kwargs)

    monkeypatch.setattr(completion, "_publish_archive", inject_failure)
    monkeypatch.setattr(completion, "_read_archive", read_archive)

    completed = host.complete()

    assert completed.data["effects"]["cleanup"]["status"] == "conflict"
    if failure == "candidate":
        assert relative in completed.data["effects"]["cleanup"]["error"]
    report = completed.data["retained_evidence"]
    expected = "archive-bound" if failure == "candidate" else "conflict"
    assert report["status"] == expected
    if failure == "candidate":
        assert all(
            row.get("archive_member") == row["path"] for row in report["artifacts"]
        )
    else:
        assert all("archive_member" not in row for row in report["artifacts"])
    if failure == "candidate":
        _assert_terminal_effect_repair_reads_are_invariant(host, "cleanup")


def test_completion_legacy_read_only_omits_retained_evidence(
    tmp_path, monkeypatch
) -> None:
    """AC-4 survivor pin: policy-less history is never upgraded by inference."""
    from dataclasses import replace

    from heddle.runtime.completion import completion_result
    from heddle.runtime.feature_context import resolve_write_context

    host = final_host(tmp_path, monkeypatch)
    assert host.complete().ok
    context = resolve_write_context(FEATURE, allow_terminal=True)
    assert not hasattr(context, "error")
    historical = replace(context.snapshot.state, feature_policy=None)
    context = replace(context, snapshot=replace(context.snapshot, state=historical))

    result = completion_result(context)

    assert result.ok, result.to_envelope()
    assert "retained_evidence" not in result.data
    assert result.data["effects"]["historical"]["status"] == "read-only"


def test_completion_retention_report_is_stable_across_retries(
    tmp_path, monkeypatch
) -> None:
    """AC-3/AC-4 red: unchanged evidence produces the same ordered report."""
    host = final_host(tmp_path, monkeypatch)
    first = host.complete()
    assert first.ok, first.to_envelope()
    host.commit_retention()

    retry = host.complete()

    assert retry.ok, retry.to_envelope()
    assert retry.data["retained_evidence"] == first.data["retained_evidence"]


def _temporary_attempt(relative: str, data: bytes, mode: int, role="temporary"):
    from heddle.contracts.review_assignments import (
        ArtifactRef,
        AttemptInvocation,
        EngineFailure,
        ReviewAttempt,
    )

    return ReviewAttempt(
        attempt_id="00000000-0000-4000-8000-000000000777",
        assignment_id="local-history:milestone-review:m1:p1",
        round_number=1,
        reviewer_slot="primary",
        invocation=AttemptInvocation(
            cli="codex",
            model="fixture",
            reasoning_effort="high",
            sandbox="read-only",
            input_hash="1" * 64,
            review_basis_hash="2" * 64,
            prompt_version="fixture",
            effective_prompt_sha256="3" * 64,
        ),
        outcome=EngineFailure("fixture", "retained cleanup input"),
        created_at="2026-09-16T00:00Z",
        artifacts=(
            ArtifactRef(
                relative,
                hashlib.sha256(data).hexdigest(),
                role,
                mode=mode,
            ),
        ),
    )


def _indexed_attempt_fixture(
    tmp_path, monkeypatch, relative, content, role, mode, *, recorded=True
):
    from heddle.contracts.review_assignments import review_attempt_document

    host = final_host(tmp_path, monkeypatch, verify_now=False)
    indexed = host.state.parent / relative
    indexed.parent.mkdir(exist_ok=True)
    indexed.write_bytes(content)
    indexed.chmod(mode)
    attempt = _temporary_attempt(
        relative,
        content,
        stat.S_IMODE(indexed.stat().st_mode) if recorded else None,
        role,
    )
    value = read(host.state)
    value["review_assignments"]["attempts"] = [review_attempt_document(attempt)]
    write(host.state, value)
    verify(host.state, "m1", "m2", "acceptance", "smoke")
    return host, indexed


def _local_cleanup_fixture(tmp_path, monkeypatch):
    relative = "reviews/disposable.tmp"
    content = b"indexed disposable output\n"
    host, candidate = _indexed_attempt_fixture(
        tmp_path, monkeypatch, relative, content, "temporary", 0o640
    )
    return host, candidate, relative, content


def _retained_log_fixture(tmp_path, monkeypatch):
    return _indexed_attempt_fixture(
        tmp_path,
        monkeypatch,
        "reviews/milestone-review.log",
        b"retained provider log\n",
        "log",
        0o600,
    )


def _derived_view_fixture(tmp_path, monkeypatch):
    return _indexed_attempt_fixture(
        tmp_path,
        monkeypatch,
        "reviews/milestone-review.md",
        b"rendered review view\n",
        "derived",
        0o600,
    )


def _git_checkout_modes(workspace: Path, mode: int) -> None:
    for path in workspace.rglob("*"):
        if path.is_file() and not path.is_symlink():
            path.chmod(mode)


def test_accepted_records_keep_identity_across_a_git_checkout_mode_rewrite(
    tmp_path, monkeypatch
) -> None:
    """Git keeps only the executable bit, so retained records compare only that."""
    host, log = _retained_log_fixture(tmp_path, monkeypatch)
    first = host.complete()
    assert first.ok and int(first.exit_code) == 0, first.to_envelope()
    with tarfile.open(host.archive, "r:gz") as archive:
        assert archive.getmember("reviews/milestone-review.log").mode == 0o600
    _git_checkout_modes(host.state.parent, 0o664)
    before = snapshot(host.root)

    for operation in (
        ops.Status(feature=FEATURE),
        ops.Orient(feature=FEATURE),
        ops.Kickoff(feature=FEATURE),
    ):
        observed = execute(operation)
        assert int(observed.exit_code) == 0, observed.to_envelope()
        assert {
            name: effect["status"] for name, effect in observed.data["effects"].items()
        } == {"stamp": "complete", "archive": "complete", "cleanup": "complete"}
        report = observed.data["retained_evidence"]
        assert report["status"] == "archive-bound"
        row = next(
            row
            for row in report["artifacts"]
            if row["path"] == "reviews/milestone-review.log"
        )
        assert row["roles"] == ["log"] and row["mode"] == 0o664
        assert row["archive_member"] == row["path"]
        assert not observed.next_actions
    retry = host.complete()
    assert int(retry.exit_code) == 0, retry.to_envelope()
    assert retry.data["retained_evidence"]["status"] == "archive-bound"
    assert snapshot(host.root) == before
    assert log.is_file()


def test_accepted_record_executable_bit_change_remains_a_conflict(
    tmp_path, monkeypatch
) -> None:
    """Survivor pin: the one mode bit Git preserves stays part of record identity."""
    host, log = _retained_log_fixture(tmp_path, monkeypatch)
    assert host.complete().ok
    log.chmod(0o700)

    retry = host.complete()

    assert retry.data["effects"]["archive"]["status"] == "conflict"
    assert "executable bit differs" in retry.data["effects"]["archive"]["error"]
    assert retry.data["retained_evidence"]["status"] == "conflict"
    _assert_terminal_effect_repair_reads_are_invariant(host, "archive")


def test_first_archive_accepts_retained_records_with_a_rewritten_mode(
    tmp_path, monkeypatch
) -> None:
    """A mode-only rewrite before acceptance neither blocks nor forges the archive."""
    host, log = _retained_log_fixture(tmp_path, monkeypatch)
    log.chmod(0o664)

    accepted = host.complete()

    assert accepted.ok and int(accepted.exit_code) == 0, accepted.to_envelope()
    assert accepted.data["retained_evidence"]["status"] == "archive-bound"
    with tarfile.open(host.archive, "r:gz") as archive:
        member = archive.getmember("reviews/milestone-review.log")
        assert member.mode == 0o664
        assert archive.extractfile(member).read() == log.read_bytes()


def _remove_checkout_local_logs(host) -> list[str]:
    state = read(host.state)
    logs = {fact["log"] for fact in state["verifications"]}
    logs.update(
        {state["completion"]["close_suite"]["log"], "reviews/milestone-review.log"}
    )
    for log in logs:
        (host.state.parent / log).unlink()
    return sorted(logs)


def _local_rows(report: dict) -> dict[str, list[str]]:
    rows: dict[str, list[str]] = {"present": [], "absent": []}
    for row in report["artifacts"]:
        rows[row["local"]].append(row["path"])
    return rows


def test_accepted_evidence_absent_from_this_checkout_is_information(
    tmp_path, monkeypatch
) -> None:
    """A checkout without the raw logs or archive reports them, with nothing to do."""
    host, _log = _retained_log_fixture(tmp_path, monkeypatch)
    assert host.complete().ok
    absent = _remove_checkout_local_logs(host)
    host.archive.unlink()
    before = snapshot(host.root)

    for operation in (
        ops.Status(feature=FEATURE),
        ops.Orient(feature=FEATURE),
        ops.Kickoff(feature=FEATURE),
        ops.FeatureComplete(feature=FEATURE),
    ):
        observed = execute(operation)
        assert int(observed.exit_code) == 0, observed.to_envelope()
        assert {
            name: effect["status"] for name, effect in observed.data["effects"].items()
        } == {"stamp": "complete", "archive": "not-local", "cleanup": "not-local"}
        assert observed.data["effects"]["archive"]["absent_disposable"] == []
        report = observed.data["retained_evidence"]
        assert report["status"] == "not-local"
        assert _local_rows(report)["absent"] == absent
        assert all(
            set(row) == {"path", "roles", "local"}
            for row in report["artifacts"]
            if row["local"] == "absent"
        )
        assert not observed.next_actions
        (notice,) = (
            item
            for item in observed.diagnostics
            if item.code == "completion-evidence-not-local"
        )
        assert notice.severity.value == "info"
        assert f"{len(absent)} retained raw capture(s) or log(s)" in notice.message
        assert "disposable" not in notice.message
        assert f"heddle feature complete --feature {FEATURE}" in notice.message
        rows = {
            item.source: item
            for item in observed.diagnostics
            if item.code == "completion-retained-evidence"
        }
        for path in absent:
            assert rows[path].severity.value == "info"
            assert rows[path].message.startswith(
                f"retained evidence not in this checkout: {path}"
            )
        assert rows["state.yaml"].message.startswith("retained local evidence")
        assert not any(
            item.code.startswith(("completion-archive", "completion-cleanup"))
            for item in observed.diagnostics
        )
        assert snapshot(host.root) == before
    assert not host.archive.exists()


def test_verified_archive_accounts_for_evidence_absent_from_the_workspace(
    tmp_path, monkeypatch
) -> None:
    """Locally absent raw logs stay bound to their verified archive members."""
    host, _log = _retained_log_fixture(tmp_path, monkeypatch)
    assert host.complete().ok
    absent = _remove_checkout_local_logs(host)

    retry = host.complete()

    assert int(retry.exit_code) == 0, retry.to_envelope()
    assert {
        name: effect["status"] for name, effect in retry.data["effects"].items()
    } == {"stamp": "complete", "archive": "complete", "cleanup": "complete"}
    report = retry.data["retained_evidence"]
    assert report["status"] == "archive-bound"
    assert _local_rows(report)["absent"] == absent
    assert all(row["archive_member"] == row["path"] for row in report["artifacts"])
    assert not retry.next_actions
    assert "absent_disposable" not in retry.data["effects"]["archive"]
    assert not any(
        item.code == "completion-evidence-not-local" for item in retry.diagnostics
    )


def test_archive_absent_with_its_cleaned_inputs_is_information(
    tmp_path, monkeypatch
) -> None:
    """A checkout with every raw log but no archive or cleaned view: nothing to do."""
    relative = "reviews/milestone-review.md"
    host, view = _derived_view_fixture(tmp_path, monkeypatch)
    accepted = host.complete()
    assert accepted.ok and accepted.data["effects"]["cleanup"]["paths"] == [relative]
    assert not view.exists()
    host.archive.unlink()
    before = snapshot(host.root)

    for operation in (
        ops.Status(feature=FEATURE),
        ops.Orient(feature=FEATURE),
        ops.Kickoff(feature=FEATURE),
        ops.FeatureComplete(feature=FEATURE),
    ):
        observed = execute(operation)
        assert int(observed.exit_code) == 0, observed.to_envelope()
        effects = observed.data["effects"]
        assert {name: effect["status"] for name, effect in effects.items()} == {
            "stamp": "complete",
            "archive": "not-local",
            "cleanup": "not-local",
        }
        assert effects["archive"]["absent_disposable"] == [relative]
        report = observed.data["retained_evidence"]
        assert report["status"] == "not-local"
        assert not _local_rows(report)["absent"]
        assert not observed.next_actions
        (notice,) = (
            item
            for item in observed.diagnostics
            if item.code == "completion-evidence-not-local"
        )
        assert notice.severity.value == "info"
        assert "nor are 1 disposable review input(s) it would" in notice.message
        assert "retained raw capture" not in notice.message
        assert snapshot(host.root) == before
    assert not host.archive.exists()


@pytest.mark.parametrize("role", ["derived", "temporary"])
def test_disposable_inputs_without_a_recorded_mode_are_checkout_local(
    tmp_path, monkeypatch, role
) -> None:
    """Survivor pin: a modeless input survives cleanup, then leaves this checkout."""
    relative = f"reviews/milestone-review.{role}"
    host, indexed = _indexed_attempt_fixture(
        tmp_path,
        monkeypatch,
        relative,
        b"no recorded mode\n",
        role,
        0o600,
        recorded=False,
    )
    assert host.complete().ok and indexed.is_file()
    indexed.unlink()
    host.archive.unlink()

    observed = execute(ops.Status(feature=FEATURE))

    assert int(observed.exit_code) == 0, observed.to_envelope()
    archive = observed.data["effects"]["archive"]
    assert archive["status"] == "not-local"
    assert archive["absent_disposable"] == [relative]
    assert not observed.next_actions


def test_disposable_input_behind_a_symlinked_parent_is_not_absence(
    tmp_path, monkeypatch
) -> None:
    """Survivor pin: a symlinked parent never turns a disposable input into absence."""
    host, view = _derived_view_fixture(tmp_path, monkeypatch)
    assert host.complete().ok and not view.exists()
    host.archive.unlink()
    moved = host.root / "moved-reviews"
    if view.parent.exists():
        view.parent.rename(moved)
    else:
        moved.mkdir()
    view.parent.symlink_to(moved)

    observed = execute(ops.Status(feature=FEATURE))

    archive = observed.data["effects"]["archive"]
    assert archive["status"] == "conflict", observed.to_envelope()
    assert "completion refuses symlink" in archive["error"]
    assert "absent_disposable" not in archive
    assert observed.data["retained_evidence"]["status"] == "conflict"


@pytest.mark.parametrize("seam", ["run_close_suite", "commit_state"])
def test_a_concurrent_winner_in_this_checkout_is_read_strictly(
    tmp_path, monkeypatch, seam
) -> None:
    """Survivor pin: losing the acceptance race within this checkout stays strict."""
    from heddle.runtime import completion

    host, _log = _retained_log_fixture(tmp_path, monkeypatch)
    original = getattr(completion, seam)
    raced: list[bool] = []

    def race() -> None:
        raced.append(True)
        winner = host.complete()
        assert winner.ok and winner.data["wrote"], winner.to_envelope()
        log = read(host.state)["completion"]["close_suite"]["log"]
        (host.state.parent / log).unlink()
        host.archive.unlink()

    def racing(*args, **kwargs):
        if raced:
            return original(*args, **kwargs)
        if seam == "commit_state":
            race()
            return original(*args, **kwargs)
        result = original(*args, **kwargs)
        race()
        return result

    monkeypatch.setattr(completion, seam, racing)

    observed = host.complete()

    assert raced and observed.data["accepted"] and not observed.data["wrote"]
    assert observed.data["effects"]["archive"]["status"] == "conflict"
    assert observed.data["retained_evidence"]["status"] == "conflict"
    assert int(observed.exit_code) == 4
    assert not host.archive.exists()


def test_a_dry_run_that_loses_the_acceptance_race_writes_nothing(
    tmp_path, monkeypatch
) -> None:
    """A dry run reads the concurrent winner's effects without repairing them."""
    from heddle.kernel.project_config import KernelError
    from heddle.runtime import completion

    host = final_host(tmp_path, monkeypatch)
    original = completion._qualify

    def race(context):
        monkeypatch.setattr(completion, "_qualify", original)
        assert host.complete().ok
        host.archive.unlink()
        raise KernelError("workspace-invalid", "lost the race", "reread")

    monkeypatch.setattr(completion, "_qualify", race)

    observed = host.complete(dry_run=True)

    assert observed.data["accepted"] and observed.data["dry_run"]
    assert not observed.data["wrote"]
    assert observed.data["effects"]["archive"]["status"] == "pending"
    assert not host.archive.exists()


def test_archive_absent_with_only_recordable_scratch_missing_is_rebuilt(
    tmp_path, monkeypatch
) -> None:
    """Survivor pin: gone provider scratch is recorded, so the archive is buildable."""
    host, candidate, relative, _content = _local_cleanup_fixture(tmp_path, monkeypatch)
    assert host.complete().ok
    assert not candidate.exists()
    host.archive.unlink()

    observed = execute(ops.Status(feature=FEATURE))
    assert observed.data["effects"]["archive"]["status"] == "pending"
    assert observed.data["retained_evidence"]["status"] == "pending"
    retry = host.complete()

    assert int(retry.exit_code) == 0, retry.to_envelope()
    assert retry.data["effects"]["archive"]["status"] == "complete"
    assert retry.data["retained_evidence"]["status"] == "archive-bound"
    assert relative in {
        item.source
        for item in retry.diagnostics
        if item.code == "completion-absent-scratch"
    }


@pytest.mark.parametrize("lost", ["close-suite-log", "cleaned-input"])
def test_the_accepting_call_still_requires_every_file_it_retains(
    tmp_path, monkeypatch, lost
) -> None:
    """Survivor pin: only a later call may read absence as another checkout's."""
    from heddle.runtime import completion

    host, view = _derived_view_fixture(tmp_path, monkeypatch)
    original = completion.archive_trajectory_best_effort

    def lose(config, feature):
        if lost == "cleaned-input":
            view.unlink()
        else:
            log = read(host.state)["completion"]["close_suite"]["log"]
            (host.state.parent / log).unlink()
        return original(config, feature)

    monkeypatch.setattr(completion, "archive_trajectory_best_effort", lose)

    accepted = host.complete()

    assert accepted.data["accepted"] and accepted.data["wrote"]
    assert accepted.data["effects"]["archive"]["status"] == "conflict"
    assert accepted.data["retained_evidence"]["status"] == "conflict"
    assert int(accepted.exit_code) == 4
    assert any(
        isinstance(action.action, ops.CommandAction)
        and isinstance(action.action.operation, ops.FeatureComplete)
        for action in accepted.next_actions
    )
    assert not host.archive.exists()
    monkeypatch.setattr(completion, "archive_trajectory_best_effort", original)
    retry = host.complete()
    assert int(retry.exit_code) == 0, retry.to_envelope()
    assert retry.data["effects"]["archive"]["status"] == "not-local"


@pytest.mark.parametrize("role", ["canonical", "evidence"])
def test_required_attempt_records_absent_after_acceptance_still_conflict(
    tmp_path, monkeypatch, role
) -> None:
    """Survivor pin: canonical and evidence records never become checkout-local."""
    relative = f"reviews/milestone-review.{role}.json"
    host, record = _indexed_attempt_fixture(
        tmp_path, monkeypatch, relative, b'{"retained": true}\n', role, 0o600
    )
    assert host.complete().ok
    state = read(host.state)
    (host.state.parent / state["verifications"][0]["log"]).unlink()
    host.archive.unlink()
    record.unlink()

    retry = host.complete()

    archive = retry.data["effects"]["archive"]
    assert archive["status"] == "conflict" and relative in archive["error"]
    assert retry.data["retained_evidence"]["status"] == "conflict"
    assert int(retry.exit_code) == 4


@pytest.mark.parametrize(
    "damage",
    ["present-log-bytes", "required-manifest", "archive-member", "symlinked-parent"],
)
def test_evidence_that_is_present_or_required_still_conflicts_after_acceptance(
    tmp_path, monkeypatch, damage
) -> None:
    """Survivor pin: only absence of raw logs is local; damage is still a conflict."""
    host, log = _retained_log_fixture(tmp_path, monkeypatch)
    assert host.complete().ok
    state = read(host.state)
    verification_log = state["verifications"][0]["log"]
    (host.state.parent / verification_log).unlink()
    if damage == "present-log-bytes":
        host.archive.unlink()
        log.write_bytes(log.read_bytes() + b"changed\n")
        expected = "retained evidence identity differs"
    elif damage == "required-manifest":
        host.archive.unlink()
        manifest = state["verifications"][0]["evidence"]["after"]["artifact"]
        (host.state.parent / manifest).unlink()
        expected = manifest
    elif damage == "archive-member":
        _remove_archive_member(host.archive, verification_log)
        expected = f"evidence absent from this checkout: {verification_log}"
    else:
        host.archive.unlink()
        moved = host.root / "moved-reviews"
        log.parent.rename(moved)
        log.parent.symlink_to(moved)
        (moved / log.name).unlink()
        expected = "completion refuses symlink"

    retry = host.complete()

    archive = retry.data["effects"]["archive"]
    assert archive["status"] == "conflict" and expected in archive["error"]
    assert retry.data["retained_evidence"]["status"] == "conflict"
    assert int(retry.exit_code) == 4
    _assert_terminal_effect_repair_reads_are_invariant(host, "archive")


def test_local_history_completion_cleans_indexed_disposable_without_record_commit(
    tmp_path, monkeypatch
) -> None:
    """AC-5 red: public completion deletes after verified local retention."""
    host, candidate, relative, content = _local_cleanup_fixture(tmp_path, monkeypatch)
    authored = {
        path.name: (path.read_bytes(), stat.S_IMODE(path.stat().st_mode))
        for path in (host.state.parent / "plan.md", host.state.parent / "brief.md")
    }

    result = host.complete()

    assert result.ok, result.to_envelope()
    assert result.data["effects"]["cleanup"]["status"] == "complete"
    assert result.data["effects"]["cleanup"]["paths"] == [relative]
    assert not candidate.exists()
    accepted = host.state.read_bytes()
    with tarfile.open(host.archive, "r:gz") as archive:
        assert archive.extractfile("state.yaml").read() == accepted
        assert archive.extractfile(relative).read() == content
    for name, (data, mode) in authored.items():
        path = host.state.parent / name
        assert path.read_bytes() == data
        assert stat.S_IMODE(path.stat().st_mode) == mode


def test_first_archive_keeps_full_mode_identity_for_disposable_inputs(
    tmp_path, monkeypatch
) -> None:
    """Survivor pin: only retained records drop the non-executable mode bits."""
    host, candidate, relative, _content = _local_cleanup_fixture(tmp_path, monkeypatch)
    candidate.chmod(0o600)
    before = snapshot(host.root)

    refused = host.complete()

    assert not refused.ok and refused.error.code == "workspace-invalid"
    assert relative in refused.error.message
    assert "bytes/type/mode" in refused.error.message
    assert read(host.state)["completion"] is None
    assert snapshot(host.root) == before
    assert not host.archive.exists()


@pytest.mark.parametrize("authored_name", ["plan.md", "brief.md"])
def test_local_history_completion_requires_authored_archive_inputs(
    tmp_path, monkeypatch, authored_name
) -> None:
    """AC-5: destructive completion requires every authored workspace record."""
    host, candidate, _relative, _content = _local_cleanup_fixture(tmp_path, monkeypatch)
    (host.state.parent / authored_name).unlink()
    before = snapshot(host.root)

    refused = host.complete()

    assert not refused.ok
    assert authored_name in (refused.error.message + refused.error.hint)
    assert snapshot(host.root) == before
    assert candidate.exists()
    assert read(host.state)["completion"] is None
    assert not host.archive.exists()


def test_local_history_accepted_retry_reuses_verified_archive_after_partial_cleanup(
    tmp_path, monkeypatch
) -> None:
    """AC-6 red: public accepted retry treats archived absence as cleaned."""
    host, candidate, relative, _content = _local_cleanup_fixture(tmp_path, monkeypatch)
    first = host.complete()
    assert first.ok, first.to_envelope()
    assert first.data["effects"]["cleanup"]["status"] == "complete"
    assert first.data["effects"]["cleanup"]["paths"] == [relative]
    assert not candidate.exists()
    accepted = host.state.read_bytes()
    close_calls = tuple(host.suite_calls())

    retry = host.complete()

    assert retry.ok, retry.to_envelope()
    assert retry.data["effects"]["cleanup"] == {
        "status": "complete",
        "paths": [],
        "preserved": [],
    }
    assert host.state.read_bytes() == accepted
    assert tuple(host.suite_calls()) == close_calls


def _remove_archive_member(path: Path, removed: str) -> None:
    def drop_entry(manifest: dict) -> dict:
        manifest["entries"].pop(removed)
        return manifest

    _rewrite_archive(path, drop_entry, removed=removed)


def _rewrite_archive(path: Path, update, *, removed: str | None = None) -> None:
    manifest_name = ".heddle-completion-archive.json"
    members = []
    with tarfile.open(path, "r:gz") as archive:
        for member in archive:
            if member.name in {removed, manifest_name}:
                continue
            stream = archive.extractfile(member) if member.isfile() else None
            members.append(
                (
                    member.name,
                    member.mode,
                    member.type,
                    member.linkname,
                    stream.read() if stream is not None else None,
                )
            )
        stream = archive.extractfile(manifest_name)
        assert stream is not None
        manifest = update(json.load(stream))
    replacement = path.with_name("replacement.tar.gz")
    with tarfile.open(replacement, "w:gz", format=tarfile.PAX_FORMAT) as archive:
        for name, mode, kind, linkname, data in members:
            member = tarfile.TarInfo(name)
            member.mode = mode
            member.type = kind
            member.linkname = linkname
            if data is not None:
                member.size = len(data)
                archive.addfile(member, io.BytesIO(data))
            else:
                archive.addfile(member)
        data = json.dumps(manifest, sort_keys=True).encode()
        member = tarfile.TarInfo(manifest_name)
        member.mode, member.size = 0o644, len(data)
        archive.addfile(member, io.BytesIO(data))
    os.replace(replacement, path)


def test_local_history_accepted_retry_requires_archived_disposable_identity(
    tmp_path, monkeypatch
) -> None:
    """AC-6: an absent disposable is clean only when its archive identity exists."""
    host, candidate, relative, _content = _local_cleanup_fixture(tmp_path, monkeypatch)
    first = host.complete()
    assert first.ok and not candidate.exists()
    accepted = host.state.read_bytes()
    close_calls = tuple(host.suite_calls())
    _remove_archive_member(host.archive, relative)

    retry = host.complete()

    archive_effect = retry.data["effects"]["archive"]
    assert retry.ok and retry.data["accepted"] is True
    assert archive_effect["status"] == "conflict"
    assert relative in archive_effect["error"]
    assert str(host.archive) in archive_effect["error"]
    assert host.state.read_bytes() == accepted
    assert tuple(host.suite_calls()) == close_calls


def test_first_archive_records_absent_indexed_scratch_and_retry_accepts_it(
    tmp_path, monkeypatch
) -> None:
    """Indexed provider scratch gone before first publication is recorded absent."""
    host, candidate, relative, content = _local_cleanup_fixture(tmp_path, monkeypatch)
    mode = stat.S_IMODE(candidate.stat().st_mode)
    candidate.unlink()

    preview = host.complete(dry_run=True)

    assert preview.ok and preview.data["accepted"] is False, preview.to_envelope()
    assert [
        row.source
        for row in preview.diagnostics
        if row.code == "completion-absent-scratch"
    ] == [relative]

    first = host.complete()

    assert first.ok, first.to_envelope()
    assert first.data["effects"]["archive"]["status"] == "complete"
    assert first.data["effects"]["cleanup"]["paths"] == []
    with tarfile.open(host.archive, "r:gz") as archive:
        assert relative not in archive.getnames()
        stream = archive.extractfile(".heddle-completion-archive.json")
        assert stream is not None
        manifest = json.load(stream)
    assert manifest["schema"] == "heddle.completion-archive/v2"
    assert manifest["absent"] == {
        relative: {"sha256": hashlib.sha256(content).hexdigest(), "mode": mode}
    }
    absent = [
        (row.source, relative in row.message)
        for row in first.diagnostics
        if row.code == "completion-absent-scratch"
    ]
    assert absent == [(relative, True)]
    accepted = host.state.read_bytes()

    retry = host.complete()

    assert retry.ok, retry.to_envelope()
    assert retry.data["effects"]["archive"]["status"] == "complete"
    assert host.state.read_bytes() == accepted


def test_recorded_absence_cannot_replace_an_archived_scratch_identity(
    tmp_path, monkeypatch
) -> None:
    """An absence record for other bytes does not qualify cleaned scratch."""
    host, candidate, relative, _content = _local_cleanup_fixture(tmp_path, monkeypatch)
    mode = stat.S_IMODE(candidate.stat().st_mode)
    first = host.complete()
    assert first.ok and not candidate.exists()

    def record_other_absence(manifest: dict) -> dict:
        manifest["entries"].pop(relative)
        manifest["absent"] = {relative: {"sha256": "0" * 64, "mode": mode}}
        return manifest

    _rewrite_archive(host.archive, record_other_absence, removed=relative)

    retry = host.complete()

    archive_effect = retry.data["effects"]["archive"]
    assert archive_effect["status"] == "conflict"
    assert relative in archive_effect["error"]


def test_legacy_v1_archive_still_qualifies_an_accepted_retry(
    tmp_path, monkeypatch
) -> None:
    """Archives published before recorded absences remain readable."""
    host, _candidate, _relative, _content = _local_cleanup_fixture(
        tmp_path, monkeypatch
    )
    assert host.complete().ok

    def legacy(manifest: dict) -> dict:
        assert manifest.pop("absent") == {}
        return {**manifest, "schema": "heddle.completion-archive/v1"}

    _rewrite_archive(host.archive, legacy)

    retry = host.complete()

    assert retry.ok, retry.to_envelope()
    assert retry.data["effects"]["archive"]["status"] == "complete"


@pytest.mark.parametrize("damage", ["candidate-bytes", "candidate-symlink", "archive"])
def test_local_history_public_completion_preserves_damaged_cleanup_inputs(
    tmp_path, monkeypatch, damage
) -> None:
    """AC-6 red: public cleanup preserves every input that loses qualification."""
    from heddle.runtime import completion

    host, candidate, relative, _content = _local_cleanup_fixture(tmp_path, monkeypatch)
    outside = host.state.parent / "reviews/operator-owned.txt"
    outside.write_text("operator owned\n")
    original = completion._publish_archive

    def damage_after_publish(*args, **kwargs):
        entries = original(*args, **kwargs)
        if damage == "candidate-bytes":
            candidate.write_bytes(b"changed after archive\n")
        elif damage == "candidate-symlink":
            candidate.unlink()
            candidate.symlink_to(outside)
        else:
            host.archive.write_bytes(host.archive.read_bytes() + b"corrupt")
        return entries

    monkeypatch.setattr(completion, "_publish_archive", damage_after_publish)

    result = host.complete()

    cleanup = result.data["effects"]["cleanup"]
    assert cleanup["status"] == "conflict"
    assert str(host.archive) in cleanup["error"]
    if damage != "archive":
        assert relative in cleanup["error"]
        reason = "is a symlink" if damage == "candidate-symlink" else "differs from"
        assert reason in cleanup["error"]
    instructions = [
        action.action.instruction
        for action in result.next_actions
        if isinstance(action.action, ops.ManualAction)
    ]
    assert any(
        str(host.archive) in instruction
        and "indexed and archived bytes/type/mode" in instruction
        and (damage == "archive" or str(candidate) in instruction)
        for instruction in instructions
    )
    assert candidate.exists() or candidate.is_symlink()


@pytest.mark.parametrize(
    ("damage", "reason"),
    [
        ("candidate-bytes", "drift"),
        ("candidate-mode", "drift"),
        ("candidate-symlink", "symlink"),
    ],
)
def test_local_history_cleanup_candidate_conflicts_are_typed_by_reason(
    tmp_path, monkeypatch, damage, reason
) -> None:
    """AC-6 red: candidate conflicts carry path, archive and reason as fields."""
    from heddle.runtime import completion

    host, candidate, _relative, _content = _local_cleanup_fixture(tmp_path, monkeypatch)
    outside = host.state.parent / "reviews/operator-owned.txt"
    outside.write_text("operator owned\n")
    original_publish = completion._publish_archive
    original_cleanup = completion._cleanup
    raised: list[BaseException] = []

    def damage_after_publish(*args, **kwargs):
        entries = original_publish(*args, **kwargs)
        if damage == "candidate-bytes":
            candidate.write_bytes(b"changed after archive\n")
        elif damage == "candidate-mode":
            candidate.chmod(0o600)
        else:
            candidate.unlink()
            candidate.symlink_to(outside)
        return entries

    def observe_cleanup(*args, **kwargs):
        try:
            return original_cleanup(*args, **kwargs)
        except Exception as error:
            raised.append(error)
            raise

    monkeypatch.setattr(completion, "_publish_archive", damage_after_publish)
    monkeypatch.setattr(completion, "_cleanup", observe_cleanup)

    result = host.complete()

    (error,) = raised
    assert isinstance(error, completion.CleanupCandidateConflict)
    assert (error.path, error.archive, error.reason) == (
        candidate,
        host.archive,
        reason,
    )
    assert not isinstance(error, completion.CleanupArchiveConflict)
    assert result.data["retained_evidence"]["status"] == "archive-bound"
    assert error.repair_instruction() in [
        action.action.instruction
        for action in result.next_actions
        if isinstance(action.action, ops.ManualAction)
    ]


def test_local_history_reserved_authored_paths_cannot_be_disposable() -> None:
    """AC-5 red: authored workspace records cannot enter cleanup authority."""
    from heddle.contracts.review_assignments import review_attempt_document

    attempt = _temporary_attempt("plan.md", b"# Authored plan\n", 0o644)
    with pytest.raises(ValueError, match="reserved authored"):
        review_attempt_document(attempt)


def test_unknown_file_is_preserved_and_reported_by_cleanup_retry(
    tmp_path, monkeypatch
) -> None:
    """Survivor pin for AC-6 paired with the public local-retention red case."""
    host = final_host(tmp_path, monkeypatch)
    accepted = host.complete()
    assert accepted.ok and accepted.data["accepted"]
    host.commit_retention()

    unknown = host.state.parent / "operator-notes.bin"
    unknown_bytes = b"operator-owned, unindexed evidence\x00\xff\n"
    unknown.write_bytes(unknown_bytes)
    unknown.chmod(0o640)
    unknown_mode = unknown.stat().st_mode

    retry = host.complete()

    relative = unknown.relative_to(host.state.parent).as_posix()
    assert retry.ok and retry.data["effects"]["cleanup"]["status"] == "complete"
    assert relative in retry.data["effects"]["cleanup"]["preserved"]
    assert unknown.is_file()
    assert unknown.read_bytes() == unknown_bytes
    assert unknown.stat().st_mode == unknown_mode


def test_distinct_milestone_evidence_allows_native_implementation_exit(
    tmp_path, monkeypatch, run_cli
):
    from heddle.kernel.model import resolve_snapshot
    from heddle.kernel.project_config import load_project_config
    from heddle.kernel.reviews import gate_converged
    from heddle.runtime.readiness import assess_current_readiness
    from tests.tiering_review_helpers import (
        dispose,
        disposition,
        gate_command,
        provider_transport,
        review_content,
        runs,
    )

    host = final_host(
        tmp_path,
        monkeypatch,
        stage="implement",
        overrides={"milestone-review": entry("milestone-review")},
    )
    calls = provider_transport(monkeypatch, review_content("milestone-review"))
    for milestone_index in range(2):
        code, result = gate_command(run_cli, "run-gate", "milestone-review")
        assert code in (0, 4), result
        assert dispose(
            host.state,
            [
                disposition(
                    runs(host.state)[-1]["run_id"], "@coverage", status="settled"
                )
            ],
        ).ok
        sealed = execute(ops.MilestoneAdvance(feature=FEATURE))
        assert sealed.ok, sealed.to_envelope()
        if milestone_index == 0:
            promoted = execute(ops.MilestoneAdvance(feature=FEATURE))
            assert promoted.ok, promoted.to_envelope()
    config = load_project_config(host.root)
    snap = resolve_snapshot(config, FEATURE)
    bases = {d.evidence_basis for d in snap.state.review_assignments.dispositions}
    assert len(bases) == 2
    assert all(
        gate_converged(snap.state, "milestone-review", m.id)
        for m in snap.state.milestones
    )
    assert not assess_current_readiness(config, snap).blockers
    result = execute(ops.PhaseExit(feature=FEATURE))
    assert result.ok, result.to_envelope()
    assert yaml.safe_load(host.state.read_text())["stage"] == "peer-review"
    assert len(calls) == 2


@pytest.mark.parametrize("base", ["light", "full"])
def test_ac10_all_peer_gates_off_still_requires_current_acceptance_and_smoke(
    tmp_path, monkeypatch, base
):
    host = final_host(tmp_path, monkeypatch, base=base, verify_now=False)
    before = snapshot(host.root)
    missing = host.complete(dry_run=True)
    assert not missing.ok
    assert snapshot(host.root) == before
    verify(host.state, "m1", "m2", "acceptance", "smoke")
    accepted = host.complete()
    assert accepted.ok, accepted.to_envelope()
    assert accepted.data["accepted"]
    value = yaml.safe_load(host.state.read_text())
    assert value["completion"] is not None
    assert value["gates"] == []  # No substitute reviewer or invented pass.
    assert host.archive.is_file()


def test_ac10_changed_content_after_stage_entry_is_requalified_at_completion(
    tmp_path, monkeypatch
):
    host = final_host(tmp_path, monkeypatch)
    (host.root / "src/example.py").write_text("VALUE = 8\n")
    before = snapshot(host.root)
    refused = host.complete()
    assert not refused.ok
    assert snapshot(host.root) == before
    assert yaml.safe_load(host.state.read_text())["completion"] is None
    assert not host.archive.exists()


@pytest.mark.parametrize(
    "overlay,boundary", [(False, "peer-review"), (True, "robustness")]
)
def test_ac10_selected_overlay_moves_the_final_proof_boundary(
    tmp_path, monkeypatch, overlay, boundary
):
    from heddle.kernel.readiness import Boundary

    host = final_host(
        tmp_path, monkeypatch, stage="peer-review", overlay=overlay, verify_now=False
    )
    status = execute(ops.Status(feature=FEATURE))
    assert status.ok, status.to_envelope()
    assert status.data["effective_policy"]["final_verification_stage"] == boundary
    readiness = current_readiness(host.root, boundary=Boundary("peer-review", None))
    scopes = {verification.scope for verification in readiness.verifications}
    if overlay:
        assert "acceptance" not in scopes
    else:
        assert {"acceptance", "smoke"} <= scopes
        assert "verification-missing" in readiness.blockers


def test_ac10_declared_live_proof_and_user_owned_close_remain_independent(
    tmp_path, monkeypatch
):
    host = final_host(tmp_path, monkeypatch)
    value = yaml.safe_load(host.state.read_text())
    value["commands"]["live_e2e_test"] = "python3 tests/check.py"
    # This is a declared runtime proof scope, not authorization to call a provider.
    host.state.write_text(yaml.safe_dump(value, sort_keys=False))
    before = snapshot(host.root)
    refused = host.complete()
    assert (
        not refused.ok
        and "live" in (refused.error.message + refused.error.hint).lower()
    )
    assert snapshot(host.root) == before
    verify(host.state, "live")  # Exact inspected local assertion only.
    value = yaml.safe_load(host.state.read_text())
    value["authorizations"] = []
    value["authorized_through"] = "robustness"
    host.state.write_text(yaml.safe_dump(value, sort_keys=False))
    before = snapshot(host.root)
    refused = host.complete()
    assert not refused.ok
    assert snapshot(host.root) == before


def test_ac10_accepted_retry_repairs_effects_without_reopening_policy_or_proof(
    tmp_path, monkeypatch
):
    """Survivor pin for AC-6/AC-8: accepted retry does not reopen proof."""
    host = final_host(tmp_path, monkeypatch)
    original_replace = os.replace
    failed_effects = []

    def fail_stamp(source, target, *args, **kwargs):
        if Path(target) == host.spec:
            assert yaml.safe_load(host.state.read_text())["completion"] is not None
            failed_effects.append(str(target))
            raise OSError("injected accepted stamp publication failure")
        return original_replace(source, target, *args, **kwargs)

    original_spec = host.spec.read_bytes()
    with monkeypatch.context() as patch:
        patch.setattr(os, "replace", fail_stamp)
        accepted = host.complete()
    assert accepted.ok and accepted.data["accepted"], accepted.to_envelope()
    assert failed_effects == [str(host.spec)]
    assert accepted.data["effects"]["stamp"]["status"] == "conflict"
    assert host.spec.read_bytes() == original_spec
    value = yaml.safe_load(host.state.read_text())
    acceptance = value["completion"]
    proofs = value["verifications"]
    (host.root / "src/example.py").write_text("VALUE = 999\n")
    retry = host.complete()
    assert retry.ok, retry.to_envelope()
    after = yaml.safe_load(host.state.read_text())
    assert after["completion"] == acceptance
    assert after["verifications"] == proofs
    assert after["feature_policy"] == value["feature_policy"]
    assert retry.data["effects"]["stamp"]["status"] == "complete"
    assert host.spec.read_bytes() != original_spec
    assert host.archive.is_file()
    for operation in (
        ops.Status(feature=FEATURE),
        ops.Orient(feature=FEATURE),
        ops.Kickoff(feature=FEATURE),
        ops.Drive(feature=FEATURE),
    ):
        observed = execute(operation)
        assert observed.ok, observed.to_envelope()
        assert observed.data["effective_policy"] == retry.data["effective_policy"]
    assert yaml.safe_load(host.state.read_text())["completion"] == acceptance


def test_ac10_policy_amendment_cannot_launder_open_findings_at_completion(
    tmp_path, monkeypatch, run_cli
):
    from tests.structured_review_helpers import finding
    from tests.tiering_review_helpers import (
        dispose,
        disposition,
        gate_command,
        provider_transport,
        review_content,
        runs,
    )

    host = final_host(
        tmp_path,
        monkeypatch,
        stage="peer-review",
        overrides={"behavior-review": entry("behavior-review")},
    )
    calls = provider_transport(
        monkeypatch,
        review_content(
            "behavior-review", findings=[finding("BE-I1", classification="implement")]
        ),
    )
    code, result = gate_command(run_cli, "run-gate", "behavior-review")
    assert code in (0, 4), result
    origin = runs(host.state)[0]["run_id"]
    all_off = {
        role: entry(role, mode="off", limit=None, minimum_rounds=0) for role in ROLES
    }
    value = yaml.safe_load(host.state.read_text())
    amended = invoke(
        "FeaturePolicy",
        slug=FEATURE,
        payload=wire_policy(revision=2, overrides=all_off),
        expect_revision=value["revision"],
    )
    assert amended.ok, amended.to_envelope()
    # Authored terminal boundary models migrated complete-but-unaccepted work;
    # completion must requalify instead of trusting an earlier stage transition.
    value = yaml.safe_load(host.state.read_text())
    value["stage"] = "complete"
    host.state.write_text(yaml.safe_dump(value, sort_keys=False))
    before = snapshot(host.root)
    from heddle.driver.loop import _next_command
    from heddle.kernel.model import resolve_snapshot
    from heddle.kernel.project_config import load_project_config

    config = load_project_config(host.root)
    boundary = resolve_snapshot(config, FEATURE)
    routed = _next_command(config, boundary, None)
    # Drive must surface the same repair, without executing a completion session/call.
    assert hasattr(routed, "ok") and not routed.ok
    assert routed.error.code == "gate-not-converged"
    assert any(
        isinstance(row.action, ops.AuthoringAction)
        and row.action.work == "review-disposition"
        for row in routed.next_actions
    )
    refused = host.complete()
    assert not refused.ok
    assert "review" in (refused.error.message + refused.error.hint).lower()
    assert snapshot(host.root) == before
    closed = dispose(
        host.state,
        [
            disposition(origin, "BE-I1"),
            disposition(origin, "@coverage", status="settled"),
        ],
    )
    assert closed.ok and closed.data["closure"]["closed"], closed.to_envelope()
    accepted = host.complete()
    assert accepted.ok and accepted.data["accepted"], accepted.to_envelope()
    assert len(calls) == 1


def test_ac10_overlay_fix_requires_fresh_proof_at_robustness_before_close(
    tmp_path, monkeypatch, run_cli
):
    from tests.structured_review_helpers import finding
    from tests.tiering_review_helpers import (
        dispose,
        disposition,
        gate_command,
        provider_transport,
        review_content,
        runs,
    )

    host = final_host(tmp_path, monkeypatch, stage="robustness", overlay=True)
    calls = provider_transport(
        monkeypatch,
        review_content(
            "robustness-analysis",
            findings=[finding("finding-1", classification="implement")],
        ),
    )
    code, result = gate_command(run_cli, "run-gate", "robustness-analysis")
    assert code in (0, 4), result
    origin = runs(host.state)[0]["run_id"]
    source = host.root / "src/example.py"
    source.write_text("# Correction after the integration-failure review.\nVALUE = 7\n")
    closed = dispose(
        host.state,
        [
            disposition(origin, "finding-1"),
            disposition(origin, "@coverage", status="settled"),
        ],
    )
    assert closed.ok, closed.to_envelope()
    before = host.state.read_bytes()
    refused = execute(ops.PhaseExit(feature=FEATURE))
    assert not refused.ok
    assert "verif" in (refused.error.message + refused.error.hint).lower()
    assert host.state.read_bytes() == before
    verify(host.state, "m1", "m2", "acceptance", "smoke")
    advanced = execute(ops.PhaseExit(feature=FEATURE))
    assert advanced.ok, advanced.to_envelope()
    assert yaml.safe_load(host.state.read_text())["stage"] == "complete"
    accepted = host.complete()
    assert accepted.ok and accepted.data["accepted"], accepted.to_envelope()
    assert len(calls) == 1


def test_ac10_acceptance_binds_every_qualified_dual_assignment_source(
    tmp_path, monkeypatch, run_cli
):
    from tests.tiering_helpers import FABLE
    from tests.tiering_review_helpers import (
        dispose,
        disposition,
        gate_command,
        provider_transport,
        review_content,
        runs,
    )

    host = final_host(
        tmp_path,
        monkeypatch,
        overrides={"behavior-review": entry("behavior-review", secondary=FABLE)},
    )
    calls = provider_transport(monkeypatch, review_content("behavior-review"))
    for cli in ("codex", "claude"):
        code, result = gate_command(
            run_cli, "run-gate", "behavior-review", "--cli", cli
        )
        assert code in (0, 4), result
    sources = [row["run_id"] for row in runs(host.state)]
    closed = dispose(
        host.state,
        [disposition(run, "@coverage", status="settled") for run in sources],
    )
    assert closed.ok and closed.data["closure"]["closed"], closed.to_envelope()
    accepted = host.complete()
    assert accepted.ok and accepted.data["accepted"], accepted.to_envelope()
    fact = yaml.safe_load(host.state.read_text())["completion"]
    assert fact["review_run_ids"] == sources
    assert len(calls) == 2


def test_ac10_completed_milestone_open_duty_remains_at_next_milestone_boundary(
    tmp_path, monkeypatch, run_cli
):
    from heddle.kernel.reviews import gate_converged
    from heddle.kernel.state import parse_state_document
    from tests.structured_review_helpers import finding
    from tests.tiering_review_helpers import (
        dispose,
        disposition,
        gate_command,
        provider_transport,
        review_content,
        runs,
    )

    host = final_host(
        tmp_path,
        monkeypatch,
        stage="implement",
        overrides={"milestone-review": entry("milestone-review")},
    )
    calls = provider_transport(
        monkeypatch,
        review_content(
            "milestone-review", findings=[finding("MI-I1", classification="implement")]
        ),
    )
    code, result = gate_command(run_cli, "run-gate", "milestone-review")
    assert code in (0, 4), result
    origin = runs(host.state)[0]["run_id"]
    before = snapshot(host.root)
    refused = execute(ops.MilestoneAdvance(feature=FEATURE))
    assert not refused.ok
    readiness = current_readiness(host.root)
    assert any(row.scope == "m1" and row.run_id == origin for row in readiness.reviews)
    assert "gate-not-converged" in readiness.blockers
    assert any("m1" in row.reason for row in readiness.next_actions)
    assert snapshot(host.root) == before and len(calls) == 1
    closed = dispose(
        host.state,
        [
            disposition(origin, "MI-I1"),
            disposition(origin, "@coverage", status="settled"),
        ],
    )
    assert closed.ok and closed.data["closure"]["closed"], closed.to_envelope()
    first_basis = yaml.safe_load(host.state.read_text())["review_assignments"][
        "dispositions"
    ][-1]["evidence_basis"]
    sealed = execute(ops.MilestoneAdvance(feature=FEATURE))
    assert sealed.ok, sealed.to_envelope()
    promoted = execute(ops.MilestoneAdvance(feature=FEATURE))
    assert promoted.ok, promoted.to_envelope()
    code, result = gate_command(run_cli, "run-gate", "milestone-review")
    assert code in (0, 4), result
    second = runs(host.state)[-1]["run_id"]
    closed = dispose(
        host.state,
        [
            disposition(second, "MI-I1"),
            disposition(second, "@coverage", status="settled"),
        ],
    )
    assert closed.ok and closed.data["closure"]["closed"], closed.to_envelope()
    value = yaml.safe_load(host.state.read_text())
    second_basis = value["review_assignments"]["dispositions"][-1]["evidence_basis"]
    sealed = execute(ops.MilestoneAdvance(feature=FEATURE))
    assert sealed.ok, sealed.to_envelope()
    bases = (first_basis, second_basis)
    assert len(set(bases)) == 2
    state = parse_state_document(
        yaml.safe_load(host.state.read_text()), source=host.state
    )
    assert gate_converged(state, "milestone-review", "m1")
    assert gate_converged(state, "milestone-review", "m2")
    assert [receipt.scope for receipt in state.review_assignments.acceptances] == [
        "m1",
        "m2",
    ]
    assert len(calls) == 2
