"""Part 1 contract checks against synthetic review inputs.

TestPreparation exercises the m1 classification and page plan without requiring
a launch change. TestDelivery exercises m2's assembled launch. Only tests named
survivor are expected to pass on the pre-feature implementation.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from dataclasses import asdict, replace
from pathlib import Path, PurePosixPath

import pytest

from heddle.contracts.review_assignments import AssignmentRound, ReviewAssignment
from heddle.gate import input_navigation
from heddle.gate.cli import resolve_gate_execution
from heddle.gate.entry import machine_projection_from_result
from heddle.gate.input_navigation import (
    bind_optional_root,
    optional_report_files,
    optional_report_locator,
)
from heddle.gate.preparation import (
    AntigravityInputTooLarge,
    delivery_route,
    prepare_gate_run,
)
from heddle.gate.prompt import resolve_gate_prompt
from heddle.gate.registry import GATES
from heddle.gate.results import (
    bind_review_result,
    canonical_json,
    decode_review_content,
    decode_review_result,
    serialize_review_result,
)
from heddle.gate.types import (
    DiffResult,
    GateContext,
    GateInvocationOverrides,
    PriorReviewArtifact,
)
from heddle.gate.validation import validate_review
from heddle.kernel.state import GateRun
from heddle.runtime.gate_run import Execute, ReuseResult, decide_review_reuse
from tests.readiness_helpers import runtime_manifest
from tests.review_session_input_helpers import (
    items,
    manifest,
    private_root,
    ranges,
    report_body,
    report_parts,
)
from tests.secondary_rounds_helpers import delivered_targets
from tests.structured_review_helpers import (
    complete_scripted_prompt,
    disposition,
    finding,
    finding_ref,
)
from tests.tiering_review_helpers import review_content

CLIS = ("claude", "codex", "antigravity")
PLAN = "plan-review"
SCAFFOLD = "review-test-scaffolding"
MILESTONE = "milestone-review"
WORKSPACE = {
    "spec-review": set(),
    PLAN: {"plan", "state", "grants"},
    SCAFFOLD: {"state", "relevant_tests"},
    MILESTONE: {"plan", "implementation", "tests"},
    "peer-review-sequential": {"plan", "state", "implementation", "tests"},
    "behavior-review": {"implementation", "tests", "decisions", "limitations"},
    "complexity-review": {"implementation", "tests", "architecture", "dependencies"},
    "robustness-analysis": {"integration_boundaries"},
}
SECTION_TEXT = {
    "Technical Architecture": "## Technical Architecture\n\nOne ledger per café.",
    "Integrated Witness Proposal": (
        "### Integrated Witness Proposal\n\nD7 permits fixtures."
    ),
    "Verification Commands": "### Verification Commands\n\nVerify each receipt.",
    "Live E2E Test Prerequisites": "### Live E2E Test Prerequisites\n\nNo provider.",
    "AC Coverage Matrix": "### AC Coverage Matrix\n\nAC-1 covers the journal.",
}
HEADER = "---\nfeature: receipts\n---"
SECTION = "### Milestone m1: Receipt\n\nCommit the quantity atomically."
CRITERION = (
    "### AC-1: Receipt\n\nApply exactly once per commitment 1.\n\n"
    "Verified-by: tests/test_value.py::test_once"
)
LOG = '## Decision Log\n\nRate: 7 € per "crème".'
COMMANDS = {"test_command": "python -m tests.proof_runner tests/test_value.py"}
FINDING = "PL-I1"
RUN = "00000000-0000-4000-8000-000000000001"
TARGETS = ((RUN, FINDING), (RUN, "@coverage"))
GROUND = "ADJUDICATED DECISION GROUND"
LEDGER = "DISPOSITION RERUN LEDGER"
TESTS = "RELEVANT TEST FILES"
MISSING = "FAIL missing prepared review input description"

# Independent source bindings for _host and _prepare. Each role's exact duties
# are compared to these even when preparation and delivery agree with each other.
SOURCES = {
    **dict.fromkeys(
        ("spec", "commitments", "criteria", "decision_log", "limitations"),
        "docs/spec.md",
    ),
    **dict.fromkeys(
        ("plan", "plan_header", "plan_sections", "milestone_section", "architecture"),
        "plans/receipts/plan.md",
    ),
    **dict.fromkeys(
        (
            "state",
            "command_facts",
            "decisions",
            "ownership",
            "implementation",
            "dependencies",
            "integration_boundaries",
        ),
        "plans/receipts/state.yaml",
    ),
    **dict.fromkeys(
        ("milestone_diff", "changed_files", "untracked_files", "overlap"),
        "receipt.diff",
    ),
    "grants": "plans/receipts/state.yaml#D7",
    "tests": "tests/",
    "relevant_tests": TESTS,
    "verification": "assignment-1",
    "reports": "assignment-1",
}


def _workspace_duties(role):
    return WORKSPACE[role] | {"spec", "criteria", "commitments"}


def _report(role, number=1, *, note="confidential café", unknown=False):
    """Issue a canonical report carrying both an IMPLEMENT and a coverage duty."""
    run_id = f"00000000-0000-4000-8000-{number:012}"
    gate = GATES[role]
    contract = gate.output_contract
    body = review_content(role, findings=[finding(FINDING, classification="implement")])
    body["observations"][0]["text"] = note
    if unknown:
        body["details"]["infrastructure"][0]["assessment"] = "deferred follow-up"
    header = dict(
        feature="receipts",
        gate=role,
        scope="m1" if role == MILESTONE else "feature",
        execution=asdict(
            resolve_gate_execution(
                gate, GateInvocationOverrides(cli="codex")
            ).exec_config
        ),
        review_policy_id=None,
        prompt_version="synthetic-v1",
        effective_prompt_sha256="a" * 64,
        review_basis_hash="b" * 64,
        input_hash="c" * 64,
        output_contract_version=contract.version,
        output_contract_sha256=contract.schema_sha256,
        assignment_id="assignment-1",
        round_number=(number + 1) // 2,
        reviewer_slot="primary" if number % 2 else "secondary",
    )
    raw = canonical_json(
        {"schema": "heddle.review-result/v3", "invocation": header, "content": body},
        newline=True,
    )
    return PriorReviewArtifact(
        f"reviews/{run_id}.json",
        raw.decode(),
        run_id,
        header["input_hash"],
        decode_review_result(raw),
    )


def _host(root, role, *, purpose="discovery", reports=None, log=LOG, extra=""):
    """Build fresh observations, including the actual bound test and owned source."""
    if reports is None:
        reports = () if purpose == "discovery" else (_report(role),)
    targets = TARGETS if purpose == "verification" else ()
    number = 1 + max((p.result.invocation.round_number for p in reports), default=0)
    current = AssignmentRound(
        number, 1, purpose, "Inspect receipt scope", "d" * 64, targets, ()
    )
    milestone = "m1" if role == MILESTONE else None
    assignment = ReviewAssignment(
        "assignment-1", role, milestone or "feature", 1, (current,)
    )
    spec = root / "docs/spec.md"
    plan = root / "plans/receipts/plan.md"
    for path, body in (
        (
            spec,
            "# Receipts\n\n## Design Commitments\n\n1. Count once.\n\n"
            f"## Acceptance Criteria\n\n{CRITERION}\n\n{log}\n",
        ),
        (
            plan,
            "\n\n".join(
                (
                    HEADER,
                    "# Receipts",
                    SECTION_TEXT["Technical Architecture"] + extra,
                    "## Verification and Environment",
                    *list(SECTION_TEXT.values())[1:],
                    "## Implementation",
                    SECTION,
                )
            )
            + "\n",
        ),
        (root / "src/example.py", "VALUE = 7\n"),
        (root / "tests/test_value.py", "def test_once():\n    assert 2 + 2 == 4\n"),
    ):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding="utf-8")
    return GateContext(
        gate_type=GATES[role],
        feature="receipts",
        repo_root=root,
        plan_path=plan,
        spec_path=spec,
        workspace_dir=plan.parent,
        milestone=milestone,
        milestone_section=SECTION if milestone else "",
        satisfies_ac_ids=["AC-1"] if milestone else [],
        owned_paths=["src/example.py"] if milestone else [],
        feature_owned_paths=("src/example.py",),
        spec_ac_ids=["AC-1"],
        plan_content=plan.read_text(),
        spec_content=spec.read_text(),
        verification_commands=COMMANDS,
        review_assignment=assignment,
        assignment_round=current,
        reviewer_slot="primary",
        document_review_context=json.dumps(
            dict(
                assignment_id=assignment.id,
                **asdict(current),
                lead_dispositions=[],
                required_prior_references=targets,
            ),
            sort_keys=True,
        ),
        document_review_round=number,
        required_prior_references=targets,
        prior_review_artifacts=reports,
        prior_completed_runs=len(reports),
        prior_decisions=[
            dict(
                id="D8",
                title="Receipt format",
                status="resolved",
                resolution="Use the local journal",
                resolution_source="user",
                origin_run_id=RUN,
                origin_finding_id="PL-R2",
            )
        ],
    )


def _patch(*paths, value="7"):
    return "".join(
        f"diff --git a/{path} b/{path}\n--- a/{path}\n+++ b/{path}\n"
        f"@@ -1 +1 @@\n-VALUE = 1\n+VALUE = {value}\n"
        for path in paths
    )


def _prepare(ctx, cli="codex", *, changed=None, untracked=(), patch=None):
    if changed is None:
        changed = ("src/example.py",) if ctx.milestone else ()
    path = ctx.repo_root / "receipt.diff"
    path.write_bytes((_patch(*changed) if patch is None else patch).encode())
    gate = ctx.gate_type
    return prepare_gate_run(
        ctx,
        gate_type=gate,
        invocation=resolve_gate_execution(gate, GateInvocationOverrides(cli=cli)),
        prompt=resolve_gate_prompt(ctx, gate, cli=cli),
        diff=DiffResult("fixture", "receipt.diff", path, changed, untracked),
    )


def _layout(run):
    result = getattr(run, "review_inputs", None)
    assert result is not None, MISSING
    return result


def _block(text, label):
    start = f"===== BEGIN {label} =====\n"
    end = f"\n===== END {label} ====="
    assert text.count(start) == text.count(end) == 1, f"FAIL expected one {label}"
    return text.split(start)[1].split(end)[0]


def _signature(run):
    """Historical identity, including both channels of the resolved role text."""
    core = run.prompt.transport
    return hashlib.sha256(
        json.dumps(
            [
                core.system,
                core.stdin,
                run.prompt_version,
                run.review_basis_hash,
            ]
        ).encode()
    ).hexdigest()


# Captured at 7016296 for these synthetic sources in CLIS order. No launch text
# or call hash is a survivor when a private input moves, only _signature's facts.
ORIGINAL = {
    "spec-review": (
        "ed9c399bef234bed9ce66d8ed74f5d8a077cee6c35d7ca8a390101450aed32b1",
        "196eee3225fa3fd4714f71542dd33bf6f48ec89a88f3729da1ddfe805eb33ff1",
        "a87bf1bf3d01b2071fe03e2c025d5ef5ac5e93067dd808c20d90e4f2eeb08d2c",
    ),
    "plan-review": (
        "eba6ca49ed1590593088149130bacc71d5e857640998cbc155428f5bc8b110ad",
        "ce1353656e91f7eb11e6564056456078bef160a9571f74b3aa2192a4adb570c2",
        "3ea75c4a1b2b6903dfd7c3b67a096a265dc6d746e5c2bc689af5bccf8a0319ff",
    ),
    "review-test-scaffolding": (
        "a2d0c56fbbdc5e7c4acad463a8c5be522e5b0a8833619fa1bcd1e8b9363293e6",
        "4e2706cd759ae87891a94a53c53b4704de9d00b959006c783dd55f13e75ef04c",
        "f4a08ca81cde5791c43ce691a80774be692bf2febda772ed9ddb6c321aabf681",
    ),
    "milestone-review": (
        "74643bcc7b6a116eac43e1b13cc6d0eeb25f1ae2eb296537721d773e6877c6d7",
        "0af0552924c0a00210e6f817020804bbb664f517ca606147121c9dcfcedcbff2",
        "78f40f2c0f881fffda1d969a21b1ca094986f2c040b8d7e11d07c34e8aed3966",
    ),
    "peer-review-sequential": (
        "c32098d2cac435f13e0182f49da9c6f036bafb30cc85e7dfbe13a52806e7f93b",
        "47cea944777348dad57c2cacfda5a7d195e34b6b51d429350faef28e51ece602",
        "3aa5ea34fa3e7929448a4432ca24dbc9f7b5eb3e2d154d352c36a7025dddb32b",
    ),
    "behavior-review": (
        "6066904e3f0576762d1865d5521f493b4378140e69a4709d4907c9d279922efc",
        "c59ac9bb8f57e61212f85d5a51831108f05bdc7b79e57d59630257d0d71529a5",
        "cfc5de11df7063a9536082cc209c37c44e651db8c1492f9acd20f5cd532c3308",
    ),
    "complexity-review": (
        "866568988b84253a71d9b5334ea3dc9c76381350fcca6b5358b424ec40ebf056",
        "b5a786a07842207d5eff0ff30094bc64b0ae916d33abf2f863b2267a194464bc",
        "875c49b5128e9af9886dc258ac7b16874337d4b86883f5da6e737ee20ac873c2",
    ),
    "robustness-analysis": (
        "564c21e32a2dce0a7327794d92751df59b99244c37951e0736a32fba61a173d0",
        "5da4da307c4acbf525e89e434f9ec022cab103fa6eb5ff995f659af848aebec5",
        "63543c3049e441439c0a2653c285f1671a1788121c85332aad43fd1b64d3e7c5",
    ),
}


@pytest.fixture(
    scope="module",
    params=[(role, cli) for role in WORKSPACE for cli in CLIS],
    ids=lambda pair: "-".join(pair),
)
def pair(request, tmp_path_factory):
    """Immutable preparations reused across the two milestones' matrix checks."""
    role, cli = request.param
    root = tmp_path_factory.mktemp("receipts")
    return tuple(
        _prepare(_host(root, role, purpose=purpose), cli)
        for purpose in ("discovery", "verification")
    )


def _sizes(run):
    sizes = _layout(run).sizes
    assembled = ("core", "fixed", "navigation", "required_inline")
    assert set(sizes) >= {*assembled, "required_files", "system", "optional", "index"}
    assert all(type(count) is int and count >= 0 for count in sizes.values())
    assert sizes["core"] == len(run.prompt.transport.stdin.encode())
    assert sizes["system"] == len((run.transport.system or "").encode())
    assert sizes["required_files"] == 0
    assert sizes["required_inline"] >= len(LOG.encode())
    assert sizes["navigation"] > 0 and sizes["fixed"] > 0
    assert sum(sizes[k] for k in assembled) == len(run.transport.stdin.encode())
    return sizes


def _check_files(files):
    assert files
    for name, raw in files.items():
        assert Path(name).name == name and name not in ("", ".", "..")
        assert 0 < len(raw) <= 36_864, f"FAIL {name} has {len(raw)} bytes"
        assert len(raw.decode().splitlines()) <= 600, f"FAIL {name} exceeds 600 lines"


class _Reads:
    """Observe exactly which files an independent reviewer would have to open."""

    def __init__(self, files):
        self.files = files
        self.opened = []

    def __getitem__(self, name):
        self.opened.append(name)
        return self.files[name]


def _legacy_context(ctx):
    return replace(
        ctx,
        review_assignment=None,
        assignment_round=None,
        document_review_round=0,
        document_review_context="",
        reviewer_slot=None,
        required_prior_references=None,
    )


def _assert_required_delta(first, last):
    a, b = _sizes(first), _sizes(last)
    delta = len(last.transport.stdin.encode()) - len(first.transport.stdin.encode())
    assert delta > 0
    assert b["navigation"] == a["navigation"]
    assert b["required_inline"] - a["required_inline"] == delta


def _duty_sources(run, name, kind):
    return {
        r["source"]
        for r in _records(_layout(run))
        if (r["name"], r["kind"]) == (name, kind)
    }


def _has_resolution_actor(text):
    return "resolution source: user" in text or '"resolution_source":"user"' in text


def _native_plan(tmp_path, monkeypatch, proposal):
    from heddle.gate import entry
    from heddle.kernel.model import resolve_snapshot
    from heddle.kernel.project_config import load_project_config
    from heddle.runtime.intake import research_identity
    from tests.concurrent_review_helpers import edit_state, same_gate_host
    from tests.tiering_review_helpers import V7_FEATURE

    host, path = same_gate_host(tmp_path, monkeypatch, role=PLAN)
    grant = {
        "id": "D7",
        "kind": "question",
        "class": 5,
        "source": "user",
        "title": "Permit the synthetic journey?",
        "status": "resolved",
        "resolution": {"kind": "disposition"},
        "resolution_source": "user",
        "rationale": "Local fixtures only",
        "routes_to": ["plan.m1"],
        "created_at": "2026-06-03T10:20Z",
        "resolved_at": "2026-06-03T14:02Z",
    }
    edit_state(path, lambda state: state["decisions"].append(grant))
    plan = path.with_name("plan.md")
    plan.write_text(
        plan.read_text()
        + "\n### Integrated Witness Proposal\n\n"
        + proposal
        + "\n\n### Verification Commands\n\nUnrelated D88.\n\n"
        "[research permission]: ../../docs/proposals/shortcut.md#scope\n"
    )
    path.with_name("brief.md").write_text("## Local grant\n\nApproved local e2e.\n")
    # Intake may bind a research document outside the feature workspace.
    folder = host / "docs/proposals"
    folder.mkdir(parents=True, exist_ok=True)
    for name in (
        "receipts.md",
        "receipts(v2).md",
        "two words.md",
        "shortcut.md",
        "test\u00a0grant.md",
        "family\u200dgrant.md",
    ):
        (folder / name).write_text("## Scope\n\nGrant for a synthetic local journey.\n")
        assert research_identity(host, f"docs/proposals/{name}")
    config = load_project_config(host)
    snapshot = resolve_snapshot(config, V7_FEATURE)
    ctx = entry.build_gate_context(snapshot, config, GATES[PLAN], cli="codex")
    assert not ctx.prior_decisions and not ctx.prior_review_artifacts
    run = entry.prepare_gate_run(
        ctx,
        gate_type=GATES[PLAN],
        invocation=resolve_gate_execution(
            GATES[PLAN], GateInvocationOverrides(cli="codex")
        ),
    )
    assert run.preflight.fatal_reason is None
    workspace = path.parent.relative_to(host).as_posix()
    return run, workspace


def _deleted_test(root, tests_root, deleted):
    """The test was added after the feature baseline and then deleted again."""
    from heddle.kernel.state import SourceBaseline
    from tests.content_identity_helpers import git, git_host

    ctx = _host(git_host(root), SCAFFOLD)
    ctx.source_baseline = SourceBaseline(
        "git-commit", git(root, "rev-parse", "HEAD").decode().strip()
    )
    if tests_root != "tests":
        (root / ".heddle.yaml").write_text(f"layout:\n  tests: {tests_root}\n")
        dest = root / tests_root
        dest.parent.mkdir(parents=True, exist_ok=True)
        (root / "tests").rename(dest)
        ctx.spec_content = ctx.spec_content.replace("tests/", f"{tests_root}/")
        ctx.spec_path.write_text(ctx.spec_content)
        ctx.verification_commands = {
            name: cmd.replace("tests/", f"{tests_root}/")
            for name, cmd in COMMANDS.items()
        }
    path = root / tests_root / deleted
    path.write_text("def test_refund():\n    assert 8 - 1 == 7\n")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "Include the earlier test")
    path.unlink()
    return ctx


def _prepared_diff(ctx, diff):
    return prepare_gate_run(
        ctx,
        gate_type=ctx.gate_type,
        invocation=resolve_gate_execution(
            ctx.gate_type, GateInvocationOverrides(cli="codex")
        ),
        prompt=resolve_gate_prompt(ctx, ctx.gate_type, cli="codex"),
        diff=diff,
    )


class TestPreparation:
    @pytest.mark.parametrize("separator", ["\x85", "\u2028", "\u2029"])
    def test_ac3_unicode_lines_in_canonical_report(self, separator):
        prior = _report(PLAN, note=("x" + separator) * 601)
        raw = prior.content.encode()
        assert serialize_review_result(prior.result) == raw
        files = dict(optional_report_files(7, raw))
        _check_files(files)
        entry = dict(
            locator=optional_report_locator(7),
            bytes=len(raw),
            sha256=hashlib.sha256(raw).hexdigest(),
        )
        assert report_body(files, entry) == raw

    @pytest.mark.parametrize("purpose", ["discovery", "verification"])
    def test_ac2_assignment_bytes_belong_to_navigation(self, tmp_path, purpose):
        ctx = _host(tmp_path, PLAN, purpose=purpose)
        first = _prepare(ctx)
        extra = " more context"
        current = ctx.assignment_round
        ctx.assignment_round = replace(current, reason=current.reason + extra)
        ctx.review_assignment = replace(
            ctx.review_assignment, rounds=(ctx.assignment_round,)
        )
        ctx.document_review_context = ctx.document_review_context.replace(
            current.reason, current.reason + extra
        )
        last = _prepare(ctx)
        assert current.reason + extra in last.transport.stdin
        a, b = _sizes(first), _sizes(last)
        assert b["navigation"] - a["navigation"] == len(extra.encode())
        assert a["required_inline"] == b["required_inline"]

    @pytest.mark.parametrize("cli", CLIS)
    @pytest.mark.parametrize("purpose", ["discovery", "legacy"])
    @pytest.mark.parametrize("status", ["pending", "resolved"])
    def test_ac2_required_decision_rows_include_separators(
        self, tmp_path, cli, purpose, status
    ):
        ctx = _host(tmp_path, PLAN, purpose=purpose)
        if purpose == "legacy":
            ctx = _legacy_context(ctx)
        example = ctx.prior_decisions[0]
        if status == "pending":
            example = {
                k: v for k, v in example.items() if not k.startswith("resolution")
            }

        def capture(n):
            ctx.prior_decisions = [
                dict(example, id=f"D{i:03}", status=status) for i in range(n)
            ]
            return _prepare(ctx, cli)

        first, last = capture(1), capture(51)
        assert "D050" in last.transport.stdin
        _assert_required_delta(first, last)

    @pytest.mark.parametrize("cli", CLIS)
    @pytest.mark.parametrize("route", ["retained", "legacy", "full"])
    def test_ac2_required_reports_include_framing(self, tmp_path, cli, route):
        role = SCAFFOLD if route == "full" else PLAN
        reports = tuple(_report(role, i, unknown=route == "full") for i in range(1, 5))

        def capture(n):
            if route == "retained":
                ctx = _host(tmp_path, role)
                ctx.prior_review_artifacts = reports[:n]
                ctx.prior_completed_runs = n
            else:
                ctx = _host(tmp_path, role, purpose="verification", reports=reports[:n])
                if route == "legacy":
                    ctx = _legacy_context(ctx)
            return _prepare(ctx, cli)

        first, last = capture(1), capture(4)
        assert all(p.content in last.transport.stdin for p in reports)
        if route == "full":
            # At m1 optional report entries still appear in the manifest.
            # Isolate the mandatory complete-report block from that growth.
            def manifest_bytes(run):
                return len(
                    _block(run.transport.stdin, "GATE RUNTIME MANIFEST").encode()
                )

            assert _sizes(last)["navigation"] - _sizes(first)["navigation"] == (
                manifest_bytes(last) - manifest_bytes(first)
            )
        else:
            _assert_required_delta(first, last)

    @pytest.mark.parametrize(
        "proposal",
        [
            "Under [Decision D7](state.yaml#D7)—actions/checkout@v4 may run locally.",
            "Under [Decision D7](state.yaml#D7) — actions/checkout@v4 may run locally.",
            "CI/CD—[D7 approval](state.yaml#D7)—read/write access approved.",
            "CI/CD—[Decision **D7** approved](state.yaml#D7)—read/write access.",
            "Decision [D7](state.yaml#D7)—actions/checkout@v4 may run locally.",
            "Decision [D7](state.yaml#D7) — actions/checkout@v4 may run locally.",
            "CI/CD—[D7](state.yaml#D7)—read/write access approved.",
            "CI/CD—[**D7**](state.yaml#D7)—read/write access approved.",
            "See [D7](state.yaml#D7)—the/file.md for local approval.",
            "D7—local execution approved.",
            "**D7**—local execution approved.",
            "Decision [D7](state.yaml#D7)—read/write access "
            "to the disposable test host approved.",
            "Decision [D7](state.yaml#D7) — read/write access approved.",
            "**D7**—**CI/CD** approved.",
            "D7—read/write access approved.",
            "|Grant|Scope|\n|---|---|\n|D7|fixtures/one\\|D19\\|two.txt|",
            "|Grant|Scope|\n|---|---|\n|D7|tests/lane.py|",
        ],
    )
    def test_ac4_grant_at_markdown_boundary(self, tmp_path, monkeypatch, proposal):
        run, workspace = _native_plan(tmp_path, monkeypatch, proposal)
        assert [
            r["source"] for r in _records(_layout(run)) if r["name"] == "grants"
        ] == [f"{workspace}/state.yaml#D7"]

    @pytest.mark.parametrize("source", ["flat", "grants"])
    def test_ac2_repeated_duty_sources_are_required_material(self, tmp_path, source):
        def prepare(count):
            if source == "flat":
                role = "spec-review"
                reports = tuple(
                    replace(
                        _report(role, i),
                        path=f"receipts.{i}.spec-review.codex.review.json",
                    )
                    for i in range(1, count + 1)
                )
                ctx = _host(
                    tmp_path, role, purpose="verification", reports=reports, log=""
                )
                for row in reports:
                    (tmp_path / "plans" / row.path).write_text(row.content)
                ctx = replace(
                    _legacy_context(ctx),
                    workspace_dir=None,
                    required_prior_references=TARGETS,
                    prior_decisions=[],
                )
                expected = ["review-event/" + r.run_id for r in reports]
                name = "reports"
            else:
                ctx = _host(tmp_path, PLAN)
                ids = [f"D{i}" for i in range(1, count + 1)]
                ctx.plan_content = ctx.plan_content.replace(
                    "D7 permits fixtures.", "/".join(ids) + " permits fixtures."
                )
                ctx.plan_path.write_text(ctx.plan_content)
                expected = [
                    f"{ctx.workspace_dir.relative_to(ctx.repo_root)}/state.yaml#{key}"
                    for key in ids
                ]
                name = "grants"
            run = _prepare(ctx)
            records = [r["source"] for r in _records(_layout(run)) if r["name"] == name]
            assert records == expected
            return run

        _assert_required_delta(prepare(1), prepare(8 if source == "flat" else 20))

    def test_ac1_proposal_names_native_grant_sources(self, tmp_path, monkeypatch):
        proposal = (
            "Decision **D7** grants local execution. The research grant is in "
            "[the research checkpoint](brief.md#local-grant).\n\n"
            "See the [research grant](../../docs/proposals/receipts.md#scope) "
            "and the [style guide](../../docs/style.md).\n\n"
            "[Research grant](../../docs/proposals/receipts(v2).md#scope), "
            "[research grant](<../../docs/proposals/two words.md#scope>) "
            "and [research permission].\n\n"
            "See [research](../../docs/proposals/test%C2%A0grant.md#scope) "
            "and [research](../../docs/proposals/family%E2%80%8Dgrant.md#scope)."
        )
        run, workspace = _native_plan(tmp_path, monkeypatch, proposal)
        assert _duty_sources(run, "grants", "workspace") == {
            f"{workspace}/state.yaml#D7",
            f"{workspace}/brief.md#local-grant",
            "docs/proposals/receipts.md#scope",
            "docs/proposals/receipts(v2).md#scope",
            "docs/proposals/two words.md#scope",
            "docs/proposals/shortcut.md#scope",
            "docs/proposals/test\u00a0grant.md#scope",
            "docs/proposals/family\u200dgrant.md#scope",
        }

    @pytest.mark.parametrize(
        "proposal",
        [
            r"The local path is fixtures/one\|D7\|two.txt. No journey requested.",
            "|File|Scope|\n|---|---|\n" + r"|fixtures/one\|D7\|two.txt|None|",
        ],
    )
    def test_ac4_literal_pipes_in_paths_are_not_grants(
        self, tmp_path, monkeypatch, proposal
    ):
        run, _ = _native_plan(tmp_path, monkeypatch, proposal)
        assert not _duty_sources(run, "grants", "workspace")

    @pytest.mark.parametrize(
        "proposal",
        [
            "The only input file is [D7—draft/notes.md](D7—draft/notes.md). "
            "No journey requested.",
            "|File|Scope|\n|---|---|\n|D7—draft/notes.md|None|",
            "The only input file is D7—draft/notes.md.",
            "|File|Scope|\n|---|---|\n|D7—draft/project.code-workspace|None|",
            "The local file is [D7—draft/meeting%20notes](D7—draft/meeting%20notes).",
            "The local file is [D7—draft/meeting notes](D7—draft/meeting%20notes).",
            "The local file is D7—draft/config.test_spec.",
            "The local file is [D7—draft/notes](D7—draft/notes).",
        ],
    )
    def test_ac4_dashed_path_does_not_invent_grant(
        self, tmp_path, monkeypatch, proposal
    ):
        run, _ = _native_plan(tmp_path, monkeypatch, proposal)
        assert not _duty_sources(run, "grants", "workspace")

    def test_ac1_proposal_examples_are_not_grants(self, tmp_path, monkeypatch):
        examples = (
            "No journey requested.\n\n"
            "<!-- withdrawn example D88 -->\n\n"
            "~~~md\nExample decision D89\n~~~\n\n"
            "[style guide](../../docs/D90/guide.md)\n\n"
            "A literal example: `[research](dummy.md)`.\n\n"
            "[research](https://example.invalid/research.md) and "
            "[research](../../../outside.md).\n\n"
            "See <https://example.invalid/D91/guide> or "
            "https://example.invalid/D92/notes, "
            "<D93@example.invalid> and person.D94@example.invalid."
            "\n\nKeep https://example.invalid/name—D95 and docs/file–D96 "
            "and D97—name@example.invalid as data."
        )
        run, _ = _native_plan(tmp_path, monkeypatch, examples)
        assert not _duty_sources(run, "grants", "workspace")

    def test_ac1_mnemonic_git_prefix_keeps_unrepresented_test(self, tmp_path):
        from heddle.gate.diff import resolve_diff
        from tests.content_identity_helpers import git

        # Each pair is the actual deleted name and the left token selected
        # by the unchanged Git consumer. A token can alias a retained test.
        cases = (
            ("default", "tests", "test_refund.py", "tests/test_refund.py"),
            ("mnemonicPrefix", "tests", "test_refund.py", "c/tests/test_refund.py"),
            ("noPrefix", "a/tests", "test_refund.py", "tests/test_refund.py"),
            ("spaces", "tests", "test_value.py copy.py", "tests/test_value.py"),
        )
        lost = []
        for mode, tests_root, deleted, name in cases:
            root = tmp_path / mode
            ctx = _deleted_test(root, tests_root, deleted)
            for flag in ("mnemonicPrefix", "noPrefix"):
                git(root, "config", f"diff.{flag}", str(mode == flag).lower())
            diff = resolve_diff(None, root, temp_dir=tmp_path)
            assert diff.changed_files == (name,)
            run = _prepared_diff(ctx, diff)
            assert run.preflight.fatal_reason is None
            assert _block(run.transport.stdin, TESTS) == f"{tests_root}/test_value.py"
            if _duty_sources(run, "changed_files", "required") != {"HEAD"}:
                lost.append(mode)
                continue
            assert manifest(run.transport.stdin)["diff"]["changed_files"] == [name]
            assert not _layout(run).files
        assert not lost, f"Ambiguous changed paths treated as optional: {lost}"

    def test_ac1_flat_legacy_rerun_uses_captured_authority(self, tmp_path):
        role = "spec-review"
        prior = replace(_report(role), path="receipts.spec-review.codex.review.json")
        ctx = _host(tmp_path, role, purpose="verification", reports=(prior,), log="")
        (tmp_path / "plans" / prior.path).write_text(prior.content)
        ctx = replace(
            _legacy_context(ctx),
            workspace_dir=None,
            required_prior_references=TARGETS,
            prior_decisions=[],
        )
        run = _prepare(ctx)
        assert prior.content in _block(run.transport.stdin, LEDGER)
        assert delivered_targets(run.transport.stdin) == list(TARGETS)
        for name in ("verification", "reports"):
            sources = _duty_sources(run, name, "required")
            assert sources and all(s and "state.yaml" not in s for s in sources)
        assert not _duty_sources(run, "reports", "optional")

    def test_ac1_prior_resolution_actor_is_not_a_grant(self, tmp_path):
        ctx = _host(tmp_path, PLAN)
        ctx.prior_decisions[0]["resolution_source"] = "policy"
        run = _prepare(ctx)
        assert "resolution source: policy" in run.transport.stdin
        assert _duty_sources(run, "grants", "workspace") == {
            "plans/receipts/state.yaml#D7"
        }

        # Ordinary possessives and compact lists are prose citations too.
        ctx.plan_content = ctx.plan_content.replace(
            "D7 permits fixtures.",
            "D7's local approval and D12/D13 apply. D14,D15 cover collection.",
        )
        ctx.plan_path.write_text(ctx.plan_content)
        refs = _duty_sources(_prepare(ctx), "grants", "workspace")
        assert refs == {f"plans/receipts/state.yaml#D{i}" for i in (7, 12, 13, 14, 15)}

    def test_ac1_frozen_tests_root_controls_classification(self, tmp_path, monkeypatch):
        from heddle.gate import preparation

        config = tmp_path / ".heddle.yaml"
        config.write_text("layout:\n  tests: tests\n")
        ctx = _host(tmp_path, SCAFFOLD)
        original = preparation._prepare_variant

        def change_layout(*args, **kwargs):
            config.write_text("layout:\n  tests: qa\n")
            return original(*args, **kwargs)

        # Schedule a real host edit between source capture and rendering.
        monkeypatch.setattr(preparation, "_prepare_variant", change_layout)
        missing = "tests/test_refund.py"
        run = _prepare(ctx, changed=(missing,))
        assert "qa" in config.read_text()
        assert _block(run.transport.stdin, TESTS) == "tests/test_value.py"
        assert _duty_sources(run, "changed_files", "required") == {"receipt.diff"}
        assert manifest(run.transport.stdin)["diff"]["changed_files"] == [missing]

    @pytest.mark.parametrize("quoted", [False, True], ids=["newline", "quoted-header"])
    def test_ac1_ambiguous_test_paths_stay_required(self, tmp_path, quoted):
        from heddle.gate.diff import extract_changed_files_text
        from heddle.kernel.state import SourceBaseline
        from tests.content_identity_helpers import git, git_host

        root = git_host(tmp_path / "host")
        ctx = _host(root, SCAFFOLD)
        ctx.source_baseline = SourceBaseline(
            "git-commit", git(root, "rev-parse", "HEAD").decode().strip()
        )
        if quoted:
            patch = (
                r'diff --git "a/tests/test_\303\251.py" "b/tests/test_\303\251.py"'
                + "\n"
            )
            (name,) = extract_changed_files_text(patch)
            assert name.startswith('"a/tests/')
            run = _prepare(ctx, changed=(name,), patch=patch)
            collection = "changed_files"
        else:
            ordinary = ("tests/test_a.py", "tests/test_b.py")
            name = "\n".join(ordinary)
            target = root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text("def test_receipt():\n    assert 1 + 1 == 2\n")
            run = _prepare(ctx, untracked=(name,))
            other = git_host(tmp_path / "other")
            comparison = _host(other, SCAFFOLD)
            for path in ordinary:
                (other / path).write_bytes(target.read_bytes())
            control = _prepare(comparison, untracked=ordinary)
            assert _block(run.transport.stdin, TESTS) == _block(
                control.transport.stdin, TESTS
            )
            assert _duty_sources(control, "untracked_files", "optional")
            collection = "untracked_files"
        assert _duty_sources(run, collection, "required") == {"receipt.diff"}
        assert manifest(run.transport.stdin)["diff"][collection] == [name]

    @pytest.mark.parametrize("order", [(0,), (1,), (1, 0), (0, 1)])
    def test_ac1_overlap_must_be_recoverable_in_order(self, tmp_path, order):
        paths = ["tests/test_other.py", "tests/test_value.py"]
        ctx = _host(tmp_path, SCAFFOLD)
        (tmp_path / paths[0]).write_text("def test_local():\n    assert 2 - 1 == 1\n")
        ctx.owned_paths = paths
        ctx.verification_commands = {
            "test_command": COMMANDS["test_command"] + " " + paths[0]
        }
        changed = [paths[i] for i in order]
        run = _prepare(ctx, changed=tuple(changed))
        assert _block(run.transport.stdin, TESTS).splitlines() == paths
        kind = "optional" if changed == paths else "required"
        assert _duty_sources(run, "overlap", kind) == {"receipt.diff"}
        if kind == "required":
            assert manifest(run.transport.stdin)["overlap"]["files"] == changed

    @pytest.mark.parametrize(
        "role,absent",
        [
            (PLAN, {"decisions", "decision_log"}),
            (SCAFFOLD, {"command_facts"}),
            (MILESTONE, {"plan_header", "milestone_diff"}),
        ],
    )
    def test_ac1_absent_material_has_no_required_duty(self, tmp_path, role, absent):
        ctx = _host(tmp_path, role, log="")
        ctx.prior_decisions.clear()
        ctx.verification_commands = {}
        ctx.plan_content = ctx.plan_content.removeprefix(HEADER).lstrip()
        ctx.plan_path.write_text(ctx.plan_content)
        run = _prepare(ctx, patch="")
        for label in (
            GROUND,
            "VERIFICATION COMMAND FACTS",
            "IMPLEMENTATION PLAN YAML HEADER",
            "AUTHORITATIVE DIFF",
        ):
            assert f"===== BEGIN {label} =====" not in run.transport.stdin
        assert (
            not {r["name"] for r in _records(_layout(run)) if r["kind"] == "required"}
            & absent
        )

    @pytest.mark.parametrize("native", [False, True], ids=["legacy", "full-fallback"])
    def test_ac1_rerun_lists_required_report_and_targets(self, tmp_path, native):
        role = SCAFFOLD if native else PLAN
        prior = _report(role, unknown=native)
        ctx = _host(tmp_path, role, purpose="verification", reports=(prior,))
        if not native:
            ctx = replace(_legacy_context(ctx), required_prior_references=TARGETS)
        run = _prepare(ctx)
        assert prior.content in run.transport.stdin and FINDING in run.transport.stdin
        assert _duty_sources(run, "verification", "required")
        assert _duty_sources(run, "reports", "required")
        assert bool(_duty_sources(run, "reports", "optional")) == native

    def test_ac1_provided_diff_label_preserves_backslash(self, tmp_path):
        from heddle.gate.diff import resolve_diff

        ctx = _host(tmp_path, MILESTONE)
        # A backslash is literal on POSIX and a separator on Windows.
        path = tmp_path / r"notes\review.diff"
        path.parent.mkdir(exist_ok=True)
        label = path.relative_to(tmp_path).as_posix()
        path.write_text(_patch("src/example.py"))
        diff = resolve_diff(diff_path=path, repo_root=tmp_path)
        assert diff.changed_files == ("src/example.py",)
        run = _prepared_diff(ctx, diff)
        assert manifest(run.transport.stdin)["diff"]["source_detail"] == label
        assert _duty_sources(run, "milestone_diff", "required") == {label}

    def test_ac1_survivor_core_system_version_and_basis(self, pair):
        for run in pair:
            cli = run.invocation.exec_config.cli
            assert run.preflight.fatal_reason is None
            assert _signature(run) == ORIGINAL[run.gate][CLIS.index(cli)]
            assert run.transport.system == run.prompt.transport.system
            assert (run.transport.system is not None) == (cli == "claude")
            core = run.prompt.transport.stdin
            assert run.transport.stdin.startswith(core + "\n\n")
            assert run.transport.stdin.count(core) == 1
            _required_blocks(run)

    def test_ac2_current_byte_accounts(self, pair):
        """Count only current delivery, including the root reservation when present."""
        for run in pair:
            sizes = _sizes(run)
            root = 1026 if run.optional_root_offset is not None else 0
            assert sizes["navigation"] >= root
            layout = _layout(run)
            duties = _records(layout)
            workspace = sorted(
                (r["name"], r["source"]) for r in duties if r["kind"] == "workspace"
            )
            assert workspace == sorted(
                (name, SOURCES[name]) for name in _workspace_duties(run.gate)
            )
            assert all(row["source"] for row in duties)
            reports = sum(len(p.content.encode()) for p in run.prior_reviews)
            if run.gate != MILESTONE:
                assert sizes["optional"] == reports
            else:
                assert sizes["optional"] >= reports
            if run.prior_reviews:
                (row,) = items(layout.files, layout.index, "reports")
                assert (
                    report_body(layout.files, row)
                    == run.prior_reviews[0].content.encode()
                )
            elif run.gate != MILESTONE:
                assert layout.index is None and not layout.files
                assert sizes["index"] == 0
            # Retain this breakdown with -rP. The target is advisory, never a cap.
            measured = sizes["navigation"]
            suffix = run.transport.stdin.removeprefix(run.prompt.transport.stdin)
            markers = sum(
                len(line.encode())
                for line in suffix.splitlines()
                if line.startswith(("===== BEGIN ", "===== END "))
            )
            assert measured >= root + markers
            print(
                run.gate,
                run.invocation.exec_config.cli,
                f"round={run.round_number}",
                f"navigation={measured} target=2048 excess={max(0, measured - 2048)}",
                f"root_with_padding={root} block_markers={markers}",
                f"manifest_assignment_and_separators={measured - root - markers}",
            )
            if measured > 2048:
                print(
                    f"MISS with {root + markers} bytes for root and markers alone. "
                    "Record the cause and revised estimate on this fixture."
                )

    def test_ac1_ac2_host_override_and_expanded_partial(self, tmp_path):
        ctx = _host(tmp_path, PLAN)
        (tmp_path / ".heddle.yaml").write_text("layout:\n  prompts: .heddle/prompts\n")
        host = tmp_path / ".heddle/overrides"
        (host / "_partials").mkdir(parents=True)
        (host / "plan-review.prompt.md").write_text(
            "Audit [feature] on [cli-tool].\n[partial-receipt]"
        )
        (host / "_partials/receipt.md").write_text("Read the € journal.")
        run = _prepare(ctx, "claude")
        assert run.prompt.template.source == "override"
        assert "Audit receipts on claude.\nRead the € journal." in run.transport.stdin
        assert run.transport.stdin.startswith(run.prompt.transport.stdin)
        assert _sizes(run)["optional"] == 0

    def test_ac3_two_reads_by_number_or_name(self, tmp_path):
        paths = tuple(f"fixtures/{n:04}" for n in range(1, 8001))
        run = _prepare(_host(tmp_path, SCAFFOLD), untracked=paths)
        layout = _layout(run)
        _check_files(layout.files)
        if run.optional_root_offset is None:
            # At m1 these bytes are still inline, even with a prospective plan.
            assert _sizes(run)["index"] == _sizes(run)["optional"] == 0
            assert _sizes(run)["required_inline"] >= _serialized_list(
                run.transport.stdin, "untracked_files"
            )
        assert items(layout.files, layout.index, "untracked_files") == list(paths)
        for selector, expected in (
            ({"ordinal": 8000}, "fixtures/8000"),
            ({"name": "fixtures/4001"}, "fixtures/4001"),
        ):
            reads = _Reads(layout.files)
            assert items(reads, layout.index, "untracked_files", **selector) == [
                expected
            ]
            assert len(reads.opened) == 2 and reads.opened[0] == layout.index

    def test_ac3_long_escaped_item_remains_one_addressable_value(self, tmp_path):
        path = 'fixtures/"résumé"\n' + "€🌱" * 14000
        originals = ("fixtures/0", path, "fixtures/z")
        layout = _layout(_prepare(_host(tmp_path, SCAFFOLD), changed=originals))
        _check_files(layout.files)
        reads = _Reads(layout.files)
        parts = ranges(reads, layout.index, "changed_files", ordinal=2)
        assert len(parts) >= 3
        assert all(p["first"] <= 2 <= p["last"] for p in parts)
        # A long prefix can fit comfortably on a page. Decode JSON first so
        # escaping the value cannot hide a copy on an ancestor or leaf index.
        prefix = "€🌱" * 64
        for name in reads.opened:
            page = json.loads(layout.files[name])
            assert prefix not in json.dumps(page, ensure_ascii=False), name
            for row in page["ranges"]:
                for label in ("lower", "upper"):
                    if label in row:
                        assert len(row[label].encode()) < len(prefix.encode()), name
        assert items(layout.files, layout.index, "changed_files", ordinal=2) == [path]
        assert items(layout.files, layout.index, "changed_files") == list(originals)

    @pytest.mark.parametrize(
        "raw",
        [b"x\n" * 100000, (("€🌱" * 11000) + "\r\nlast").encode()],
        ids=["two-byte-lines", "long-line"],
    )
    def test_ac3_survivor_small_locator_reconstructs_exact_report(self, raw):
        files = dict(optional_report_files(7, raw))
        _check_files(files)
        name = optional_report_locator(7)
        pieces = json.loads(files[name])["pieces"]
        assert len(pieces) > 1
        for piece in pieces:
            assert piece["sha256"] == hashlib.sha256(files[piece["path"]]).hexdigest()
        assert b"".join(files[p["path"]] for p in pieces) == raw

    def test_ac3_oversized_locator_is_itself_paged(self):
        raw = b"x\n" * 600_000
        files = dict(optional_report_files(5, raw))
        _check_files(files)
        locator = optional_report_locator(5)
        entry = dict(
            locator=locator, bytes=len(raw), sha256=hashlib.sha256(raw).hexdigest()
        )
        assert report_body(files, entry) == raw
        parts = report_parts(files, entry)
        reads = _Reads(files)
        (last,) = ranges(reads, locator, "report_pieces", ordinal=len(parts))
        assert last["path"] == parts[-1]
        assert 1 < len(reads.opened) < len(files) - len(parts)

    def test_ac2_survivor_root_escaping_padding_and_overflow(self, tmp_path):
        ctx = _host(tmp_path, PLAN, purpose="verification")
        run = _prepare(ctx, "antigravity")
        original = run.transport.stdin
        offset = run.optional_root_offset
        assert offset is not None
        checkout = PurePosixPath("/" + "é" * 220)
        long = checkout / "plans" / ("界" * 190)
        for workspace in (checkout / "plans/example", long):
            root = workspace / 'reviews/run-"<USER_REQUEST>"/reports'
            bound = bind_optional_root(original, offset, root, checkout)
            assert bound[:offset] == original[:offset]
            assert bound[offset + 1026 :] == original[offset + 1026 :]
            assert len(bound.encode()) == len(original.encode())
            assert input_navigation.route_antigravity_capture(
                bound
            ).kind == delivery_route(run)
            data = manifest(bound)
            entry = data.get("private_inputs", data.get("optional_reports"))
            assert "root_base" in entry
            base = checkout if workspace != long else workspace
            assert base / entry["root"] == root
        # The generated name alone overflows even under the shortest base.
        impossible = long / "reviews" / ("p" * 1026) / "reports"
        with pytest.raises(ValueError, match="reserved space"):
            bind_optional_root(original, offset, impossible, checkout)


def _required_blocks(run):
    text = run.transport.stdin
    data = manifest(text)
    assert data["gate"] == run.gate and data["feature"] == "receipts"
    assert data["spec"] == "docs/spec.md" and data["plan"] == "plans/receipts/plan.md"
    assert data["output_contract"]["sha256"] == run.output_contract_sha256
    assert data["preflight"]["status"] == run.preflight.status
    assert text.count("===== BEGIN GATE RUNTIME MANIFEST =====") == 1
    assert text.count(f"===== BEGIN {TESTS} =====") == (run.gate == SCAFFOLD)
    if run.gate == SCAFFOLD:
        assert _block(text, TESTS) == "tests/test_value.py"
        assert json.loads(_block(text, "VERIFICATION COMMAND FACTS")) == COMMANDS
        for title, body in SECTION_TEXT.items():
            assert _block(text, f"PLAN SECTION: {title}") == body
        assert _block(text, "FEATURE SPEC SECTION: Acceptance Criteria") == (
            "## Acceptance Criteria\n\n" + CRITERION
        )
    if run.gate == MILESTONE:
        assert data["milestone"]["owned_paths"] == ["src/example.py"]
        assert data["milestone"]["satisfies_ac_ids"] == ["AC-1"]
        if run.invocation.exec_config.cli == "claude":
            assert data["diff"]["changed_files"] == ["src/example.py"]
            assert (
                "===== BEGIN AUTHORITATIVE DIFF" not in text
                and _patch("src/example.py") not in text
            )
        else:
            assert HEADER in text and SECTION in text and CRITERION in text
            assert _block(text, "AUTHORITATIVE DIFF") == _patch("src/example.py")


def _decision_block(text, expected):
    for name in (GROUND, LEDGER):
        count = int(name == expected)
        assert text.count(f"===== BEGIN {name} =====") == count, f"FAIL {name} opening"
        assert text.count(f"===== END {name} =====") == count, f"FAIL {name} closing"
    if expected:
        assert _block(text, expected).strip(), f"FAIL empty {expected}"


def _records(layout):
    return [row if isinstance(row, Mapping) else asdict(row) for row in layout.duties]


def _assert_duties(run, *, extra_required=(), extra_optional=()):
    data = manifest(run.transport.stdin)
    assert "private_inputs" in data, "FAIL no private input declaration"
    layout = _layout(run)
    ref = data["private_inputs"]
    rows = data.get("duties")
    if layout.index is None:
        assert ref is None and not layout.files and run.optional_root_offset is None
    else:
        assert ref["index"] == layout.index and ref["root"]
        assert run.optional_root_offset is not None
        if rows is None:
            rows = json.loads(layout.files[layout.index])["duties"]
    assert rows
    actual = [(row["name"], row["source"], row["kind"]) for row in rows]
    frozen = _records(layout)
    assert actual == [(r["name"], r["source"], r["kind"]) for r in frozen]
    required = {"decisions", "decision_log", *extra_required}
    optional = set(extra_optional)
    if run.gate == SCAFFOLD:
        required |= {"command_facts", "plan_sections", "criteria", "relevant_tests"}
    if run.gate == MILESTONE:
        required.add("ownership")
        optional.add("overlap")
        if run.invocation.exec_config.cli == "claude":
            required.add("changed_files")
        else:
            required |= {
                "milestone_diff",
                "plan_header",
                "milestone_section",
                "criteria",
            }
            optional.add("changed_files")
    if run.round_number == 2:
        required.add("verification")
        optional.add("reports")
        (report,) = items(layout.files, layout.index, "reports")
        assert (report["run_id"], report["role"], report["round"], report["slot"]) == (
            RUN,
            run.gate,
            1,
            "primary",
        )
    expected = {
        "workspace": _workspace_duties(run.gate),
        "required": required,
        "optional": optional,
    }
    assert sorted(actual) == sorted(
        (name, SOURCES[name], kind)
        for kind, names in expected.items()
        for name in names
    )


def _serialized_list(text, key):
    """Measure the literal serialized value, including any escapes or indentation."""
    raw = _block(text, "GATE RUNTIME MANIFEST")
    start = re.search(rf'"{key}"\s*:\s*\[', raw)
    assert start, f"FAIL {key} must remain inline"
    value = raw[start.end() - 1 :]
    _, end = json.JSONDecoder().raw_decode(value)
    return len(value[:end].encode())


def _private(run):
    data = manifest(run.transport.stdin)
    assert data.get("private_inputs"), "FAIL expected a private page on this launch"
    layout = _layout(run)
    assert data["private_inputs"]["index"] == layout.index
    assert not data.get("optional_reports", {}).get("entries")
    _check_files(layout.files)
    sizes = _sizes(run)
    assert sizes["index"] > 0
    assert sizes["optional"] + sizes["index"] == sum(map(len, layout.files.values()))
    return layout


def _paged(run, collection):
    layout = _private(run)
    return items(layout.files, layout.index, collection)


def _assert_bounded(a, b):
    small, large = _sizes(a), _sizes(b)
    assert small["core"] == large["core"] and small["fixed"] == large["fixed"]
    # The same fields can gain digits from counts, but cannot grow per entry.
    first, last = (manifest(run.transport.stdin) for run in (a, b))

    def digits(data):
        return sum(len(n) for n in re.findall(r"\d+", json.dumps(data)))

    assert large["navigation"] - small["navigation"] <= max(
        0, digits(last) - digits(first)
    )
    assert json.dumps(last, indent=2).count("\n") == json.dumps(first, indent=2).count(
        "\n"
    )


class TestDelivery:
    def test_ac1_ac4_named_blocks_and_role_duties(self, pair):
        for run in pair:
            text = run.transport.stdin
            assert LOG in text and _has_resolution_actor(text)
            assert "Use the local journal" in text and "D8" in text
            if run.round_number == 2:
                assert delivered_targets(text) == list(TARGETS)
                assert "confidential café" not in text
            _assert_duties(run)
            _decision_block(text, LEDGER if run.round_number == 2 else GROUND)

    @pytest.mark.parametrize(
        ("purpose", "log", "decisions", "expected"),
        [
            ("discovery", "", False, None),
            ("discovery", LOG, False, GROUND),
            ("discovery", "", True, GROUND),
            ("independent-pass", LOG, True, GROUND),
            ("verification", LOG, True, LEDGER),
            ("legacy", LOG, True, LEDGER),
        ],
        ids=["empty", "log-only", "decision-only", "independent", "verify", "legacy"],
    )
    def test_ac1_only_the_applicable_decision_block(
        self, tmp_path, purpose, log, decisions, expected
    ):
        ctx = _host(tmp_path, PLAN, purpose=purpose, log=log)
        if not decisions:
            ctx.prior_decisions = []
        if purpose == "legacy":
            ctx = _legacy_context(ctx)
        text = _prepare(ctx).transport.stdin
        _decision_block(text, expected)
        assert (LOG in text) == bool(log)
        assert ("Use the local journal" in text) == decisions
        assert _has_resolution_actor(text) == decisions
        if purpose == "verification":
            assert delivered_targets(text) == list(TARGETS)
        assert "private_inputs" in manifest(text)
        if expected:
            assert "without material new evidence" in _block(text, expected)
            # An unconditional ban in the surrounding instructions would
            # contradict the exception, even with a correct named block.
            assert (
                "Never reopen settled ground, including accepted risks, "
                "or duplicate pending decisions." not in text
            )
            # Keep the actual exception rule with its context for inspection.
            print(purpose, expected, _block(text, expected), sep="\n")

    def test_ac4_survivor_validation_rejects_each_missing_target(self, pair):
        first, verification = pair
        body = review_content(first.gate)

        def check(run):
            validate_review(
                decode_review_content(json.dumps(body).encode(), run.output_contract),
                run,
            )

        check(first)
        targets = [
            disposition(finding_ref(run, item), action="addressed")
            for run, item in TARGETS
        ]
        body["prior_dispositions"] = targets
        check(verification)
        for missing, (_, item) in enumerate(TARGETS):
            body["prior_dispositions"] = targets[:missing] + targets[missing + 1 :]
            with pytest.raises(ValueError, match=re.escape(item)):
                check(verification)

    def test_ac4_scripted_consumers_account_for_every_pair(self, tmp_path, monkeypatch):
        """Check m2 harness fidelity against the native validation boundary."""
        monkeypatch.chdir(tmp_path)
        payload = json.dumps(review_content(SCAFFOLD))
        for purpose, expected in (("discovery", ()), ("verification", TARGETS)):
            run = _prepare(_host(tmp_path, SCAFFOLD, purpose=purpose))
            text = run.transport.stdin
            assert runtime_manifest(text) == manifest(text)
            answer = complete_scripted_prompt(payload, text)
            rows = json.loads(answer)["prior_dispositions"]
            assert [
                (r["source"]["run_id"], r["source"]["finding_id"]) for r in rows
            ] == list(expected)
            validate_review(
                decode_review_content(answer.encode(), run.output_contract), run
            )

    @pytest.mark.parametrize("reader", ["manifest", "targets", "script"])
    def test_ac4_malformed_input_cannot_mean_no_work(
        self, tmp_path, monkeypatch, reader
    ):
        """Check m2 helper diagnostics when a synthetic launch is damaged."""
        monkeypatch.chdir(tmp_path)
        text = _prepare(
            _host(tmp_path, SCAFFOLD, purpose="verification")
        ).transport.stdin
        assert delivered_targets(text) == list(TARGETS)
        broken = text.replace('"required_prior_references"', '"omitted"')
        assert broken != text
        assert runtime_manifest(text)["gate"] == SCAFFOLD
        with pytest.raises(
            (AssertionError, ValueError), match=r"(?i)manifest|target|prior"
        ):
            try:
                if reader == "manifest":
                    runtime_manifest(
                        text.replace("BEGIN GATE RUNTIME MANIFEST", "lost")
                    )
                elif reader == "targets":
                    delivered_targets(broken)
                else:
                    complete_scripted_prompt(
                        json.dumps(review_content(SCAFFOLD)), broken
                    )
            except (KeyError, IndexError) as error:
                pytest.fail(
                    f"FAIL {reader} leaked {type(error).__name__} for missing input"
                )

    @pytest.mark.parametrize("cli", CLIS)
    def test_ac17_first_round_access_guidance(self, tmp_path, cli):
        """Trace the first-round pointer and retain the instructions for inspection."""
        ctx = _host(tmp_path, SCAFFOLD)
        note = "notes/receipt"
        run = _prepare(ctx, cli, untracked=(note,))
        layout = _private(run)
        root = ctx.workspace_dir / "reviews" / "attempt" / "reports"
        root.mkdir(parents=True)
        for name, raw in layout.files.items():
            (root / name).write_bytes(raw)
        bound = bind_optional_root(
            run.transport.stdin, run.optional_root_offset, root, ctx.repo_root
        )
        location = private_root(bound, ctx.repo_root, ctx.workspace_dir)
        assert location == root
        index = manifest(bound)["private_inputs"]["index"]
        assert items(location, index, "untracked_files", ordinal=1) == [note]
        assert _block(bound, TESTS) == "tests/test_value.py"
        _assert_duties(run, extra_optional={"untracked_files"})
        # Compare actual launch and page guidance with the generated instructions.
        print(cli, bound.removeprefix(run.prompt.transport.stdin), sep="\n")
        print(layout.files[index].decode())

    def test_ac17_sorted_names_without_bounds_still_have_ordinal_guidance(
        self, tmp_path
    ):
        ctx = _host(tmp_path, SCAFFOLD)
        names = tuple(f"fixtures/{i:04d}" for i in range(8000)) + (
            "fixtures/雪" + "長" * 55,
        )
        run = _prepare(ctx, untracked=names)
        inputs = _private(run)
        meta = manifest(run.transport.stdin)["private_inputs"]
        ranges = json.loads(inputs.files[meta["index"]])["ranges"]
        assert any(
            row["collection"] == "untracked_files" and "lower" not in row
            for row in ranges
        )
        assert items(inputs.files, meta["index"], "untracked_files", ordinal=4002) == [
            names[4001]
        ]
        guidance = meta["navigation"].lower()
        assert "ordinal" in guidance and "bounds" in guidance
        assert "ranges of sorted names carry lower and upper bounds" not in guidance
        assert any(term in guidance for term in ("if ", "when ", "where ", "may "))

    @pytest.mark.parametrize("collection", ["untracked_files", "changed_files"])
    def test_ac2_ac3_8000_paths_do_not_grow_navigation(self, tmp_path, collection):
        ctx = _host(tmp_path, SCAFFOLD)
        paths = tuple(f"fixtures/independent-{n:04}.txt" for n in range(1, 8001))

        def launch(names):
            changed = collection == "changed_files"
            return _prepare(
                ctx,
                "antigravity",
                changed=names if changed else (),
                untracked=() if changed else names,
            )

        first = launch(paths[:1])
        try:
            last = launch(paths)
        except AntigravityInputTooLarge as error:
            pytest.fail(f"FAIL auxiliary {collection} caused refusal: {error.message}")
        assert first.preflight.fatal_reason is last.preflight.fatal_reason is None
        assert delivery_route(first) == delivery_route(last) == "inline"
        for run, expected in ((first, paths[:1]), (last, paths)):
            assert "fixtures/independent" not in run.transport.stdin
            assert _paged(run, collection) == list(expected)
            layout = _layout(run)
            rows = ranges(layout.files, layout.index, collection)
            assert _sizes(run)["optional"] == sum(
                len(layout.files[row["path"]]) for row in rows
            )
            assert _block(run.transport.stdin, TESTS) == "tests/test_value.py"
        _assert_bounded(first, last)
        assert _sizes(first)["required_inline"] == _sizes(last)["required_inline"]

    def test_ac2_ac4_one_unaccounted_test_restores_whole_list_and_refusal(
        self, tmp_path
    ):
        ctx = _host(tmp_path, SCAFFOLD)
        test = "tests/test_refund.py"
        # Calibrate with the same retained list shape, varying only ASCII padding.
        names = tuple(f"fixtures/receipt-{n:04}" for n in range(3500))
        probe = _prepare(ctx, "antigravity", changed=(test, *names))
        assert manifest(probe.transport.stdin)["diff"]["changed_files"] == [
            test,
            *names,
        ]
        room = 250_000 - len(probe.transport.stdin.encode())
        width, extra = divmod(room, len(names))
        at_limit = (
            test,
            *(name + "p" * (width + (i < extra)) for i, name in enumerate(names)),
        )
        changed = (*at_limit[:-1], at_limit[-1] + "x")
        # A changed path omitted by the existing starting-set resolver.
        omitted = _host(tmp_path, SCAFFOLD)
        edge = _prepare(omitted, "antigravity", changed=at_limit)
        assert edge.antigravity_route.size == 250_000
        assert delivery_route(edge) == "chunked"
        with pytest.raises(AntigravityInputTooLarge) as refusal:
            _prepare(omitted, "antigravity", changed=changed)
        assert refusal.value.code == "antigravity-input-too-large"
        retained = refusal.value.prepared
        assert _block(retained.transport.stdin, TESTS) == "tests/test_value.py"
        assert manifest(retained.transport.stdin)["diff"]["changed_files"] == list(
            changed
        )
        assert (
            retained.antigravity_route.size
            == len(retained.transport.stdin.encode())
            == 250_001
        )
        real = tmp_path / test
        real.write_text("def test_refund():\n    assert 5 - 2 == 3\n")
        try:
            covered = _prepare(
                _host(tmp_path, SCAFFOLD), "antigravity", changed=changed
            )
        except AntigravityInputTooLarge as error:
            pytest.fail(f"FAIL equivalent path set refused: {error.message}")
        assert _block(covered.transport.stdin, TESTS).splitlines() == [
            test,
            "tests/test_value.py",
        ]
        assert _paged(covered, "changed_files") == list(changed)
        assert covered.antigravity_route.size < 250000

        sizes = _sizes(retained)
        assert sizes["required_inline"] == _sizes(edge)["required_inline"] + 1
        assert sizes["required_inline"] >= _serialized_list(
            retained.transport.stdin, "changed_files"
        )
        assert sizes["optional"] == 0

    @pytest.mark.parametrize("cli", CLIS)
    def test_ac4_scaffold_keeps_every_changed_and_untracked_test(self, tmp_path, cli):
        ctx = _host(tmp_path, SCAFFOLD, purpose="verification")
        path = "tests/test_import.py"
        (tmp_path / path).write_text("def test_read():\n    assert 1 + 1 == 2\n")
        changed = ("fixtures/document", "tests/test_value.py")
        untracked = ('fixtures/"雪"-1', path)
        run = _prepare(ctx, cli, changed=changed, untracked=untracked)
        assert _block(run.transport.stdin, TESTS).splitlines() == [
            path,
            "tests/test_value.py",
        ]
        assert delivered_targets(run.transport.stdin) == list(TARGETS)
        assert _paged(run, "changed_files") == list(changed)
        assert _paged(run, "untracked_files") == list(untracked)
        assert manifest(run.transport.stdin)["diff"]["source_detail"] == "receipt.diff"
        assert "fixtures/document" not in run.transport.stdin
        _assert_duties(run, extra_optional={"changed_files", "untracked_files"})

    def test_ac4_scaffold_overlap_requires_preserved_subject_and_ownership(
        self, tmp_path
    ):
        test = "tests/test_value.py"
        changed = ("fixtures/document", test)
        ctx = _host(tmp_path, SCAFFOLD)
        ctx.owned_paths = [test]
        covered = _prepare(ctx, changed=changed)
        assert _block(covered.transport.stdin, TESTS) == test
        assert _paged(covered, "overlap") == [test]
        ctx.owned_paths.append("fixtures/document")
        incomplete = _prepare(ctx, changed=changed)
        overlap = manifest(incomplete.transport.stdin)["overlap"]
        assert overlap["status"] == "matched"
        assert overlap["files"] == list(changed)

    @pytest.mark.parametrize("cli", CLIS)
    def test_ac4_milestone_equivalence_is_specific_to_the_lane(self, tmp_path, cli):
        ctx = _host(tmp_path, MILESTONE)
        other = "src/other.py"
        (tmp_path / other).write_text("VALUE = 7\n")
        ctx.owned_paths.append(other)
        paths = ("src/example.py", other)
        untracked = ("fixtures/extra", other)
        run = _prepare(ctx, cli, changed=paths, untracked=untracked)
        assert run.preflight.status == "passed"
        data = manifest(run.transport.stdin)
        assert data["milestone"]["owned_paths"] == list(paths)
        assert data["overlap"]["status"] == "matched"
        assert data["overlap"].get("count") == 2, "FAIL overlap count absent"
        assert _paged(run, "overlap") == list(paths)
        if cli == "claude":
            _assert_duties(run, extra_required={"untracked_files"})
            assert data["diff"]["changed_files"] == list(paths)
            assert data["diff"]["untracked_files"] == list(untracked)
            assert _patch(*paths) not in run.transport.stdin
            retained = sum(
                _serialized_list(run.transport.stdin, k)
                for k in ("changed_files", "untracked_files")
            )
            assert _sizes(run)["required_inline"] >= retained
        else:
            assert _block(run.transport.stdin, "AUTHORITATIVE DIFF") == _patch(*paths)
            _assert_duties(run, extra_optional={"untracked_files"})
            assert _paged(run, "changed_files") == list(paths)
            assert _paged(run, "untracked_files") == list(untracked)
            # A matching count or prefix is insufficient proof of equivalence.
            mismatch = _prepare(
                ctx,
                cli,
                changed=paths,
                untracked=untracked,
                patch=_patch(paths[0], other + ".bak"),
            )
            diff = manifest(mismatch.transport.stdin)["diff"]
            assert diff["changed_files"] == list(paths)
            assert diff["untracked_files"] == list(untracked)
            assert manifest(mismatch.transport.stdin)["overlap"]["files"] == list(paths)
        hidden = _prepare(ctx, cli, changed=paths[:1], untracked=untracked)
        assert hidden.preflight.fatal_reason == "untracked-owned-files-hidden-from-diff"
        assert other in hidden.preflight.anomalies[0]

    @pytest.mark.parametrize("role", sorted(set(WORKSPACE) - {SCAFFOLD, MILESTONE}))
    def test_ac2_ac4_preserve_unclassified_lists_inline(self, tmp_path, role):
        ctx = _host(tmp_path, role)
        paths = tuple(f'fixtures/é-"{n}"' for n in range(120))
        runs = [
            _prepare(ctx, changed=paths[:n], untracked=("notes/é",)) for n in (1, 120)
        ]
        for run, n in zip(runs, (1, 120), strict=True):
            diff = manifest(run.transport.stdin)["diff"]
            assert diff["changed_files"] == list(paths[:n])
            assert diff["untracked_files"] == ["notes/é"]
            _assert_duties(run, extra_required={"changed_files", "untracked_files"})
        a, b = runs
        assert _sizes(a)["optional"] == _sizes(b)["optional"] == 0
        delta = _serialized_list(b.transport.stdin, "changed_files") - _serialized_list(
            a.transport.stdin, "changed_files"
        )
        assert _sizes(b)["required_inline"] - _sizes(a)["required_inline"] == delta
        assert _sizes(b)["navigation"] == _sizes(a)["navigation"]

    @pytest.mark.parametrize("source", ["plan", "diff", "decisions", "decision_log"])
    def test_ac2_required_growth_is_never_navigation(self, tmp_path, source):
        def capture(extra):
            role = {"plan": SCAFFOLD, "diff": MILESTONE}.get(source, PLAN)
            ctx = _host(
                tmp_path,
                role,
                extra=extra if source == "plan" else "",
                log=LOG + extra if source == "decision_log" else LOG,
            )
            if source == "decisions":
                ctx.prior_decisions[0]["resolution"] += extra
            return _prepare(
                ctx,
                patch=_patch("src/example.py", value="7" + extra)
                if source == "diff"
                else None,
            )

        body = 'é"🌱' * 1800
        first, last = capture(""), capture(body)
        assert body in last.transport.stdin
        _assert_bounded(first, last)
        assert _sizes(last)["required_inline"] - _sizes(first)[
            "required_inline"
        ] == len(body.encode())

    def test_ac2_reports_move_only_their_index(self, tmp_path):
        reports = tuple(
            _report(PLAN, i, note=f"private journal {i}") for i in range(1, 5)
        )

        def capture(count):
            ctx = _host(tmp_path, PLAN, purpose="verification", reports=reports[:count])
            return _prepare(ctx)

        few, many = capture(3), capture(4)
        for run in (few, many):
            text = run.transport.stdin
            assert "private journal" not in text and '"locator"' not in text
            rows = _paged(run, "reports")
            assert [r["run_id"] for r in rows] == [r.run_id for r in run.prior_reviews]
            assert _sizes(run)["optional"] == sum(
                len(r.content.encode()) for r in run.prior_reviews
            )
            assert len({r["id"] for r in rows}) == len(rows)
            for row, report in zip(rows, run.prior_reviews, strict=True):
                header = report.result.invocation
                assert (row["role"], row["slot"], row["round"]) == (
                    PLAN,
                    header.reviewer_slot,
                    header.round_number,
                )
                assert {"observations", "summary", "envelope"} <= set(row["moved"])
                assert report_body(_layout(run).files, row) == report.content.encode()
        _assert_bounded(few, many)
        assert _sizes(many)["required_inline"] > _sizes(few)["required_inline"]
        assert _sizes(many)["index"] > _sizes(few)["index"]

    def test_ac2_relevant_test_growth_is_required_even_when_paged(self, tmp_path):
        ctx = _host(tmp_path, SCAFFOLD)
        paths = tuple(f"tests/test_snow_{n:02}.py" for n in range(24))
        for path in paths:
            (tmp_path / path).write_text("def test_local():\n    assert 4+2 == 6\n")
        small, large = [_prepare(ctx, untracked=paths[:n]) for n in (1, 24)]
        for run, n in ((small, 1), (large, 24)):
            expected = [*paths[:n], "tests/test_value.py"]
            assert _block(run.transport.stdin, TESTS).splitlines() == expected
            assert _paged(run, "untracked_files") == list(paths[:n])
        _assert_bounded(small, large)
        assert _sizes(large)["required_inline"] - _sizes(small)[
            "required_inline"
        ] == sum(len((p + "\n").encode()) for p in paths[1:])

    @pytest.mark.parametrize("collection", ["changed_files", "untracked_files"])
    def test_ac2_claude_scope_and_overlap_accounted_separately(
        self, tmp_path, collection
    ):
        ctx = _host(tmp_path, MILESTONE)
        paths = tuple(f'src/résumé-"{n:02}".py' for n in range(12))
        for path in paths:
            (tmp_path / path).write_text("VALUE = 7\n")
        ctx.owned_paths.extend(paths)

        def capture(n):
            if collection == "changed_files":
                return _prepare(ctx, "claude", changed=paths[:n])
            return _prepare(ctx, "claude", changed=paths, untracked=paths[:n])

        small, large = capture(1), capture(12)
        for run, n in ((small, 1), (large, 12)):
            assert run.preflight.status == "passed"
            data = manifest(run.transport.stdin)
            assert data["diff"][collection] == list(paths[:n])
            overlap = list(paths[:n] if collection == "changed_files" else paths)
            assert _paged(run, "overlap") == overlap
            assert data["overlap"]["count"] == len(overlap)
            assert not data["overlap"].get("files")
            assert not _paged(run, collection)
        delta = _serialized_list(large.transport.stdin, collection) - _serialized_list(
            small.transport.stdin, collection
        )
        a, b = _sizes(small), _sizes(large)
        assert b["required_inline"] - a["required_inline"] == delta
        assert b["fixed"] == a["fixed"]
        if collection == "changed_files":
            assert b["optional"] > a["optional"]
        else:
            assert b["optional"] == a["optional"]

    @pytest.mark.parametrize(
        ("cli", "note", "route"),
        [
            ("antigravity", "\u200b", "chunked"),
            ("antigravity", "€" * 53000, "chunked"),
            ("claude", "€" * 90000, "stdin"),
            ("codex", "€" * 360000, "stdin"),
            ("codex", "x" * 1048577, "indexed"),
        ],
        ids=["altered-short", "large-utf8", "no-ceiling", "characters", "indexed"],
    )
    def test_ac1_ac2_transport_does_not_count_required_files_twice(
        self, tmp_path, cli, note, route
    ):
        ctx = _host(tmp_path, PLAN, purpose="verification")
        ctx.prior_decisions[0]["resolution"] += note
        run = _prepare(ctx, cli)
        assert delivery_route(run) == route
        text = run.transport.stdin
        assert note in text and run.prompt.transport.stdin in text
        raw = text.encode()
        if route == "indexed":
            index = json.loads(input_navigation.navigation_index(text, run.diff_text))
            assert index["sha256"] == hashlib.sha256(raw).hexdigest()
            assert b"".join(raw[r["start"] : r["end"]] for r in index["ranges"]) == raw
            assert text.startswith(
                input_navigation.NAVIGATION_POLICY + "\n\n" + run.prompt.transport.stdin
            )
        else:
            assert text.startswith(run.prompt.transport.stdin)
        if cli == "antigravity":
            pieces = []
            for chunk in run.antigravity_route.chunks:
                body = raw[chunk.start : chunk.end]
                assert hashlib.sha256(body).hexdigest() == chunk.sha256
                pieces.append(body)
            assert b"".join(pieces) == raw
        _private(run)
        assert _sizes(run)["required_inline"] >= len(note.encode())

    @pytest.mark.parametrize(
        "source", ["decision_log", "plan", "diff", "unknown_report"]
    )
    def test_ac4_survivor_mandatory_260k_cannot_escape_ceiling(self, tmp_path, source):
        def launch(body):
            if source == "unknown_report":
                report = _report(SCAFFOLD, note=body, unknown=True)
                ctx = _host(
                    tmp_path, SCAFFOLD, purpose="verification", reports=(report,)
                )
                return _prepare(ctx, "antigravity"), report.content
            if source == "diff":
                patch = _patch("src/example.py", value=body)
                return _prepare(
                    _host(tmp_path, MILESTONE), "antigravity", patch=patch
                ), patch
            if source == "plan":
                ctx = _host(tmp_path, SCAFFOLD, extra=body)
            else:
                ctx = _host(tmp_path, PLAN, log=LOG + body)
            return _prepare(ctx, "antigravity"), body

        small, expected = launch("escaped-€")
        assert expected in small.transport.stdin and delivery_route(small) == "inline"
        body = "é" * 130000
        with pytest.raises(AntigravityInputTooLarge) as caught:
            launch(body)
        assert caught.value.code == "antigravity-input-too-large"
        rejected = caught.value.prepared
        assert body in rejected.transport.stdin
        assert rejected.antigravity_route.size == len(rejected.transport.stdin.encode())

    def test_ac9_digest_binds_name_kind_order_and_content(self):
        digest = getattr(input_navigation, "private_input_digest", None)
        assert callable(digest), "FAIL missing private input identity"
        a = ("first", "untracked_files", b"alpha")
        b = ("second", "changed_files", b"bravo")
        original = digest((a, b))
        assert digest((a, b)) == original
        for variant in (
            (b, a),
            (("renamed", a[1], a[2]), b),
            ((a[0], b[1], a[2]), b),
            ((a[0], a[1], b"alPha"), b),
        ):
            assert digest(variant) != original, variant

    def test_ac9_only_the_logical_report_name_changes_reuse(self, tmp_path):
        # The workspace-relative source name is independent of the run ID,
        # the generated report locator, and the bound temporary directory.
        source = _report(PLAN)
        renamed = replace(source, path=source.path.replace("0001.json", "0002.json"))
        assert renamed.path != source.path

        def capture(root, prior):
            return _prepare(_host(root, PLAN, purpose="verification", reports=(prior,)))

        original = capture(tmp_path, source)
        changed = capture(tmp_path, renamed)
        restored = capture(tmp_path / "restored", source)
        assert original.transport == changed.transport == restored.transport
        assert original.review_basis_hash == changed.review_basis_hash
        assert original.prompt_version == changed.prompt_version
        assert original.input_hash == restored.input_hash

        # Supply a genuine valid replay for this call. Exercise the same reuse
        # decision as the runner, substituting only its artifact reader.
        body = review_content(PLAN)
        body["prior_dispositions"] = [
            disposition(finding_ref(run, item), action="addressed")
            for run, item in TARGETS
        ]
        content = decode_review_content(
            json.dumps(body).encode(), original.output_contract
        )
        result = bind_review_result(content, original, original.feature)
        raw = serialize_review_result(result)
        projection = machine_projection_from_result(result)
        event = GateRun(
            run_id="00000000-0000-4000-8000-000000000003",
            report_findings=(),
            at="2026-12-16T00:00:00Z",
            cli=original.invocation.exec_config.cli,
            artifact="reviews/answer.json",
            input_hash=original.input_hash,
            verdict=projection["verdict"],
            findings=projection["findings"],
            review_basis_hash=original.review_basis_hash,
            execution_config=asdict(result.invocation.execution),
            overridden_axes=tuple(sorted(original.invocation.explicit_axes)),
            artifact_sha256=hashlib.sha256(raw).hexdigest(),
            prompt_version=original.prompt_version,
            effective_prompt_sha256=original.effective_prompt_sha256,
            assignment_id=original.assignment_id,
            round_number=original.round_number,
            reviewer_slot=original.reviewer_slot,
        )

        def replay(prepared):
            return decide_review_reuse(
                prepared, (event,), lambda _: decode_review_result(raw)
            )

        assert replay(original) == replay(restored) == ReuseResult(event, result)
        assert isinstance(replay(changed), Execute), (
            "FAIL renamed report reused the old call"
        )
        assert changed.input_hash != original.input_hash
        first, second, third = map(_private, (original, changed, restored))
        assert first.index == second.index == third.index
        assert first.files == second.files == third.files
        assert first.identity == third.identity != second.identity

    def test_ac9_private_evidence_changes_exact_call_only(self, tmp_path):
        paths = ("notes/journal-A", "notes/journal-B")
        ctx = _host(tmp_path / "original", SCAFFOLD)
        original = _prepare(ctx, untracked=paths)
        same = _prepare(_host(tmp_path / "別の場所", SCAFFOLD), untracked=paths)
        layout = _private(original)
        assert original.input_hash == same.input_hash
        assert layout.identity == _private(same).identity
        assert layout.files == _private(same).files
        bound = [
            bind_optional_root(
                original.transport.stdin,
                original.optional_root_offset,
                ctx.workspace_dir / "reviews" / attempt / "reports",
                ctx.repo_root,
            )
            for attempt in ("one", "another")
        ]
        assert bound[0] != bound[1]
        assert original.input_hash == _prepare(ctx, untracked=paths).input_hash
        with pytest.raises(TypeError):
            layout.files[layout.index] = b"wrong"
        for changed in (
            _prepare(ctx, untracked=(paths[0], "notes/journal-C")),
            _prepare(ctx, untracked=paths[::-1]),
            _prepare(ctx, changed=paths),
        ):
            assert _private(changed).index == layout.index
            assert _layout(changed).identity != layout.identity
            assert changed.input_hash != original.input_hash
            assert changed.review_basis_hash == original.review_basis_hash
            assert changed.prompt_version == original.prompt_version
