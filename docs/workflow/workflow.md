# Agent-Driven Development: Complete Workflow Reference

Heddle records workflow authority, evidence and the next legal action. The user
and implementing agent supply product and engineering judgment. This reference
explains the lifecycle; it is not another state machine or review schedule.

## How to Use This Document

Enter a session with `heddle orient`, follow its ordered `next_actions`, and run
`heddle kickoff` only when routed. The delivered stage briefing owns detailed
work instructions. Native operations own state transitions, policy, commands,
decisions, tasks and sessions; never hand-edit those facts.

Use [document structure](document-structure.md) for the two-document boundary,
[brainstorming guidelines](brainstorming-guidelines.md) for research and scope,
[engineering principles](engineering-principles.md) for preferences, and the
[testing strategy](testing-strategy.md) for proof selection and execution
authority. Load the sources needed for the current decision. Missing access is
unavailable evidence, not evidence of absence.

Test execution follows the [testing strategy](testing-strategy.md). Use focused
affected selections and direct consumers: during edit loops and between review
rounds, rerun only fast failed, directly affected, or unrun checks (a couple of
seconds or less), defer full suites and slow tests to a single pass once the
milestone or stage's review rounds converge, and run costly live tests
(`> a couple of dollars`) only once after finishing the whole implementation
and once again, if needed, after finishing all review stages just before
completion. Broad suites and both local
full-workflow e2e and live tests need explicit execution authority for that scope;
phase exits, review, pre-merge and populated commands do not independently grant
it. Existing applicable grants persist. Keep required unrun proof pending and
report carried-forward evidence, deferred stage-completion suites, and optional
unrequested regression separately. Inspect nested launches, and
do not substitute a focused pass for a required native verification scope.

## Core Principles

- **Fix the demonstrated cause.** Distinguish model instructions, missing
  context, tool delivery and runtime defects. Behavior-changing instruction
  edits follow the [prompt-refinement protocol](prompt-refinement.md).
  Unexpected Heddle behavior follows the [Tooling Discovery Protocol](#tooling-discovery-protocol).
- **Make governing knowledge discoverable.** Keep each contract in one home
  with source-backed reading pointers. Self-containment means sources are
  accessible, not that the plan copies the spec or chat becomes authority.
- **State outcomes; delegate reversible internals.** ACs own observable
  promises. The spec resolves consequential commitments; the plan explains
  approach and architecture. Scaffolding supplies discriminating test cases.
- **Deliver useful, verifiable increments.** Milestones earn their boundaries
  through capability, dependencies and proof, not hours, line counts or a
  fixed number of tasks. Record task progress through native operations.
- **Enforce at the defining owner.** Prefer an existing type, linter or
  structural check for a real invariant or recurring failure. Delete redundant
  guards when the structural cause disappears; do not add checks merely
  because wording can be matched.
- **Keep decisions and evidence honest.** Reconcile substantive discoveries,
  preserve failed and withheld evidence, and distinguish source freshness from
  assertion quality or execution authority. A clean review is not a test run.
- **Propagate durable knowledge.** Move lasting lessons into their permanent
  document home; keep progress and execution detail in retained native history.

Measure gate effectiveness at every feature close; improvement proposals remain
owner-decided under [Gate Quality Monitoring](#gate-quality-monitoring).

## Workflow Selection

Research precedes formal admission. Assess **scope** (Small/Medium/Large),
**complexity** (Low/High), and **testability** (Full/Partial/None) independently.
Explain what is known, consequential uncertainty and proof limitations. These
axes inform a recommendation; none grants permission or implies another axis.

Use `heddle feature prepare` with its declared research-input contract. Present
the recommendation and confirm the user's **Direct** or **Heddle** choice.
Direct work creates no formal workspace, spec, plan or review schedule. For
Heddle, present the complete resolved per-role matrix and record the user's
actual confirmation through `heddle feature policy`; then use `heddle feature
start` and follow its emitted actions. When the owner states how far the
feature may run, record that ceiling and where they said it at start with
`--through`; without it the grant ends at `specify`. While the specification
checkpoint is on, the feature still waits at specify exit until the owner
resolves that checkpoint. Host exclusions remain constraints, not silent
substitutions. Native help owns argument and payload spellings.

The confirmed policy records `off`, `upper-limit` or `convergence` per role,
reviewer tuples, each secondary's `secondary_rounds` window, required contexts
and any maximum. Change it only through its
explicit amendment operation. One such amendment is a second-model
milestone-review secondary, which the Full base already recommends. When a
milestone reuses or rebinds an inherited boundary and the policy has none, the
specify session asks the owner about it in a question of its own,
apart from the specification checkpoint, and the owner applies an approved
amendment before implement starts; it serves every milestone's review.
Runtime-owned closure accounts
for required passes, current evidence, dispositions and decisions. No document introduces a hidden
round cap, waives a selected role or schedules a retired synthesis gate.

The former tier presets and automatic tier overrides are retired. Historical
policies remain interpretable under their recorded version, not templates for
new admission. Every formal feature retains mandatory final proof even when
all model-review roles are Off.

## Architecture & Orchestration

The implementing agent coordinates work through native actions. Formal reviewers
are non-modifying judgment producers that may run commands to gather evidence;
the runtime records their canonical results.
The lead dispositions original findings and records owner decisions without
rewriting a reviewer result into a new combined authority.

Use [exploration patterns](subagent-exploration-patterns.md) only when independent
read-only work is available, authorized and useful beside local work. Explorer
reports are evidence, not formal reviews, decisions or state-writing authority.
Formal review slots launch concurrently by one rule at every stage. When
readiness would route two or more review slots whose reviews read none of each
other's findings, such as the primary and secondary of one review or distinct
reviews due together, it emits one `heddle run-gates` action in place of their
`heddle run-gate` actions. The command accepts only `--feature`. It re-derives
the set under one lock per gate, prepares every member from one state snapshot
exactly as that slot's own `run-gate` would, and runs isolated workers. Workers
write gate artifacts; the parent alone records each result, in catalog role
order and primary before secondary, as soon as the next one is available. A
recorded unconverged verdict is a completed review: the command returns
`ok: true` with exit 4, as `run-gate` does for one slot. It fails
(`ok: false`) only when a member fails, is interrupted, cannot launch or cannot
be recorded. Set `reviews.launch: sequential` in `.heddle.yaml` to launch one
slot at a time.

Off roles, unauthorized stages, slots the host's `gates` or `agents` settings
refuse, sealed reviews, slots that already have an accepted review, and reviews
whose completed output awaits repair after a source change never join a set. A
refused slot, or a lone remaining one, keeps its `heddle run-gate` action and
its place. Do not construct a role list or worker count: no such
public inputs exist. When no set launches, the refusal names its cause in
`details.cause`: `launch-sequential`, `implementation-pending`,
`other-work-first`, `single-slot` or `no-launchable-slot`, or
`launch-set-changed` when the set changed while `run-gates` waited for its
locks. Every launch and refusal lists the slots of routed reviews it left out,
with their reasons, under `excluded_slots`, unless the set itself could not be
derived. The current milestone's
review is exit evidence: while that milestone has no tasks or an unfinished one,
`run-gates` and the slot's own `run-gate` both refuse it (`task-incomplete` for
`run-gate`) and name the open work. On a provider failure, interruption, or
CAS conflict, inspect every returned member summary; each carries its own
remedy naming its role, scope and reviewer. Completed artifacts remain available for restart, and
`heddle run-gates` or the slot's own `run-gate` records recoverable output
before admitting another provider call. Commands carrying
`--expect-revision` remain sequential and must reread the revision before each
write. This reference grants neither delegation nor external execution.

### Decision Classification Protocol

The [shared decision policy](../../heddle/resources/decision-routing.md) owns
when to apply existing authority, investigate, decide, ask, or stop dependent
work. Kickoff and gate preparation deliver it in full. Engineering principles
own preferences; this workflow owns checkpoints and native recording actions.
Decision ownership, severity, and execution permission remain separate.

Review findings preserve their native IMPLEMENT, REPORT and IGNORE meanings.
Act on in-scope IMPLEMENT work, route REPORT to its owner, and retain IGNORE as
awareness. Account for exact original run/finding identities, contradictions
and coverage through native disposition operations. An aggregate summary or
reviewer's no-issue statement cannot settle missing coverage or a pending choice.
Milestone review reports an observation or limitation that states a departure
from an acceptance criterion, a spec clause, a recorded decision or a later
lane as a finding, unless it cites evidence that the commitment holds or an
owner decision that accepts the departure. A Minor finding, limitation or
observation needs no correction of its own, but before recording `@coverage`
the lead states how each MUST criterion or decision it names is satisfied or
what gap remains. After a material change to a milestone's reviewed code or
proof since its latest round, the lead judges whether another verification
round is needed before the milestone advances, weighing what changed, the
severity of the findings it touches and whether rerun proof covers it, and
records that judgement in the dispositions' reasons or the session log;
formatting-only changes, later milestones' work and reviews that are off need
none. The lead may also stop at the latest round when the remaining findings
are of low importance. At a confirmed round limit, the owner decides whether to
allow another round. A driven session opens a round itself, limited to a
verification round in the assignment's scope, and the milestone advances only
once its review converges. Kickoff delivers this rule to every review stage as
the shared [review-round rule](../../heddle/resources/review-rounds.md).

When a review stops for no progress, no decrease or its round cap, the native
round-open operation records an owner question in place of a round. It reports
the recorded stop as success (`ok: true`) with exit 4, naming the stop
decision, because owner work remains before any further round. An owner can
authorize one next round with `heddle decisions resolve <id> --kind
continue-review --resolution <rationale>`; `--routes-to` is optional for a
continuation and defaults to the feature spec. The resolution binds the exact
assignment and stopped round; advancing the round consumes it, and replay
grants no extra pass. While a round remains under the policy, readiness routes
that round before the stage exits, even when the lead has since closed every
row.
A reached cap still requires an explicit feature-policy amendment, so a
round-limit stop lists both steps up front: the resolution, then
`heddle review allowance`. A generic `disposition` ruling does not authorize
another stagnant round. Later stops get new questions, while all previous
rounds, decisions and obligations remain.
Use `heddle review allowance` to preview or publish an owner-approved absolute
quality round ceiling for an existing upper-limit role. The command changes no
provider retry budget, invokes no provider, and leaves the stop in force. With
the stop resolved by `continue-review` and the cap raised, in either order, use
`heddle review round-open` through ordinary native routing.

For an unsealed assignment, disposition freshness follows its review subject. Spec review
tracks the spec; plan review tracks the plan and governing spec; implementation
reviews track feature inputs and the assigned milestone's owned paths (the union
of owned paths for feature-wide assignments). Each disposition also tracks its
explicitly cited evidence. A relevant edit invalidates that disposition; an
uncited plan edit does not reopen spec review, and an unrelated milestone edit
does not reopen another milestone's review. Reviewer inspection and verification
evidence retain their own provenance checks. Older dispositions whose broad
source basis differs need a new supported disposition; historical evidence is
never silently stamped fresh or converted into a mandatory provider rerun.
Successful duty-bearing stage and milestone transitions seal accepted predecessor
assignments in boundary receipts. Later changes do not reopen that accepted work;
current milestone and final proof still qualify against live evidence. See the
[review closure model](../design/workflow-model.md#review-results-and-closure).

### Batching Protocol

Use the shared policy's question types and content. Keep the actual owner's
answer in native decisions and the decision journal. The spec's Decision Log
holds lasting alternatives and rationale, not checkpoint transcripts or a second
operational ledger. A lead applying a standing grant records that grant and its
scope in the rationale; the resolution-source field alone does not name the actor.

## Workflow Overview

Research and route confirmation precede formal specification. The native stages
then cover specify, spec review, plan review, scaffold, implementation, peer
review, robustness and completion. A stage may have no selected model gate;
its required work and proof still apply. The runtime derives order and legal
advancement from the recorded policy and current evidence.

| Review role | Responsibility |
| --- | --- |
| `spec-review` | Product contract, scope, concepts and consequential commitments |
| `plan-review` | Approach, methodology, technical architecture and delivery proof |
| `review-test-scaffolding` | Executable test design, AC linkage and proof adequacy |
| `milestone-review` | Milestone implementation correctness and code quality |
| `peer-review-sequential` | Integrated implementation review under its named dimensions |
| `complexity-review` | Necessity, ownership, dependencies and simplification |
| `behavior-review` | Observable behavioral consistency and consumer contracts |
| `robustness-analysis` | Conceptual boundary risks, failure classes and integration scenarios |

Use the selected role's delivered input boundary. Do not substitute a retired
gate, treat one role as another, or infer a provider tuple from an old example.

## Phase 1: Research & Problem Understanding

Clarify the user outcome, smallest useful slice and negative scope. Inspect
actual callers, integrations and repository precedent. Begin related-spec
discovery with `heddle search "<intent>" --titles-only`; a successful zero-hit
result stands, while command failure permits the documented knowledge-index
fallback. Distinguish observed behavior, inference and unknowns.

Resolve consequential commitments and label assumptions. Delegate reversible
internals rather than inventorying every future file or test. Follow the
brainstorming scope-authorization contract and native intake described above.
The research checkpoint is not the later specification checkpoint.

Both later owner checkpoints, the specification checkpoint and the review
change confirmation, are on by default. A host turns either off for every
feature under `checkpoints` in `.heddle.yaml`; at the research checkpoint the
owner may skip either for one feature. Turning one off removes the green light
on conforming work, not owner ownership: scope changes, concept deltas,
footprint widening and execution grants still go to the owner as approvals of
prepared work.
When the specification checkpoint will not run, the research checkpoint asks
for the e2e grant it would have carried.

Before specifying, describe the concept in the brief's `## Concept` section by
answering three questions at the altitude of concepts and high-level contracts:
what are we building, how are we building it (including the footprint it will
touch), and how will we know it works. The owner approves it at the research
checkpoint with the decomposition, before the spec and plan are written; a
driven specify session without an approved concept drafts against it and
presents it at the specification checkpoint. An independent concept review runs
only when the owner opts in; by default it is GPT-6.3 Astra at `xhigh`, run
directly through the Codex CLI with a prompt written for the feature, not a
native gate. The [brainstorming guidelines](brainstorming-guidelines.md) own its
sections and review procedure.

## Phase 2: Specification (Feature Spec + Implementation Plan)

The spec owns the product goal, approved scope, concepts, the canonical AC list
and Design Commitments. The plan owns approach, technical architecture,
methodology, sequencing and proof strategy. Use their canonical scaffolds and
[document contracts](document-structure.md); do not create another template here.
The spec's Approved MVP retains the approved concept's "How are we building
it?" answer verbatim and the spec elaborates it; the plan follows its approach,
flow and footprint. A departure is a labeled concept delta, not a silent change.

Keep machine-read AC/milestone identifiers and reader anchors stable. Preserve
Priority and Verified-by linkage without turning each AC into an exhaustive
test inventory. Signatures are spec material when they promise behavior to a
consumer; chosen implementation interfaces otherwise belong in the plan and
actual source. Standing enforcement and native commands are referenced, not
copied. Record delegated internals explicitly where that affects review.

After drafting both documents, propose the integrated witness in the plan's
`### Integrated Witness Proposal`. Name the complete flow, e2e and feasible live
lanes, AC coverage and concrete fallback witnesses, pass conditions, real versus
doubled systems, alignment criteria/artifacts, prerequisites, execution stages,
caps and finishing criterion. State the conceptual lane posture in the spec.
Record its rulings at the specification checkpoint below. The proposal itself
grants no execution.

## Specification Checkpoint

Before any review starts, the specify lead gives the owner a short overview of
what was specified, and the owner gives an explicit green light. The overview
re-answers the approved concept's three questions for what was actually
specified: each part that held is "as approved", each difference is described,
and what the concept could not know is added (changed or added parts, the
components the plan names, the ACs, the definition of done, the e2e/live
scenario and its cost, and anything judged rather than checked). It then checks
scope (anything, including growth inside an authorized part, that does not
trace to the parts authorized at the research checkpoint and the approved
concept) and footprint and complexity (owned paths against the approved
footprint, contracts changed, new public surface, structure no AC needs), with
evidence and exceptions first. A small feature gets a few sentences.

The lead records one class-8 question, `Specification checkpoint: <slug>`, with
the overview as its body. It carries scope per part, concept deltas and the e2e
shape, stages and grant; live, or declining live for a feature in either live
case,
adds the class-5 `Live witness: <slug>` question. Both are cited in the spec's
Approved MVP and the plan. Both are approvals of prepared work, a question type
the shared decision policy defines: a single option, and revisions happen in an
interactive specify session while the questions stay open, because resolving
lets the driver advance to spec review. Later, widening ownership outside the
approved footprint (the spec's retained Footprint plus accepted widenings)
needs one class-2 question first; tests and docs follow the area they serve.
When the checkpoint is off, the spec's Approved MVP records that and who turned
it off in place of the ruling, the plan cites the research checkpoint's e2e
grant by its research reference, and a live lane still gets its class-5
question.

## Phase 3: Automated Spec Review & Refinement (CLI Gate)

Follow the selected native spec-review assignment. It evaluates the observable
contract, scope and commitments; omission of reversible internals is not itself
a defect. Required scope assessment and every required dimension remain covered.

Remediate findings within their authority, preserve original results and record
explicit dispositions. Reruns follow the native required-pass/stop policy and
prior-result boundary. No EARS mirror, copied-contract sweep, code-layout quota
or separate synthesis is required for new documents.

## Review Change Confirmation

Reviews tend to add requirements. The review change confirmation keeps those
additions visible to the owner without re-asking what the specification
checkpoint settled. The spec-review lead first checks that ruling in native
state, since the gate cannot see it, and reconciles the documents with it; a
spec without a cited ruling gets its green light there, before the first gate
run. At the exit of spec review, and again at the exit of plan review, the lead
asks one approval-only class-2 question about changes that would alter the
owner's answer, unless a gate REPORT already owns them, or asks nothing. An
addition a review proposed defaults to a named deferred follow-up. When the
confirmation is off, it still covers changes to scope, the approved concept or
a witness grant, but not refinements inside the approved parts.

## Phase 4: Plan Review (CLI Gate)

The plan explains why its approach meets the spec, what owns each change and
how dependencies and interfaces fit actual consumers. Review commitments made
and internals delegated; challenge unnecessary abstraction, duplicated authority
and outward dependencies using the named Architecture principles.

Verification and milestone scope must cover the canonical ACs and declared
failure classes. Unknowns may justify a prototype with explicit promotion or
discard evidence. Lines, hours, task counts and a copied Design Context do not
establish plan quality. Run the selected assignment and record closure natively
before scaffolding when the runtime requires it.

Check that the confirmed witness drives the approved flow through the real
application boundary, doubles only external systems, covers required ACs across
its routes, and has credible prerequisites, caps and explicit grants. Follow the
referenced native rulings, or the cited research reference for an e2e grant
made at the research checkpoint; plan prose alone cannot establish approval. Changes
plan review makes to what the owner approved go to the review change
confirmation at this stage's exit.

## Phase 5: Test Scaffolding

Translate ACs into executable, non-tautological assertions at the actual
production boundary, using the reviewed plan's architecture and real interfaces.
Inspect existing tests, fixtures and infrastructure before choosing commands.
Classify effects and execution authority separately from purpose and cost under
the testing strategy. Realize the confirmed proposal and bind exact acceptance
and declared live commands within the checkpoint grants. Scaffolding can safely
collect e2e/live witnesses; collection is not execution proof and scaffold
execution needs its own explicit coverage in a grant. A material change to lane
coverage, conditions, real/doubled systems, effects, stages, caps or user-required
prerequisites is a class-2 question referencing the original ruling before
dependent work. Preserve complete AC coverage through named fallback witnesses.

Record exact commands natively, prerequisites and AC coverage in their plan
reader sections, and actual test links under Verified-by. Follow the selected
scaffolding review assignment. Missing proof remains pending; do not weaken a
contract or launch a nested broad workflow to make scaffold look green.

### Smoke Failure Ownership

Feature-caused or unattributed red blocks the applicable boundary. An exception
requires proven pre-existing, outside-owned failure, retained exact evidence and
the explicit current owner decision supported by native degraded-smoke policy.
A close-stage acceptance does not silently authorize an earlier phase exit.
Preserve the failure as red, with its disposition separate from the result.

## Phase 6: Milestoned Implementation with Continuous Verification

Read the current milestone, governing ACs/Design Commitments, plan architecture
and actual interfaces, plus the witness proposal and its native rulings. Expand
tasks at the current frontier through native
operations. Implement the owned slice, run affected authorized checks, repair
change-caused failures, and record evidence and task completion truthfully.

Use the milestone's selected review assignment and original-finding disposition
flow. Between milestone-review rounds, verify fixes with fast targeted checks
(a couple of seconds or less) and defer full or slow milestone verification
until all review rounds for that milestone converge; run it once before
advancing. Never run costly live suites (`> a couple of dollars`) per
milestone. Final review or all-Off policy does not replace milestone proof. Advance
only when the native boundary is satisfied. Commit scoped behavior changes
separately from mechanical cleanup using the repository's commit procedure.

After the last milestone and all of its review rounds converge (whole
implementation finished), run every declared witness lane once with `heddle verify
--scope acceptance` and, when live is declared, `--scope live` (isolating
failing or unrun live scenarios via selection flags rather than repeating
unaffected passing ones). Phase exit to
peer review refuses until each lane passes on current content, so reviews start
from a feature the witness has shown to work. When a lane passed and then went
stale only through formatting-only changes, readiness also offers the owner a
class-5 `witness-waiver` question: resolved as `accept-prior-witness`, it
accepts the earlier witness at implement exit instead of a rerun. A content,
membership or ownership change, or a witness that never passed, still needs
the rerun. The lead performs any declared alignment assessment on this
pre-review run, so reviewers can inspect it.

`heddle verify` runs a stored command under Heddle's hard and inactivity
limits: the session defaults in [the limits module](../../heddle/contracts/limits.py),
2700 s overall and 900 s without output, unless
`HEDDLE_VERIFY_HARD_TIMEOUT_SECONDS` or `HEDDLE_VERIFY_INACTIVITY_TIMEOUT_SECONDS`
sets another. Before a long lane runs, raise the hard limit above its expected
duration and the inactivity limit above its longest stretch without output;
`--dry-run` shows the effective values. Each run reports `run`: how it
ended (`completed`, `timeout`, `inactivity` or `launch-failed`), its elapsed
seconds and its limits. A run Heddle stopped records a failing fact and names
the limit to raise. It reports no pytest `counts`, because a chained command's
last summary may belong to an earlier step; otherwise `counts` are the last
pytest summary in the log.

Milestone ownership may name another feature's Heddle records when a migration
explicitly changes or deletes those exact paths. It may not name the active
feature's workspace, close records, or the shared gate-effectiveness log, and a
broad `plans` declaration is invalid because it overlaps those controls. After a
milestone is done, ownership can only expand. Replacing its nonblank verification
command additionally requires that strict expansion and must preserve the
recorded expected result; filling a previously blank command remains the narrow
one-way repair.

When a long-lived feature incorporates unrelated work, inspect every unresolved
path before completion. Add the feature's own omissions to milestone ownership
and refresh the affected verification. Attribute exact outside-feature changes
with `heddle feature sources attribute --feature <slug> --from-file <json>`.
The command accepts `--dry-run` and `--expect-revision` and publishes an atomic,
append-only batch:

```json
{
  "schema": "heddle.source-attribution-input/v1",
  "attributions": [
    {
      "paths": ["src/other_feature.py"],
      "references": ["docs/other-feature-scope.md"],
      "reason": "Delivered by the separately accepted feature cited here."
    }
  ]
}
```

This records the author's scope judgment; it does not infer ownership from Git
or establish analytical acceptance. Heddle binds each leaf's content, type and
executable bit, including deleted paths, and the cited regular evidence files.
Owned paths, directories, unknown paths and mutable self-references are rejected.
Changed bindings block coverage until explicitly re-inspected and attributed
again, unless Git reports no change to the path since the feature baseline:
it then needs no coverage, and its attribution is moot until Git reports a
change again. New unclassified paths still block. Later ownership takes precedence and
requires normal source-bound proof. Attribution never rewrites the baseline,
shrinks ownership or supplies verification evidence.

### Formatting, Review Equivalence and Refresh

Every recorded source path keeps its raw identity: the digest of its exact
bytes, kind and executable mode. Review equivalence adds a versioned rule
digest beside it for two file kinds, so a formatter reflow stops reopening
reviews:

- `python-tree/1` for `.py` files compares the syntax tree, comments and
  cleaned docstrings, so quotes, trailing commas, line splits and blank lines
  do not count. Its rule id names the interpreter's major and minor version.
- `markdown-text/1` for `.md` files ignores table padding, delimiter dash
  counts, internal runs of spaces, trailing whitespace that is not a hard break
  and line endings. Code, HTML blocks, front matter, link targets and every
  rewrap still count. Its rule id names the CommonMark parser's version.

Every other file, and a record made before source evidence v2, compares raw.
Review evidence (disposition bases, reviewer bases, cited references) and
witness waivers stay current across review-equivalent changes. Verification
stays raw, because a stored command may read the exact bytes: a reflow makes a
fact `content-stale`, and its explanation names each path `formatting-only`.
Content delivered to reviewers and commands is always the raw working bytes.
Phase exit and milestone advance re-bind dispositions that are current only by
equivalence, then seal the current raw basis.

Stale explanations carry typed `changes` naming each changed path or
component and its kind. Refresh in one step per kind of evidence:

- `heddle verify --stale` reruns the actionable stale scopes readiness leads
  with, each recorded as its own fact, and lists the scopes it skips with their
  reasons; with nothing to run it exits 0. It never runs `live`, missing,
  failed or command-stale scopes. It continues past a recorded failing run and
  then exits 3 with every row, and stops at anything else, such as a conflict
  (exit 5) or an integrity failure, keeping the rows already recorded and
  listing the unrun scopes.
- `heddle review reaffirm`, after the lead judges that recorded resolutions
  still apply, writes every stale row of the unsealed assignments at the
  current boundary whose citations and evidence still qualify. It lists the
  rest with their changed paths and exits 4 while any remain, 1 when none was
  writable, and 0 when nothing remains. `--role` with `--scope` narrows it to
  one assignment. Readiness routes it as `review-reaffirm` authoring work, so
  the driver opens a session rather than running it.

The scaffolding review judges the declared tests and bindings plus every test
under the tests root that differs from the feature baseline under review
equivalence, so a commit and its revert change nothing. If a rebase drops the
baseline, readiness reports `baseline-unavailable` and the driver blocks; the
owner re-points it with
`heddle feature baseline set --commit <rev> --reason <text>`, which no agent
session may run.

### Document Reconciliation

The spec defines intended behavior, code shows current behavior, the plan
explains approach, and state records progress and authority. Resolve a real
contradiction at its defining owner. Do not rewrite a consumer promise to match
a bug or update the reviewed plan merely because the working frontier moved.

### Impact Assessment During Implementation

Assess a discovery before proceeding:

- **Level 1:** local implementation changes, with ACs and commitments intact;
  record the approach and evidence in milestone notes.
- **Level 2:** downstream approach or sequencing changes with the governing
  contract intact; update affected native milestones and plan judgment, propagate
  durable lessons at the boundary, and refresh invalidated proof/review.
- **Level 3:** an AC cannot hold, a consequential assumption is false, or an
  owner decision's trade-off no longer holds; stop work that relies on it,
  record the invalidation and resolve the governing choice before continuing.

### Re-Plan Protocol (Level 3)

Record what changed, its evidence, affected ACs, assumptions and decisions, and
the available alternatives. Consult engineering principles; escalate choices
that still belong to the owner. Amend the governing spec only under that
authority, align plan architecture and remaining native milestones, then
refresh affected qualification. No copied Design Context needs synchronization.
Independent work may continue only where the unresolved contract cannot affect it.

### Tooling Discovery Protocol

Heddle is used to build Heddle, so every feature session is also a live test of the runtime. When a `heddle` command, gate, briefing, or projection behaves against its documented contract — or against what you expected — treat it as a tooling discovery with a fixed response. The response is deliberately short so that it costs less than the workaround it replaces, and it runs in the moment, not from memory at feature close.

1. **Stop.** Do not route around the behavior silently and do not patch Heddle inside the feature (Stay inside owned scope; Fail loud). A workaround adopted without a record is the silent adaptation the Inviolables forbid.
2. **Flag.** Append one row to `plans/friction-log.md` now, while the evidence is on screen: date, feature, observed versus expected behavior with the command or artifact as evidence, and the proposed resolution from step 4. If the behavior blocks the current step, also record it with `heddle decisions add` so it reaches the owner at the next checkpoint instead of at feature close.
3. **Trace.** Classify the cause per Core Principle 1 — missing context, conflicting instruction, model selection, tool delivery, or runtime defect — and name the governing record that defines the expected behavior: `docs/design/workflow-model.md`, `docs/design/architecture.md`, the owning Feature Spec, or the command's `--help` contract. The docs lead: when the record says Heddle is right, the discovery is an expectation or documentation gap, and the row says so. Use the `root-cause-analysis` skill read-only when the symptom may mislead; a diagnosis does not authorize a fix.
4. **Propose.** Record the smallest change that removes the mechanism, the decisive engineering principle it satisfies, and where it lands (module, contract, or document). Prefer a resolution that leaves Heddle simpler than it was found — a deleted guard, a unified owner, a corrected contract — over a new layer. Size it: a trivial correction with clear correct behavior becomes a maintenance edit in its own commit under owner approval; anything larger becomes a named follow-up through researched intake, confirmed policy and `heddle feature start` or, when it reshapes a ratified contract, a proposal under `docs/proposals/`. A workaround inside the feature's own code is never the resolution.
5. **Resume.** Continue the feature. The row's `Retired by` names the feature, decision, or commit that retires the friction, or `candidate` while nothing does; a `candidate` that recurs is checkpoint material.

At Phase 9 the feature's rows feed the friction retrospective's Tooling fights category, and each row still marked `candidate` receives a disposition at the final checkpoint. Appending rows by hand is the intended shape until recurrence proves a `heddle` command worth building.

### Continuous Enforcement Extraction

Consider enforcement for demonstrated recurring failures or a stable contract
that belongs at an existing structural boundary. Record the invariant, owner,
evidence and enforce-now/later disposition. Do not invent a check to satisfy a
quota. An executable change carries its own affected tests and review refresh.

### Prototyping Milestones

Isolate the uncertain mechanism, evaluate the declared promotion/discard
criteria, and retain both successes and failures. Update the chosen approach
and remaining milestones from that evidence. A discarded prototype does not
prove the alternative implementation.

### Handling Multi-Session Implementation

Native task/milestone facts identify the resume point. Use `heddle session log`
for concerns, evidence references and next-frontier reading pointers. Resume
through orient and the emitted actions. The managed plan-status region is a
projection; it does not create another progress owner.

## Phase 7: Automated Peer Review (CLI Gate)

Execute the emitted review action: `heddle run-gates` when independent slots
launch together under `reviews.launch`, otherwise each slot's
`heddle run-gate`. Then follow
native routing for dispositions and any verification round.
Judge implementation against the spec's commitments, plan architecture and
actual consumer behavior within each role's allowed inputs. Preserve original
findings from every required context; one passing reviewer does not erase
another's findings or unavailable coverage.

Apply fixes, verify them between review rounds with fast targeted checks (a
couple of seconds or less), and record exact dispositions and decisions. Defer
full suites, slow tests, `smoke`, `acceptance`, and declared `live` runs until
all peer-review rounds converge, then run them once at stage completion (and
run costly live suites exceeding a couple of dollars only if needed, waiving
otherwise). Peer review owns final proof when Overlay R is Off;
when R is selected, robustness owns final post-hardening proof. Follow native
applicability and do not infer an extra broad test grant from this stage.

At the owning final boundary, the lead retains current milestone, acceptance and
smoke proof under existing smoke-disposition rules, plus declared live proof and
any declared alignment assessment. Live never replaces acceptance. Rerunning a
witness lane that review changes made stale is the default. The owner may waive
one lane's rerun with a class-5 `witness-waiver` decision resolved as
`accept-prior-witness`; it binds the latest passing pre-review fact and current
source. A later formatting-only change keeps it; any other relevant edit
restores the rerun. Failed, missing, unstable or command-stale evidence cannot
be waived. Each stale witness row in `heddle status` and `heddle orient` states
its `rerun_route` (`waivable`, `accept-prior` or `rerun-only`) with the reason.
Where a lane has a row, offer the owner a waiver only where it names one; where
it has none, the dry run decides. Check every proposal with
`heddle decisions add --dry-run` before asking. With R Off, peer review owns
final proof, so its exit requires declared live; robustness, which is traversed
even with R Off, and complete require it again.
After the last relevant fix and final applicable pass, refresh the assessment
of retained artifacts against the declared criteria; a waived rerun keeps the
pre-review assessment with the waiver named among its limitations. Misalignment blocks;
quality observations and results against the spec's Assessment Targets do not.
Record one Assessment entry under the plan's `### Verification Commands` with assessor,
native run/source reference, exact artifacts, conclusion and limitations. Session
and spec summaries reference it. Refresh after relevant fixes or new output;
judgment is not a verification fact. Reviewer inspections may precede final
execution. There is no independent assessment-only review, but authored plan
changes can stale existing evidence. Record the entry before a required qualifying
final rereview, or revalidate and refresh affected native closure evidence
afterward; originating-inspection and allowance requirements still apply.

## Peer-Review Decision Batch

Resolve outstanding owned review questions with their original identity,
evidence and alternatives. Existing settled decisions stand unless material new
evidence justifies reopening them through the proper owner. Native closure,
not a manually merged review or prose recommendation, decides readiness.

## Phase 8: Robustness & Conceptual Validation

When Overlay R is selected, use its robustness assignment and delivered
conceptual validation work. When it is Off, follow the native route without a
substitute inline review obligation; final proof remains at peer review.
Probe contract-relevant failure classes, integration boundaries and
recoverability; do not add speculative defenses beyond the contract by default.
Retain limitations and route out-of-scope discoveries rather than hiding them.

Between robustness rounds, verify fixes with fast targeted checks (a couple of
seconds or less). Once all robustness review rounds converge and the last
relevant fix is committed, complete the required current final scopes once
(running costly live suites exceeding a couple of dollars only if needed and
isolating failed or unrun live scenarios via selection flags),
including applicable separately authorized installed/e2e/live witnesses, or
hold a bound owner waiver for a witness lane's rerun. Every
formal feature owes final proof even when all review roles are Off. A required
unrun witness remains pending and blocks the claim it proves; optional ungranted
broad regression is a reported limitation, not an invented completion gate.

The robustness lead performs or refreshes the declared alignment assessment on
that final evidence, using the same finishing contract as the peer-review lead.
Deferring a required lane leaves it pending; only an explicit contract decision
with reconciled coverage, command facts and evidence changes the obligation.

## Phase 9: Completion & Knowledge Capture

Entering `complete` accepts nothing. This is a human-owned close stage; the
native complete briefing owns its detailed checkpoint, acceptance and recovery
protocol. Work within the existing grant and stop for outstanding owner choices.

Sweep propagation tags, mine durable lessons, disposition deferred enforcement,
classify gate effectiveness and write concise spec outcomes. A waived witness
rerun is disclosed there: the lane's evidence predates review changes. Prepare the native
decision journal and friction retrospective. Audit Verified-by routes against
the final tests and required current evidence, including the final alignment
assessment and its retained artifacts when declared. Keep detailed logs and qualification
records at their retained source rather than dumping them into the spec.

Present memory and pattern candidates with the close package. Proposed durable
memory/pattern writes require their stated approval and the host's own rules;
they are not implied by ordinary documentation work. The complete briefing
preserves the two-pass checkpoint. Drop unconfirmed terminal candidates visibly.

Preview `heddle feature complete --feature <slug> --dry-run`. Actual acceptance
requires the applicable explicit grant, current required evidence, audited close
artifacts and every configured close suite within its execution authority.
The runtime records one typed acceptance before stamp/archive/cleanup effects.

Write the feature's `GE-<date>-<slug>` entry using the measurement shape below.
When instruction text was added to the packaged corpus, assess it against the
measured-gap rule in `heddle/resources/prompt-authoring-standards.md`; any proposed
prompt distillation follows the refinement protocol before live bytes change.

Feature admission stores the source baseline from the initial source commit.
A record commit for workflow files is optional. At close, `completion.tar.gz`
provides local retention for the accepted ledger, authored records and indexed
artifacts; verified readback, rather than Git HEAD, qualifies bounded cleanup.
Preserve `plan.md`, `brief.md`, canonical reviews at their original paths and
referenced verification/close logs; unknown or changed files remain reported.
Never remove the whole workspace. Accepted pending effects can return exit 4;
use the exact recovery action and retry without re-running acceptance.
[Document structure §6](document-structure.md#6-completion-and-handoff) and the
complete briefing retain the full handoff boundary.

## Deterministic Enforcement

The [enforcement baseline](enforcement-baseline.md) names active checks and their
owners. Use it by reference. Prefer existing language/tool support; additional
guards need an actual invariant or recurring failure and maintenance value.
Tests should prove observable behavior or a structural boundary, not merely
assert new wording. The testing strategy governs execution and evidence claims.

## Gate Quality Monitoring

Automated gates are only valuable if they're catching real issues and not producing excessive noise. Without monitoring, gate quality degrades silently. Monitoring has two instruments that meet at Phase 9: the runtime's trajectory export (numbers, automatic) and the gate-effectiveness log (judgment, written by the closing session).

### Instruments

- **Trajectory export.** `heddle feature complete` exports `docs/gate-trajectories/<slug>.json` and regenerates `_aggregate.md`. Both are local records for the host repository; regression tests create their own isolated records. Current v2 exports include confirmed policy history, assignments, rounds, calls and original dispositions, including zero-run Off policies. Historical iteration/cap and synthesis metrics remain separate; they are not current closure authority. CLI/model/effort, prompt identity and finding classifications stay attributable to their original runs. `scripts/gate-trajectory-report.py --since <date>` renders the same aggregate for a window.
- **Gate-effectiveness log.** `plans/gate-effectiveness.md` persists across features and holds one entry per feature, written at Phase 9 in the shape below.

The export runs at acceptance, after the log entry is written, so the entry cites the feature's gate summaries under `plans/<slug>/reviews/` and `heddle status --json`, and its trend compares against the aggregate as it stood before this feature; the aggregate catches up at acceptance. Gathering the numbers by hand is the intended shape until recurrence proves a pre-acceptance summary command worth building.

### Per-Feature Measurement (Phase 9)

Every feature close writes one entry with the stable ID `GE-<YYYY-MM-DD>-<slug>`; findings inside it are cited as `GE-<date>-<slug>/<finding-id>`. The ID is what a prompt-refinement record or a decision cites as its observed failure, so an entry that cannot be cited is incomplete.

1. **Runs.** Per assignment: rounds, completed calls, selected reviewers, closure/disposition outcomes, CLI/model/effort and findings by severity (critical / important / minor) and classification (implement / report / ignore). Compare only compatible policy/schema cohorts; label legacy iteration means as historical and Off assignments as intentionally not run.
2. **Classification.** True positives, false positives, and false negatives with counts and finding IDs. A false negative is an issue found later — by a later gate, by implementation, by human review, or post-release — that a gate's declared job included; do not assign a miss to a gate whose charter did not cover the check.
3. **Finding quality.** Assess on fixed axes so entries compare across features: precision (share of findings that were real), actionability (could the finding be applied without re-investigation), severity calibration (inflated or deflated severities), duplication across reviewers or reruns, and evidence quality (the finding cites a trace, not a speculation). Name the finding IDs behind each judgment.
4. **Trend.** Compare the same measures with the previous three to five compatible features from the aggregate or the `--since` report. Identify changes in rounds/calls, findings, limits and prompt versions; preserve legacy contradiction/convergence trends separately. If there is no comparable cohort, say so.
5. **Improvement proposals.** Each proposal names its target class — flow (confirmed policy matrix, assignment topology, budgets), prompt (a gate template or partial), workflow (a `docs/workflow/` document), or enforcement (linter, structural test, CI) — the measured gap behind it cited by entry ID, its route below, and the smallest change that closes the gap. A proposal without a cited gap is dropped, not deferred.

### Improvement Proposals Are Owner-Decided

Nothing in Phase 9 changes a gate, prompt, flow, or workflow document. Each proposal is recorded with `heddle decisions add` (Category B, with a Routes-to annotation) and presented as a pass-2 item at the final checkpoint, individually explicit like a pattern candidate. The outcome — accepted, declined, deferred — is written back into the entry's proposals table so the next feature's trend can see it.

Accepted proposals route by target class:

- **Prompt** → a [prompt-refinement](prompt-refinement.md) record whose `observed_failure_ids` cites the entry; the protocol's comparison and promotion bar applies unchanged. When the owner directs the change without a comparison, its commit record cites the entry through the protocol's [owner-directed promotion](prompt-refinement.md#owner-directed-promotion) route.
- **Flow** → a proposal under `docs/proposals/` or a D-numbered decision, since policy matrices and assignment topology are ratified contracts.
- **Workflow** → an owner-approved edit to the named document.
- **Enforcement** → the [enforcement extraction](#continuous-enforcement-extraction) disposition path.

### Entry Shape

```markdown
### GE-YYYY-MM-DD-[slug] — [Feature Name]

| Assignment | Calls | Rounds (compatible mean) | Critical / Important / Minor | TP | FP | FN |
| --- | ---: | ---: | --- | ---: | ---: | ---: |
| milestone-review | 3 | 3 (2.5) | 0 / 2 / 3 | 5 | 0 | 1 |

- Classification: [finding IDs per TP / FP / FN, with the gate that missed each FN and why]
- Quality: [precision, actionability, severity calibration, duplication, evidence — with finding IDs]
- Trend: [against the previous 3–5 compatible features: rounds/calls, finding mix, limits, prompt-version boundaries; historical metrics separately]

| Proposal | Target | Evidence | Route | Decision |
| --- | --- | --- | --- | --- |
| [one line] | prompt / flow / workflow / enforcement | GE-…/[id] | refinement record / proposal / doc edit / enforcement | accepted / declined / deferred |
```

### Post-Release Findings

If a bug is discovered after a feature ships, append a `Post-release` line to that feature's entry: the issue, which gate should have caught it, why it was missed, and the proposal it produces, routed as above.

### Cadence

The trend read at every Phase 9 replaces the unowned periodic review. A deeper cross-feature review — gates with sustained high false-positive rates, systematic blind spots, prompt drift — is optional and, when run, is recorded as its own `GE-<date>-review` entry with proposals routed the same way.

Retain true/false-positive dispositions and record demonstrated misses in
`plans/gate-effectiveness.md`. Gate quality changes follow the refinement
protocol with attributable inputs, cases and promotion decisions. A newer model
is an audit trigger, not authority to retune prompts or change execution policy.
Post-release measurement can inform future work without silently becoming a
current release dependency.

## CLI Orchestration Quick Reference

`heddle help --json` owns current command/payload contracts. Orient owns routing;
kickoff supplies the stage briefing; status shows recorded facts and blockers.
Use native policy, milestone, task, command, decision, review, verification and
completion operations for their owned facts. A refusal's exact diagnostic and
legal remedy takes precedence over remembered legacy command examples.
