<picture>
  <source media="(prefers-color-scheme: dark)"
          srcset="assets/brand/logos/heddle-horizontal-inverse.svg">
  <source media="(prefers-color-scheme: light)"
          srcset="assets/brand/logos/heddle-horizontal-graphite.svg">
  <img alt="Heddle" src="assets/brand/logos/heddle-horizontal-graphite.svg"
       width="360">
</picture>

Heddle is a harness for LLM coding workflows: you define what a feature must do
and how it will be proven, and the agent builds it through a formalized,
verifiable process.

Most LLM coding workflows put the process in a prompt and hope the model
follows it. Heddle formalizes the process and checks it: it records what
actually happened and refuses to advance when the evidence is missing, failed,
or stale. If you know Spec Kit, start with
[how Heddle differs from it](docs/comparison.md).

## Why Heddle?

- **Intent** — You own the conceptual work: the goal, the functional
  requirements, the acceptance criteria and, where it matters, the architecture
  and interfaces.
- **Process** — The agent implements through a formal process it can't quietly
  skip: a spec for the product, a plan for the architecture, tests designed from
  the acceptance criteria before any code (end-to-end included), and review
  rounds sized to the change.
- **Enforcement** — Each step is checked against recorded evidence before the
  next one opens. Test results are bound to the content of the files they
  covered, and review findings stay open until each one is resolved with
  evidence.
- **Accountability** — The agent is held to the standard we set for human
  teams, who rely on reviews and CI rather than a developer's word that the
  work is done.
- **Proof** — You know exactly what you'll get, the agent knows exactly what
  finished means, and completion rests on evidence.

### In practice

- **Review** — Heddle recommends a review policy based on scope, complexity,
  and testability. You confirm the review roles, models, reasoning effort, and
  round mode, with optional independent reviewers across Codex, Claude Code
  and Antigravity, so one provider can check another.
- **Continuity** — Resume with recorded tasks, decisions, verification results,
  and session handoffs. `heddle orient` identifies the next action, while stage
  briefings give agents the instructions and context for the work ahead.
- **Principles** — Host-authored engineering principles inform design choices,
  implementation, and review. The packaged guidance emphasizes repository
  research, justified scope, simple designs, and focused testing, giving agents
  a consistent basis for everyday trade-offs.
- **Autonomy** — Work interactively or use supervised automation for authorized
  stages. The driver pauses for unresolved decisions, blocked progress, and the
  human completion handoff. Review limits and non-progress checks help keep
  repeated attempts under control.

Heddle runs locally and keeps workflow records in your workspace. The
recommended review policies use Codex, Claude Code and the
[Antigravity CLI](docs/workflow/host-integration.md#use-the-antigravity-review-lane)
(`agy`). Both policies recommend Gemini 4 Neon for milestone reviews.
Choose reviewers that your host can run before confirming the policy.

## Try it in two minutes

You need [uv](https://docs.astral.sh/uv/); it fetches Python 3.13 on demand.
You do not need Codex, Claude Code or Antigravity to look around. Heddle calls
those runners only when a confirmed review policy schedules a model review; a
concept review you opt into before the spec is a separate call.

Run the v0.3.0 release without installing it:

```bash
uvx --from git+https://github.com/Wrosinski/heddle@v0.3.0 heddle help
```

Or put it on your `PATH`:

```bash
uv tool install --python 3.13 "heddle @ git+https://github.com/Wrosinski/heddle.git@v0.3.0"
heddle help
```

Replace `@v0.3.0` with `@dev` to follow unreleased work instead.

The PyPI package named `heddle` is an unrelated project; do not install it by
bare name.

Then take the [tour](docs/tour.md). It creates a throwaway repository, adopts
it, admits one feature with every model review switched off, records real test
evidence, and ends at the boundary Heddle refuses to cross. The transcript in
the next section is taken from it.

## What it looks like

A feature moves through eight stages: specify, spec review, plan review,
scaffold, implement, peer review, robustness, and complete. Your agent does the
work in each stage. Heddle records the facts, tells the agent what is legal
next, and refuses the transitions the facts do not support.

Adoption writes four files and nothing else:

```console
$ heddle init
init:
  create: .heddle.yaml (scaffold-once)
  create: AGENTS.md (managed-region)
  create: docs/workflow/engineering-principles.md (scaffold-once)
  create: .heddle.lock (runtime-owned)
```

Admission takes a researched intake and a review policy you confirm in full.
From then on every session starts the same way:

```console
$ heddle orient
add-rate-limit — stage specify (authorized through specify) — fresh entry
  task: (none)
  guidance (read-only): stage-work; briefing: heddle kickoff --feature add-rate-limit
  blocking:  awaiting-human-authorization
  next: heddle kickoff --feature add-rate-limit — render the specify briefing — fresh stage, no facts yet
```

Proof is recorded against the files it covered. Change one of them and the
proof stops counting (trimmed):

```console
$ heddle verify --scope m1
verify [add-rate-limit] revision 10

$ heddle status
  ...
  verification m1: fresh

$ printf '\n\ndef limit(client):\n    return True\n' >> src/app.py

$ heddle status
  ...
  blocking:  verification-missing, awaiting-human-authorization
  verification m1: content-stale; rerun: heddle verify --scope m1 --expect-revision 11 --feature add-rate-limit

$ heddle phase-exit
heddle: error[verification-missing]: verification scope 'm1' is not fresh: content-stale
  hint: rerun every listed verification action and retry the transition
  next: heddle verify --scope m1 --expect-revision 11 --feature add-rate-limit - refresh m1 verification (content-stale)
```

Git was not consulted. The runtime compared the owned files with the manifest
from the recorded run and refused the boundary.

### The process, distilled

1. **Research and route.** The agent researches the change. You choose Direct
   work or a Heddle feature. Prepare records the intake and recommends a
   review policy; you confirm the whole matrix; start admits the feature.
2. **Define.** At specify, the agent drafts the feature spec (goal, scope,
   acceptance criteria) and the implementation plan (architecture, approach)
   from your intent, using packaged scaffolds. You confirm the scope and the
   end-to-end test shape before anything is built. `heddle kickoff` renders the
   briefing for whichever stage is current.
3. **Review.** Each role in the policy runs through `heddle run-gate` with
   Codex, Claude Code or Antigravity as a non-modifying reviewer that may run
   commands. Findings stay attached to the review that raised them; the lead
   records an evidence-bound disposition for each; closure is derived, not
   declared.
4. **Design the proof.** At scaffold, the agent turns the acceptance criteria
   into executable tests at the real application boundary, end-to-end
   included, and binds the commands that will prove them. When the policy
   includes test-scaffolding review, its findings close before implementation
   starts.
5. **Build and prove.** Milestones declare owned paths and a verification
   command. `heddle verify` runs it and records exit code, log, and content
   identity. `heddle phase-exit` moves one stage only when the recorded
   evidence supports it.
6. **Close.** Completion is human-owned. Acceptance needs current proof, the
   configured close suite, and an explicit grant. Records are retained locally.
7. **Automate when you choose.** `heddle drive` executes the next legal
   actions until it reaches a decision, a blocker, or the human handoff.
   It is experimental and not yet recommended for production work. Run
   production features from an interactive lead session, which does stage
   work itself or delegates it to subagents it manages.

### What to expect

- Inputs are small YAML or JSON payloads; `heddle help` prints every schema
  with an example.
- Every mutating command returns a revision, and the next command can guard on
  it, so two sessions cannot silently overwrite each other.
- Records live under the plans and intake directories in your repository.
  Whether you commit them is the host's decision.
- Model reviews cost exactly the provider calls the confirmed policy schedules,
  plus any concept review you opt into. All-off is a legal policy; final proof
  is required regardless.
- Expect more ceremony than a slash command. Small changes can take the Direct
  route without a workspace.
- This is version 0.3.0. Contracts can change between releases.

## Quick start

### Install Heddle for adoption

The two-minute install above pins the release tag. For a repository you
mean to keep, choose one installation mode; see the
[host-integration guide](docs/workflow/host-integration.md) for setup details.
Requires **Python 3.13+**, [uv](https://docs.astral.sh/uv/), and installed,
authenticated Codex, Claude Code or Antigravity (`agy`) runners for the review
roles you select.

#### Editable checkout — develop Heddle

Use a local clone when you want your Heddle source edits to take effect in new
CLI processes. Replace `<checkout>` with that clone's absolute path:

```bash
uv tool install --force --editable --python 3.13 <checkout>
```

#### Pinned Git commit — use a fixed version

This non-editable installation uses a fixed snapshot, independent of later
changes to a local clone. Replace the placeholder with a reviewed full commit SHA:

```bash
uv tool install --force --refresh --python 3.13 "heddle @ git+https://github.com/Wrosinski/heddle.git@<full-commit-sha>"
```

#### Reviewed wheel — use a built package

Also non-editable; install the exact wheel you reviewed:

```bash
uv tool install --force --python 3.13 /absolute/path/to/dist/heddle-<version>-py3-none-any.whl
```

Editable source changes need a fresh CLI process; metadata or dependency changes
also need reinstallation. For non-editable installations, rerun the chosen
install command to select a new commit or wheel.

### Adopt a host

From the repository you want Heddle to manage, preview and apply its setup:

```bash
heddle init --dry-run
heddle init
```

Init preserves existing `AGENTS.md` content while integrating its session-entry
instructions. The adopter must author and ratify
`docs/workflow/engineering-principles.md`: set `status: ratified` after reviewing
and adopting those principles. Interactive work proceeds without it; the
automated flow stops on a `principles-not-ratified` blocker until it is set.
The adopter must also create and ratify a testing strategy at
`docs/workflow/testing-strategy.md`, using Heddle's as a baseline, adjusting it
or writing a new one; the
[host-integration guide](docs/workflow/host-integration.md#create-and-ratify-the-testing-strategy)
describes the three routes. No Heddle command checks it.
Then run doctor to check the installation:

```bash
heddle doctor
heddle orient
```

If the host already has Heddle configuration and principles but no adoption lock,
use `heddle init --adopt-existing --dry-run` before applying
`heddle init --adopt-existing`. See the
[host-integration guide](docs/workflow/host-integration.md) for refusal handling
and configuration details.

### Start your first feature

Ask your agent to research the change, then choose Direct work or a formal
Heddle workflow. For Heddle, the agent prepares the intake and presents the full
review policy for your confirmation before starting:

```bash
heddle feature prepare <slug> --area <area> --from-file <intake.yaml>
heddle feature policy <slug> --from-file <approved-policy.yaml> --expect-revision <revision>
heddle feature start <slug> --area <area> --expect-revision <revision>
heddle orient --feature <slug>
```

The files contain researched intake and the complete owner-approved policy;
`heddle help` describes their schemas, and the [tour](docs/tour.md) shows
worked examples of both. Use the current revision returned by each mutating
command for the next command's guard, then follow `next_actions`.

## Daily use

Start each session with `heddle orient` and follow its `next_actions`.
Run `heddle kickoff` when routed, `heddle status` for progress and blockers,
and `heddle help` for commands. `.heddle.yaml` holds host configuration;
native commands maintain workflow state. Repository instructions and your
authorization continue to govern test runs and external actions.

## Updating

Stop long-lived processes, especially `heddle drive`, and checkpoint your work
before changing installations. Start a fresh CLI process and run `heddle doctor`
after updating. Follow the [update procedure](docs/workflow/host-integration.md#update-heddle-safely)
for verification, runtime compatibility, and explicit projection previews.
Installation changes never silently rewrite host documents.

## Documentation and contributing

- [Tour](docs/tour.md): one feature from adoption to a refused boundary, in ten minutes.
- [How Heddle differs from Spec Kit](docs/comparison.md): enforcement, verification, review, lock-in, and cost, side by side.
- [Workflow guide](docs/workflow/workflow.md): the development lifecycle.
- [Workflow model](docs/design/workflow-model.md): state, review, and evidence rules.
- [Architecture](docs/design/architecture.md): package structure and integration boundaries.
- [Testing strategy](docs/workflow/testing-strategy.md): test design, speed targets, selection and execution authority.
- [Writing tests](docs/workflow/writing-tests.md): how to design, write and review one test.
- [Release process](docs/workflow/release-process.md): how a version is qualified, tagged and published.
- [Changelog](CHANGELOG.md): what each release changed.
- [Contributing](CONTRIBUTING.md): development setup and checks.
- [Security](SECURITY.md): vulnerability reporting.

Heddle is copyright Wojtek Rosinski and distributed under the [MIT License](LICENSE),
with no support commitment, guarantees, or warranty. Review commands before
allowing them to change a repository or call an external service.
