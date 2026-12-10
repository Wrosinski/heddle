# Enforcement Baseline

Catalog of automated enforcement currently active for this repository.
Implementation Plans link to this owner rather than copy an Active Enforcement
Rules register.

Last updated: 2026-09-17

## Pre-Commit Hooks

### Standard hooks

| Hook | What it enforces |
| ---- | ---------------- |
| `trailing-whitespace` | No trailing whitespace on committed lines |
| `end-of-file-fixer` | Text files end with exactly one newline |
| `check-yaml` | YAML syntax is valid |
| `check-toml` | TOML syntax is valid |
| `check-json` | JSON syntax is valid |
| `check-merge-conflict` | Merge-conflict markers are absent |
| `check-case-conflict` | File names remain portable across case-insensitive filesystems |
| `debug-statements` | Python debugger imports and calls are absent |
| `detect-private-key` | Private-key material is not committed |
| `check-symlinks` | Committed symlinks resolve to an existing target |
| `check-executables-have-shebangs` | Executable text files declare an interpreter |
| `check-shebang-scripts-are-executable` | Files with shebangs carry executable mode |
| `check-added-large-files` | Large accidental files are not committed |
| `ruff-check` | Ruff lint rules pass over maintained Python, with safe fixes applied |
| `ruff-format` | Python formatting matches Ruff format |
| `mypy` | Whole-package Heddle type checking passes through `pyproject.toml` |

### Local hooks

The workflow-owned guards marked "packaged" run from the packaged hook
library `heddle/resources/hooks/`. This repository wires them explicitly in
`.pre-commit-config.yaml`; `scripts/install-repository-hooks.py` installs its
commit, message and push hooks. `heddle init` does not install host Git hooks.

| Hook | Runs on | What it enforces |
| ---- | ------- | ---------------- |
| `check-local-workflow-records` | repository index | Local workflow records stay out of Git under `release/public-repository.toml` |
| `check-prompt-conventions` | the `layout.prompts` corpus (`heddle/resources/prompts/` here) | Prompt files named in that corpus's `conventions.yaml` carry their declared convention markers |
| `check-no-src-print` | `heddle/**/*.py` | Non-CLI source modules do not add accidental `print()` calls |
| `check-test-deletions` (packaged) | commit message and staged test ids | Tests and test files are not removed without `ALLOW_TEST_DELETION=1`; a test moved to another file under its name passes, a rename passes with a `Test-Renamed: <old id> -> <new id>` trailer, and a file without tests passes when Git sees it renamed |
| `check-subprocess-handlers` | `heddle/gate/**/*.py` and `heddle/io/**/*.py` | Direct subprocess calls stay inside sanctioned helper modules |
| `check-bypass-justification` (packaged) | environment / commit message | Active `ALLOW_*` bypasses require a `Bypass-Justification:` trailer or `BYPASS_JUSTIFICATION` |
| `check-principles-amendment` (packaged) | commit message when `docs/workflow/engineering-principles.md` is staged | Principles amendments carry an owner-ratified `Principles-Amendment:` trailer |
| `check-no-committed-gate-locks` (packaged) | `plans/` | Gate lock files under `plans/.gate-locks` or `*.lock` are not committed |
| `check-skip-only-test-scaffolding` (packaged) | staged test diff | New skips need a narrow reviewed reason; strict `xfail` needs an executable non-constant assertion |
| `check-enforcement-baseline-doc-language-aware` | this document | This baseline stays filled and names the active local hooks |
| `check-ac-test-coverage` | staged tests and bound specs / native workspace metadata | Active scaffold and later AC bindings resolve through the AST checker; explicitly changed historical bindings also resolve |
| `check-skill-sync` | repository skill files | Canonical shared skills exist under `.agents/skills`, each shared entry in `.claude/skills` is a relative symlink to `../../.agents/skills/<name>`, Claude-only skills match the classified inventory, and `.codex/skills` is absent; missing, copied, unclassified, legacy, or unsafe symlink paths fail |

The repository authors five shared skills canonically under `.agents/skills`
and exposes them to Claude Code via per-skill relative symlinks under
`.claude/skills` (`../../.agents/skills/<name>`). The Claude-only
implementation skill lives as a regular directory under `.claude/skills` in an
explicitly classified inventory; other files under `.agents/` remain ignored
and local to each checkout, and the legacy `.codex/skills` directory is
retired. Run `python scripts/check-skill-sync.py` to validate both trees
without writing. Validation checks canonical regular files, exact relative
symlink targets, and the classified Claude inventory, refusing missing, copied,
unclassified, legacy, or escaping symlink paths. This is repository
maintenance; it does not distribute skills to host projects.

Native verification facts supply command, source identity, outcome and log.
The push hook checks each outgoing commit for private workflow records; CI
repeats that history check with a full checkout.

## Linter Rules

Ruff is configured in `pyproject.toml`.

| Setting | Value |
| ------- | ----- |
| Target version | `py313` |
| Line length | `88` |
| Selected rule groups | `E`, `F`, `I`, `B`, `UP` |

The `ruff-check` and `ruff-format` hooks cover every `.py` file under
`heddle/`, `tests/`, and `scripts/`. Their shared scope makes the maintained
Python surface identical for lint and format enforcement.

## Type Checking

Mypy is configured in `pyproject.toml`.

| Setting | Value |
| ------- | ----- |
| Python version | `3.13` |
| Checked package | `heddle` |
| Missing imports | not ignored |
| Untyped bodies | checked |
| Redundant casts | warned |
| Unreachable code | warned |
| Equality overlap | checked |
| Unused configuration | warned |
| Unused ignores | warned |

The development environment pins mypy, `types-pyyaml`, and `types-jsonschema`
to reproducible versions. The pre-commit mypy hook runs `.venv/bin/mypy`
without file arguments, so `files = ["heddle"]` in `pyproject.toml` remains the
single owner of package scope.

## CI Checks

`.github/workflows/quality.yml` runs on pushes and pull requests with
`contents: read` permission. The hooks job checks the publication boundary and runs the repository hooks. After it passes, the fast and toolchain bands run concurrently on separate Python 3.13 runners. Each has its own checkout and development environment. The toolchain job provisions its offline formatter fixture. The `quality` check requires hooks and both bands to succeed.

For local work, select exact tests using the
[test-selection map](../testing/test-selection-map.md). The CI band commands
are broad execution, not an automatic local permission grant. A focused check
sequence is:

```bash
.venv/bin/pre-commit run --all-files
.venv/bin/ruff check heddle tests scripts
.venv/bin/ruff format --check heddle tests scripts
.venv/bin/mypy
.venv/bin/python -m tests.proof_runner <exact-file.py-or-node-id>
.venv/bin/heddle validate
```

## Structural Tests

The import AST rails below enforce "Dependencies point inward, not back out".
Write-sink rails protect "One owner per authority" at the existing publication
boundary. The ratified principles define the rules; this table names their
current enforcement rather than introducing another standard.

| Test area | What it enforces |
| --------- | ---------------- |
| `tests/kernel/test_boundaries.py` | Kernel boundary and write/process sink discipline |
| `tests/runtime/test_boundaries.py` | Runtime write/process sink allowlists and publication ownership |
| `tests/runtime/test_schemas.py` | Runtime schema constants and write-seam expectations |
| `tests/runtime/test_contracts.py` | Command contract metadata and output schema discipline |
| `tests/runtime/test_dispatch.py` | Dispatcher routing and command behavior |
| `tests/runtime/test_write_path_manifest_guardrails.py` | Write-path manifest, repository guardrails, and exit bars |
| `tests/guardrails/test_repository_hooks.py` | Focused behavior checks for the wired local hooks (scripts + packaged) |
| `tests/guardrails/test_packaged_hooks.py` | Packaged hook library: manifest conformance, stdlib-only contract, placeholder rendering, per-hook pass/reject behavior |
| `tests/gate/test_extraction.py` | Plan owned-path extraction and host-contract path recognition |

## Known Gaps

These hooks protect this repository's configured layout. They do not automatically
install themselves in host projects or confine an external provider. Host owners
choose their own hooks and execution permissions. Passing structural checks and
fixture-based runtime tests does not establish real-provider behavior quality.

They are local guards. `git commit --no-verify` skips them. Rebase and
cherry-pick replay commits without commit hooks, except a reworded commit, a
conflicted cherry-pick or revert concluded with `--continue`, and a conflicted
rebase step committed with `git commit`; `git rebase --continue` commits a
resolved step without them. The test-deletion census proves test definitions
are kept, not that pytest still collects them or their parameter cases. It
reads test definitions from tokens, so a file that does not tokenize under
the hook's interpreter holds no tests; run the hook under one as new as the
project's. When a commit concludes a merge, every parent counts: a test a
parent has must stay unless another parent lacks it that the holder's merge
base with HEAD had, since that deletion was checked where it was made, and
only a test or file no parent had can be a move or rename target. A file only
a merged-in head had is checked through its tests. A merge that discards a
side's tests (`-s ours`), or keeps once a test two branches renamed
differently, needs the bypass.
