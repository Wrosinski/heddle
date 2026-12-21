---
status: ratified
ratified: 2026-12-10
amended: 2026-12-21
---

# Testing strategy

_Status: ratified. This is the active testing policy of this repository. The formal runner, execution bands, authority checks and root configuration apply now._

This document says how we design, select and run tests in this repository. It starts with one philosophy, then lists the principles and hard rules that follow from it. The [methodology](#methodology) turns them into budgets and methods, [Writing tests](writing-tests.md) says how to write one test well, and the [reference sections](#reference) hold the procedures and runner mechanics.

It applies the [engineering principles](engineering-principles.md) to testing and does not amend them. When a testing question has more than one reasonable answer, an agent uses the philosophy and principles here to decide, and cites the principle that settles it by name, with the evidence. The reference sections follow from the principles. If one of them appears to contradict a principle, raise the conflict instead of quietly picking a side.

This document owns test design, test selection, execution authority and what counts as proof. The [workflow guide](workflow.md) and the delivered stage briefings own the stage-by-stage procedure. The [selection map](../testing/test-selection-map.md) lists the current witnesses for each contract. `tests/pytest_policy.py` owns the band predicates.

Every repository that Heddle is integrated into has its own ratified testing strategy. This one is Heddle's. A host may use it as a baseline, adjust it or write a new one; the [host integration guide](host-integration.md#create-and-ratify-the-testing-strategy) says how.

## Philosophy

We test to learn, as early and as cheaply as we can, whether a feature does what its contract says. A check teaches us that only if it could have failed.

So we ask three things of our checks: that they answer fast, that something independent of the implementer decides what "right" means, and that the whole feature runs before we call it done. How much of this a feature gets depends on what can go wrong in it.

- *Fast feedback* means the checks an agent waits on finish in seconds, and the fast and toolchain bands together finish in under a minute. They are deterministic, they need nothing outside the checkout, and a failure points at the defect.
- *Independent evidence* means the expected result comes from somewhere other than the code being judged and the agent that wrote it: an example or invariant the owner ratified, a check written before the implementation by another session, or the real system.
- *Full verification* means the whole approved flow runs from start to finish through the real application boundary. Where only the real world can show the end behavior, the flow also runs there: against the real provider, or with the real systems working together.
- *Proportionate* means the method and the effort follow the risks in the change. Speed is the exception: every check an agent waits on is fast, whatever the feature.

Four beliefs are behind this.

**Feedback loses value as it gets slower.** A check that answers in seconds runs after every change, so a defect is found while its cause is still the last edit. A slower check gets batched or skipped, and then one failure has many possible causes. When the fast and toolchain bands run in under a minute, nobody has to decide which tests to run.

**A check is evidence only if it could have failed.** Agents write the code and the tests here, and they stop when the checks are green. A test written by the implementer shares the implementer's misunderstanding. A check the implementer can edit can be made to pass by editing it. The checks are the agent's target, and by default the agent sets its own target. So independence has to be arranged on purpose. That is cheap, because writing is cheap.

**Parts that pass do not prove that the whole works.** A fast test checks one part against what we believe about its neighbors. Defects in a complex feature live between the parts, and shared mistakes collect in what a model believes about an external system. Examples and cases test what we thought of. Only running the whole flow and the real systems tests what is actually there.

**Every check is a cost for as long as it exists.** A test has to be run, kept working and trusted, and so does the tooling around it. The owner reads concepts: examples, invariants, and the list of what changed. More tests do not mean more confidence. Verification machinery is software too, and it follows the same rule as the product: the simplest thing that is complete and correct.

The Inviolables are hard limits. An option that breaks one is out, whatever else is good about it. The principles are not ranked. Each one says which side it takes in the trade-off it covers. If two principles pull in different directions, go back to the philosophy: pick the option that finds the defects that matter soonest, with evidence the implementer did not write, for the least time and attention. When the principles are silent or tie, prefer fewer and cheaper checks.

## Principles

The principles are not ranked, and the order within a group means nothing.

### Fast feedback

- **Budget first: the loop in seconds, the suite in a minute.** Choose the budget before you design the tests, then design to it. In this repository the fast and toolchain bands together have a 60-second wall-clock budget. Required local end-to-end journeys run and are timed separately. Get there through design first, then test classes, then parallel workers. In the edit loop and between review rounds, run only fast, targeted tests for what changed or failed (a couple of seconds or less); run full and slower suites once when completing a milestone or stage after all review rounds converge, and run costly live suites (`> a couple of dollars`) only once after finishing the whole implementation and once again, if needed, after finishing all review stages just before completion. Redesign a test that is too slow. Moving it to a slower lane is an exception, and it is recorded.
- **Test logic in the pure core; fake only the outside world.** Test values, boundaries and failures against pure logic on plain data, where that is cheapest. Fake at the process and I/O boundary, and let a fake accept only what the real system would accept. A patch inside the unit under test proves nothing about it. When logic is hard to test without effects, fix the design (Pure core, effects at the edges) before writing a slower test.
- **Every test names its defect; depth follows risk.** Test what carries a real risk or what we need to be sure about, and stop there. Before writing a case, say which observable defect it detects. A test that cannot fail for a real defect proves nothing and still costs upkeep, so do not write it, and remove it when you find it. Prove each property once, at the cheapest layer that can show it. Spend depth on what is uncertain or costly to get wrong. Do not write a test per helper, or one for every combination of parameters, just because they are cheap to generate. No count or coverage figure shows that tests are adequate.

### Independent evidence

- **Contract checks are evidence; author tests are scaffolding.** A contract check is tied to an acceptance criterion or a ratified invariant, runs at a public boundary, and is written before the implementation by a session that does not implement it. Where its entry point already exists, it is seen to fail at its assertion. A check that rightly passes from the start, such as a refusal, first shows the accepted case in the same test. An author test is what the implementer writes to steer itself. It is useful, but it does not prove a criterion. If a refactor that keeps behavior breaks an author test, delete the test.
- **The owner ratifies concepts, not tests.** The owner's judgment is the one fully independent check we have, so spend it where one sentence judges many cases: acceptance examples, invariants, named failures and non-goals. Keep the set small enough to be read, because a list that nobody reads anchors nothing.
- **The judge is not changed quietly.** Editing, deleting, skipping, reclassifying or waiving a contract check is a contract change. It is allowed, and it is listed for the owner at close. Adding a contract check needs no listing, with one exception: when the implementer adds one for a criterion case that scaffold missed, it is listed too, because its author is not independent.
- **A review finding is a failing test.** A reviewer works from the spec and the diff, without the author's account of them. A correctness finding arrives as a failing test at a public boundary, and after the fix it stays as a contract check. A clean review means no counterexample was found; it does not prove correctness. Design and scope findings remain judgment and are labeled as such.

### Full verification

- **Prove the whole by running the whole, before review.** The witness drives the complete approved flow through the real entry point and fakes only external systems. It is a small set of journeys, one for each user-visible flow, and each takes a couple of seconds. It passes before any review starts and runs again after review changes. It shows that the parts are wired together and that state survives from step to step. Combinations are tested at the core, where they are cheap.
- **Live shows what examples cannot.** A fake encodes our belief about a provider, and a chosen example encodes our belief about how the parts behave together. Run live in two cases. The first is when the feature changes what is sent to a provider or what is expected back from one. The second is when a complex feature has several systems or architecture elements working together, and its end behavior has to be seen in the real world to be trusted. In both cases a live run also has to be feasible: representative input, obtainable credentials, bounded cost and safe effects. A feature that only consumes a provider result is proved against the fake. A live run takes as long as the thing it tests, so it has no fixed time budget, only declared caps. One live run shows that the path works. It does not show that behavior which varies between runs is reliable. Declining live in either case is the owner's decision.
- **A defect found late becomes a cheap check.** When the witness, a live run or real use exposes a defect that a cheaper layer can show, add the fast case at that layer together with the fix. For a defect from real use, also ask which layer should have caught it. The answer is the only direct measure of whether this strategy works.

### Proportion and upkeep

- **Match the method and the effort to the risk.** Complexity is not a single scale. At specify, name the kinds of risk in the change, and use the method that answers each one; [Method by risk](#method-by-risk) lists them. A complex feature does not close on author tests alone, and a simple change does not get heavy machinery. A larger feature gets more fast checks, not slower ones.
- **Verification is built core first.** Add a verification method when a named risk or an escaped defect calls for it, not because the method exists. A documented manual step, such as a list read at close, is a valid first version. If the verification machinery grows faster than the product, cut it back.
- **Tests are removed like code.** When a contract goes, its tests go in the same change. Organize tests by contract, not by the feature that introduced them. Do not keep a test just to match an old count. A flaky test is a defect with an owner; do not keep rerunning it until it happens to pass.
- **Proof is deterministic; judgment is recorded apart.** Completion rests on checks a machine can decide. Restate a vague criterion in observable terms. What still needs judgment after that is an assessment target with its own owner, and it does not gate completion. Behavior that varies between runs is measured over many runs against a threshold.

## Inviolables

These are hard rules. They hold no matter what a principle, a ceiling or a deadline suggests.

- **Only what ran and passed is proof.** A skip, an xfail, a timeout, a collection error, zero selected tests, a partial pass, an unrun lane or an agent's statement that something passed is never a pass. Required proof that has not run stays pending and is reported as pending. Never weaken, deselect or relabel a check to make a result green.
- **Costly execution needs the owner's grant.** Live runs, and any suite or end-to-end run that exceeds its ceiling, happen only under explicit authority for that exact scope. A prerequisite, a credential, a marker, an environment variable, a populated command, a phase exit, a time allowance or an instruction to finish is never that grant. A failed run never grants further paid retries.
- **Every required AC keeps its proof.** Excluding an AC from one lane never waives it; the excluded AC names its fallback witness. Selecting fewer tests or editing this document never removes an obligation. Changing an obligation takes an explicit contract decision.
- **Tests never read real run evidence.** Test inputs are synthetic: written in fixtures or created in disposable hosts. Never use this repository's feature workspaces, provider responses, run logs or completion archives as regression input, and never share a real user home or provider authentication. A case replayed from a real failure keeps only identifiers and digests.

## Methodology

### Three clocks

Each check belongs to one clock. The first two are what an agent waits on, and their ceilings do not grow with the feature. The owner set these targets on 2026-12-10.

| Clock | Budget | What runs | When |
| --- | ---: | --- | --- |
| Loop | A couple of seconds (30 s ceiling with static checks) | Static checks and only the failed, affected, or unrun tests for what changed | After each coherent change and between review rounds |
| Suite | Under 60 s | The complete fast and toolchain bands together | Once upon completing a milestone or stage (after all review rounds converge) and before close |
| Boundary | No fixed time | Local end-to-end journeys, live runs under declared caps, and later, slow checks of the tests themselves | Once after finishing the whole implementation (`implement` exit) and once again, if needed, after finishing all review stages just before completion (under the owner's grant — never per milestone or between review rounds for costly live suites exceeding a couple of dollars) |

Per-case ceilings, which count the whole lifecycle of the case:

| Test class | Ceiling |
| --- | ---: |
| Pure core behavior | 100 ms |
| Component or boundary integration | 1 s |
| Fast feature acceptance | 1 s |
| End-to-end journey with faked external systems | A couple of seconds |
| Necessary slower hermetic or toolchain proof | 10 s, as an exception that carries a reason |

The suite ceiling is wall-clock time, using the worker count the repository has qualified. Reach the ceilings in this order: first design (pure logic, cheap setup, and an expensive immutable artifact, such as a wheel, built once and shared), then test classes so that the loop can select a subset, then parallel workers once isolation is proved. Until a repository's suite meets the ceiling, agents select tests by class, and the overrun counts as backlog. Marking a slow test live does not meet a ceiling: live means real external dependencies and nothing else.

These ceilings are design requirements, not measured performance claims, pytest options or enforced timeouts. Measure a per-case ceiling with one worker, and state whether the run was cold or warm and what environment it ran in. A timeout counts as failed or incomplete proof. An unavoidable overrun needs an exact target, the required property, the observed cost, a finite alternative ceiling, an owner and a review point in the existing plan or map. A new test meets its ceiling or carries that exception. Automated deadline enforcement is deferred and must not use stopwatch assertions in correctness tests.

### Two kinds of test

| | Contract check | Author test |
| --- | --- | --- |
| Purpose | Evidence that a criterion or invariant holds | Steering for the implementer |
| Written by | A session that does not implement the feature. The implementer may write a case that scaffold missed; that check is then listed at close | The implementer |
| Written when | Before the implementation. It fails at its assertion where the entry point exists; a refusal may pass from the start if the test first shows the accepted case | During it |
| Runs against | A public boundary: a command, its result, exit code and state effect, or a function the spec or the reviewed plan names | Anything useful |
| Changing it | Listed for the owner at close | Free; delete it when a refactor breaks it |
| Counts as proof | Yes | No |

### Method by risk

Name the risks at specify. A change gets the rows that apply to it and nothing else. The status says when a method is taken up; [Adoption](#adoption) gives the triggers.

| Risk in the change | Method | Judge | Status |
| --- | --- | --- | --- |
| Mechanical change: rename, move, format | The suite passes unchanged and the commit edits no expected result | Machine | Now |
| Local behavior | Acceptance examples as contract checks at the public boundary | Machine; the owner ratifies the examples | Now |
| Several components working together | End-to-end witness with a fake provider, then a review that searches for counterexamples | Machine; independent agent | Now |
| Several systems or architecture elements whose end behavior must be seen for real | Live run of the whole flow, under the owner's grant and caps | The real system | Now |
| Provider boundary: what we send or expect has changed | Live run under the owner's grant and caps | The real system | Now |
| Hard to undo: stored formats, public contracts, deletion | The owner reads the surface diff (commands, schema, error codes); a migration check on synthetic fixtures of the old format | Owner; machine | Now |
| State that depends on the order of operations | Ratified invariants checked on generated command sequences | Machine; the owner ratifies the invariants | Next |
| A fake that may disagree with the provider | One conformance suite run against both | The real system | When earned |
| Tests that may be unable to fail | Mutation of changed lines, run in the background | Machine lists survivors; an agent disposes of them | When earned |
| Behavior that depends on a model: prompts, review gates | Repeated runs against a labeled set with planted defects | A threshold over many runs | When earned |

### Through the workflow

| Stage | What happens | Who judges |
| --- | --- | --- |
| Specify | Acceptance examples, invariants, non-goals and the named risks are written, with the methods those risks call for | The owner ratifies them |
| Scaffold | Contract checks are written by a session that will not implement, and their first run is recorded | Machine |
| Implement | The loop clock while editing and between milestone-review rounds, author tests as needed, milestone verification once after each milestone's review rounds converge, and the integrated witness (including any costly live suite) once after finishing the whole implementation | Machine |
| Review | The reviewer gets the spec and the diff. Correctness findings come back as failing tests. Between review rounds, remediation runs only fast targeted checks (a couple of seconds or less); full and slower hermetic suites run once when completing the stage, and costly live suites (`> a couple of dollars`) run at most once more, if needed, after all review stages converge just before completion | Independent agent; machine |
| Close | One page: each criterion with its evidence, every change to a contract check and every one the implementer wrote, the witness result, live status, and anything pending | The owner |
| Real use | A defect becomes a regression check, plus the answer to which layer should have caught it | The real system |

### Writing a test

[Writing tests](writing-tests.md) owns how one test is designed, written and reviewed: the three questions to ask of every test, the steps from a criterion to its tests, what writing before the implementation does and does not solve, and how to keep a test cheap. These rules stay here because they concern the suite, not a single test:

- Classify a test by what it executes, so that the loop can select a subset. Keep ordinary behavior tests from launching a broad pytest run or tooling that runs over all files.
- Keep the product's performance contracts separate from measurements of the suite's speed. Timing ceilings that a contract already sets stay until the contract that owns them changes. Do not add new fragile assertions on host speed as a way to manage the suite.
- Installation and host adoption tests start from the adopter's own state.

When you move, split, reduce or rename tests, update `Verified-by:`, exact plan commands, mappings, required node identities and structural guards in the same coherent migration. Preserve historical verification artifacts. Keep mechanical moves separate from behavior changes in Git commits; a mechanical commit edits no expected result.

### What we do not do

- **Coverage, test-count or mutation-score targets.** Each measures activity, and an agent can reach each without checking anything.
- **Assertions on prose.** A test that a document contains a phrase detects edits, not defects. Structural facts, such as links that resolve and commands that exist, are lints. Whether a prompt works is a question of behavior. Existing tests of this kind are backlog for removal.
- **Tests that copy a literal or restate the code.** They fail only when someone edits the code, and whoever does that edits both copies. A literal pin is right only for a public surface that is hard to undo, such as a wire vocabulary, an exit-code set or a stored format. Existing pins of internal constants are backlog for removal.
- **Snapshots the implementer can regenerate.** Regenerating one overwrites the judge without anyone seeing it.
- **A model's opinion as proof.** "Looks correct" is not a pass, and a review in the author's own context is not independent.
- **Hand-maintained selection maps,** once the suite meets its ceiling and runs whole.
- **Formal proof and second implementations, in general.** Their cost is far above the risk in most of our changes.

### Adoption

The status says when a step is taken up, not that it is done; [Current capabilities](#current-capabilities) says what exists. The first three steps change prompts, documents and tests. Nothing after them is built until its trigger occurs.

| Step | What it costs | What it buys | Status |
| --- | --- | --- | --- |
| 1. Two kinds of test, and the change list at close | Scaffold and close guidance. The commit guard already covers deleted and renamed tests; the rest of the list is assembled by hand at first | Weakening a check becomes visible. Every later step depends on this one | Now |
| 2. Review produces counterexamples | Review prompts, and how a finding is recorded | A finding becomes something a machine can confirm | Now |
| 3. The 60-second suite, run whole | The largest item: redesign slow tests, share one built artifact, add parallel workers | Selection stops being a judgment, and a full run stops being expensive | Now |
| 4. Invariants on generated sequences | One generator over the pure kernel and one development dependency | One ratified sentence judges thousands of sequences nobody chose | Next: with the next feature that changes state transitions |
| 5. Conformance suite for the fake | One suite, run always against the fake and, under a live grant, against the provider | The fake cannot drift from the provider | When a defect is caused by the fake disagreeing with the provider |
| 6. Mutation of changed lines | Tooling, compute, and triage of survivors | A mechanical answer to whether the tests can fail | When a defect escapes code that had passing contract checks, or when pruning the suite needs data |
| 7. Repeated runs for model behavior | A labeled set with planted defects, and paid runs | The first measurement of whether a review gate catches anything | When a review prompt or model changes and we need to say whether it got better |

## Reference

The sections below state the procedures and mechanics that carry out the principles and methodology above.

### Selecting tests

Selection applies in the edit loop, and at boundaries for as long as a repository's suite is over its ceiling.

1. Identify the changed behavior, acceptance criteria, public contracts and directly affected consumers. Consult their `Verified-by:` references and the [selection map](../testing/test-selection-map.md).
2. Start with a shallow inspection of the actual assertions, the helpers they use directly, ancestor and autouse fixtures, and configuration. Look for wheel builds, provider calls, real workflows, sleeps and nested verification. Go deeper when what you are unsure of could change the selection, your confidence or execution safety; an ordinary edit does not need a transitive dependency graph.
3. Choose the smallest set of existing files or nodes that proves the affected behavior. Include a relevant slow case when it covers a distinct failure mode that matters. When a witness is known to be slow-only, select it directly through its focused lane; you do not have to run an empty fast selection first.
4. Check execution authority separately from relevance. Full workflows and live dependencies need explicit authorization even when the tests are local.
5. Run the selected checks. After a failure or fix, rerun only the failed, directly affected, or not-yet-run checks — never re-run a full suite or unaffected passing scenarios just to re-confirm unchanged passing cases. Record what ran and passed, what was carried forward from an earlier unchanged run, and what remains pending or intentionally deferred until stage completion.

**Targeted reruns and selectable harnesses (amended 2026-12-21):** Default to targeted verification during implementation, debugging, and multi-round review remediation. Use native test selectors (`pytest path/to/test.py::test_name`, `-k`, `--lf`) in edit loops. Every multi-step or multi-scenario harness (especially live, integration, or slow e2e scripts) must expose explicit selection flags (such as `--scenarios` or `--steps`) so failing or pending scenarios run in isolation rather than repeating already-passing cases.

The selection map is a starting point, not a complete record of dependencies. When a mapping is missing or stale, inspect the code. Do not conclude that no tests apply, and do not fall back to a repository-wide run instead.

### Execution authority and cadence

A complete suite and end-to-end journeys that meet their ceilings run without a grant. This repository's suite and installed journeys have not been qualified against the ceilings, so here the rules below still apply to broad and e2e runs, and the runner still requires its permission flags.

Narrow, relevant hermetic tests, configured lint and applicable pre-commit checks are authorized as normal implementation work. A related slow test may run when it is needed to verify the changed contract. Explain the selection briefly.

Running the full repository, or a broad run across features, requires an explicit user request that covers that scope. None of these supplies that request: a milestone exit, a phase exit, review, pre-merge, completion, a populated plan command, or a general instruction to finish. Existing explicit authorization stays valid within its stated scope; do not ask for it again. Host-wide suites at close are optional and need completion authority that comes explicitly from the user. Do not make unrelated repository or tooling qualification a default obligation for closing a feature.

Local full-workflow e2e tests and real external tests both require explicit execution authority and exact file or node targets. They are scheduled at implement exit (after finishing the whole implementation, before any review) and, if needed, once again after finishing all review stages just before feature completion (peer-review exit when Overlay R is off, or robustness exit when Overlay R is on; waivable via `witness-waiver` when post-review changes do not warrant repeating the run). **Costly live suites (exceeding a couple of dollars)** run strictly on that twice-maximum cadence — never per milestone and never between review rounds. Running a live check earlier is limited to cheap bounded checks (a couple of dollars or less) when specifically requested — for example a single provider schema probe when a change alters a schema a provider must accept before model or service calls run, under explicit paid-run authority. It proves that the provider accepts the schema; it does not prove how the system behaves. Scaffolding may design these tests and safely collect them without running them.

**No slow, full, or live suites between review rounds (amended 2026-12-21):** Across every multi-round review gate and review stage — including milestone review, peer review, behavior review, complexity review, robustness analysis, and scaffolding review — do not run full test suites, live/e2e suites, or any test taking more than a couple of seconds between review rounds. Between rounds, limit verification to fast, targeted checks directly covering the edit (typically a couple of seconds or less) so effort stays on fixing code issues. Run full suites and slow tests (`> a couple of seconds`) once when completing the milestone or stage after all review rounds converge, and run costly live suites (`> a couple of dollars`) only once after finishing the whole implementation and once again, if needed, after finishing all review stages just before completion. If a workflow boundary strictly blocks opening the next review round without refreshing a stored verification command, check whether a fast targeted command or `evidence_kind: inspection` suffices, or confirm with the user before running any slow or live suite between rounds. When running slow or costly live/e2e suites at completion boundaries, isolate and fix failing or unrun scenarios one by one rather than repeating unaffected already-passing scenarios unless explicitly requested.

Before a live run, establish the provider or service, the targets, expected cost, timeout, allowed effects, credential source and where the evidence goes. Keep the applicable workflow approval and retry limits. Local e2e still needs its execution grant, but do not invent credential or provider requirements for it.

Inspect nested subprocesses and verification helpers. A narrow wrapper around a broad suite has the broad suite's cost and execution scope. Collection is not evidence of execution; imports and collection hooks must not launch external work.

| Work stage | Test activity |
| --- | --- |
| Research and specification | Inspect contracts and tests. Propose integrated witness lanes, prerequisites, caps and grants. No broad baseline run by default |
| Specification checkpoint | Before any review, even when reviewers are Off, confirm the witness shape and the explicit execution grants with their scope, and settle the prerequisites the owner must decide. The review change confirmation asks only about review-driven changes |
| Plan review and scaffolding | Review feasibility, realize the confirmed design, bind exact commands, and keep meaningful red and green expectations, costs and fixtures |
| Task implementation | After a coherent change, run only the failed, directly affected, or unrun fast checks (a couple of seconds or less). Reuse results that still apply; defer slower cases unless a specific contract failure requires one |
| Milestone review and boundary | Run the milestone's recorded verification before Round 1, then between milestone-review rounds run only fast targeted checks covering the fix (a couple of seconds or less) and record dispositions with `inspection` evidence. Run the milestone's full/slower recorded proof once upon converging all review rounds for the milestone, before advancing. Never run costly live suites (`> a couple of dollars`) per milestone |
| Implement exit (whole implementation complete) | Once all milestones and their review rounds converge, run every declared e2e or live witness lane once within its grant (isolating any failing or unrun live scenarios one by one). Reviews start only after each lane passes, or after the owner accepts an earlier passing witness that formatting-only changes alone made stale |
| Review and remediation (peer, behavior, complexity, robustness, scaffolding) | Between review rounds, reuse evidence that still applies and run only fast targeted checks directly covering each fix (a couple of seconds or less). Do not run full suites, slow tests (`> a couple of seconds`), or live/e2e lanes between rounds. Reviewers keep to their role limits |
| Final review stage completion (pre-close) | Once all review stages have converged (peer-review exit when Overlay R is off, or robustness exit when Overlay R is on), run required `smoke` and `acceptance` once, and rerun costly live suites (`> a couple of dollars`) once only if needed (waive via `witness-waiver` otherwise), isolating any failing/unrun live scenarios rather than repeating unaffected passing ones |
| Completion | Account for all required evidence and explicit dispositions. Do not add an automatic broad run |

If a required scope cannot run yet, keep its proof claim pending and continue with safe work that does not depend on it. If an optional broad regression run was not requested, its absence is reported as a limitation; it is not a new completion gate.

### Witness lanes

Every formal feature proposes its integrated witness after the spec and plan are drafted. The plan's `### Integrated Witness Proposal` owns the design, and the spec's conceptual end-to-end outline states the lane posture. The [workflow guide](workflow.md) and the stage briefings own the step-by-step procedure, and the [host integration guide](host-integration.md) covers features that were specified before this guidance. This section states the rules they carry out.

- **Lanes.** The e2e lane drives the whole approved flow through the real application boundary and replaces only true external systems with doubles. Bind it as `acceptance_test`. Propose a live lane, bound as `live_e2e_test`, when two things hold. First, the feature changes what is sent to a real provider or service or what is expected from one, or it is a complex feature whose end behavior depends on several systems or architecture elements working together. Second, representative input, obtainable credentials, bounded cost and safe effects make a live run feasible. The live lane repeats the applicable flow with real dependencies. Its effects must be idempotent or reversible under an approved cleanup and recovery plan. Declining live for such a feature requires an owner-confirmed reason and fallback. A feature without a real provider or service proposes e2e only. Fast milestone and public-boundary checks stay independently selectable.
- **Proposal.** Record the flow; the ACs each lane covers; the deterministic conditions that tell a pass from a failure; which systems are real and which are doubled; any alignment criteria and retained artifacts; prerequisites; execution stages; caps; and the finishing criterion. Every required AC needs proof; an AC excluded from one lane names its concrete fallback witness. Classify prerequisites as auto-resolvable setup or user-required decisions, including targets, credentials by reference, data freshness, network, quotas and cost, effects and evidence destination.
- **Rulings.** Draft at specify, and record the questions at specify's specification checkpoint, before any review, even when spec review is Off. The unresolved questions hold the feature until the owner rules. The scope ruling explicitly confirms the e2e shape, its execution stages and bounded reruns for every posture; no separate e2e decision is needed. Recommend e2e authority for implementation and milestones. A live lane, or declining live, gets one class-5 question that bundles the posture, user-required prerequisites, allowed effects, per-attempt and aggregate cost caps, execution stages and bounded retries. Scope approval alone does not imply an execution grant, and neither do prerequisites.
- **Runs.** Every declared lane runs at most twice: once after finishing the whole implementation (`implement` exit, before any review), and once again, if needed, after finishing all review stages just before completion (never per milestone or between review rounds). Caps cover both runs. Multi-step and multi-scenario harnesses must expose selection flags (`--steps`, `--scenarios`) so failures isolate only failed or unrun scenarios. The owner may opt out of a lane's post-review rerun at the checkpoint (or waive it when review changes do not require repeating a costly live run); the lead applies that ruling through a witness waiver.
- **Changes.** The plan references exact native decision IDs, and scaffold binds exact commands within their approved scope. Reuse grants for those stages and bounds. Running earlier, including at scaffold, needs a grant that explicitly covers it. A material change to coverage, pass conditions, real or doubled systems, effects, stages, caps or user-required prerequisites reopens the original ruling through a class-2 question. Auto-resolvable setup that is scheduled may remain a task; owner choices that are unresolved remain blockers. Broad suites keep their own, separate authority.
- **Caps.** Size the live timeout, turn, retry and cost caps from the expected cost of a healthy run plus headroom, within the approved aggregate budget. Finite caps stop runaway work; they cannot guarantee that every healthy run succeeds.
- **Finishing.** Finishing requires current milestone, acceptance and smoke proof under the existing smoke-disposition rules, plus the declared live proof and any declared alignment assessment. Live does not replace acceptance.

The implement-exit run is mandatory: the phase exit to peer review is refused until every declared lane passes on current content. There is one exception, so that a reflow does not cost a paid rerun. When every change since a lane's passing run is formatting-only (review-equivalent Python or Markdown), readiness offers the owner a class-5 `witness-waiver` decision next to the rerun, and resolving it as `accept-prior-witness` accepts that earlier witness at implement exit. A change to content, membership or ownership requires the rerun, and a witness that never passed is never acceptable.

At the final boundary, a lane that review changes made stale reruns by default. The owner may waive one lane's rerun with the same decision. The waiver binds the latest stable passing fact and the current source manifest: a later formatting-only change keeps the waiver current, and any other relevant edit brings the rerun back. Verification itself stays raw, so a formatting-only change still makes the fact stale until it reruns or is waived. Failed, missing, unstable and command-stale evidence is never waivable. The waiver satisfies the stage boundary and completion only; it is not verification evidence for a review disposition. The completion fact names the waiver, and spec Outcomes state that the lane's evidence predates review changes. Deferring execution leaves proof pending; changing an obligation requires an explicit contract decision, with commands, AC coverage and evidence reconciled.

### Engineering proof and judgment-based assessment

Completion rests on engineering proof alone: tests, native verification facts, declared live runs and an alignment check whose criteria are observable contract conditions. A threshold that a deterministic check can measure, such as a latency bound or an exact-match score on a fixed labeled set, is engineering proof.

A target that needs subjective or expert judgment to evaluate is an assessment target: the analytical quality, depth, soundness or usefulness of an output, a grade from a human or model assessor, or a judged comparison with a baseline. If competent inspectors could reasonably disagree on whether a criterion passes or fails, it is an assessment target. Where a criterion's intent allows, first restate it in observable terms; only what still needs judgment after that is an assessment target. A vague criterion is sharpened, not moved. Such a target is never an acceptance criterion, `Verified-by` route, alignment criterion or completion condition. The spec names it under `## Assessment Targets` with what it evaluates and the follow-up work that owns it. An assessment made during the feature is recorded as an observation with its instrument and limitations; it never blocks completion or adds a condition to it, and a completed feature claims nothing about the target. Judgment-based work proceeds under its own owner and instrument, so an unmet target never holds engineering completion open.

This rule governs how a contract is written; it is not a way to close a feature by going around its contract. Moving a judged criterion out of an already-accepted spec's acceptance criteria is a contract change that needs an explicit owner ruling; it is never a silent demotion.

### Alignment assessment and quality observation

Where deterministic assertions cannot judge a promised outcome, declare the remaining alignment criteria and artifacts in the proposal. Alignment criteria are observable contract conditions that inspection can confirm, such as live output carrying the promised fields, references and structure; judging how good the output is belongs to assessment targets. Tests still prove every AC condition that can be assessed deterministically. The implement lead first judges the retained output of the passing pre-review run against the spec and plan. After the final applicable passing run and the last relevant fix, the lead who owns execution refreshes that judgment: at peer review when Overlay R is Off, or at robustness when R is On. If the rerun was waived, the pre-review assessment stands, with the waiver named among its limitations. Misalignment is a defect and blocks finishing. Quality observations are recorded separately and never block finishing or add a condition to it.

The plan's verification note under `### Verification Commands` owns one Assessment entry with criteria, assessor, native run reference and relevant source identity, exact retained artifacts, conclusion and limitations. Session handoffs and spec Outcomes reference it. Refresh it after a relevant fix or a replacement output; an old assessment cannot qualify a new run. Keep the artifacts in durable local evidence, preferably within the workspace archive, or name the external location where they are kept. Judgment never becomes a verification fact or turns a red witness green. Reviewers inspect criteria and cited evidence within their role; they do not author the lead's assessment. Source review may precede final execution without inventing a pass. There is no independent assessment-only review obligation, but the entry is authored plan content and can invalidate source-bound evidence. Record it before any required qualifying final rereview, or validate and refresh affected dispositions and review evidence after recording it. Native freshness, originating inspection and review-allowance requirements remain unchanged.

### Structure and classification

Keep the ownership layout, which follows the architecture:

| Area | Primary responsibility |
| --- | --- |
| `tests/kernel/` | Deterministic policy, state interpretation, contract decisions, and core invariants |
| `tests/runtime/` | Application operations, CLI behavior, persistence, verification, installation and lifecycle boundaries |
| `tests/gate/` | Prompt construction, review parsing, runner contracts, monitoring and provider adapters |
| `tests/driver/` | Supervised execution, authorization, readiness, session behavior and provider-session doubles |
| `tests/guardrails/` | Repository and packaged-hook contracts, instruction integrity and development tooling |
| `tests/live/` | Existing tests that run against external systems, and local workflow tests. Being in this directory does not decide permission |
| `tests/fixtures/` and support modules | Representative input corpora and reusable test setup with explicit mutation ownership |

Within an area, separate files by observable contract and infrastructure when that makes selection and setup cheaper. Do not impose empty unit, integration, acceptance and e2e directories on every feature, and do not relocate the whole suite.

Keep these three classifications independent of each other:

- **Purpose:** behavior, integration, acceptance, installation or toolchain, or a complete user journey. `acceptance` means an AC witness; ordinary acceptance tests also meet the fast-feedback budget.
- **Effects:** isolated local resources versus real providers and services.
- **Cost:** collection and import, setup, test call, teardown, and total invocation.

The registered marker vocabulary adds `e2e`, `slow` and `toolchain` to the existing `live` and `acceptance` concepts. Milestone markers may remain for historical discovery, but they must not decide execution permission or be copied into every new feature. Retire an obsolete marker only together with the migration of its references.

- `e2e`: a complete user workflow through the real application boundary, including local installed-CLI journeys with controlled providers.
- `live`: real external dependencies, including paid providers. A live adapter probe need not be e2e; a live workflow has both markers.
- `toolchain`: runs build, install or hook infrastructure. A simple test of a command builder is not toolchain just because its output describes a build.
- `slow`: a classification by measured cost, with a reason and a review point. It is never a way to hide a regression that was just introduced.
- `acceptance`: AC coverage, independent of the other markers. It grants no execution permission.

A test that runs a single local subprocess to check parsing is not automatically e2e. A test that runs a complete feature lifecycle through the CLI is. Classify by what executes, including helpers, not by filename, mock count, directory or acceptance label.

An AC can require both fast acceptance and e2e or live evidence. Existing required journeys remain required even when their execution is scheduled separately. The native acceptance verification scope and the historical `acceptance` marker are not automatically the same as the fast acceptance test class. Reconcile commands, required scopes and `Verified-by:` before changing any proof route.

### Runner contract

The root pytest integration and the formal proof entry enforce these rules.

| Band | Eligibility predicate | Permission |
| --- | --- | --- |
| `fast` (default) | not slow, toolchain, e2e, or live | Focused ordinary work |
| `routine` | not toolchain, e2e, or live; includes slow | Focused relevant work |
| `toolchain` | toolchain; excludes both e2e and live | Explicit infrastructure selection within task authority |
| `e2e` | e2e and not live; includes any slow/toolchain members | `--allow-e2e` plus human authority |
| `live` | live, with any other classification | `--allow-live`; also `--allow-e2e` for e2e members |

The implementation defines these predicates in one place. `-m` and `-k` refine a band; they cannot broaden it or grant permission. Plain pytest excludes e2e and live. An exact node that is not eligible for the band selects nothing and exits nonzero. An e2e or live run is also refused before any fixture runs if the direct permission is missing or a target is not exact. An ordinary selection of mixed files may exclude ineligible cases, but must report that it did; zero selected tests is never a pass.

Invocation forms:

```bash
.venv/bin/python -m pytest --test-band=fast <exact-file.py-or-node-id>
.venv/bin/python -m pytest --test-band=routine <exact-file.py-or-node-id>
.venv/bin/python -m pytest --test-band=toolchain <exact-file.py-or-node-id>
.venv/bin/python -m pytest --test-band=e2e --allow-e2e <exact-file.py-or-node-id>
.venv/bin/python -m pytest --test-band=live --allow-live --allow-e2e <exact-file.py-or-node-id>
```

Permission flags must come from the current caller's invocation, not from the inherited environment or pytest configuration. An e2e or live run requires explicit Python files or nodes; selecting the root or a directory is not enough. Disabling the project plugin on purpose is unsupported. These controls protect runs by cooperating callers in this repository; they do not defend against arbitrary hostile Python code.

Formal pytest proof uses the checked launcher, given exact existing files or nodes, for a target that is directly relevant and has been inspected:

```bash
.venv/bin/python -m tests.proof_runner <exact-file.py-or-node-id>
```

The launcher turns on strict mode and requires positive, completed proof as well as a zero pytest exit. It requires every requested witness to complete and pass, and it refuses inherited permission flags and any configuration overrides that could change which witnesses run. Passing `--strict-proof` to pytest directly is not, by itself, the formal entry. A requested witness that was left out, a skip, an xfail, a collection error or an incomplete run cannot satisfy proof. An ordinary exploratory run may report legitimate skips, as long as it does not claim that the skipped property was proved. An ad hoc run does not replace the native `heddle verify` facts that are required.

### Formal verification and evidence

Heddle verification scopes and pytest bands are different concepts. Scopes name workflow obligations (`m<N>`, feature, smoke, acceptance, live); bands select eligible tests. A local e2e acceptance witness can therefore require the e2e band while it remains part of an acceptance obligation. Do not rename runtime scopes just to match pytest terminology.

Configure exact commands through `heddle commands set` and milestone operations; never edit `state.yaml` directly. Where it is available, preview an unfamiliar recorded command with `heddle verify --scope <scope> --dry-run`, and inspect any nested launches. `heddle verify` records required execution and its provenance. A focused ad hoc pytest pass does not replace a broader required fact. `heddle verify --stale` runs the same stored commands that readiness would route one scope at a time, for the actionable stale scopes that readiness leads with, and never `live`. It adds no execution authority, so inspect each command it selects as you would if you ran that scope's action on its own. Its `--dry-run` lists every command it would run.

Before changing band defaults, map every required witness to a command that still executes it. Exact target lists and strict proof checks stop default exclusions from silently turning incomplete acceptance into a green exit. The reviewer must still confirm that the selection is adequate: a runner cannot tell that an AC is missing when the target list itself was written wrongly.

Record in the existing plan or session verification note:

| Field | Contents |
| --- | --- |
| Obligation | Changed behavior, AC, and relevant consumer |
| Command | Exact selection, band, permissions, and nested scope |
| Cost | Expected setup, time and resources, or a statement that they are unknown |
| Outcome | Counts of selected, executed, passed, failed and skipped tests, and the actual exit code |
| Applicability | Relevant source and environment, with the linked native fact where required |
| Assessment | When declared: criteria, assessor, native run and source reference, exact retained artifacts, alignment conclusion, limitations, and quality observations kept separate. One entry in the plan, which session and spec summaries reference |
| Unrun | Required proof still pending (including full, slow, or live suites intentionally deferred until stage completion or post-review completion), what was carried forward from an earlier unchanged run, and optional regression that nobody requested, kept separate |

Reuse evidence only while Heddle's identity rules for relevant content and commands still hold. A new Git commit alone does not invalidate relevant content that has not changed, and an informal claim that two things are equivalent does not override stale native provenance. Keep failed and interrupted evidence, recorded as failed or interrupted. Do not create another receipt authority or persistent result cache for this program.

### Long-term maintenance

The original activation census proves that classification lost nothing at the revision it recorded; it is not a permanent contract on the size of the suite. Keep the historical inventory and results, and evolve the current collection checks so that they require complete band coverage and correct classification of the current suite. An approved deletion needs a contract disposition and, where the invariant survives, a replacement among the current witnesses. The explicit, reviewed preview-and-write command maintains the current inventory and keeps its exact account of added and removed nodes.

After an intentional change to the set of tests, regenerate the reviewed inventory with:

```bash
.venv/bin/python -m tests.guardrails.test_pytest_inventory --write
```

Whoever changes a contract also updates its row in the selection map and its test classification. Reviewers check direct consumers, hidden setup, independent assertions and missing proof. Wave handoffs name the contributor responsible for any outstanding regression or quarantine; do not invent an unassigned standing team or an automatic background job.

Measure representative selected runs. Break each one down into collection, setup, call and teardown, and record the worker count, the environment, and the number of fixtures and builds. Compare the same selection and relevant inputs before and after an optimization. Report the slowest individual nodes and the end-to-end latency. Choose design budgets from the feedback loop you need, then use representative measurements to establish compliance, exceptions and improvements. Do not adopt an already slow baseline as the budget. Automated hard enforcement needs an explicit contract and a stable measurement environment; until then, an overrun needs design attention and a visible disposition. Running a different selection is not evidence that unchanged work got faster.

For a flaky test, keep the original failure and record its owner, the affected contract, a reproduction command, the issue or reason, and a review date. Quarantine needs an explicit disposition and substitute proof for any required obligation; it does not turn a required test green. Skips and xfails follow the same ownership rules.

Share immutable wheel artifacts where measurement supports it; isolate mutable installations and workspaces. Parallelize only after isolation is proved. Try bounded worker counts instead of assuming that `-n auto` is best; xdist runs session fixtures once per worker, and process-global state still needs care. Keep cases that depend on ordering or compete for resources serial, and name the reason.

Review missed mappings, quarantine age, duplicated proof launches, setup cost and the slowest cases when the affected area changes and during explicitly scheduled maintenance. This strategy introduces no automatic nightly broad suite, live-provider schedule, affected-test selector, evidence cache across runs or new reporting service. Any future automation needs a measured benefit and defined authority.

### Current capabilities

`tests/pytest_policy.py`, loaded through the root `tests/conftest.py`, owns the execution bands and strict-proof checks. Plain pytest selects the fast band. E2E and live nodes refuse to run, before any fixture, unless their exact direct permissions are present. The root conftest also drops inherited git location variables (`GIT_DIR` and its relatives) before collection, so fixture hosts never write into the checkout when git itself starts pytest, for example from a hook or `git bisect run` inside a linked worktree.

| Capability | Current status |
| --- | --- |
| Focused test selection | A maintained strategy and a bounded selection map maintained by hand. |
| Execution bands and strict proof | Active at the repository root through `tests/pytest_policy.py` and `tests/proof_runner.py`. |
| Packaged testing guidance | Briefings and review prompts carry the selection, budget and execution-authority rules; local checks of their content do not prove the quality of provider behavior. |
| Feedback and suite budgets | The [three clocks](#three-clocks) are design budgets. Qualification of the combined fast and toolchain bands and automated enforcement are pending. CI assigns the fast and toolchain bands to separate runners after hooks pass. |
| Contract checks, change list at close, counterexample review | Adopted as policy. The scaffold stage writes tests before implementation and the commit guard covers deleted and renamed tests. The packaged briefings and review prompts carry the separate author, the change list and the failing-test finding as instructions. Nothing enforces them yet: the change list is assembled by hand from the plan's Discoveries and the Git history, and the lead, not the harness, confirms that a reviewer's test fails. |
| Invariants on generated sequences, fake conformance, mutation, repeated runs | Not built; see [Adoption](#adoption) for the triggers. |
| Host testing strategy | Required for every host, and created and ratified by hand during integration. `heddle init` does not project this document or the map, and no command checks that a host's strategy exists or is ratified. |
| Shared-helper hardening and parallel workers | The [selection map](../testing/test-selection-map.md) records the measured two-process Antigravity selection. Whole-suite worker counts still require isolation checks and timing on the intended host. |

Update these capability claims when the implementation and its supporting evidence change. The configured health command is an exact strict-proof selection; its presence does not grant broader, e2e or live execution.

## Editing

The philosophy, principles, Inviolables and budget ceilings are the owner's preferences. Agents change them only at the owner's direction. The owner ratifies the strategy after reviewing it, and the frontmatter records that with `status: ratified` and the date. The reference sections change together with the implementation or procedure they describe.

When you write or change a principle, follow the authoring rules in the [engineering principles](engineering-principles.md#editing): keep it short and general, give the condition and the reason, state it once, and keep "never" and "always" for the Inviolables. A principle earns its place only if it could realistically lose.

This strategy applies these engineering principles: "Pure core, effects at the edges", "One owner per authority", "Structural beats policed", "Delete before adding", "Core first; scope is earned", and "Never misrepresent". It also draws on an independent first-principles design review of verification for agent-written software.

Implementation references: [pytest marker/options support](https://docs.pytest.org/en/stable/example/markers.html), [pytest invocation and durations](https://docs.pytest.org/en/stable/how-to/usage.html), [pytest-socket](https://github.com/miketheman/pytest-socket), and [xdist fixture/process behavior](https://pytest-xdist.readthedocs.io/en/stable/how-to.html). Recheck tool compatibility against installed versions when the owning wave starts.
