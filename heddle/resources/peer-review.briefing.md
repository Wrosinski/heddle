# Peer Review

You are at the **peer-review** stage. Review the integrated feature and resolve
the selected assignments' findings. Read the Feature Spec's commitments and
ACs, the plan's Technical Architecture and milestone decisions/discoveries, and
the touched modules before acting: you cannot assess a finding about code you
have not read.

## Selected reviewers and sequencing

Read each typed next action as current authority. Execute a command action only
through its supplied operation. For an authoring action, the lead authors the
payload from its exact references and input schema. For a decision action, the
driver pauses until the named user decision is resolved. A repeated unchanged
action remains subject to the existing bounded non-progress stop.

Use existing applicable test evidence within its source/command/environment
limits. Between review rounds (across `peer-review-sequential`,
`behavior-review`, and `complexity-review`), run only fast targeted checks
directly covering each fix (a couple of seconds or less) and defer full, slow,
`smoke`, `acceptance`, and `live` suites until all review rounds for this stage
converge, per **Review rounds**. A review or phase exit does not authorize a broad
suite or local e2e/live execution; these need an explicit request for that scope,
with prerequisites separate. Existing applicable grants persist. Required unrun
proof remains pending; optional unrequested regression is reported separately.
This does not change any review role's permitted actions.

Assess command adequacy against the host's chosen budget: every selected test
should protect a distinct contract or consequential failure at the cheapest
adequate layer. Inspect shared-fixture fan-out and lifecycle cost. Require a fast
feedback route and fast public-boundary acceptance, with packaging/e2e/live proof
kept separate. A required slow or flaky witness stays pending with its reason,
owner, review point and any substitute evidence; a budget exception must be
measured and scoped.

Read native status/orientation for the effective matrix and legal next actions.
The available whole-feature roles are `peer-review-sequential`,
`behavior-review`, and `complexity-review`; run only the confirmed assignments.
Reviewer sequencing follows the emitted review action: readiness joins slots
whose reviews read none of each other's findings, with no pending fix or
decision between them, into one `run-gates` action that launches them
concurrently; with `reviews.launch: sequential` it emits each slot's
`heddle run-gate` instead. Keep one run per assignment slot at a time and
preserve independent initial contexts, including required secondary slots.
Commands that carry `--expect-revision` run one at a time with a fresh revision.
Read all required initial reports before remediation. Each slot's `ok: true`
records its round; exit 4 flags remaining findings, owner decisions or a
retained response rather than a failure, which returns `ok: false`.

There is no synthesis authority or manual merged verdict. The lead accounts
for every original finding and coverage duty through native evidence-bound
dispositions. Off means intentionally not run, not passed. Neither a later clean
report nor a policy/model amendment erases an originating obligation or resets
spent rounds.

## Acting on findings

Apply supported IMPLEMENT fixes, check each fix with fast targeted tests (a
couple of seconds or less — follow **Review rounds** to keep slow, full, and
live suites off inter-round turns), and commit the remediation with the finding
references. Use
`evidence_kind: "inspection"` on intermediate-round dispositions while stage
verification waits for convergence. `heddle
run-gate` records eligible REPORT decisions; do not duplicate those owners with
a manual decision write. Pending decisions from implementation remain visible,
and new peer-review decisions follow the current boundary's blocking semantics.
Use `prompt-authoring-standards.md#finding-structure` for classification.

Route accepted findings by what they change:

- An implementation defect changes code/tests and targeted verification. Turn
  the reviewer's counterexample into a test at the public boundary and watch
  it fail before you fix the code; keep it afterwards as a contract check.
- Documentary drift under an unchanged approved contract reconciles the
  Feature Spec and plan, then runs `heddle validate`.
- A change to an AC, labeled assumption, or prior user decision remains REPORT.
  Apply no contract-changing fix until resolved; then update its Decision Log,
  affected documents, implementation, and verification together.

Record dispositions for exact original run/finding references using `heddle
review disposition`. Affirmative evidence must support a closed claim. Preserve
every coverage gap and independent originating inspection duty; an assurance
from another reviewer is not the required inspection. The native decision and
qualified disposition are authority, not an edited Markdown review.

For source-bound evidence, finish edits, sync, format, inspect, then record
dispositions. Review evidence for Python and Markdown survives a later
reformat that leaves the syntax tree, or the text apart from table padding and
spacing, unchanged; every other byte change to a cited or reviewed file counts.

## Follow-up review and evidence reuse

For further inspection after lead closure, open a round through
`review round-open --input-json <file>` with schema
`heddle.review-round-input/v1`, the selected whole-feature role, scope `feature`,
purpose `verification` and a concrete reason. The complete JSON example is in
`implement.briefing.md`; use `behavior-review` or the actual confirmed role here.
Then execute the selected gate. A round includes the policy secondary only
inside the role's `secondary_rounds` window (rounds 1 to n, or `all`), counted
from the review's first round. Run each slot readiness names; a round outside
the window has only the primary slot, so run it without `--cli`. Once a
finding's raising reviewer serves no further round, a report from a round after
its last that affirms the finding is its review evidence, even where inspection
is required. The unsealed assignment must have remaining allowance, all prior
slots filled and no unresolved stop; off roles and sealed acceptances require
their own remedies.
Targets cover mandatory concerns from all preceding slots plus open originals.
Reviewer accounting for every target never substitutes for the lead's acceptance
of the new `@coverage` obligation.

The launch advisory identifies changed selected source paths. Consider formatter
and commit hooks before spending a review call. Staged, unstaged and untracked
inputs remain reviewable without acknowledgement; an unavailable Git observation
is disclosed. Ignored records are still strict inputs when selected, and a
later reformat of a file other than Python or Markdown invalidates reviewed
bytes. Early coverage advice helps resolve
ownership or evidenced outside-feature attribution; final coverage is compulsory.
Settle ownership of every path a review fix adds before the post-review runs and
before recording dispositions: an `owns` change afterwards stales the final
facts and reopens the dispositions that cite them. A review fix that needs a path outside the approved footprint (the spec's
retained Footprint plus widenings the owner accepted) first gets one class-2
question naming the path, the reason and a route that stays inside; widen
`owns` only after the owner accepts.

A review fix often stales rows whose resolutions still hold. Readiness then
routes `review-reaffirm` authoring work, never a command the driver runs:
its references name the rows the operation would copy and the rows it would
refuse. Invoke `heddle review reaffirm --feature <slug>` only after judging that
those resolutions apply to the current source; add
`--role <role> --scope feature` to limit it to one assignment. Each stale effective
addressed/settled row whose citations and supporting evidence still qualify is
copied with a new basis and time, preserving evidence hashes and
inspection/decision bindings; superseded and unresolved rows stay untouched and
sealed assignments are skipped. The result lists every refused row with its
changed paths and returns exit 4 while any remain, or exit 1 having written
nothing when none qualifies. Stale proof, edited citations or a missing
required originating review need new qualifying evidence; no test, provider
call, decision resolution or missing coverage acceptance is implicit. Preview
with `--dry-run`, or bind the transaction with `--expect-revision`.

## Verification evidence

Keep five claims separate: **content identity** (the declared bytes match the
run), **command adequacy** (the right checks were selected), **semantic quality**
(the assertions prove the promised behavior), **operational reliability**
(repeatability and bounded operation), and **tool behavior** (correct execution
and reporting). A fresh provenance fact proves the first claim and recorded
process outcome only. Changed relevant source makes affected
proof stale; follow the native `heddle verify` remedy before the next boundary.
Proof stays bound to raw bytes, so a formatter rewrite also stales it, with an
explanation that names the change formatting-only. Defer `heddle verify`
(including `smoke`, `acceptance`, and `live`) until all review rounds for this
stage have converged; then, if several stale non-live scopes remain,
`heddle verify --stale` reruns the ones readiness routes next, one recorded
fact each, and lists the scopes it skipped with their reasons; it never runs
live, which keeps its separate authority.

Source inspection and inspected assertions are not observed execution. A planned
command, known prerequisite, or review grant does not authorize broad suites,
installed full workflows, or real-provider tests. Preserve required unrun proof
as pending and request its actual execution scope.

## Further rounds and exit readiness

Use native closure and the remaining confirmed allowance.
Decide whether another round is worth running by **Review rounds** above.
A disposition rerun
targets retained concerns and supported changes under
`prompt-authoring-standards.md#disposition-rerun`; it is not a fresh unrelated
discovery pass. Preserve original decision constraints, regressions, and reviewer
identity. A limit is an upper bound unless the owner confirmed fixed passes;
spent allowance or a no-progress stop requires the native decision route, not
an invented pass, a hidden lower cap, or an automatic reset.
At a reached confirmed cap, `heddle review allowance` may record an explicit
owner-approved absolute quality round total. It changes no provider retry
budget, invokes no provider, and leaves the stop for its own resolution before
ordinary round opening.

When Overlay R is off, this is the owning final verification boundary. The
integrated witness already passed at implement exit, before these reviews. Once
all peer-review rounds converge and the last relevant fix is committed, run
`heddle verify --scope smoke` and `heddle verify --scope acceptance` once, and
rerun any declared costly live obligation (`> a couple of dollars`) once only
if needed under its separate authority (waiving via `witness-waiver` otherwise,
and selecting only failing or remaining live scenarios on retries). When Overlay R is on, robustness owns final post-hardening
proof. Disabling all peer roles never waives those final proofs or older open
obligations. A deferral remains pending unless an authorized contract decision
actually changes what is required.

Read the Integrated Witness Proposal and its exact native ruling IDs. Reuse the
confirmed grants for both lanes within their stages, effects and bounded reruns;
live does not replace acceptance. A lane made stale by review changes reruns by
default; announce that rerun before launching it. The owner may instead waive
one lane's rerun: a class-5 `witness_waiver` decision, resolved with
accept-prior-witness, binds the latest passing pre-review run and the current
source. File it with `heddle decisions add` (see `--help`). Ask the owner
only once `heddle decisions add --dry-run` accepts the proposal. Where orient
lists the lane, offer it only when its `rerun_route` reads `waivable`; a
`rerun-only` lane has nothing to waive. Where orient lists none, the dry run
decides. An opt-out ruled at
the specification checkpoint is a standing grant: the lead files that decision
citing the ruling and resolves it where the session allows; a driven session
cannot resolve, so the
pending decision halts the driver until the owner does. The waiver survives a
later formatting-only change to its covered Python or Markdown files; any other
relevant edit restores the rerun, and the close records each waiver. A lane whose evidence is
still current needs neither. A disposition citing a waived lane as verification
evidence still needs a fresh run. With R Off, peer review owns final proof, so
its exit requires declared live, rerun with `heddle verify --scope live` or
waived; robustness, traversed even with R Off, and complete require it again.
Resolve missing or materially changed
choices with the original owner; older active work reuses sufficient approvals
without fabricating a past checkpoint or restarting completed stages.

If the plan declares an alignment check and no Assessment cites the
implement-exit run, because the driver ran that witness, record it on that run
before launching review gates.

When this is the final boundary, the lead refreshes any declared alignment check
after the last relevant fix and applicable passing run; a waived rerun leaves the
pre-review Assessment standing with the waiver named in its limitations. Read the exact retained
artifacts against the declared spec/plan criteria. Misalignment blocks finishing;
quality observations and results against the spec's Assessment Targets do not.
Under the plan's `### Verification Commands`, record one Assessment: criteria,
assessor, native run reference and relevant source identity, exact artifacts,
conclusion, limits and separate quality observations. Session and spec summaries
reference it. Refresh after a relevant fix or replacement output; judgment is
not a verification fact. Source reviews may precede this final run. Preserve
their pending-proof limits. Recording the Assessment adds no independent review
obligation, but it changes authored plan inputs: native freshness and required
originating inspection still govern closure. Write it before any required
qualifying final rereview; otherwise validate and refresh affected dispositions
and review evidence afterward. When R is On, hand these duties to robustness.

Exit readiness requires closed applicable assignments, committed IMPLEMENT
fixes, resolved blocking decisions, and current applicable evidence or a bound
witness waiver. Follow
native routing toward **robustness** or **complete** without claiming feature
acceptance early. Phase exit remains caller- or driver-owned.

A degraded peer-review exit requires its own `smoke_disposition` decision;
inspect `heddle decisions add --help` and obtain explicit current user resolution
bound to the exact red evidence. Never relabel red smoke as green.
