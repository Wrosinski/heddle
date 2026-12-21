<!-- heddle:begin session-entry -->

This repository's feature workflow runs through the `heddle` CLI.

To enter a feature-work session:

1. Run `heddle orient`.
2. Follow the `next_actions` it returns.
3. Run `heddle kickoff` only when `orient` routes there.

Record completed reviews before upgrading Heddle. An unrecorded review may require a new paid call after the upgrade.

A review session, which Heddle marks with `HEDDLE_AGENT_SESSION=gate`, is not a feature-work session: Heddle runs and records the review itself, so never run `heddle` in one. Under the feature's `reviews/` directory, read only the inputs Heddle names for this run. These include private copies of earlier reports and optional auxiliary lists, reached through the private index its runtime manifest names and the pages and pieces that index lists. Private auxiliary lists never replace required reads. Never list or search the tree or open sibling outputs, archives or files from other attempts.

<!-- heddle:end session-entry -->

Engineering preferences are governed by `docs/workflow/engineering-principles.md`.

When spawning an explorer, select the model specified in the
[exploration policy](docs/workflow/subagent-exploration-patterns.md#model-tier).

Feature execution records stay local under the paths declared in
`release/public-repository.toml`. Never stage or force-add those records.
Keep proposals in the ignored proposal directory; publish maintained product
documentation separately from implementation history. Follow the repository
policy in `docs/workflow/local-records.md` even when packaged guidance permits
optional record commits. Tests use synthetic fixtures, never local run evidence.

Test selection, execution authority, design and maintenance are governed by
[the testing strategy](docs/workflow/testing-strategy.md). Consult its current
capability notes and [selection map](docs/testing/test-selection-map.md) before
choosing commands. Repository pytest policy is active: plain pytest selects the
fast band, while formal proof uses
`.venv/bin/python -m tests.proof_runner <exact-targets>`.

Run narrow relevant hermetic tests (only failed, directly affected, or unrun
nodes via exact selectors), configured lint and applicable pre-commit checks as
part of the requested work. Fix failures caused by the change and rerun only
the failed or directly affected checks without asking at each step. Between
review rounds across all Heddle gates, run only fast targeted checks (a couple
of seconds or less); defer full suites and slow tests (`> a couple of seconds`)
to a single pass once all review rounds for the milestone or stage converge,
and run costly live tests (`> a couple of dollars`) only once after finishing
the whole implementation and once again, if needed, after all review stages
converge just before completion. Broad suites and both local
full-workflow e2e and real-provider tests require explicit execution authority
for that scope; existing applicable grants persist. Prerequisites and inherited
plan commands are not permission. Preserve required unrun proof as pending and
inspect nested launches before execution. Use `--test-band e2e --allow-e2e`
or `--test-band live --allow-live --allow-e2e` only for an exactly authorized
file or node selection.

Branches: `dev` is the working branch. Base work on it, land finished work on
it, and push to it by default. `main` points at the latest release and moves
only when a release ships, by fast-forward, following
[the release process](docs/workflow/release-process.md).

Committing: use `scripts/git-commit-retry.sh <git-commit args>` — when pre-commit hooks reformat
staged files it re-stages exactly those files and retries once; any other failure propagates
unchanged.
Keep behavior changes and mechanical changes (formatting, renames, moves) in
separate commits.

Skills: shared workflow skills live canonically under
`.agents/skills/<name>/SKILL.md` (discovered natively by Codex, Antigravity,
and other compatible agents). Each shared skill is exposed to Claude Code via a
relative symlink at `.claude/skills/<name>` pointing to
`../../.agents/skills/<name>`, while Claude-only skills remain regular
directories under `.claude/skills/`. Other files under `.agents/` stay ignored
and local to each checkout.

The user's instructions come before a skill's. If a skill makes you pause, ask
for confirmation, or leave requested work unfinished, name the skill file and
quote the line that caused it.
