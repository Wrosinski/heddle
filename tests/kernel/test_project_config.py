"""
Config-loader contract tests — milestone foundation.

Covers: AC-1 (loader parses both fixture halves), AC-2 (defaults,
diagnostics, discovery, wrong-type failures), AC-3 (TESTS_ROOT seam retired;
this repo's .heddle.yaml carries the §A2 host policy values).
Behavior contract: reader-kernel-read-model

preimplementation state: imports heddle.kernel.project_config, which does not exist
until
foundation — collection errors are the expected pre-implementation signal
(pattern red-phase-always-green-scaffolding: the current milestone's tests
bite directly).

Expected values are transcribed literals from the Feature Spec (pinned
defaults table, the fixture halves, the repo .heddle.yaml literal in the
Decision Log) — never derived from the loader under test
(pattern contract-value-citation-lock).
"""

from __future__ import annotations

import os
import stat
from pathlib import Path

import pytest

from heddle.kernel import KernelError
from heddle.kernel.project_config import (
    MISSING_PROJECT_ROOT,
    LayoutConfig,
    find_project_root,
    find_project_root_from_cwd,
    load_project_config,
)

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
FIXTURES_ROOT = REPO_ROOT / "tests" / "fixtures"
TINY = FIXTURES_ROOT / "workspaces" / "tiny"
GOLDEN = FIXTURES_ROOT / "workspaces" / "golden"
CONFIGS = FIXTURES_ROOT / "configs"

# Pinned defaults table (Feature Spec §Conceptual Design, Decision Log
# "Config loader defaults") — transcribed, not imported.
DEFAULT_LAYOUT = LayoutConfig(
    specs="docs/features",
    plans="plans",
    prompts=".heddle/prompts",
    schemas=".heddle/schemas",
    tests="tests",
    source="src",
)


class TestAC1ConfigParsesBothHalves:
    """AC-1: tiny (minimal + defaults) and golden (every configuration section, typed
    exactly, file order preserved). Zero diagnostics on both."""

    def test_tiny_minimal_half(self):
        config = load_project_config(TINY)
        assert config.root == TINY
        # tiny declares all six layout keys explicitly (= the defaults shape).
        assert config.layout == DEFAULT_LAYOUT
        assert dict(config.commands) == {"test": "pytest -q"}
        # Absent sections per the pinned defaults table.
        assert dict(config.agents) == {}
        assert config.gates_enabled is None
        assert config.diagnostics == ()

    def test_golden_full_half(self):
        config = load_project_config(GOLDEN)
        assert config.root == GOLDEN
        assert config.layout == LayoutConfig(
            specs="docs/features",
            plans="plans",
            prompts=".heddle/prompts",
            schemas=".heddle/schemas",
            tests="src/tests",
            source="src/example",
        )
        assert dict(config.commands) == {
            "test": "poetry run pytest -q -n auto",
            "lint": "poetry run flake8",
            "typecheck": "poetry run mypy --config-file=pyproject.toml",
        }
        assert dict(config.agents) == {"claude": True, "codex": True}
        # gates.enabled in file order — direct tuple equality, never sorted
        # (assertion-tightness rule).
        assert config.gates_enabled == (
            "spec-review",
            "plan-review",
            "review-test-scaffolding",
            "milestone-review",
            "peer-review-sequential",
            "behavior-review",
            "complexity-review",
            "robustness-analysis",
        )
        assert config.diagnostics == ()


class TestAC2DefaultsDiagnosticsDiscovery:
    """AC-2: the synthetic config corpus (tests/fixtures/configs/ — see its
    README coverage map) plus root discovery."""

    def test_empty_config_applies_full_defaults(self):
        # AC-2 (a): empty file ⇒ the full pinned defaults table.
        config = load_project_config(CONFIGS / "empty")
        assert config.layout == DEFAULT_LAYOUT
        assert dict(config.commands) == {}
        assert dict(config.agents) == {}
        assert config.gates_enabled is None
        assert dict(config.checkpoints) == {
            "specification": True,
            "review_changes": True,
        }
        assert config.diagnostics == ()

    def test_unknown_keys_are_advisory_diagnostics(self):
        # AC-2 (b): unknown section `ci` + unknown layout key `docs` — loads
        # successfully, one advisory config-unknown-key diagnostic per key.
        config = load_project_config(CONFIGS / "unknown-keys")
        assert config.layout.tests == "tests"  # the declared key still lands
        assert len(config.diagnostics) == 2, (
            "FAIL: expected exactly one config-unknown-key diagnostic per "
            "unknown key (one section, one layout key)"
        )
        for diagnostic in config.diagnostics:
            assert diagnostic.code == "config-unknown-key"
            assert diagnostic.severity == "advisory"
        messages = " ".join(d.message for d in config.diagnostics)
        assert "ci" in messages, "FAIL: diagnostic must name the unknown section"
        assert "docs" in messages, "FAIL: diagnostic must name the unknown layout key"

    def test_malformed_yaml_fails_workspace_invalid(self):
        # AC-2 (c): malformed YAML is fatal with an actionable hint — a typed
        # KernelError, never a raw yaml traceback.
        with pytest.raises(KernelError) as excinfo:
            load_project_config(CONFIGS / "malformed")
        assert excinfo.value.code == "workspace-invalid"
        assert excinfo.value.hint, "FAIL: workspace-invalid must carry a hint"

    def test_discovery_nested_inside_tiny(self):
        # AC-2 (d): walk-up discovery from a nested directory finds the
        # nearest .heddle.yaml.
        assert find_project_root(TINY / "plans" / "sample-feature") == TINY

    def test_discovery_outside_any_project(self, tmp_path):
        # AC-2 (d): no .heddle.yaml anywhere up-tree ⇒ None. tmp_path lives
        # outside this repository (which gains its own .heddle.yaml at foundation).
        outside = tmp_path / "no-project" / "deep"
        outside.mkdir(parents=True)
        assert find_project_root(outside) is None

    @pytest.mark.parametrize("git_entry", ["directory", "file"])
    def test_discovery_stops_at_the_first_git_boundary(self, tmp_path, git_entry):
        # A nested checkout (a directory, or a linked worktree's or
        # submodule's file) never inherits the enclosing project.
        (tmp_path / ".heddle.yaml").write_text("")
        nested = tmp_path / ".claude" / "worktrees" / "edge"
        nested.mkdir(parents=True)
        if git_entry == "directory":
            (nested / ".git").mkdir()
        else:
            (nested / ".git").write_text("gitdir: /elsewhere\n")
        (nested / "src").mkdir()
        assert find_project_root(nested / "src") is None

    def test_discovery_prefers_config_beside_the_git_boundary(self, tmp_path):
        (tmp_path / ".git").mkdir()
        (tmp_path / ".heddle.yaml").write_text("")
        (tmp_path / "src").mkdir()
        assert find_project_root(tmp_path / "src") == tmp_path

    def test_discovery_finds_a_project_below_the_git_root(self, tmp_path):
        (tmp_path / ".git").mkdir()
        project = tmp_path / "services" / "api"
        (project / "deep").mkdir(parents=True)
        (project / ".heddle.yaml").write_text("")
        assert find_project_root(project / "deep") == project

    def test_discovery_ignores_a_symlinked_git_entry(self, tmp_path):
        (tmp_path / ".heddle.yaml").write_text("")
        nested = tmp_path / "vendored"
        nested.mkdir()
        (nested / ".git").symlink_to(tmp_path)
        assert find_project_root(nested) == tmp_path

    def test_missing_root_error_names_the_git_boundary(self, tmp_path, monkeypatch):
        (tmp_path / ".heddle.yaml").write_text("")
        nested = tmp_path / "worktree"
        nested.mkdir()
        (nested / ".git").write_text("gitdir: /elsewhere\n")
        monkeypatch.chdir(nested)
        with pytest.raises(KernelError) as excinfo:
            find_project_root_from_cwd()
        assert excinfo.value.code == "workspace-invalid"
        assert excinfo.value.reason == MISSING_PROJECT_ROOT
        assert str(nested.resolve()) in excinfo.value.message
        assert "worktree" in excinfo.value.hint
        (nested / ".git").unlink()
        (nested / ".git").mkdir()
        with pytest.raises(KernelError) as excinfo:
            find_project_root_from_cwd()
        assert str(nested.resolve()) in excinfo.value.message
        assert "worktree" not in excinfo.value.hint

    @pytest.mark.parametrize(
        ("variant", "offending_key"),
        [
            ("wrong-type-layout", "tests"),
            ("wrong-type-command", "test"),
            ("wrong-type-agent", "codex"),
            ("wrong-type-gates", "enabled"),
        ],
    )
    def test_wrong_typed_values_fail_naming_the_key(self, variant, offending_key):
        # AC-2 (e): each wrong-typed pinned value fails workspace-invalid
        # with a hint naming the offending key.
        with pytest.raises(KernelError) as excinfo:
            load_project_config(CONFIGS / variant)
        assert excinfo.value.code == "workspace-invalid"
        blob = f"{excinfo.value.message} {excinfo.value.hint}"
        assert offending_key in blob, (
            f"FAIL [{variant}]: the error must name the offending key "
            f"{offending_key!r} — got: {blob}"
        )


class TestConfigReadFailures:
    """
    Peer review review: config read failures stay on the typed error
        channel — KernelError(workspace-invalid), never a bare OSError or
        UnicodeDecodeError reaching the dispatcher's generic wrapper (the
        mirror of the state reader's guard).
    """

    def test_non_utf8_config_fails_workspace_invalid(self, tmp_path):
        root = tmp_path / "host"
        root.mkdir()
        (root / ".heddle.yaml").write_bytes(b"\xff\xfe\x00bad")
        with pytest.raises(KernelError) as excinfo:
            load_project_config(root)
        assert excinfo.value.code == "workspace-invalid"
        assert ".heddle.yaml" in (f"{excinfo.value.message} {excinfo.value.hint}"), (
            "FAIL: the error must name the unreadable config file"
        )

    def test_unreadable_config_fails_workspace_invalid(self, tmp_path):
        if os.geteuid() == 0:
            pytest.skip("permission bits do not bind when running as root")
        root = tmp_path / "host"
        root.mkdir()
        config_path = root / ".heddle.yaml"
        config_path.write_text("layout:\n  plans: plans\n", encoding="utf-8")
        config_path.chmod(0)
        try:
            with pytest.raises(KernelError) as excinfo:
                load_project_config(root)
            assert excinfo.value.code == "workspace-invalid"
        finally:
            config_path.chmod(stat.S_IRUSR | stat.S_IWUSR)


class TestLayoutRootContainment:
    """
    Checkpoint 2 R3 (review): configuration's layout values are
        project-root-relative directory paths — absolute or parent-traversing
        values are fatal (workspace-invalid), naming the offending key.
    """

    @pytest.mark.parametrize(
        "value",
        ["/tmp/outside", "../outside", "a/../../outside"],
        ids=["absolute", "parent-traversal", "embedded-traversal"],
    )
    def test_escaping_layout_paths_fail_workspace_invalid(self, tmp_path, value):
        root = tmp_path / "host"
        root.mkdir()
        (root / ".heddle.yaml").write_text(
            f"layout:\n  plans: {value}\n", encoding="utf-8"
        )
        with pytest.raises(KernelError) as excinfo:
            load_project_config(root)
        assert excinfo.value.code == "workspace-invalid"
        assert "plans" in f"{excinfo.value.message} {excinfo.value.hint}", (
            "FAIL: the error must name the offending layout key"
        )

    def test_nested_relative_layout_paths_stay_legal(self):
        # The counter-case: golden declares `tests: src/tests` — nested
        # relative paths under the root are the normal adopter shape.
        config = load_project_config(GOLDEN)
        assert config.layout.tests == "src/tests"
        assert config.layout.source == "src/example"


class TestAC3SeamRetired:
    """AC-3: TESTS_ROOT is gone from heddle/gate/prompt.py and this
    repository carries its own .heddle.yaml with the §A2 host policy values
    (the exact literal pinned in the Feature Spec Decision Log). The
    behavioral half — prompt context building still works — is the existing
    tests/gate suite staying green (plan Milestone 1 Verification)."""

    def test_tests_root_constant_retired(self):
        source = (REPO_ROOT / "heddle" / "gate" / "prompt.py").read_text(
            encoding="utf-8"
        )
        assert "TESTS_ROOT" not in source, (
            "FAIL: heddle/gate/prompt.py still references TESTS_ROOT — the "
            "tests root must resolve from project config "
            "(load_project_config(ctx.repo_root).layout.tests, REQ-5)"
        )
        # The replacement must be config-sourced, not an inlined "tests"
        # literal — the behavioral discriminator on a non-default
        # layout.tests host lives in tests/gate/test_prompt_config_seam.py
        # (scaffolding review review, iteration 2).
        assert "load_project_config" in source and "layout.tests" in source, (
            "FAIL: heddle/gate/prompt.py must resolve the tests root via "
            "load_project_config(...).layout.tests (REQ-5) — retiring the "
            "constant by inlining a hardcoded 'tests' is not the seam"
        )

    def test_repo_heddle_yaml_carries_a2_host_policy(self):
        config = load_project_config(REPO_ROOT)
        assert config.root == REPO_ROOT
        assert config.layout == LayoutConfig(
            specs="docs/features",
            plans="plans",
            # A1: heddle's own corpus IS the packaged floor it ships.
            prompts="heddle/resources/prompts",
            schemas=".heddle/schemas",
            tests="tests",
            source="heddle",
        )
        assert dict(config.commands) == {
            "test": (
                ".venv/bin/python -m tests.proof_runner "
                "tests/kernel/test_project_config.py tests/runtime/test_schemas.py "
                "tests/runtime/test_boundaries.py::TestRuntimeImportBoundary::"
                "test_runtime_modules_import_only_declared_roots"
            ),
            "lint": ".venv/bin/ruff check heddle/ tests/",
            "typecheck": ".venv/bin/mypy heddle",
        }
        assert dict(config.agents) == {
            "claude": True,
            "codex": True,
            "antigravity": True,
        }
        # gates deliberately omitted — no host narrowing; the tier matrix
        # alone governs (Decision Log).
        assert config.gates_enabled is None
        assert config.diagnostics == ()


class TestOwnerCheckpointSwitches:
    """Owner checkpoints stay on unless the host turns one off (owner ruling
    2026-10-01); a wrong type fails loud and an unknown key stays advisory."""

    def _config(self, tmp_path: Path, body: str):
        (tmp_path / ".heddle.yaml").write_text(body, encoding="utf-8")
        return load_project_config(tmp_path)

    def test_a_host_turns_one_checkpoint_off(self, tmp_path):
        config = self._config(tmp_path, "checkpoints:\n  specification: false\n")
        assert dict(config.checkpoints) == {
            "specification": False,
            "review_changes": True,
        }
        assert config.diagnostics == ()

    def test_a_non_bool_switch_fails_naming_the_key(self, tmp_path):
        with pytest.raises(KernelError) as excinfo:
            self._config(tmp_path, "checkpoints:\n  review_changes: 'no'\n")
        assert excinfo.value.code == "workspace-invalid"
        assert "checkpoints.review_changes" in excinfo.value.message

    def test_an_unknown_switch_is_advisory(self, tmp_path):
        config = self._config(tmp_path, "checkpoints:\n  completion: false\n")
        assert dict(config.checkpoints) == {
            "specification": True,
            "review_changes": True,
        }
        assert [d.code for d in config.diagnostics] == ["config-unknown-key"]


class TestReviewLaunchSetting:
    """concurrent-reviews-v1 AC-10: `reviews.launch` is a closed host value,
    concurrent unless the host sets sequential; a wrong value or type fails
    loud naming the key, and unknown keys stay advisory (spec AC-10)."""

    def _config(self, tmp_path: Path, body: str):
        (tmp_path / ".heddle.yaml").write_text(body, encoding="utf-8")
        return load_project_config(tmp_path)

    def _launch(self, config) -> str:
        assert hasattr(config, "review_launch"), (
            "FAIL AC-10: ProjectConfig has no typed review_launch field"
        )
        return config.review_launch

    @pytest.mark.parametrize(
        "body",
        (
            pytest.param("", id="absent"),
            pytest.param("reviews:\n", id="bare-heading"),
            pytest.param("reviews:\n  launch: concurrent\n", id="concurrent"),
        ),
    )
    def test_concurrent_is_the_default(self, tmp_path, body):
        config = self._config(tmp_path, body)
        assert self._launch(config) == "concurrent"
        assert config.diagnostics == ()

    def test_a_host_selects_sequential(self, tmp_path):
        config = self._config(tmp_path, "reviews:\n  launch: sequential\n")
        assert self._launch(config) == "sequential"
        assert config.diagnostics == ()

    @pytest.mark.parametrize(
        "value",
        (
            pytest.param("parallel", id="unknown-value"),
            pytest.param("Concurrent", id="wrong-case"),
            pytest.param("true", id="bool"),
            pytest.param("2", id="int"),
            pytest.param("[concurrent]", id="list"),
        ),
    )
    def test_an_invalid_value_or_type_fails_naming_the_key(self, tmp_path, value):
        with pytest.raises(KernelError) as excinfo:
            self._config(tmp_path, f"reviews:\n  launch: {value}\n")
        assert excinfo.value.code == "workspace-invalid"
        assert "reviews.launch" in excinfo.value.message, (
            f"FAIL AC-10: error does not name reviews.launch: {excinfo.value.message}"
        )

    @pytest.mark.parametrize(
        "body",
        (
            pytest.param("reviews: sequential\n", id="scalar"),
            pytest.param("reviews:\n  - launch\n", id="list"),
        ),
    )
    def test_a_non_mapping_section_fails_naming_the_section(self, tmp_path, body):
        with pytest.raises(KernelError) as excinfo:
            self._config(tmp_path, body)
        assert excinfo.value.code == "workspace-invalid"
        assert "section 'reviews'" in excinfo.value.message, (
            f"FAIL AC-10: error does not name the section: {excinfo.value.message}"
        )

    def test_an_unknown_key_is_advisory(self, tmp_path):
        config = self._config(tmp_path, "reviews:\n  workers: 2\n")
        assert self._launch(config) == "concurrent"
        assert [d.code for d in config.diagnostics] == ["config-unknown-key"]
        assert "workers" in config.diagnostics[0].message

    def test_a_mis_indented_launch_key_is_an_advisory_unknown_section(self, tmp_path):
        config = self._config(tmp_path, "reviews:\nlaunch: sequential\n")
        assert self._launch(config) == "concurrent"
        assert [d.code for d in config.diagnostics] == ["config-unknown-key"]
        assert "'launch'" in config.diagnostics[0].message


class TestAntigravityCompactionSetting:
    """`reviews.antigravity_compaction` sets the share of the model's context
    window at which an Antigravity reviewer compacts. Absent, it leaves
    Heddle's default; a value that is not a whole percentage from 1% to 100%
    fails loud naming the key."""

    def _config(self, tmp_path: Path, body: str):
        (tmp_path / ".heddle.yaml").write_text(body, encoding="utf-8")
        return load_project_config(tmp_path)

    def test_absent_leaves_the_default(self, tmp_path):
        config = self._config(tmp_path, "reviews:\n  launch: sequential\n")
        assert config.antigravity_compaction is None
        assert config.diagnostics == ()

    @pytest.mark.parametrize("value", ("1%", "50%", "100%"))
    def test_a_whole_percentage_is_kept(self, tmp_path, value):
        config = self._config(
            tmp_path, f"reviews:\n  antigravity_compaction: {value}\n"
        )
        assert config.antigravity_compaction == value
        assert config.review_launch == "concurrent"
        assert config.diagnostics == ()

    @pytest.mark.parametrize(
        "value",
        (
            pytest.param("0%", id="zero"),
            pytest.param("101%", id="above-100"),
            pytest.param("50.5%", id="fraction"),
            pytest.param("50", id="no-percent-sign"),
            pytest.param("500000", id="token-count"),
            pytest.param("'%'", id="no-digits"),
            pytest.param("[50%]", id="list"),
        ),
    )
    def test_an_invalid_value_fails_naming_the_key(self, tmp_path, value):
        with pytest.raises(KernelError) as excinfo:
            self._config(tmp_path, f"reviews:\n  antigravity_compaction: {value}\n")
        assert excinfo.value.code == "workspace-invalid"
        assert "reviews.antigravity_compaction" in excinfo.value.message


class TestAntigravityAgentKey:
    """antigravity-reviewer-lane-v1 AC-4 (m2): `agents.antigravity` is a host
    agents key like `claude` and `codex`. A set value parses as a bool; an
    absent key stays absent, which leaves the lane selectable."""

    def _config(self, tmp_path: Path, body: str):
        (tmp_path / ".heddle.yaml").write_text(body, encoding="utf-8")
        return load_project_config(tmp_path)

    @pytest.mark.parametrize("value", [True, False])
    def test_a_set_key_parses_without_diagnostics(self, tmp_path, value):
        """Red: today the key is an unknown, ignored advisory."""
        config = self._config(
            tmp_path,
            f"agents:\n  claude: true\n  antigravity: {str(value).lower()}\n",
        )
        assert config.diagnostics == (), (
            "FAIL AC-4: agents.antigravity must be a known key, got "
            f"{[d.message for d in config.diagnostics]}"
        )
        assert dict(config.agents) == {"claude": True, "antigravity": value}

    def test_a_non_bool_value_fails_naming_the_key(self, tmp_path):
        """Red: today a non-bool value is ignored as an unknown key."""
        try:
            self._config(tmp_path, "agents:\n  antigravity: 'yes'\n")
        except KernelError as error:
            assert error.code == "workspace-invalid"
            assert "agents.antigravity" in error.message
        else:
            pytest.fail("FAIL AC-4: a non-bool agents.antigravity must fail loud")

    def test_an_absent_key_stays_absent(self, tmp_path):
        """Survivor: absence is not defaulted to false, so it never excludes
        the lane's slots and doctor reports nothing for it."""
        config = self._config(tmp_path, "agents:\n  claude: true\n  codex: true\n")
        assert dict(config.agents) == {"claude": True, "codex": True}
        assert "antigravity" not in config.agents
