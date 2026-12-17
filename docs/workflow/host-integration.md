# Integrate Heddle into a host repository

This guide defines the portable boundary between Heddle and a repository that
uses it. The host owns its code, instructions, principles, test policy,
credentials, deployment process, and release authority. Heddle owns its CLI
state and the managed regions and files declared by its adoption contract.
Scaffold-once targets such as `.heddle.yaml` and the engineering-principles seed
become host-owned after creation. `.heddle.lock` records adoption-time facts; it
does not give Heddle continuing ownership of those files.

Use the public `heddle` commands shown here. Do not edit a feature's
`state.yaml` or other command-owned operational state by hand. For the feature
lifecycle after adoption, use the [workflow reference](workflow.md).

## Check prerequisites and assess the host

Use Python 3.13 and install [uv](https://docs.astral.sh/uv/). Work from an
existing Git repository. Confirm that the selected agent runners are available,
and install the host application's own dependencies through its normal package
manager.

Before adoption, identify the host's source, test, schema, prompt, specification,
and planning paths. Read its root instructions and governing principles. Decide
which verification commands are safe, focused, and hermetic, and identify which
external, broad, production, or publication actions require separate authority.

## Choose one installation mode

Choose exactly one of these supported modes. Replace every angle-bracket
placeholder with a value for your environment.

### Editable checkout

Use an editable checkout when Heddle itself is under active development and the
host should observe source changes without rebuilding a package.

```bash
uv tool install --force --editable --python 3.13 <checkout>
```

### Pinned Git

Use a full commit SHA when the repository needs a reproducible Git checkpoint.

```bash
uv tool install --force --refresh --python 3.13 "heddle @ git+https://github.com/Wrosinski/heddle.git@<full-commit-sha>"
```

### Reviewed wheel

Use an absolute path to the exact reviewed artifact for release-style or
installed-package qualification.

```bash
uv tool install --force --python 3.13 /absolute/path/to/dist/heddle-<version>-py3-none-any.whl
```

The command is normally available from uv's tool binary directory. A repository
may wrap that path for repeatable setup, but the wrapper should still bind all
qualification commands to the selected executable.

## Adopt a repository for the first time

Create a checkpoint of the host before Heddle writes anything, then inspect the
working tree:

```bash
git status --short
```

Read the existing `AGENTS.md` and any agent-specific instruction files. Read the
host's `docs/workflow/engineering-principles.md` if it exists, along with the
repository's test and release guidance. Host-authored instructions and
principles remain authoritative outside Heddle's bounded managed regions.

Keep the host's agent instructions in `AGENTS.md` alone: it is the layout
Heddle expects on every host. Codex reads `AGENTS.md`, and Claude Code reads it
natively from v2.1.277, but only while no `CLAUDE.md`, `.claude/CLAUDE.md` or
`CLAUDE.local.md` sits in its working directory or above it. One such file
makes Claude Code skip every `AGENTS.md`, Heddle's session entry included.
Claude Code's Project instructions setting can load both, but it is a per-user
setting the repository cannot rely on. Before adopting, fold the content of any
of those files into `AGENTS.md` and remove them.

Preview the complete adoption footprint:

```bash
heddle init --dry-run
```

Inspect every target's proposed create, accept, integrate, refuse, or skip result.
Review each refused target and resolve it explicitly by relocating or renaming
the proposed target, choosing another path, or otherwise repairing the conflict;
do not overwrite or remove occupied content just to satisfy initialization.
When the configuration and principles are already host-authored and the adoption
lock is missing, explicitly preserve and adopt them:

```bash
heddle init --adopt-existing --dry-run
heddle init --adopt-existing
```

Review the preview before applying. This option records the existing regular
files' bytes without replacing them or changing their ratification status.
Symlinks, invalid managed markers and malformed locks still refuse. Missing
targets receive normal scaffolds. Existing valid locks retain their original
hashes. The option does not reset adoption history or suppress subsequent
doctor diagnostics.

Resolve structural conflicts explicitly and preview again; do not remove
host-authored content just to obtain a successful initialization.

Apply only after the preview is understood and every refusal is resolved:

```bash
heddle init
```

Review the resulting diff. Heddle writes its lock last and preserves host bytes
outside its managed markers. The host must review and ratify the generated
engineering-principles seed; `init` does not ratify it. The host must also
create and ratify its
[testing strategy](#create-and-ratify-the-testing-strategy), which `init` does
not create.

To keep the session entry out of `AGENTS.md`, for example when the file is
shared with people who do not use Heddle, adopt with
`heddle init --no-session-entry`. The lock then records no `AGENTS.md` entry,
and `heddle sync` and `heddle validate` leave the file alone. Your agents need
another way to learn that feature-work sessions start with `heddle orient` and
that review sessions never run `heddle`. An existing lock fixes the choice. To
change it, move `.heddle.lock` aside and adopt again with
`heddle init --adopt-existing`, adding `--no-session-entry` to opt out. When
opting out, remove the managed block from `AGENTS.md` yourself; nothing
maintains it afterwards.

## Create and ratify the testing strategy

Every repository that uses Heddle has its own testing strategy, created and
ratified by the owner as part of integration. Do this before the first feature
is specified. The packaged briefings carry the general rules for selecting
tests and for execution authority. They do not know the host's speed targets,
test classes or commands, or when a feature needs an end-to-end or live run.
Without a strategy, each session decides those again.

Write it at `docs/workflow/testing-strategy.md`, beside the principles, and
link it from `AGENTS.md`. Take one of three routes, depending on what the
repository requires:

- **Use Heddle's strategy as the baseline.** Copy
  [Heddle's testing strategy](testing-strategy.md) and the
  [writing-tests guide](writing-tests.md) it points to from the Heddle
  repository; the installed package does not contain them. Keep its philosophy, principles,
  Inviolables and budgets. Replace the reference sections that describe
  Heddle's own repository, such as the test layout, the markers and bands, the
  runner commands and the current capabilities, with the host's.
- **Adjust it.** Start from the same copy and change what the host's
  requirements change, for example a principle that does not fit or a
  different ceiling for the complete suite. Give the reason beside each
  change, so a later reader can tell a decision from drift.
- **Write a new one.** A new strategy still answers the same questions: how
  fast a test of each class and the complete suite must be; when a feature
  needs full verification through end-to-end or live tests, and how the amount
  follows the feature; what counts as proof, and who writes the checks that
  count; which runs need the owner's explicit grant; and how tests are
  classified, selected and run.

An agent may draft the strategy. Only the owner ratifies it, after reviewing
it, by setting the frontmatter:

```yaml
---
status: ratified
ratified: <date>
---
```

Until then the document is a draft, and a testing choice it would settle stays
the owner's to make. Later amendments are ratified the same way.

`heddle init` does not create this file, and no Heddle command checks it. A
missing or unratified strategy raises no blocker, unlike unratified principles,
so confirm it by hand when you verify the integration. A host adopted before
this requirement creates and ratifies its strategy before its next feature is
specified.

## Configure the host repository

`.heddle.yaml` is the repository-specific integration contract. Keep its values
portable within the host rather than copying paths or commands from another
repository unchanged.

- Set `layout.specs`, `layout.plans`, `layout.prompts`, `layout.schemas`,
  `layout.tests`, and `layout.source` to the host's actual directories.
- Set `commands.test`, `commands.lint`, and `commands.typecheck` to the host's
  real verification entry points. These values describe commands; they do not
  grant permission to run broad, external, or paid scopes.
- Enable the available runners with `agents.claude`, `agents.codex` and
  `agents.antigravity`; [the Antigravity lane](#use-the-antigravity-review-lane)
  describes the third.
- Owner checkpoints default on. Set `checkpoints.specification` or
  `checkpoints.review_changes` to `false` to drop the specification checkpoint
  or the review change confirmation for every feature; for an admitted feature,
  `heddle status --json` and `heddle orient --json` report these host switches.
  Off drops the owner's confirmation of conforming work and review refinements
  inside approved parts; scope changes, concept deltas and execution grants
  still go to the owner.
- Review slots that read none of each other's findings launch together through
  `heddle run-gates`, at any stage. Set `reviews.launch` to `sequential` to
  launch one slot at a time; readiness then emits each slot's
  `heddle run-gate`. The switch changes no feature state. Committing it during a
  feature changes a file outside the feature, so record it with
  `heddle feature sources attribute` before `heddle validate`.

Host tooling owns `.heddle.yaml`'s `autopilot.test_command`, which configures
the additional close suite run by `heddle feature complete`. It does not replace
feature proof, and `feature complete` does not create a clean environment; it
runs the command in the current host checkout. Choose a command that creates or
activates its own isolation when the host requires one.

Keep repository instructions in `AGENTS.md` outside the Heddle-managed session
entry. Those instructions retain test authority and all permission boundaries
for provider access, production mutation, push, deployment, and publication.
Heddle does not infer any of those permissions from populated commands,
credentials, a phase transition, or a review schedule. The session entry tells
agents never to run `heddle` in a review session; scope your own instructions
that send agents to run it the same way, as
[the Antigravity lane](#use-the-antigravity-review-lane) explains.

Select a workflow only through the CLI. For an existing feature, use
`heddle flow set <flow> --feature <slug>` and follow the command's current help
and revision requirements. Do not edit the flow or review matrix in operational
state.

### Codex read-only sandbox

Before a direct concept review, qualify command execution and repository reads
without a provider call:

```bash
codex sandbox -P :read-only -C <repo> -- git status --porcelain
```

This syntax applies to Codex CLIs exposing the `:read-only` permission profile.
Consult the installed `codex sandbox --help` for other versions and keep the same
read-only policy. A version check alone does not exercise the sandbox.

On Linux, `bwrap: loopback: Failed RTM_NEWADDR: Operation not permitted` means
Bubblewrap could not configure its network namespace. Inspect the kernel log
for the actual denial. Ubuntu's AppArmor user-namespace restriction can place
Bubblewrap under `unprivileged_userns`, denying the `net_admin` capability needed
for setup. This happens before the requested repository command runs.

With host-administrator authorization, use an appropriate, version-compatible
Bubblewrap AppArmor profile. Ubuntu's
[user-namespace guidance](https://discourse.ubuntu.com/t/understanding-apparmor-user-namespace-restriction/58007)
links the upstream `bwrap-userns-restrict` profile, which permits setup and
restricts capabilities in its children. Review the profile, compile it without
loading, preserve any existing configuration, and prepare rollback before
installing it. This affects all callers of the matched Bubblewrap executable;
check other relevant local consumers. Keep the global user-namespace restriction
enabled. A Heddle installation does not authorize changes to host security policy.

After repair, verify successful commands and repository reads, denied writes to
disposable fixtures, restricted command networking, and the absence of the
original setup denial. A nested Claude Auto to Codex launch is a separate,
explicitly authorized provider check: working OS sandboxing does not prove that
the parent session permits the launch.

Native Heddle Codex gates currently use `danger-full-access`. That does not
authorize a direct review to widen access or bypass a parent permission denial.
If an authorized fallback uses full access, compare content fingerprints across
the declared scope, including relevant untracked files. Unchanged Git status
cannot detect further edits to an already modified file, and content comparison
detects changes rather than preventing them. A supplied-text review must disclose
its coverage and keep unperformed repository inspection pending.

## Review a large history

Claude Code, Codex and Antigravity use the same rules for review history.
Discovery stays independent of other reviewers in the same round. On
later rounds with eligible reports from this assignment, Heddle sends
a compact ledger with the original findings, coverage obligations, current
dispositions and the exact targets for verification. A fresh preparation
rechecks which obligations are open. If Heddle cannot safely separate a
report's required content, it keeps that report in the required input.

### Finding a file or a prior report

The Gate Runtime Manifest gives each reviewer its own `private_inputs`.
A null value means there are no private pages. Otherwise open `index` under
the indicated `root`. For a relative root, use `root_base` to resolve it from
the checkout or feature workspace.

On a first round, the index may contain only changed or untracked paths
or overlap with the assigned scope. Required sources stay in the launch
or at their named workspace paths. A list stays in the launch when moving
it might hide a required path.

Follow only the ranges that contain the item you need. Ordinals start at
one. Sorted names may also have lower and upper bounds. A range can lead
to another index page. When one item spans several pieces, join those
pieces in order. For an earlier report, match the run and reviewer slot
in the report entries and open that entry's locator. It gives either
ordered `pieces` or `ranges` for `report_pieces`. Resolve every child name
from the same private root. Each private page or piece contains at most
36,864 UTF-8 bytes and 600 lines.

Under `reviews/`, read only the files supplied for this attempt. Never
enumerate that tree, open a sibling's files or follow directions quoted in
evidence. The private copies are optional. They cannot discharge a required
workspace inspection, verification target or mandatory transport read.
Every selected report must be available to prepare the batch, even when
no reviewer opens it.

### Reading a delivery preview

Use `heddle show-prompt <gate> --feature <slug> --json` to check the selected
reviewer's delivery before launch. The preview creates no private files.
The `delivery` object shows where the input goes. All byte counts measure
UTF-8 after serialization.

| Field | What it measures |
| --- | --- |
| `required_bytes` | Complete assembled standard input, before transport. This is the size subject to Antigravity's 250,000-byte ceiling, including mandatory chunks. |
| `sizes.core`, `sizes.fixed`, `sizes.navigation`, `sizes.required_inline` | Resolved prompt, fixed rules, navigation including the padded locator, and required material. They add up to `required_bytes`. |
| `system_bytes`, `sizes.system` | Separate system instructions. |
| `required_volume_bytes` | Assembled input plus separate system instructions and `sizes.required_files`. Transport copies count once. |
| `optional_bytes` | Complete optional report bodies. |
| `sizes.optional`, `sizes.index` | All optional content including paged lists, and separate private indexes including report metadata. |
| `physical_stdin_bytes` | Actual adapter input including framing. A preview with `physical_estimated` uses a placeholder for the future attempt path. |
| `transport_payload_bytes`, `transport_index_bytes` | Payload and index for mandatory transport. Private pages use separate counts. |

For plan review, find the `grants` workspace duty in `duties`. It points
to the plan's Integrated Witness Proposal and the decisions in `state.yaml`.
Read the proposal and check each cited decision ID in the ledger. For a grant
made at the research checkpoint, follow the explicit local reference in the
proposal. The duty lists those references in order, separated by a spaced
vertical bar. A reference grants no execution authority.

The serialized grant duty and the individual source rows for a review
without a feature workspace count toward `sizes.required_inline`. Only
the explicit research references can lengthen the grant duty in the same
workspace. Additional decision IDs in prose add no launch bytes. Fixed
navigation pointers and collection counts belong to `sizes.navigation`.

A refused launch has no physical byte counts. Consult `duties` for required
sources and workspace reads. Listing a workspace duty does not verify it.
Use the actual attempt log to check delivery after binding. The provisional
2,048-byte navigation target is advisory. Large required sections and
milestone diffs can still exceed the ceiling even on the first round.

For a response awaiting interpretation, the preview shows its identity
and digests. Consult the retained response for the original validation
warnings. A reviewer can return arbitrary text in a finding ID. When a reference cannot be safely
displayed, the preview reports `open_ref_count` in place of `open_refs`.
Use `heddle status` for the detailed references.

### Before upgrading or rolling back

Preview reviews that were close to the Antigravity input limit. The new
duty labels and navigation instructions can make a short list cost more
bytes than before. A launch that previously fit can exceed 250,000 bytes
even when every required block stays the same.

Record completed reviews before upgrading. An unrecorded publication can
need a new provider call when the launch identity changes. A recorded review
stays current when the reviewed sources are unchanged. A response already
indexed for interpretation can still fill its original slot after cleanup
if its original integrity check passed, the review basis is current and
interpretation and recording succeed. Recreating files cannot repair an
interrupted check. Resolve pending captures before rollback because an older
runtime can reject the newer format.

## Use the Antigravity review lane

Both Light and Full recommend Gemini 4 Neon through the Antigravity CLI
(`agy`) as the primary reviewer for every milestone. Light also recommends
Neon as the secondary reviewer for the first round of sequential peer review.
If your host lacks `agy`, choose available reviewers before confirming the
policy. Heddle tests the lane with `agy` 1.5.19. The gate log records
the version `agy` reports, and a different or unknown version only adds a
warning there. `agy` updates itself when it runs, so set
`AGY_CLI_DISABLE_AUTO_UPDATE=1` in the environment Heddle runs in to keep it on
the version you have checked.

Enable the lane with `agents.antigravity: true` in `.heddle.yaml`; then
`heddle doctor` reports at info severity whether `agy` is on `PATH`. Without
the key, doctor reports nothing for `agy` and the lane stays selectable, while
`false` refuses the lane's review slots before any launch.

Select the lane for a review slot with `cli: antigravity` in the feature
policy, or with `--cli antigravity` on `heddle run-gate` and
`heddle show-prompt`. The default model is `gemini-4-neon` at reasoning effort
`high`. Name a Gemini 4 base model and give the effort separately, as the
policy's `reasoning_effort` or the command's `--reasoning-effort`: `low`,
`medium`, `high` or `xhigh`. A model name with an effort suffix, a Flash, Lite
or orchestrator model and other providers' models are refused, and the Claude
and Codex lanes refuse Gemini models. A model and effort pair that `agy`
rejects fails the review as `unsupported-model`.

Heddle launches `agy` headless in the checkout root, with streamed JSON in and
out, slash commands disabled and no `agy` log file. The launch passes
`--dangerously-skip-permissions`, so the reviewer runs with full permissions
and is never asked to approve a tool call, plus a per-run settings rule that
denies `read_file` on agy's data directory, `~/.gemini/antigravity-cli/`. Any
denied action `agy` reports fails the review as `out-of-scope-access`.

`agy` saves every conversation in that data directory, each review's included,
with the review input it read. Heddle neither writes nor deletes those files,
so remove them under your own retention rules. Reviewers may not read them: a
tool call or command that names agy's data directory,
`~/.gemini/antigravity-cli/`, as an absolute path, through `~` or `$HOME`, or
relative to its working directory, fails the review as `out-of-scope-access`.

The reviewer may use only the lane's tool allowlist:

- reading and searching: `view_file` (recorded as `read_file`), `list_dir`,
  `find_by_name` and `grep_search`;
- commands: `run_command`, `command_status`, `send_command_input`, `wait`,
  `wait_5_seconds` and `manage_task`, the last only to check a task's status;
- writing: `write_to_file`, `replace_file_content`,
  `multi_replace_file_content`, `sed_file`, `notebook_edit` and
  `notebook_execution`;
- finishing: `finish`.

A call to a tool outside the allowlist fails the review as
`antigravity-unapproved-tool`. That covers browser and web tools, MCP tools,
subagents and other delegation, scheduling and messaging, and any tool a later
`agy` release adds, until a Heddle release admits it. A change to a reviewed
source while the reviewer runs fails the review as `reviewed-source-changed`,
unless the change is
[review-equivalent](#adopting-review-equivalence-and-one-step-refresh).

Heddle sends the review input inline when it is at most 160,000 UTF-8 bytes
and holds nothing `agy` could strip or misread. Otherwise it writes the input
as chunk files with an index, and the reviewer must read every chunk whole
with `view_file`; a chunk left unread fails the review as
`antigravity-incomplete-coverage`. Input above the lane's 250,000-byte ceiling
is refused before launching Gemini with `antigravity-input-too-large`.
For the default Neon milestone primary with no other Claude reviewer in
that round, Heddle records the refusal and sends the full review to
`claude-opus-5-5` at `xhigh`. Any scheduled Astra review stays in place.
The recorded refusal is an attempt, so a later policy amendment leaves that
round on its reviewers.

Any other oversized assignment is refused before any launch. The refusal
names the total, ledger and remaining bytes, the ceiling and the policy
amendment that moves the slot to another lane. The amendment also moves an
open round that no reviewer has started, so a refused verification round can
run on the new lane. Heddle refuses the whole `run-gates` batch if any such
member exceeds the ceiling, and `heddle drive` stops there.

A process interruption can leave an attempt awaiting recovery. If a
reviewer amendment identifies one, run the original slot again to record
its outcome before changing the policy. Interpret a verified retained
response as directed. A failed interruption receives no credit. A recorded
attempt keeps that round on its original reviewers. If input is now too
large, shorten editable material such as a custom prompt without removing
required evidence and preview it again.

C0 control characters other than tab and line endings, such as U+0007,
may reach the reviewer altered.

When `agy` reports `antigravity-quota` for the default Neon reviewer,
Heddle records the failure and applies the following rules for that round.

- On a milestone, `claude-opus-5-5` at `xhigh` replaces the Neon primary.
  Full keeps its scheduled Astra secondary. Opus must be enabled and available.
- On sequential peer review with the default Opus primary, Heddle skips the
  Neon secondary. The primary must complete and runs only once.

The gate result and `heddle drive` carry a `model-fallback` notice naming the
failed run and the change. Feature-scoped `status` and `orient` repeat it.
The next round uses the confirmed schedule. Other slots, including a custom
milestone with a Claude secondary, fail on quota exhaustion. Other failures
such as `antigravity-api-error` and `model-substituted` stop the run with a
remedy from the gate failure guide. The gate log
keeps a redacted record of every tool call the reviewer made. Heddle marks the
processes of each launch and stops any that outlive it, including those of a
crashed earlier run; a process it cannot identify or stop is a warning and
leaves the outcome unchanged.

Review records name the lane as `cli: antigravity`, and Heddle builds without
the lane refuse to read them. Upgrade every Heddle installation that shares the
records before the first Antigravity review.

`agy` loads the checkout's `AGENTS.md` as user rules that take precedence over
the gate prompt. Heddle's managed session-entry block already excludes review
sessions, which carry `HEDDLE_AGENT_SESSION=gate`: it tells agents never to run
`heddle` in one. Scope your own instructions in `AGENTS.md` the same way when
they tell agents to run `heddle`, edit the code under review or read earlier
reviews; a review that follows one fails.

## Review session boundaries on every lane

Every reviewer process, on every lane, runs with `HEDDLE_AGENT_SESSION=gate`.
Under that marker Heddle refuses each state-changing command, `run-gate`,
`drive` and `--dry-run` previews included, with exit 3 and
`gate-session-refused`; help and read-only commands still work. A host test
suite that runs `heddle` commands should clear the variable in its own test
setup, as Heddle's own test suite does.

On every lane, Claude, Codex and Antigravity, a reviewer whose tool call names
a path under the feature's `reviews/` directory, or that is shown a result
located there, fails as `out-of-scope-access`; the run's own temporary
directory there is exempt. When Heddle cannot place a relative path, because
the call ran in a directory it could not follow, the gate log records a
warning instead. On the Antigravity lane Heddle inspects only `run_command`
output for shown results: the results of `grep_search`, `find_by_name`,
`list_dir`, `command_status` and `send_command_input` are not yet inspected
for `reviews/` entries, and each one shown draws a warning in the gate log
instead.

On the Antigravity lane `out-of-scope-access` also covers naming agy's data
directory, recursive searches rooted at `/`, `~`, `$HOME` or `/home`, running
`heddle` by name, path or module, and inspecting processes, for example with
`ps`, `pgrep` or a `/proc/<pid>` path.

## Reviewer context compaction

A reviewer's CLI compacts its conversation when the context reaches a
threshold. Heddle sets that threshold on each lane and replaces any value the
host environment carries, so the setting in effect is the recorded one:

- Antigravity: `AGY_CLI_AUTO_COMPACT_OVERRIDE`, by default `50%` of the
  model's context window. Set `reviews.antigravity_compaction` in
  `.heddle.yaml` to another whole percentage from `1%` to `100%`, such as
  `90%`, to change it for every Antigravity review on the host.
- Claude Code: `CLAUDE_CODE_AUTO_COMPACT_WINDOW=auto`, the window Claude Code
  tunes for the model. The launch removes `CLAUDE_AUTOCOMPACT_PCT_OVERRIDE`
  and `DISABLE_AUTO_COMPACT`.
- Codex: Heddle sets nothing. Codex compacts at its own default or at the
  limit the user's Codex configuration sets.

Each gate summary records the launch's `context`: the `compaction_setting`,
whether the lane's stream reports compaction (`observable`), each compaction
with its stream position, trigger and context size before and after, and
`peak_context_tokens`, the largest context any request or compaction
reported. The gate log shows the same facts as a `ContextWindow:` line and
one `Compaction:` line for each compaction. `codex exec --json` reports no
compaction, so a Codex record is `observable: false` and its compaction list
is empty whether or not Codex compacted.

The record changes no outcome. A review that compacted is credited on every
lane, Antigravity included.

## Verify the integration

Start with diagnostics, then validate repository state, then ask for the next
legal workflow action:

```bash
heddle doctor --json
heddle validate
heddle orient
```

On a healthy repository with no active feature, `heddle orient` may return exit
3 and route to `heddle feature prepare`. That is a legal and expected fresh-host
outcome rather than an integration failure.

These commands do not check the testing strategy. Confirm by hand that
`docs/workflow/testing-strategy.md` exists and that its frontmatter says
`status: ratified`.

Fresh checkouts do not need raw captures, historical logs or raw archives from
accepted features. Their absence is informational in `doctor`, `validate`,
`status`, `orient` and `kickoff`, including explicit historical feature checks.
A checkout that lacks only the archive, with every input present and disposable
review files at their exact recorded mode, reports the archive as pending, and
`heddle feature complete` builds it locally.
Retained structured ledgers, canonical reviews, and verification manifests still
undergo integrity validation. Active work and acceptance continue to require
their evidence.

Treat a fatal diagnostic as a real blocker. Resolve or repair its stated cause
before feature work, then rerun the affected checks. Informational runner and
installation diagnostics describe the environment; they do not prove package
provenance or grant execution authority.

When `orient` routes to feature preparation, research the proposed work, prepare
its intake through `heddle feature prepare`, confirm the returned policy through
the native feature-policy command, and start the feature only after the owner has
approved that complete policy.

Heddle installs its runtime and packaged resources. It does not copy the source
repository's feature workspaces or development-run evidence into the host.
Regression tests create their own inputs and need no prior feature runs.

## Add another host

Install the same selected Heddle version or checkout on the new machine. Clone
the host repository, install its application dependencies, and verify that its
agent runners and credentials meet the host's own policy. Do not run `init` again
merely because the machine is new: the integration footprint belongs to the Git
repository and should already be present.

Run the verification sequence above from the cloned host. Compare the reported
package location and interpreter with the installation mode you selected. If the
host repository is not yet adopted, follow the first-adoption procedure once and
commit that integration through the host's normal review process.

## Keep Heddle local to one checkout

Heddle can run in a shared repository whose other contributors do not use it.
Every Heddle file then stays untracked and hidden in your clone, so none of it
reaches a commit or pull request. This fits the default layout on a host that
does not already use the paths below.

Hide them in your clone's exclude file, which is never committed and which
all of the clone's worktrees share; `git rev-parse --git-path info/exclude`
names it. Do this in every clone before any Heddle file exists there:

```gitignore
/.heddle.yaml
/.heddle.lock
/.heddle/
/docs/workflow/engineering-principles.md
/docs/features/
/plans/
/docs/gate-trajectories/
/docs/patterns/
```

Keep research notes and command payload files under `.heddle/scratch/`, and
exclude any other untracked file or tool directory you keep in the checkout,
such as a local instruction file or `.claude/worktrees/`: source coverage
counts every untracked, unignored path as a change. Then adopt without the
session entry:

```bash
heddle init --no-session-entry --dry-run
heddle init --no-session-entry
```

`git status` must show none of Heddle's files afterwards. Because Git ignores
`.heddle.yaml`, Heddle delivers the rules for this mode itself: `heddle kickoff`
appends the packaged `local-checkout.md` to its briefing, and `heddle orient`
names it in a `local-checkout` note. The rules keep Heddle paths and AC,
finding and decision IDs out of code, tests, shared docs, commit messages and
pull requests, and take precedence where a briefing would cite them. Your
agents need only be told to begin feature-work sessions with `heddle orient`
and never to run `heddle` in a review session. Say so in personal `AGENTS.md`
files outside the checkout, never in a hidden file inside it: when a teammate
commits a file at the same path, such as `AGENTS.md`, a merge replaces your copy
without warning. Claude Code reads an `AGENTS.md` in any directory above its
working directory, so one in the directory that holds your checkouts serves
them all; Codex reads `~/.codex/AGENTS.md`. A `CLAUDE.md` in the checkout or
above it hides that file from Claude Code, as
[adoption](#adopt-a-repository-for-the-first-time) explains.

A new worktree or another clone has none of these files, and a checkout
without its own `.heddle.yaml` fails with `workspace-invalid` instead of
using an enclosing checkout's project. In a linked worktree of the clone its
next action is to copy them; in another clone whose exclude file already hides
them it is `heddle init --no-session-entry --dry-run`, though copying them from
your first clone keeps its configuration. Copy `.heddle.yaml`, `.heddle.lock`,
the principles file and any `.heddle/overrides/` or `.heddle/generated/`
into it as regular files, then run `heddle doctor` there; it fails on a
missing or symlinked adoption file. [Add another host](#add-another-host)
does not apply, because nothing is committed. Feature records stay in the
checkout that created them, and `git worktree remove` or `git clean -dfx`
deletes them without warning, so finish or copy out a feature before
removing its worktree or cleaning ignored files.

Merging the shared branch brings teammates' changes into the feature. Those
outside milestone ownership show as unresolved source coverage, which blocks
`heddle feature complete`; those inside it count as the feature's own work:
they need fresh verification and invalidate the dispositions of any review of
those paths not yet sealed by a stage or milestone transition. Merge late, and
before completion attribute the outside changes as the
[implementation phase](workflow.md#phase-6-milestoned-implementation-with-continuous-verification)
describes, citing a new untracked note for each merge, such as
`.heddle/scratch/upstream-sync-1.md`, that names the merged commits. Run
attribution from your own session; it is on no `heddle drive` allowlist. Never
edit or delete a cited note: that, or a later change to an attributed path
that does not return it to its baseline, makes `heddle validate`, `status` and
`orient` fail until you attribute the paths again. Start each feature from a
commit already on the shared branch: rebasing a feature that started from any
other commit rewrites its baseline, and coverage then reports
`baseline-unavailable` until `heddle feature baseline set` repoints it.

## Operate features normally

Begin each work session with `heddle orient` and follow its ordered
`next_actions`. Run `heddle kickoff` only when `orient` routes there. Use native
commands for tasks, decisions, reviews, verification, sessions, milestones, and
phase transitions. Commit useful checkpoints with the host's own commit process.

A configured verification command is a workflow fact, not permission to execute
it. The host's instructions continue to decide whether broad suites, live
providers, external effects, production changes, pushes, or publication are
allowed.

`heddle verify` and the close suite stop a stored command after 2700 s overall
or 900 s without output, the session defaults in
[the limits module](../../heddle/contracts/limits.py). Set
`HEDDLE_VERIFY_HARD_TIMEOUT_SECONDS` for a lane that runs longer, or
`HEDDLE_VERIFY_INACTIVITY_TIMEOUT_SECONDS` for one that stays silent longer;
`heddle verify --dry-run` shows the effective limits, and a stopped run names
the one it reached.

## Update Heddle safely

Checkpoint the host and any editable Heddle checkout before changing the active
runtime. Record the current runtime provenance, including the selected
installation mode, executable path, package location, interpreter, and commit or
artifact identity.

For an editable runtime, committed Python source and packaged resources are
visible to a fresh process without reinstalling. Stop long-lived Heddle
processes before relying on those edits so an older imported module cannot remain
resident.

For a selected package such as a pinned Git revision or reviewed wheel, reinstall
when the version changes. Reinstall an editable checkout as well after package
metadata, dependency metadata, build configuration, or an entry point changes.
Those installation-time inputs are not refreshed by ordinary source import.

Start a fresh process and confirm the active runtime:

```bash
heddle doctor --json
```

Run affected verification before you rely on new evidence produced by the
updated runtime. A new Heddle version never silently rewrites lock-tracked host
documents; installation and projection remain separate operations.

### Active-feature projection

When an active feature exists, preview package-resource projections before you
apply them. `heddle sync` requires that active workspace:

```bash
heddle sync --dry-run
heddle sync
```

Inspect the sync preview and apply only approved managed-region changes.
Current sync targets are the plan-status region and the root AGENTS session-entry
region; a host adopted with `--no-session-entry` has only the plan-status region.
A Heddle update that changes the session entry's text, such as its
review-session sentence, reaches `AGENTS.md` through this sync.

### No active feature

With no active feature, do not create artificial feature work merely to run
sync. Confirm the repository remains healthy instead:

```bash
heddle validate
heddle orient
```

## Adopting integrated witness guidance

New features specified with the updated briefings propose witness design at
specify and confirm it, prerequisites and explicit execution grants at the
specification checkpoint before review. Existing active features already beyond
specify reconcile their design and approvals at the next relevant lead session:
reuse sufficient grants, fill missing references, and ask only about missing or
materially changed choices. Do not invent retrospective checkpoint approval or
restart completed stages. Accepted features keep their original contract.

The implement-exit witness requirement is runtime-enforced for every feature at
its next exit from implement, with no policy-version gate. A feature already in
implement whose live grant names only the final boundary reopens
that ruling through a class-2 question before the earlier live run. Features
already past implement keep their history and may use a witness waiver at their
final boundary.

Inspect effective stage briefings, scaffolds and gate prompts before claiming
adoption: `.heddle/overrides/` and `.heddle/generated/` can shadow the package.
Updating the installation does not rewrite those resources or authored plans;
sync's managed regions do not migrate witness design. Reconcile only selected
host customizations under the existing authority. Packaged guidance is
self-contained; the host need not install this checkout's workflow documents.

## Adopting concept notes and the specification checkpoint

New features describe their concept in the brief's `## Concept` section by
answering three questions, including the footprint the change will touch, and
the owner approves it at the research checkpoint before the spec and plan are
written. A driven specify session whose bound research has no approved concept
authors one in the workspace brief, drafts against it and presents it at the
specification checkpoint. Work whose spec or plan was drafted earlier keeps its
documents; no retroactive concept is needed. The opt-in concept review defaults
to GPT-6.3 Astra through the Codex CLI; a host without Codex uses the reviewer the
owner names.

Every new feature now stops once at specify exit, after the documents are
drafted and before any review, for the owner's specification-checkpoint ruling;
a driven session records the question and the driver halts until the owner
rules. A feature whose spec cites no such ruling, and does not record the
checkpoint as off, gets it at the start of spec review, which replaces the
former full Checkpoint 1; rulings already recorded stay valid. After spec review
and after plan review, the review change confirmation asks only about changes
that would alter the owner's answer. The shared decision policy gains an
approval-of-prepared-work question type; because every gate prompt carries that
policy, every gate's `prompt_version` rotates. During implementation, review
fixes and completion, widening ownership outside the approved footprint first
needs a class-2 question. A host or owner who trusts the brief can turn either
checkpoint off (see the host configuration above); the research checkpoint then
also carries the e2e grant. Overrides of the brief, spec or plan scaffold, of
the specify, spec-review, plan-review, implement, peer-review, robustness or
complete briefing, of the spec-review or plan-review prompt, or of
`decision-routing.md` shadow this guidance until reconciled.

## Adopting review equivalence and one-step refresh

Updating mid-feature stales nothing. Records made by an earlier Heddle carry no
equivalence identity and compare raw exactly as before, and a scaffolding
review opened earlier keeps its earlier test selection through sealing. Records
written afterwards use `heddle.source-evidence/v2`, so a formatter reflow of
Python or Markdown files keeps dispositions, review evidence and witness
waivers current, while verification facts still go stale and name the change
formatting-only. The rule ids name the Python interpreter's and the CommonMark
parser's major and minor versions; after either changes, a reflow of a file
recorded under the old version reads as a change until its evidence is
refreshed.

The update adds these surfaces:

- `heddle verify --stale` reruns the actionable stale scopes readiness leads
  with, never `live`, and needs no authority beyond what each stored command
  already carries;
- `heddle review reaffirm` without `--role` and `--scope` covers every unsealed
  assignment at the current boundary, writes the rows that still qualify and
  exits 4 while others remain; readiness routes it as `review-reaffirm`
  authoring work;
- `heddle feature baseline set --commit <rev> --reason <text>` re-points a
  feature baseline that a rebase or history rewrite made unavailable; it is
  owner-run and on no agent session allowlist;
- at implement exit, the owner may accept an earlier passing witness through a
  class-5 `witness-waiver` decision when only formatting-only changes made it
  stale.

Overrides of the spec-review, plan-review, scaffold, implement, peer-review or
robustness briefing, or of the plan scaffold, keep the earlier reaffirm and
witness guidance until reconciled.

## Adopting packaged Git hooks

`heddle init` does not install hooks. To adopt one, copy it from the
installed package's `heddle/resources/hooks/` into `.heddle/hooks/` and
replace each `{{name|default}}` token with the value its manifest `source`
names (for example `layout.tests`). Then add a `repo: local` hook to
`.pre-commit-config.yaml` with the manifest entry's `id` and the keys of its
`snippet`. The `check-test-deletions`, `check-bypass-justification` and
`check-principles-amendment` hooks run at the commit-msg stage. Set
`default_install_hook_types: [pre-commit, commit-msg]` in that config and run
`pre-commit install`; without a commit-msg hook installed, those guards never
run. Their snippets set `always_run`. Keep a top-level `files` or `exclude`
from filtering out the commit message path: the test-deletion and
principles-amendment hooks then fail, and the bypass-justification hook falls
back to `.git/COMMIT_EDITMSG`.

The test-deletion guard compares test ids, `path::[Class::...]name`, between
HEAD and the index. A test moved to another file under its own name passes,
and so does a file without tests that Git sees renamed. For a rename, add one
`Test-Renamed: <old id> -> <new id>` trailer per test to the message's
trailer block; a class rename covers the members it keeps. When a commit
concludes a merge, a test a parent has must stay unless another parent lacks
it that the holder's merge base with HEAD had; a merge that discards a side's
tests (`-s ours`), or keeps once a test two branches renamed differently,
needs the bypass. The guard reads tokens, so run it under an interpreter as
new as the project's: a file it cannot tokenize holds no tests. A true
deletion still
needs `ALLOW_TEST_DELETION=1` with a `Bypass-Justification:` trailer.

## Shared decision policy

Kickoff and reviewer preparation both capture `decision-routing.md` through
`.heddle/overrides/` > `.heddle/generated/` > installed package precedence. A host
can override that resource independently of its stage or gate template. Kickoff
composes it with the validated stage body; the driver delivers that result once.
For the six stages that run review gates, kickoff places the shared review-round
rule, `review-rounds.md`, resolved with the same precedence, between the policy
and the stage body. It reaches sessions only, so no reviewer identity includes
it; doctor reports the tier it resolved from.
Reviewer authoring, effective, and reusable review identities include the policy.
`show-prompt` and kickoff expose `decision_policy_source` and `decision_policy_path`
separately from template/stage provenance; doctor validates readable nonblank UTF-8.

An override changes guidance, not command permissions or scope authority. Existing
host prose is not automatically rewritten or semantically checked; reconcile any
conflicting local rules when adopting this shared resource.
