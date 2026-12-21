# Review rounds

A review's first round runs because the confirmed policy selects the role.
Readiness offers a further round only for an unmet minimum, a continuation the
owner authorized or a retained inspection duty; every other round is the lead's
judgement. Under `convergence`, the default mode, no round count ends a review:
closure ends it, or a stop that asks the owner, no progress for every role and
no decrease for spec, plan and scaffolding reviews. A confirmed `upper-limit`
adds a round-limit stop; a round past it needs the owner's continuation and
allowance.

Always tell the user when a `model-fallback` notice reports Gemini quota
exhaustion or a pre-launch input limit. Name the affected milestone and
round where Opus replaced Neon, or say that sequential peer review skipped
Neon and required only Opus.
Report this even when the review succeeds. The next round follows the
confirmed schedule.

Open another verification round when the latest round's findings, or a change
since that round, need a reviewer to look again. Weigh what changed, the
severity of the findings it touches and whether rerun proof covers it. A
Critical or Important fix to reviewed content usually needs one. A material
change made for a Minor finding or an owner's REPORT ruling can need one too,
because an unreviewed fix can regress. A Minor finding left unchanged, a
formatting-only change or a change outside the review's subject does not.
Record the judgement where a later reader finds it: in the reasons of the
dispositions it concerns, or in the session log when no row exists.

The lead may end the review at the latest round, opening no further one, when
the findings that remain are of low importance. Minor findings never block
closure. Each open Critical or Important finding still closes through a
disposition with qualifying evidence and its reason, whether or not another
round runs. A retained inspection duty closes on a later report from a reviewer
that may inspect it; when your own inspection is enough, re-record the row
without the duty and say why in its reason.

Between review rounds across every review stage (milestone review, peer review,
behavior review, complexity review, robustness analysis, and scaffolding
review), do not run full test suites, live/e2e suites, or any test taking more
than a couple of seconds. Limit inter-round verification to fast, targeted
checks directly covering the fix (typically a couple of seconds or less), and
record intermediate-round dispositions with `evidence_kind: "inspection"`
(citing the changed files and noting the fast targeted run plus deferred suites
in the reason) rather than refreshing a slow stored `heddle verify` scope
between rounds. Run full suites and slow tests (`> a couple of seconds`) once
when completing the milestone or stage, after all review rounds for it have
converged. Run costly live suites (exceeding a couple of dollars) at most
twice per feature: once after finishing the whole implementation (`implement`
exit) and once again, if needed, after finishing all review stages just before
feature completion (waiving the post-review rerun via `witness-waiver` when
not needed) — never per milestone or between review rounds. If a workflow
boundary strictly blocks opening the next round without refreshing a stored
verification command, check whether a fast targeted command suffices or
confirm with the user before running any slow or live suite between rounds.
Report clearly what ran and passed, what was carried forward from an earlier
unchanged run, and what remains deferred until stage completion.

A round freezes its reviewers when it opens. A policy amendment moves an open
round that no reviewer has started onto the amended reviewers; confirming the
current policy again does the same for a round opened before an amendment. A
round with any recorded attempt keeps its reviewers, and the amendment applies
from the next round.

Under `heddle drive`, a session opens a round it judges necessary itself with
`heddle review round-open`, limited to purpose `verification` without a scope
change, and the driver runs it before the stage moves on. Other rounds and scope
changes come from native next actions or the owner.
