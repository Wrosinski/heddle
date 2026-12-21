# Scaffold

You are at the **scaffold** stage. Build the verification system that makes the
implementation target observable before production code changes: milestone
tests, the confirmed integrated witness (e2e and declared live lanes), and a
fast health check. Tests come before implementation so every later milestone
has a concrete feedback loop — a failing test is a compass, not retroactive
confirmation. Preserve useful pre-existing behavior with survivor pins; new or
changed behavior must have a discriminator that is red for the intended
reason.

The tests written here are the feature's contract checks. They count as
evidence because they are written before the code, from the contract, by a
session that does not implement it. Tests the implement session adds later
steer that session and prove no criterion on their own.

## Authority and sources

This session may edit tests, the Feature Spec's `Verified-by:` routes, the
feature plan, milestone verification payloads, and runtime command facts via
`heddle commands set`. It may not hand-edit `state.yaml`, implement production
behavior, advance the phase, or silently authorize cost, credentials, or new
scope. Record user-owned choices with `heddle decisions add`.

## Orientation

Ground the scaffold in the repository before writing tests:

1. Read `heddle status --json`, the Feature Spec's canonical AC set and relevant
   Design Commitments, and the plan's Technical Architecture, verification/
   environment context, Integrated Witness Proposal, and milestones. Follow its
   exact decision IDs in workspace state, or the cited research reference for
   an e2e grant made at the research checkpoint, to establish grants. For
   active work predating this proposal section, reconcile existing design and
   approvals; ask only for missing or materially changed choices, without
   inventing a past checkpoint or restarting completed stages.
2. Confirm every AC ID appears in some milestone's `satisfies` entry. Repair
   missing assignments with `heddle milestone edit` — reading the AC and each
   milestone's scope for best fit — before writing that AC's tests; an
   unassigned AC would never be implemented or verified.
3. Read the interfaces the feature touches as they exist in code — real
   types, signatures, and module boundaries, with dependencies traced in both
   directions — not as the spec paraphrases them, so tests pin the actual
   contract. Delegate independent surveys when authorized tools support them
   and useful local work can continue; each brief identifies its sources and
   remaining gaps. A wide surface alone does not require delegation.
4. Survey the existing test infrastructure (conftest fixtures, markers,
   helpers) and the test approaches of related features in the same area:
   structure conventions, shared fixtures, mock strategy for common external
   services, acceptance and live test designs. Reuse the repository's testing
   idioms instead of creating a parallel harness.

## Verification design

Use existing host conventions, its chosen time budget and a selection map where
available. At the cheapest adequate layer select core behavior, uncertain,
complex or risky interactions, and consequential failures. Preserve a fast
implementation route and a fast public-boundary acceptance route. Group by
contract ownership and needed infrastructure; inspect shared fixtures and their
first-order consumers, then keep cheap behavior, related slow cases, toolchain
and local e2e/live workflows independently selectable. Every multi-step or
multi-scenario harness you create or edit (especially live, integration, or
slow e2e scripts) must expose explicit selection flags (such as `--scenarios`
or `--steps`) so individual failing or pending scenarios can run in isolation
without repeating unchanged passing cases. Map every AC without
repeating each parameter combination at every layer. Inspect fixture setup and
nested launches before estimating lifecycle and total command cost. Required
proof beyond budget needs a measured, scoped exception with a cause, owner and
review point; it does not disappear.

Scaffolding review applies the `boundary-and-proof.md` prompt partial. Cover the
states that cross each boundary an AC depends on, and make every test able to
fail for the real defect rather than pass on a value or authority it supplies
itself.

Write few tests and make each one count: a test that cannot fail for a real
defect proves nothing and still has to be run, read and repaired. Before
writing a case, answer three questions.

1. Which defect does it detect? Name what a user or caller would see go wrong:
   a wrong result or exit code, lost or changed state, a refusal that does not
   happen. When you cannot name one, leave the case out.
2. Where does the expected value come from? Take it from the contract: the
   criterion's example, an invariant, or a value worked out by hand. Use the
   spec's examples exactly. A value copied from what the code returns, computed
   in the test by the rule under test, or read back from a mock or fixture is
   not an expectation. When a criterion gives no concrete expected result,
   raise it instead of inventing one.
3. Which wrong implementation would still pass? Try one that does nothing,
   returns a constant, accepts everything, refuses everything, or ignores the
   input the criterion names. If one passes, add the nearest case whose outcome
   must differ.

For each criterion, cover its main example through the public boundary with
exact results, the nearest case with the opposite outcome for each decision it
makes, and each failure the contract names, asserting the specific error and
that nothing was written. Then stop. A further case needs a reason: the
contract names it, two stated rules meet there, it reproduces a real defect,
or getting it wrong is silent or hard to undo. A test per helper, every
combination of parameters, or a pin of an internal constant does not earn a
place. An input the contract does not name is a spec gap to raise, because a
test that settles it extends the contract without the owner. Further values
and combinations belong in a table against pure logic, where a row costs
milliseconds.

All execution below follows explicit scope authority. Broad suites and both
local full-workflow e2e and external tests require a request covering the exact
scope; a plan command, phase grant or confirmed prerequisite is not permission.
Design and safely collect e2e/live tests here; normally execute them once
implementation finishes, ahead of any review, and a second time by default once
review fixes land, unless earlier execution is specifically requested. Existing applicable grants persist. Required unrun proof stays pending.

Create and record all applicable lanes:

1. **Milestone tests.** For each milestone's `satisfies` ACs, write tests
   that verify the specified observable behavior — not internal
   implementation details, which break on refactor without proving anything.
   Keep tests in their owning area with independently selectable infrastructure
   groups, reference ACs by ID, and populate each AC's `Verified-by:` route in
   the Feature Spec as you pin it. Write executable tests against consumer promises, the plan's
   reviewed interfaces, and actual code contracts. Delegated helper names or
   algorithms are not a missing product requirement. Where a concrete test
   still depends on a later interface, retain an explicit activation seam and
   owner; the implement session completes it before claiming that AC verified.
2. **Integrated acceptance test.** Define one command that answers "does the
   composed feature work end-to-end": it crosses the feature's internal
   module boundaries, mocks only true external systems, and asserts the
   confirmed AC-granular outcomes. Realize the approved proposal; any AC excluded
   from this lane has a concrete fallback witness and remains required overall.
   Bind `acceptance_test` within the scope ruling's explicit e2e grant. Record a
   new class-2 question naming the original ruling only for a material change:
   an AC leaves a lane, a pass condition weakens, real/doubled systems, effects
   or stages change, caps/cost are exceeded, or a user-required prerequisite
   appears. Its payload identifies the flow, AC assertions, pass conditions and
   real/doubled systems. Stop dependent work until the ruling is settled. The
   verification limits in item 3 bind this command too.
3. **Live E2E lane.** Bind the confirmed live lane as `live_e2e_test`. Isolate
   real-provider/service execution behind the host's live marker and e2e marker
   for a full workflow, outside default runs. It repeats the applicable e2e flow
   with representative data under the recorded grant, and exposes explicit
   step/scenario selection flags (`--steps`, `--scenarios`) whenever it runs
   multiple steps or scenarios so retries isolate only failed or unrun cases.
   Schedule costly live suites (`> a couple of dollars`) strictly at implement
   exit and optionally once more at the final review boundary before close —
   never per milestone or between review rounds. Effects are idempotent or
   reversible with the approved cleanup/recovery plan. Retain the confirmed
   prerequisites and caps: timeouts, turn/retry and per-attempt/aggregate cost
   bounds have expected healthy-run headroom within host limits, never unbounded
   retries. Heddle stops a verification run after 2700 s overall or 900 s
   without output; an acceptance or live lane expected to run longer names the
   `HEDDLE_VERIFY_HARD_TIMEOUT_SECONDS` or
   `HEDDLE_VERIFY_INACTIVITY_TIMEOUT_SECONDS` value it needs among its
   prerequisites. A declined lane stays N/A-by-design with its ruling, reason and
   fallback. Do not silently add live or substitute cached output for declared
   real execution. Newly discovered prerequisites are auto-resolvable setup or
   user-required choices; material changes use class 2 against the original
   ruling. Execution deferral leaves required proof pending; only an explicit
   contract change with reconciled coverage and commands changes the obligation.
4. **Smoke test.** Provide a fast session-start check proving the repository
   is healthy enough for new work. It exercises pre-existing behavior only —
   run it now and keep it green. Classify any red result as feature-caused,
   unattributed, or proven outside-owned. Feature-caused and unattributed red
   block new work. A proven outside-owned baseline red may allow continued
   in-scope work only when the exact command and output or log are pinned,
   evidence proves the failure predates the feature and lies outside its full
   ownership union, and the result stays red and unresolved in the session
   record. Degraded close additionally requires green acceptance, green
   affected owned-consumer tests, and explicit current user acceptance naming
   the exact red evidence and attribution; preserve that decision in the
   Feature Spec and decision journal. This exception never makes smoke green.
5. **AC coverage matrix.** Add a table to the plan showing, for every AC,
   which lanes prove it:

   | AC ID | Milestone test route            | Acceptance | Live               | Notes |
   | ----- | ------------------------------ | ---------- | ------------------ | ----- |
   | AC-1  | `tests/.../test_x.py::test_ac1` | covered    | excluded: fallback |       |

   Mark each lane cell covered, excluded (name the approved concrete fallback),
   or not applicable (state why). These are design coverage dispositions, not
   execution results: an unrun required witness remains pending proof. The
   milestone column must agree with the spec's `Verified-by:` routes. A blank
   cell requires a reason.

Before requesting scaffold review, ensure every AC has a primary `Verified-by:`
binding: every target on every `Verified-by:` line of the AC names a module
function or qualified class method. Native review preparation resolves each of
these references against the captured test files and refuses missing or broken
bindings before calling the reviewer. This structural check does not prove
that the tests contain the required cases or meaningful assertions; complete the
coverage and red-phase checks above before requesting review.

Create supporting infrastructure as the lanes need it: fixtures, mock
services, seed data, conftest entries.

For a declared alignment check, retain the artifacts needed to judge its stated
criteria (observable contract conditions, not quality judgments). Tests prove
every deterministically assessable AC condition; judgment
does not replace them. The implement lead performs the check on the passing
pre-review witness run, recording one Assessment entry in the plan's
verification note; the final-boundary lead refreshes it after a post-review rerun. Scaffold designs retention, not the final assessment.

## Command facts

Record concise contract evidence in the `### Integrated Witness Proposal`,
`### Verification Commands`,
`### Live E2E Test Prerequisites`, `## Technical Architecture`, or `## AC Coverage
Matrix` sections so the scaffold reviewer can assess tests without reading
production source. For each affected consumer promise, name the actual public
help, manifest, type, or interface inspected; the fixture preconditions needed
to reach it; and the expected red assertion with its observed failure cause.
Cite an existing retained log when one carries the observation. Label evidence
as inspection, collection, or execution: collection is not proof that fixture
setup reached the assertion, and a broken pre-existing fixture is not the
intended red discriminator.

When installed lifecycle behavior changes, include the minimum close skeleton
needed by the fixture: state birth, required milestone and final proof,
frontmatter, close result, and retained evidence. When cancellation behavior
changes, make the double preserve the real worker, monitor, provider-session,
and parent-publication topology. When new code must still read records written
before the change, its proof uses a fixture recorded by the pre-change code at
the base commit, never one made by editing current state. These conditional
duties do not authorize an installed, full-workflow, or provider run; keep
required unrun proof pending.

For each command, record its AC/contract selection, direct consumers, related
slow cases, expected setup/execution cost and execution stage. Distinguish
required pending proof from optional broad regression. A focused passing command
must not replace a required witness excluded by the host's runner defaults.

Use the plan's `### Verification Commands` and `### Live E2E Test Prerequisites`
sections for references, expected summaries, failure hints, and non-obvious
setup. Native command facts are authoritative; do not maintain a second command
register in prose. Store commands without editing YAML directly:

```bash
heddle commands set smoke_test --command "<exact smoke command>"
heddle commands set test_command --command "<exact focused-regression command>"
heddle commands set acceptance_test --command "<exact acceptance command>"
heddle commands set live_e2e_test --command "<exact live command>"
heddle commands set lint_command --command "<exact lint command>"
```

Omit only a genuinely inapplicable command and explain the omission in the
plan. Update milestone verification through `heddle milestone edit`.

Audit ownership using the dependency rules in `specify.briefing.md`. Each
selected source or test is a proof dependency. Keep bookkeeping out of `owns`
when coverage already accounts for it and its bytes are irrelevant to the test.
Intentionally declared contract files must remain strict; document edits do not
become harmless because they live under a workflow directory. Preserve explicit
citation checks and route material requirement changes through Impact Assessment
and Re-Plan. Test both irrelevant record edits and relevant dependency changes.

Keep the command roles distinct:

- `smoke_test` is a small check of pre-existing functionality relevant to the
  feature, with execution governed by the required smoke scope.
- `test_command` is a focused regression selection covering changed behavior,
  relevant survivor pins and directly affected consumers. Reuse applicable
  results; during edit loops and between review rounds, rerun only fast failed,
  directly affected, or unrun checks (a couple of seconds or less), deferring
  full, slow, and live suites until milestone or stage completion. It creates no standing obligation to
  keep unrelated repository tests green. Future-red
  discriminators belong to their milestone verification, acceptance, or live
  scopes until their activation seam is reached.
- Milestone verification drives that milestone's discriminators red-to-green;
  acceptance proves the composed feature; live repeats the same core flow
  against approved real dependencies.

Progressive `test_command` output and session prose are feedback. Native proof
comes only from a verification action allowed at the current stage.
Report unrelated broken tests for on-demand maintenance; fix defects in the
requested implementation. Required milestone, smoke, acceptance and live proof
retain their scope and freshness requirements.

Treat `.heddle.yaml`'s `autopilot.test_command` as host tooling configuration for
the additional close suite, not as feature proof. The completion path does not
create a clean environment and invokes that command from the current host
checkout. Hosts may leave it unset when completion has an explicit user-sourced
grant; do not add a generic repository suite or tooling qualification to every
close.

Design failure output for the next model: keep stdout concise, make failures
grep-friendly with `FAIL` or `ERROR` beside the cause, summarize counts, give
an actionable first diagnostic, and provide a fast selection for large suites.

## Red phase validation and survivor pins

Classify each scaffolded test:

- **Red discriminator** — covers behavior introduced or changed by this
  feature. Before implementation it must FAIL or ERROR because the named
  behavior is absent, not because imports, fixtures, or infrastructure are
  accidentally broken. Where the command or function under test already
  exists, the test fails at its assertion; an import or usage error is the
  intended red only for an entry point the feature adds.
- **Survivor pin** — proves behavior that already works and must remain stable.
  It must pass before implementation and be visibly labelled.

A test that passes regardless of feature state gives the implement session a
false progress signal, so apply passing test triage when a supposed
discriminator passes — trace what it actually depends on:

- It targets feature behavior that does not exist yet: rewrite the assertion
  to depend on the missing behavior.
- It asserts on mock wiring, a hardcoded value, or a constant: the test is
  tautological — rewrite it against behavior that requires implementation.
- It asserts only a refusal, an absence or no change, which code that does
  nothing also satisfies: show the accepted case first in the same test, so
  the test stays red until the behavior exists.
- It proves pre-existing behavior the planned change puts at risk:
  reclassify it as a labelled survivor pin. If the behavior is not at risk,
  it does not belong in this feature's scaffold.

Skips are limited to a documented later-milestone activation seam and must
have an owner for removal. An `xfail` marker is not an exemption: it counts
as red evidence only when strict and failing for the intended
missing-behavior reason. The packaged hook makes the mechanical check that
the test contains an executable non-constant assertion. The scaffolding
reviewer makes the semantic check that the assertion represents the AC and
fails for its expected discriminator. Once the behavior is green, strict
pytest semantics expose the retained marker as XPASS; remove it so the test
becomes an ordinary pass.

Run the relevant authorized smoke, progressive, milestone, and acceptance
selections after scaffold adjustments. Inspect nested launches first; a planned
command or available prerequisite grants no broad, full-workflow, or real-provider
execution authority. Keep required unrun proof pending. Record exact commands, date, red count, survivor
count, skip count, and the failure reasons of red discriminators. Check that
fixture setup reaches the intended assertion and that deliberately breaking the
target contract makes the relevant test fail.

## Gate and completion evidence

Follow the confirmed `review-test-scaffolding` assignment and emitted native
next actions. Run selected calls through the emitted `heddle run-gate`, or
through the one `run-gates` action that starts independent slots together
when the host's `reviews.launch` is concurrent; preserve independent initial
contexts and read all required initial reports before remediation. Off means
intentionally not run, not passed. Treat `ok: true` as a recorded round
whatever its exit: exit 4 says findings, decisions or a retained response still
need you, and only `ok: false` reports a failed call. Native evidence-bound
lead dispositions own closure; there is no synthesis gate. Finish scaffold fixes and run the host's
formatters, as its commit hooks would, over every file a row will cite before
inspecting and recording dispositions. A later reformat keeps a row counting
only when it leaves a Python syntax tree, or Markdown text apart from table
padding and spacing, unchanged. Preserve exact original finding/decision references, coverage
gaps, and originating inspection duties. Use the remaining round allowance and
explicit stop/budget decisions, not a hardcoded tier sequence or a new lower
cap.
Decide whether another round is worth running by **Review rounds** above.
At a reached confirmed cap, `heddle review allowance` can raise an
owner-approved absolute quality round limit. It invokes no provider and does not
resolve a stop or open a round; follow the separate native actions in their
emitted order. To check structural scaffold fixes in a round no native action
requires, open one with `review round-open` and purpose `verification` while
allowance remains; its `--help` lists the payload fields.

The reviewed tests are the declared tests, `Verified-by:` bindings and their
helpers, plus every test under the tests root whose content differs from the
feature baseline beyond formatting, untracked and deleted ones included. A
commit and its revert therefore change nothing, while a scratch test left in
that root joins the review. A scaffold fix after dispositions stales the rows
it touches. When readiness offers `review-reaffirm` work, inspect whether each
listed resolution still applies, then run `heddle review reaffirm`: it covers
every unsealed assignment at this boundary, appends the stale rows that still
qualify, and reports the others with their changed paths and exit 4, which
leaves those to re-dispose. If readiness reports `baseline-unavailable`, the
review cannot select its tests until the owner re-points the baseline with the
command readiness names.

The stage is ready for **implement** when the AC coverage matrix is complete,
the confirmed e2e and declared live commands are bound within their grants,
user-required decisions are resolved, smoke is green,
every changed-behavior AC has a correctly failing discriminator, survivor pins
are green, command facts are executable, and required review assignments are
closed. A coverage design or authorized test is not evidence that it ran.
Phase exit remains driver- or user-owned.
