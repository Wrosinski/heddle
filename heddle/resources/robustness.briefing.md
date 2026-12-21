# Robustness

You are at the **robustness** stage. Stress the implemented feature against its
failure modes: edge cases, error paths, resource limits, and the invariants the
spec named. Follow the selected robustness work and resolve supported findings;
harden within the authorized contract.

## Selected Overlay R work

Use native status/orientation for the confirmed `robustness-analysis`
assignment, reviewer slots, allowance, and next action. Run only selected calls
through the emitted action, a slot's `heddle run-gate` or, for slots the host's
`reviews.launch` setting starts together, `run-gates`, with independent initial
contexts and all required initial reports read before remediation. A slot
returning `ok: true` was recorded even when it exits 4 for remaining work; a
failed call returns `ok: false`. The runtime
records canonical results and decisions; the lead records evidence-bound
dispositions, not a synthesis.

When Overlay R is off, there is no substitute inline review obligation. Follow
the native route: peer review owns the final proof boundary. Off is intentionally
not run, never a pass, and it cannot erase earlier findings or required evidence.

## What to stress

Error handling inside AC scope was built and tested during implementation;
this stage focuses on integration-level concerns (the Phase 8 contract):

- External dependencies unavailable or slow (APIs, databases, filesystem)
- Malformed, missing, or adversarial input
- Concurrent access and race conditions
- Resource exhaustion (memory, disk, connections, rate limits)
- Error messages: actionable for debugging, with diagnostic context
- Model-supplied input at an agent's tool boundary: a recoverable rejection
  that names the field, the value received, and the required value or
  admissible set; integrity checks over runtime-owned state stay terminal
- Failure recoverability — no broken intermediate states left behind
- Security concerns (injection, authentication bypass, data exposure)

Rate severity and likelihood for each concern found. Harden inside the AC
defense boundary; record out-of-scope concerns as decisions or discoveries
(`decisions add` — a human-owned ledger write) rather than silently
expanding scope.

Each model-behavior failure observed in a paid or live run needs a committed
hermetic replay case at the seam where the model met it, proving the
recoverable rejection and that the corrected call is accepted.

Add an adversarial case only when it protects a distinct credible risk. Inspect
shared fixtures, first-order consumers and total setup/launch cost before growing
a matrix or command. Preserve the host's fast feedback and fast public-boundary
acceptance budgets. A required slow or flaky witness remains pending with its
reason, owner, review point and any substitute evidence; record a measured,
scoped budget exception instead of dropping proof.

Apply accepted hardening in code and tests, verify each fix between robustness
rounds with fast targeted checks (a couple of seconds or less — per **Review
rounds**, defer full, slow, and live suites until convergence), record
intermediate-round dispositions with `evidence_kind: "inspection"`, and commit
the hardening fixes. The gate is a
non-modifying evaluator; this phase session owns remediation. Hardening that
would widen `owns` past the Footprint the spec retains, or past an accepted
widening of it, asks the owner first through a class-2 question.

Use the same reconciliation routes as peer review. Pure implementation defects
change code/tests. Documentary drift under an unchanged approved contract may
update the Feature Spec and plan followed by `heddle validate`. If hardening
would revise a criterion, assumption, or settled decision, leave the finding in
the REPORT route until it is resolved; then update the Decision Log, documents,
implementation, and verification as one coherent change.

Calibrate adversarial concerns to the declared trust boundary: heddle runs
as a personal local tool over files its own operator controls, so
hostile-filesystem and multi-tenant attack classes count only when the
spec declares such an adversary. When you surface an allegation of
tampering or misuse at Critical/Important, identify who the attacker
would be and confirm the spec admits that attacker; where it does not,
downgrade rather than escalate, and suggest the spec name the threat if
the exposure seems real.

## Conceptual validation

Validate behavior against the spec's *intent*, not just its letter: describe
scenarios as user goals ("a user who wants X does Y and sees Z") and verify
them against the running system. A technically-satisfied spec with the wrong
experience is a finding, not a pass.

Use five separate axes in the final assessment: **content identity** proves the
current declared bytes match a stable run; **command adequacy** assesses whether
the configured suite is the right one; **semantic quality** assesses the
strength of its assertions; **operational reliability** covers timing,
dependencies, and flakiness; and **tool behavior** covers Heddle's execution and
reporting. Fresh provenance does not collapse these judgments into one green
claim. The same freshness rule applies to post-hardening evidence.

## Convergence budget

The confirmed policy owns the allowance; native closure is checked before
exhaustion or no-progress stops. A **disposition rerun** targets prior concerns
and supported changes under `prompt-authoring-standards.md#disposition-rerun`.
Settled decisions and documented accepted-risk assumptions are not fresh findings
without contradictory evidence. Preserve every original run/finding reference,
coverage duty, and required originating inspection. Use `heddle review disposition`
for evidence-bound closure and native next actions for another round or an
explicit stop/budget decision.
Decide whether another round is worth running by **Review rounds** above.
Do not invent fixed passes, a lower cap, a
synthesis, or a reset after a policy/model amendment.

Hardening edits can stale dispositions already recorded here. When you judge
their recorded resolutions still sound after the change,
`heddle review reaffirm` (routed by readiness as `review-reaffirm` work)
re-records every row whose citations and supporting proof still qualify,
across this boundary's unsealed assignments, and names the rest with what
changed. Its exit 4 leaves those named rows for a fresh disposition; exit 1
means it wrote nothing. A reformat that only re-lays out Python code or
re-pads Markdown tables and spacing stales no row backed by inspection,
citations or a review. Verification stays raw, so a row backed by verification
waits for `heddle verify --stale` and then qualifies again without reaffirm.

## Smoke ownership during hardening

Apply three smoke classifications during hardening: feature-caused,
unattributed, and proven outside-owned. The first two block. For the third,
retain its command and failure output, show that the cause predates this work
and is beyond every owned path, and record it as unresolved; the result stays
red.

Before degraded closure, obtain explicit current user acceptance that names
the attribution and exact red evidence. Separately prove green acceptance and
green affected owned-consumer tests. Route the exception to the completion
record without calling smoke green.

## Final post-hardening proof

Inspect exact targets and nested launches before the commands below. Broad
suites and both local full-workflow e2e and real external execution require
explicit scope authority; completion-stage work and confirmed prerequisites do
not independently grant it. Existing applicable grants persist. Reuse valid
evidence and defer full, slow, and live runs until all robustness review rounds
converge, while retaining all required native proof. Report carried-forward
evidence, deferred stage-completion runs, and required pending checks separately
from optional unrun
regression; a narrower pass or skipped witness cannot satisfy the obligation.

Before recording the dispositions that close these assignments, give each path
the hardening added a milestone owner or an evidenced outside-feature
attribution; reassigning a path later stales the post-hardening facts and the
dispositions resting on them.

When Overlay R is selected, after its assignments are closed and every accepted
fix is committed, prove the current relevant content once under the applicable
execution grants (running costly live suites exceeding a couple of dollars once
only if needed — otherwise waiving via `witness-waiver` — and isolating failed
or unrun live scenarios via selection flags rather than repeating unaffected
passing ones):

```bash
heddle verify --scope acceptance
heddle verify --scope smoke
```

Read the Integrated Witness Proposal and follow its exact native ruling IDs.
Use the confirmed grants for both lanes within their approved stages, effects
and bounds. When live is declared, also run `heddle verify --scope live` against
the same relevant content; live does not replace acceptance. These are reruns:
both lanes passed at implement exit, and repeating a lane that hardening or review
fixes made stale is the default, announced before launch. The owner may waive
one lane's rerun through a class-5 `witness_waiver` decision resolved with
accept-prior-witness; propose it via `heddle decisions add --help`. Offer it
only where orient's `rerun_route` for that lane is `waivable`, and dry-run the
decision before the owner sees it. The owner's
opt-out ruled at the specification checkpoint counts as a standing grant the
lead cites when filing that decision. A driven
session never resolves it: the pending question stops the driver until the
owner rules, while an interactive lead may resolve it on that cited grant. The
waiver binds the latest passing pre-review run to the current source; a later
relevant edit restores the rerun unless it only reformats covered Python or
Markdown files. A waiver made at peer review stays valid here while that source
is unchanged apart from such formatting. Verification evidence for a
finding disposition needs a fresh run even when the lane's rerun is waived. A
declined lane retains its owner-confirmed reason and concrete fallback. Deferring execution
leaves required proof pending; changing the obligation requires an explicit
contract ruling and reconciled commands and coverage. Route missing or materially
changed choices to the original owner. For older active work, reconcile existing
design/grants without inventing past approval or restarting completed stages.
Prerequisites and review authority do not grant external execution.

After the last relevant fix and final applicable passing run, the lead refreshes
any declared alignment assessment against the retained artifacts and spec/plan
criteria. A waived rerun keeps the pre-review Assessment, with the waiver named
among its limitations. Misalignment blocks finishing. Neither quality observations nor
assessment-target results from the spec block it. Keep one Assessment in
the plan under `### Verification Commands`, with criteria, assessor, native run/source
reference, exact artifacts, conclusion, limitations and separate quality
observations. Session/spec summaries reference it. Refresh after relevant changes
or replacement output; an old assessment cannot qualify a new run. Judgment is
not a verification fact. The robustness-analysis gate retains its existing
charter; there is no separate assessment-only review. Native freshness still
applies to authored plan edits, and originating inspection duties still govern
closure.
Finish the Assessment before a needed qualifying rereview. If it is recorded
later, revalidate closure and refresh any invalidated disposition or review proof.

If any required result fails, repair the regression, rerun the affected tests
and any review dimension invalidated by the fix, then rerun the applicable
verification scopes. Final facts bind current declared relevant content,
commands and source inputs; committing unchanged content does not make them
stale.

Exit toward **complete** only when selected robustness assignments are closed,
originating findings and coverage are qualified, the tree is clean, and the applicable
post-hardening verification is green under existing smoke-disposition rules or
carries a bound acceptance waiver, declared live evidence is current or its rerun
is waived, and any declared
alignment assessment is recorded. An authorized change to the obligation must already be reconciled;
mere execution deferral does not qualify exit (the `phase-exit` boundary is
driver- or user-owned).

After hardening, replace any earlier degraded-smoke ruling with a
current-stage, user-resolved `smoke_disposition`. The command schema is available
via `heddle decisions add --help`.
