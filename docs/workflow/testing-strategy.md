---
status: ratified
ratified: 2026-12-10
---

# Testing strategy

_Status: ratified. This is the active testing policy of this repository. The formal runner, execution bands, authority checks and root configuration apply now._

This document says how we design, select and run tests in this repository. It starts with one philosophy, then lists the principles and hard rules that follow from it. The [methodology](#methodology) turns them into budgets, methods and rules for writing tests, and the [reference sections](#reference) hold the procedures and runner mechanics.

It applies the [engineering principles](engineering-principles.md) to testing and does not amend them. When a testing question has more than one reasonable answer, an agent uses the philosophy and principles here to decide, and cites the one principle by name, with the evidence. The reference sections follow from the principles. If one of them appears to contradict a principle, raise the conflict instead of quietly picking a side.

This document owns test design, test selection, execution authority and what counts as proof. The [workflow guide](workflow.md) and the delivered stage briefings own the stage-by-stage procedure. The [selection map](../testing/test-selection-map.md) lists the current witnesses for each contract. `tests/pytest_policy.py` owns the band predicates.

Every repository that Heddle is integrated into has its own ratified testing strategy. This one is Heddle's. A host may use it as a baseline, adjust it or write a new one; the [host integration guide](host-integration.md#create-and-ratify-the-testing-strategy) says how.

## Philosophy

We test to learn, as early and as cheaply as we can, whether a feature does what its contract says. A check teaches us that only if it could have failed.

So we ask three things of our checks. They answer fast. Something independent of the implementer decides what "right" means. The whole feature runs before we call it done. How much of this a feature gets follows what can go wrong in it.

- *Fast feedback* means the checks an agent waits on finish in seconds, and the complete suite in under a minute. They are deterministic, they need nothing outside the checkout, and a failure points at the defect.
- *Independent evidence* means the expected result comes from somewhere other than the code being judged and the agent that wrote it: an example or invariant the owner ratified, a check written before the implementation by another session, or the real system.
- *Full verification* means the whole approved flow runs from start to finish through the real application boundary, and in the real world where only that shows the end behaviour: against the real provider, or with the real systems working together.
- *Proportionate* means the method and the effort follow the risks in the change. Speed does not: every check an agent waits on is fast, whatever the feature.

Four beliefs are behind this.

**Feedback loses value as it gets slower.** A check that answers in seconds runs after every change, so a defect is found while its cause is still the last edit. A slower check gets batched or skipped, and then one failure has many possible causes. When the whole suite runs in under a minute, nobody has to decide which tests to run.

**A check is evidence only if it could have failed.** Agents write the code and the tests here, and they stop when the checks are green. A test written by the implementer shares the implementer's misunderstanding. A check the implementer can edit can be made to pass by editing it. The checks are the agent's target, and by default the agent sets its own target. Independence has to be arranged. It is cheap to arrange, because writing is cheap.

**Parts that pass do not prove that the whole works.** A fast test checks one part against what we believe about its neighbours. Defects in a complex feature live between the parts, and what a model believes about an external system is where shared mistakes concentrate. Examples and cases test what we thought of. Only running the whole flow, and the real systems, tests what is actually there.

**Every check is a cost for as long as it exists.** A test has to be run, kept working and trusted, and so does the tooling around it. The owner reads concepts: examples, invariants, and the list of what changed. More tests are not more confidence, and verification machinery is software that follows the same rule as the product: the simplest thing that is complete and correct.

The Inviolables are hard limits. An option that breaks one is out, whatever else is good about it. The principles are not ranked. Each one says which side it takes in the trade-off it covers. If two principles pull in different directions, go back to the philosophy: pick the option that finds the defects that matter soonest, with evidence the implementer did not write, for the least time and attention. When the principles are silent or tie, prefer fewer and cheaper checks.

## Principles

The principles are not ranked, and the order within a group means nothing.

### Fast feedback

- **Budget first: the loop in seconds, the suite in a minute.** Choose the budget before designing the tests and design to it. Everything an agent waits on, end-to-end tests included, runs in under 60 seconds in essentially every repository we test. Reach that by design first, then test classes, then parallel workers. Inside the edit loop run the tests for what changed; at a boundary run all of it. A test that is too slow is redesigned. Moving it to a slower lane is a recorded exception.
- **Test logic in the pure core; fake only the outside world.** Put the values, boundaries and failures against pure logic on plain data, where they are cheapest. Fake at the process and I/O boundary, and let a fake accept only what the real system would accept. A patch inside the unit under test proves nothing about it. When logic is hard to test without effects, fix the design (Pure core, effects at the edges) before writing a slower test.
- **Every test names its defect; depth follows risk.** Before writing a case, say which observable defect it detects. Prove each property once, at the cheapest layer that can show it. Spend depth on what is uncertain or costly to get wrong. Do not write a test per helper or a full product of parameters because they are cheap to generate. No count or coverage figure shows that tests are adequate.

### Independent evidence

- **Contract checks are evidence; author tests are scaffolding.** A contract check is tied to an acceptance criterion or a ratified invariant, runs at a public boundary, and is written before the implementation by a session that does not implement it. It is seen to fail first. An author test is what the implementer writes to steer itself. It is useful and it does not prove a criterion. When a refactor that keeps behaviour breaks one, delete it.
- **The owner ratifies concepts, not tests.** The owner's judgment is the one fully independent check we have, so spend it where one sentence judges many cases: acceptance examples, invariants, named failures and non-goals. Keep the set small enough to be read. A list that nobody reads anchors nothing.
- **The judge is not changed quietly.** An edit, deletion, skip, reclassification or waiver of a contract check is a contract change. It is allowed, and it is listed for the owner at close. Additions pass freely.
- **A review finding is a failing test.** A reviewer works from the spec and the diff, without the author's account of them. A correctness finding arrives as a failing test at a public boundary, and after the fix it stays as a contract check. A clean review means no counterexample was found; it does not prove correctness. Design and scope findings remain judgment and are labelled as such.

### Full verification

- **Prove the whole by running the whole, before review.** The witness drives the complete approved flow through the real entry point and fakes only external systems. It is a small set of journeys, one for each user-visible flow, and each takes a couple of seconds. It passes before any review starts and runs again after review changes. It shows that the parts are wired and that state survives the steps. Combinations are tested at the core, where they are cheap.
- **Live shows what examples cannot.** A fake encodes our belief about a provider, and a chosen example encodes our belief about how the parts behave together. Run live in two cases: when the feature changes what is sent to a provider or expected from one, and when a complex feature has several systems or architecture elements working together and the end behaviour has to be seen in the real world to be trusted. A feature that only consumes a provider result is proved against the fake. A live run takes as long as the thing it tests, so it has no fixed time budget, only declared caps. One live run shows that the path works. It does not show that a behaviour which varies between runs is reliable. Declining live in either case is the owner's decision.
- **A defect found late becomes a cheap check.** When the witness, a live run or real use exposes a defect that a cheaper layer can show, add the fast case at that layer with the fix. For a defect from real use, also ask which layer should have caught it. That question is the only direct measure of whether this strategy works.

### Proportion and upkeep

- **Match the method and the effort to the risk.** Complexity is not one scale. At specify, name the kinds of risk in the change, and use the method that answers each one; [Method by risk](#method-by-risk) lists them. A complex feature does not close on author tests alone, and a simple change does not get heavy machinery. A larger feature gets more fast checks, not slower ones.
- **Verification is built core first.** Add a verification method when a named risk or an escaped defect calls for it, not because the method exists. A documented manual step, such as a list read at close, is a valid first version. If the verification apparatus grows faster than the product, cut it back.
- **Tests are removed like code.** When a contract goes, its tests go in the same change. Organise tests by contract, not by the feature that introduced them. No test is kept to match an old count. A flaky test is a defect with an owner, and it is not retried until it passes.
- **Proof is deterministic; judgment is recorded apart.** Completion rests on checks a machine can decide. Restate a vague criterion in observable terms. What still needs judgment is an assessment target with its own owner, and it does not gate completion. Behaviour that varies between runs is measured over many runs against a threshold.

## Inviolables

These are hard rules. They hold no matter what a principle, a ceiling or a deadline suggests.

- **Only what ran and passed is proof.** A skip, an xfail, a timeout, a collection error, zero selected tests, a partial pass, an unrun lane or an agent's statement that something passed is never a pass. Required proof that has not run stays pending and is reported as pending. Never weaken, deselect or relabel a check to make a result green.
- **Costly execution needs the owner's grant.** Live runs, and any suite or end-to-end run that exceeds its ceiling, happen only under explicit authority for that exact scope. A prerequisite, a credential, a marker, an environment variable, a populated command, a phase exit, a time allowance or an instruction to finish is never that grant. A failed run never grants further paid retries.
- **Every required AC keeps its proof.** Excluding an AC from one lane never waives it; it names its fallback witness. Selecting fewer tests or editing this document never removes an obligation. Changing one takes an explicit contract decision.
- **Tests never read real run evidence.** Test inputs are synthetic: written in fixtures or created in disposable hosts. Never use this repository's feature workspaces, provider responses, run logs or completion archives as regression input, and never share a real user home or provider authentication. A case replayed from a real failure keeps only identifiers and digests.

## Methodology

### Three clocks

Each check belongs to one clock. The first two are what an agent waits on, and their ceilings do not grow with the feature. The owner set these targets on 2026-12-10.

| Clock | Budget | What runs | When |
| --- | ---: | --- | --- |
| Loop | Seconds; 30 s at most | Static checks and the tests for what changed | After each coherent change |
| Suite | Under 60 s | Every test that is not live, end-to-end and toolchain tests included | Milestone, before review, before close |
| Boundary | No fixed time | Live runs under declared caps; later, slow checks of the tests themselves | Under the owner's grant |

Per-case ceilings, counting the whole lifecycle of the case:

| Test class | Ceiling |
| --- | ---: |
| Pure core behavior | 100 ms |
| Component or boundary integration | 1 s |
| Fast feature acceptance | 1 s |
| End-to-end journey with faked external systems | A couple of seconds |
| Necessary slower hermetic or toolchain proof | 10 s, as an exception that carries a reason |

The suite ceiling is wall-clock time with the worker count the repository has qualified. Reach the ceilings in this order: design (pure logic, cheap setup, an expensive immutable artifact such as a wheel built once and shared), then test classes so a subset can be selected in the loop, then parallel workers once isolation is proved. Until a repository's suite meets the ceiling, agents select by class and the overrun is backlog. Marking a slow test live does not meet a ceiling: live means real external dependencies and nothing else.

These are design requirements, not measured performance claims, pytest options or enforced timeouts. Measure a per-case ceiling with one worker, and state cold or warm conditions and the environment. A timeout is failed or incomplete proof. An unavoidable overrun needs an exact target, the required property, the observed cost, a finite alternative ceiling, an owner and a review point in the existing plan or map. A new test meets its ceiling or carries that exception. Automated deadline enforcement is deferred and must not use stopwatch assertions in correctness tests.

### Two kinds of test

| | Contract check | Author test |
| --- | --- | --- |
| Purpose | Evidence that a criterion or invariant holds | Steering for the implementer |
| Written by | A session that does not implement the feature | The implementer |
| Written when | Before the implementation, and seen to fail | During it |
| Runs against | A public boundary: command, result, exit code, state effect | Anything useful |
| Changing it | Listed for the owner at close | Free; delete it when a refactor breaks it |
| Counts as proof | Yes | No |

### Method by risk

Name the risks at specify. A change gets the rows that apply to it and nothing else. The status says when a method is taken up; [Adoption](#adoption) gives the triggers.

| Risk in the change | Method | Judge | Status |
| --- | --- | --- | --- |
| Mechanical change: rename, move, format | The suite passes unchanged and the commit edits no expected result | Machine | Now |
| Local behaviour | Acceptance examples as contract checks at the public boundary | Machine; the owner ratifies the examples | Now |
| Several components working together | End-to-end witness with a fake provider, then a review that searches for counterexamples | Machine; independent agent | Now |
| Several systems or architecture elements whose end behaviour must be seen for real | Live run of the whole flow, under the owner's grant and caps | The real system | Now |
| Provider boundary: what we send or expect has changed | Live run under the owner's grant and caps | The real system | Now |
| Hard to undo: stored formats, public contracts, deletion | The owner reads the surface diff (commands, schema, error codes); a migration check on synthetic fixtures of the old format | Owner; machine | Now |
| State that depends on the order of operations | Ratified invariants checked on generated command sequences | Machine; the owner ratifies the invariants | Next |
| A fake that may disagree with the provider | One conformance suite run against both | The real system | When earned |
| Tests that may be unable to fail | Mutation of changed lines, run in the background | Machine lists survivors; an agent disposes of them | When earned |
| Behaviour that depends on a model: prompts, review gates | Repeated runs against a labelled set with planted defects | A threshold over many runs | When earned |

### Through the workflow

| Stage | What happens | Who judges |
| --- | --- | --- |
| Specify | Acceptance examples, invariants, non-goals and the named risks are written, with the methods those risks call for | The owner ratifies them |
| Scaffold | Contract checks are written by a session that will not implement, and are recorded failing because the feature is absent | Machine |
| Implement | The loop clock while editing, author tests as needed, the whole suite at each milestone, the witness before review | Machine |
| Review | The reviewer gets the spec and the diff. Correctness findings come back as failing tests, and the harness confirms that they fail | Independent agent; machine |
| Close | One page: each criterion with its evidence, every change to a contract check, the witness result, live status, and anything pending | The owner |
| Real use | A defect becomes a regression check, plus the answer to which layer should have caught it | The real system |

### Writing a test

1. Assert expected behavior that is independent of the code under test: not the same value or algorithm the setup used.
2. Go through the public boundary: the command, its result, its exit code and its effect on state. Keep the real CLI and hook entry points where an AC promises their behavior. Use structural assertions for structural contracts.
3. Map every AC to evidence. Keep interacting combinations when a named contract needs them.
4. Keep optional imports and expensive fixtures local to their consumers. Build an expensive immutable input once and share it; mutable state needs an isolated lifetime and explicit restoration. Avoid suite-wide expensive autouse fixtures.
5. Put shared helpers in support modules. Do not import private helpers from other test modules or depend on another test running first.
6. Control time with events, barriers and event-anchored clocks, and do not sleep. Keep real scheduling, locking, cancellation, process-group cleanup and recovery tests when those effects are the property being proved.
7. A test cleans up its processes, file descriptors, temporary workspaces and environment changes on success and on failure. Tests are self-contained across fresh workspaces and do not share mutable repository fixtures. Installation and host adoption start from the adopter's own state.
8. Classify a test by what it executes, so the loop can select a subset. Keep ordinary behavior tests from launching broad pytest or all-file tooling.
9. Separate product-performance contracts from suite-performance measurement. Existing contractual timing ceilings remain until their owning contract changes. New fragile host-speed assertions are not a suite management tool.
10. When a model-driven run fails because the model supplied a wrong value, the runtime's answer is the testable defect. A check on model-supplied input returns a recoverable rejection that names the field, the value received, and the required value or admissible set. Integrity checks over runtime-owned state stay terminal, and a value the runtime can derive is never requested from the model. Replay each such failure from a paid or live run as a committed hermetic case at the seam where the model met it, proving the recoverable rejection and that the corrected call is accepted. Scripted model doubles send only calls a strict provider could send.

When moving, splitting, reducing or renaming tests, update `Verified-by:`, exact plan commands, mappings, required node identities and structural guards in the same coherent migration. Preserve historical verification artifacts. Keep mechanical moves separate from behavior changes in Git commits; a mechanical commit edits no expected result.

### What we do not do

- **Coverage, test-count or mutation-score targets.** Each measures activity, and an agent can reach each without checking anything.
- **Assertions on prose.** A test that a document contains a phrase detects edits, not defects. Structural facts, such as links that resolve and commands that exist, are lints. Whether a prompt works is behaviour. Existing tests of this kind are removal backlog.
- **Snapshots the implementer can regenerate.** That overwrites the judge without anyone seeing it.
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
| 5. Conformance suite for the fake | One suite, run against the fake always and the provider under a live grant | The fake cannot drift from the provider | When a defect is caused by the fake disagreeing with the provider |
| 6. Mutation of changed lines | Tooling, compute, and triage of survivors | A mechanical answer to whether the tests can fail | When a defect escapes code that had passing contract checks, or when pruning the suite needs data |
| 7. Repeated runs for model behaviour | A labelled set with planted defects, and paid runs | The first measurement of whether a review gate catches anything | When a review prompt or model changes and we need to say whether it got better |

## Reference

The sections below state the procedures and mechanics that carry out the principles and methodology above.

### Selecting tests

Selection applies in the edit loop, and at boundaries for as long as a repository's suite is over its ceiling.

1. Identify the changed behavior, acceptance criteria, public contracts and directly affected consumers. Consult their `Verified-by:` references and the [selection map](../testing/test-selection-map.md).
2. Start with shallow inspection of the actual assertions, directly used helpers, ancestor and autouse fixtures, and configuration. Check for wheel builds, provider calls, real workflows, sleeps and nested verification. Go deeper when uncertainty changes selection, confidence or execution safety; an ordinary edit does not need a transitive dependency graph.
3. Choose the smallest existing files or nodes that prove the affected behavior. Include a relevant slow case when its distinct failure mode matters. Select a known slow-only witness through its focused lane directly; an empty fast run is not a prerequisite.
4. Check execution authority separately from relevance. Full workflows and live dependencies need explicit authorization even when the tests are local.
5. Run the selected checks. After a fix, rerun failed and affected checks. Record what passed, what did not run, and what remains required.

The selection map is a starting point, not an exhaustive dependency oracle. A missing or stale mapping calls for inspection. Do not infer that no tests apply, and do not substitute a repository-wide run.

### Execution authority and cadence

A complete suite and end-to-end journeys that meet their ceilings run without a grant. This repository's suite and installed journeys have not been qualified against the ceilings, so here the rules below still apply to broad and e2e runs, and the runner still requires its permission flags.

Narrow relevant hermetic tests, configured lint and applicable pre-commit checks are normal authorized implementation work. A related slow test may run when it is necessary to verify the changed contract. Explain the selection briefly.

Full-repository and broad cross-feature execution requires an explicit user request covering that scope. Milestone exit, phase exit, review, pre-merge, completion, a populated plan command and a general instruction to finish do not supply that request. Existing explicit authorization stays valid within its stated scope; do not ask for it again. Host-wide close suites are optional and need explicit user-sourced completion authority. Do not configure unrelated repository or tooling qualification as a default obligation for closing a feature.

Both local full-workflow e2e and real external tests require explicit execution authority and exact file or node targets. Normal scheduling is at implement exit, before any review, and again by default at final verification or post-hardening after review changes. Earlier execution is valid only when specifically requested, for example a bounded diagnostic. A provider schema probe is one such bounded check: when a change alters a schema that a provider must accept before any model or service call runs, the probe may run as soon as the schema changes, under the same paid-run authority. It proves that the provider accepts the schema, not that the system behaves. Scaffolding may design and safely collect these tests without running them.

For live execution, establish the provider or service, targets, expected cost, timeout, allowed effects, credential source and evidence destination. Preserve the applicable workflow approval and retry limits. Local e2e still needs its execution grant, but does not need invented credential or provider requirements.

Inspect nested subprocesses and verification helpers. A narrow wrapper around a broad suite has the broad suite's cost and execution scope. Collection is not execution evidence; imports and collection hooks must not launch external work.

| Work stage | Test activity |
| --- | --- |
| Research and specification | Inspect contracts and tests; propose integrated witness lanes, prerequisites, caps and grants; no broad baseline by default |
| Specification checkpoint | Confirm witness shape and explicit execution grants with scope before any review, including when reviewers are Off; settle owner-required prerequisites. The review change confirmation asks only about review-driven changes |
| Plan review and scaffolding | Review feasibility, realize the confirmed design, bind exact commands, and retain meaningful red/green expectations, costs and fixtures |
| Task implementation | Run a small affected selection after a coherent change; reuse applicable results and include related slow cases for a concrete reason |
| Milestone boundary | Execute the applicable recorded milestone proof within its authority; preserve required unrun obligations |
| Implement exit | Run every declared e2e/live witness lane within its grant; reviews start only after each passes, or after the owner accepts an earlier passing witness that only formatting-only changes made stale |
| Review and remediation | Reuse applicable evidence; rerun affected checks after fixes; reviewers retain their role limits |
| Final verification / robustness | Complete required acceptance and authorized e2e/live proof against current relevant content; rerun stale lanes by default unless the owner waived that lane |
| Completion | Account for all required evidence and explicit dispositions; do not add an automatic broad run |

If a required scope cannot yet run, keep its proof claim pending and continue independent safe work. Optional broad regression that was not requested is a reported limitation, not a new completion gate.

### Witness lanes

Every formal feature proposes its integrated witness after the spec and plan are drafted. The plan's `### Integrated Witness Proposal` owns the design, and the spec's conceptual end-to-end outline states the lane posture. The [workflow guide](workflow.md) and the stage briefings own the step-by-step procedure, and the [host integration guide](host-integration.md) covers features that were specified before this guidance. This section states the rules they carry out.

- **Lanes.** The e2e lane drives the whole approved flow through the real application boundary and doubles only true external systems. Bind it as `acceptance_test`. Propose a live lane, bound as `live_e2e_test`, when the feature changes what is sent to a real provider or service or expected from one, or when it is a complex feature whose end behavior depends on several systems or architecture elements working together, and representative input, obtainable credentials, bounded cost and safe effects make it feasible. Live repeats the applicable flow with real dependencies. Its effects must be idempotent or reversible under an approved cleanup and recovery plan. Declining live for such a feature requires an owner-confirmed reason and fallback. A feature without a real provider or service proposes e2e only. Fast milestone and public-boundary checks stay independently selectable.
- **Proposal.** Record the flow, the ACs per lane, discriminating deterministic conditions, real versus doubled systems, any alignment criteria and retained artifacts, prerequisites, execution stages, caps and the finishing criterion. Every required AC needs proof; an AC excluded from one lane names its concrete fallback witness. Classify prerequisites as auto-resolvable setup or user-required decisions, including targets, credentials by reference, data freshness, network, quotas and cost, effects and evidence destination.
- **Rulings.** Draft at specify and record the questions at specify's specification checkpoint, before any review and including when spec review is Off. The unresolved questions hold the feature until the owner rules. The scope ruling explicitly confirms the e2e shape, its execution stages and bounded reruns for every posture; no separate e2e decision is needed. Recommend e2e authority during implementation and milestones. A live lane, or declining live, has one class-5 question bundling posture, user-required prerequisites, allowed effects, per-attempt and aggregate cost caps, execution stages and bounded retries. Neither scope approval alone nor prerequisites imply execution grants.
- **Runs.** Every declared lane runs twice: at implement exit, before any review, and again by default after review changes. Caps cover both runs. The owner may opt out of a lane's post-review rerun at the checkpoint; the lead later applies that ruling as a standing grant through a witness waiver.
- **Changes.** The plan references exact native decision IDs, and scaffold binds exact commands within their approved scope. Reuse grants for those stages and bounds. Earlier execution, including at scaffold, needs explicit coverage in a grant. A material change to coverage, pass conditions, real or doubled systems, effects, stages, caps or user-required prerequisites reopens the original ruling through a class-2 question. Scheduled auto-resolvable setup may remain a task; unresolved owner choices remain blockers. Broad suites retain their separate authority.
- **Caps.** Size live timeout, turn, retry and cost caps from expected healthy cost with headroom, within the approved aggregate budget. Finite caps stop runaway work; they cannot guarantee that every healthy run succeeds.
- **Finishing.** Finishing requires current milestone, acceptance and smoke proof under existing smoke-disposition rules, plus declared live proof and any declared alignment assessment. Live does not replace acceptance.

The implement-exit run is mandatory: phase exit to peer review refuses until every declared lane passes on current content. One exception keeps a reflow from costing a paid rerun: when every change since a lane's passing run is formatting-only (review-equivalent Python or Markdown), readiness offers the owner a class-5 `witness-waiver` decision beside the rerun, and resolving it as `accept-prior-witness` accepts that earlier witness at implement exit. A content, membership or ownership change requires the rerun, and a witness that never passed is never acceptable.

At the final boundary, a lane that review changes made stale reruns by default. The owner may waive one lane's rerun with the same decision. It binds the latest stable passing fact and the current source manifest: a later formatting-only change keeps it current, and any other relevant edit restores the rerun. Verification itself stays raw, so a formatting-only change still makes the fact stale until it reruns or is waived. Failed, missing, unstable and command-stale evidence is never waivable. The waiver satisfies the stage boundary and completion only; it is not verification evidence for a review disposition. The completion fact names it, and spec Outcomes state that the lane's evidence predates review changes. Execution deferral leaves proof pending; changing an obligation requires an explicit contract decision and reconciled commands, AC coverage and evidence.

### Engineering proof and judgment-based assessment

Completion rests on engineering proof alone: tests, native verification facts, declared live runs and an alignment check whose criteria are observable contract conditions. A threshold that a deterministic check can measure, such as a latency bound or an exact-match score on a fixed labeled set, is engineering proof.

A target that needs subjective or expert judgment to evaluate is an assessment target: the analytical quality, depth, soundness or usefulness of an output, a grade from a human or model assessor, or a judged comparison with a baseline. If competent inspectors could reasonably disagree on whether a criterion passes or fails, it is an assessment target. First restate a criterion in observable terms where its intent allows; only what still needs judgment after that is an assessment target, so a vague criterion is sharpened rather than moved. Such a target is never an acceptance criterion, `Verified-by` route, alignment criterion or completion condition. The spec names it under `## Assessment Targets` with what it evaluates and the follow-up work that owns it. An assessment made during the feature is recorded as an observation with its instrument and limitations; it never blocks completion or adds a condition to it, and a completed feature claims nothing about the target. Judgment-based work proceeds under its own owner and instrument, so an unmet target never holds engineering completion open.

The rule governs how a contract is written, not a way to close around one. Moving a judged criterion out of an already-accepted spec's acceptance criteria is a contract change that needs an explicit owner ruling; it is never a silent demotion.

### Alignment assessment and quality observation

Where deterministic assertions cannot judge a promised outcome, declare the remaining alignment criteria and artifacts in the proposal. Alignment criteria are observable contract conditions that inspection can confirm, such as live output carrying the promised fields, references and structure; judging how good the output is belongs to assessment targets. Tests still prove every deterministically assessable AC condition. The implement lead first judges the retained output of the passing pre-review run against the spec and plan. After the final applicable passing run and last relevant fix, the execution-owning lead at peer review (Overlay R Off) or robustness (R On) refreshes that judgment; a waived rerun keeps the pre-review assessment with the waiver named among its limitations. Misalignment is a defect and blocks finishing. Quality observations are recorded separately and never block finishing or add a condition to it.

The plan's verification note under `### Verification Commands` owns one Assessment entry with criteria, assessor, native run reference and relevant source identity, exact retained artifacts, conclusion and limitations. Session handoffs and spec Outcomes reference it. Refresh it after a relevant fix or replacement output; an old assessment cannot qualify a new run. Retain artifacts in durable local evidence, preferably within the workspace archive, or name their external retention location. Judgment never becomes a verification fact or turns a red witness green. Reviewers inspect criteria and cited evidence within their role; they do not author the lead's assessment. Source review may precede final execution without inventing a pass. There is no independent assessment-only review obligation, but the entry is authored plan content and can invalidate source-bound evidence. Record it before any required qualifying final rereview, or validate and refresh affected dispositions and review evidence after recording it. Native freshness, originating inspection and review-allowance requirements remain unchanged.

### Structure and classification

Keep the architecture-based ownership layout:

| Area | Primary responsibility |
| --- | --- |
| `tests/kernel/` | Deterministic policy, state interpretation, contract decisions, and core invariants |
| `tests/runtime/` | Application operations, CLI behavior, persistence, verification, installation and lifecycle boundaries |
| `tests/gate/` | Prompt construction, review parsing, runner contracts, monitoring and provider adapters |
| `tests/driver/` | Supervised execution, authorization, readiness, session behavior and provider-session doubles |
| `tests/guardrails/` | Repository and packaged-hook contracts, instruction integrity and development tooling |
| `tests/live/` | Existing externally executed and local workflow tests; directory membership is not the permission authority |
| `tests/fixtures/` and support modules | Representative input corpora and reusable test setup with explicit mutation ownership |

Within an area, separate files by observable contract and infrastructure when that makes selection and setup cheaper. Do not impose empty unit, integration, acceptance and e2e directories on every feature, and do not relocate the whole suite.

Keep these independent:

- **Purpose:** behavior, integration, acceptance, installation or toolchain, or a complete user journey. `acceptance` means an AC witness; ordinary acceptance tests also meet the fast-feedback budget.
- **Effects:** isolated local resources versus real providers and services.
- **Cost:** collection and import, setup, test call, teardown, and total invocation.

The registered marker vocabulary adds `e2e`, `slow` and `toolchain` to the existing `live` and `acceptance` concepts. Milestone markers may remain for historical discovery, but must not decide execution permission or be copied into every new feature. Retire obsolete markers only with their reference migration.

- `e2e`: a complete user workflow through the real application boundary, including local installed-CLI journeys with controlled providers.
- `live`: real external dependencies, including paid providers. A live adapter probe need not be e2e; a live workflow has both markers.
- `toolchain`: build, install and hook infrastructure execution. A simple test of a command builder is not toolchain merely because its output describes a build.
- `slow`: a measured cost classification with a reason and review point; never a way to hide a newly introduced regression.
- `acceptance`: orthogonal AC coverage. It grants no execution permission.

A single local subprocess checking parsing is not automatically e2e. A complete feature lifecycle through the CLI is. Classify by what executes, including helpers, not by filename, mock count, directory or acceptance label.

An AC can require both fast acceptance and e2e or live evidence. Existing required journeys remain required even when their execution is scheduled separately. The native acceptance verification scope and the historical `acceptance` marker are not automatically identical to the fast acceptance test class. Reconcile commands, required scopes and `Verified-by:` before changing any proof route.

### Runner contract

These semantics are enforced by the root pytest integration and the formal proof entry.

| Band | Eligibility predicate | Permission |
| --- | --- | --- |
| `fast` (default) | not slow, toolchain, e2e, or live | Focused ordinary work |
| `routine` | not toolchain, e2e, or live; includes slow | Focused relevant work |
| `toolchain` | toolchain; excludes both e2e and live | Explicit infrastructure selection within task authority |
| `e2e` | e2e and not live; includes any slow/toolchain members | `--allow-e2e` plus human authority |
| `live` | live, with any other classification | `--allow-live`; also `--allow-e2e` for e2e members |

The implementation owns these predicates once. `-m` and `-k` refine a band; they cannot broaden it or grant permission. Plain pytest excludes e2e and live. An exact band-ineligible node produces a nonzero zero-selection result. E2e and live execution also rejects missing direct permission or non-exact targets before fixtures. An ordinary mixed-file selection may exclude ineligible cases, but must report that fact; zero selected tests is never a pass.

Invocation forms:

```bash
.venv/bin/python -m pytest --test-band=fast <exact-file.py-or-node-id>
.venv/bin/python -m pytest --test-band=routine <exact-file.py-or-node-id>
.venv/bin/python -m pytest --test-band=toolchain <exact-file.py-or-node-id>
.venv/bin/python -m pytest --test-band=e2e --allow-e2e <exact-file.py-or-node-id>
.venv/bin/python -m pytest --test-band=live --allow-live --allow-e2e <exact-file.py-or-node-id>
```

Permission flags must come from the current caller's invocation, not inherited environment or pytest configuration. E2e and live execution requires explicit Python files or nodes, not a root or directory selection. Intentionally disabling the project plugin is unsupported; these controls protect cooperative repository execution, not arbitrary hostile Python code.

Formal pytest proof uses the checked launcher with exact existing files or nodes, for a directly relevant, inspected target:

```bash
.venv/bin/python -m tests.proof_runner <exact-file.py-or-node-id>
```

The launcher enables strict mode and requires positive completed proof as well as a zero pytest exit. It requires every requested witness to complete and pass, and it refuses inherited permission flags and configuration overrides that could reshape the witness set. The direct-pytest `--strict-proof` flag alone is not the formal entry. Omitted requested witnesses, skips, xfails, collection errors and incomplete execution cannot satisfy proof. Ordinary exploratory runs may report legitimate skips without claiming the skipped property was proved. An ad hoc invocation does not replace required native `heddle verify` facts.

### Formal verification and evidence

Heddle verification scopes and pytest bands are different concepts. Scopes name workflow obligations (`m<N>`, feature, smoke, acceptance, live); bands select eligible tests. A local e2e acceptance witness can therefore require the e2e band while remaining part of an acceptance obligation. Do not rename runtime scopes merely to match pytest terminology.

Configure exact commands through `heddle commands set` and milestone operations; never edit `state.yaml` directly. Preview an unfamiliar recorded command with `heddle verify --scope <scope> --dry-run` where available and inspect any nested launches. Required execution and provenance are recorded by `heddle verify`. An ad hoc focused pytest pass does not replace a broader required fact. `heddle verify --stale` runs the same stored commands readiness would route one scope at a time, for the actionable stale scopes it leads with, and never `live`; it adds no execution authority, so inspect each selected command as you would its single-scope action. Its `--dry-run` lists every command it would run.

Before changing band defaults, map every required witness to a command that still executes it. Exact target lists and strict proof checks prevent default exclusions from silently converting incomplete acceptance into a green exit. The reviewer must still establish selection adequacy: a runner cannot infer a missing AC from an incorrectly authored target list.

Record in the existing plan or session verification note:

| Field | Contents |
| --- | --- |
| Obligation | Changed behavior, AC, and relevant consumer |
| Command | Exact selection, band, permissions, and nested scope |
| Cost | Expected setup/time/resources, or explicitly unknown |
| Outcome | Selected/executed/passed/failed/skipped counts and actual exit |
| Applicability | Relevant source and environment, linked native fact where required |
| Assessment | When declared: criteria, assessor, native run/source reference, exact retained artifacts, alignment conclusion, limitations and separate quality observations; one entry in the plan referenced by session/spec summaries |
| Unrun | Required pending proof separately from optional unrequested regression |

Reuse evidence only while Heddle's relevant-content and command identity rules hold. A new Git commit alone does not invalidate unchanged relevant content; an informal assertion of equivalence does not override stale native provenance. Retain failed and interrupted evidence as such. Do not create another receipt authority or persistent result cache for this program.

### Long-term maintenance

The original activation census proves lossless classification at its recorded revision; it is not a permanent suite-size contract. Preserve historical inventory and results while evolving current collection checks to require complete band coverage and correct classification of the current suite. Approved deletions need contract dispositions and current-witness replacements where the invariant survives. The explicit reviewed preview/write command maintains the current inventory without dropping exact added and removed node accounting.

Regenerate the reviewed inventory after an intentional test-corpus change with:

```bash
.venv/bin/python -m tests.guardrails.test_pytest_inventory --write
```

The author changing a contract also updates its selection-map row and test classification. Reviewers check direct consumers, hidden setup, independent assertions and missing proof. Wave handoffs name the contributor responsible for any outstanding regression or quarantine; do not invent an unassigned standing team or automatic background job.

Measure representative selected invocations with a collection, setup, call and teardown breakdown, worker count, environment, and fixture and build counts. Compare the same selection and relevant inputs before and after an optimization. Report per-node slowest cases and end-to-end latency. Choose design budgets from the required feedback loop, then use representative measurements to qualify compliance, exceptions and improvements. Do not normalize an already slow baseline into the desired budget. Automated hard enforcement needs an explicit contract and a stable measurement environment; until then, overruns require design attention and a visible disposition. Changing the selection is not evidence that unchanged work became faster.

For a flaky test, retain the original failure and record its owner, affected contract, reproduction command, issue or reason, and review date. Quarantine needs an explicit disposition and substitute proof for any required obligation; it does not turn a required test green. Skips and xfails follow the same ownership discipline.

Share immutable wheel artifacts where measurement supports it; isolate mutable installations and workspaces. Parallelize only after isolation is proved. Test bounded worker counts rather than assuming `-n auto` is optimal; xdist session fixtures execute once per worker, and process-global state still needs care. Keep ordering-sensitive or resource-conflicting cases serial with a named reason.

Review mapping misses, quarantine age, duplicate proof launches, setup cost and slowest cases during changes to the affected area and at explicitly scheduled maintenance work. No automatic nightly broad suite, live-provider schedule, affected-test selector, cross-run evidence cache or new reporting service is introduced. Any future automation needs measured benefit and defined authority.

### Current capabilities

`tests/pytest_policy.py`, loaded through root `tests/conftest.py`, owns execution bands and strict-proof checks. Plain pytest selects the fast band. E2E and live nodes refuse before fixtures unless their exact direct permissions are present. The root conftest also drops inherited git location variables (`GIT_DIR` and its relatives) before collection, so fixture hosts never write into the checkout when git itself starts pytest, for example from a hook or `git bisect run` inside a linked worktree.

| Capability | Current status |
| --- | --- |
| Focused test selection | Maintained strategy and bounded, manually maintained selection map. |
| Execution bands and strict proof | Active at the repository root through `tests/pytest_policy.py` and `tests/proof_runner.py`. |
| Packaged testing guidance | Briefings and review prompts carry selection, budget and execution-authority rules; local content checks do not prove provider behavior quality. |
| Feedback and suite budgets | The [three clocks](#three-clocks) apply as design requirements; existing tests and the complete suite are not qualified against them, parallel workers are not set up, and nothing enforces the ceilings automatically. |
| Contract checks, change list at close, counterexample review | Adopted as policy. The scaffold stage writes tests before implementation and the commit guard covers deleted and renamed tests. The packaged briefings and review prompts do not yet carry the separate author, the change list or the failing-test finding. |
| Invariants on generated sequences, fake conformance, mutation, repeated runs | Not built; see [Adoption](#adoption) for the triggers. |
| Host testing strategy | Required for every host, and created and ratified by hand during integration. `heddle init` does not project this document or the map, and no command checks that a host's strategy exists or is ratified. |
| Shared-helper hardening and parallel workers | No suite-wide isolation or qualified parallel-worker guarantee. Inspect the selected helpers. |

Update capability claims when implementation and supporting evidence change. The configured health command is an exact strict-proof selection; its presence does not grant broader, e2e or live execution.

## Editing

The philosophy, principles, Inviolables and budget ceilings are the owner's preferences. Agents change them only at the owner's direction. The owner ratifies the strategy after reviewing it, and the frontmatter records that with `status: ratified` and the date. The reference sections change together with the implementation or procedure they describe.

When you write or change a principle, follow the authoring rules in the [engineering principles](engineering-principles.md#editing): keep it short and general, give the condition and the reason, state it once, and keep "never" and "always" for the Inviolables. A principle earns its place only if it could realistically lose.

This strategy applies these engineering principles: "Pure core, effects at the edges", "One owner per authority", "Structural beats policed", "Delete before adding", "Core first; scope is earned", and "Never misrepresent". It also draws on an independent first-principles design review of verification for agent-written software.

Implementation references: [pytest marker/options support](https://docs.pytest.org/en/stable/example/markers.html), [pytest invocation and durations](https://docs.pytest.org/en/stable/how-to/usage.html), [pytest-socket](https://github.com/miketheman/pytest-socket), and [xdist fixture/process behavior](https://pytest-xdist.readthedocs.io/en/stable/how-to.html). Recheck tool compatibility against installed versions when the owning wave starts.
