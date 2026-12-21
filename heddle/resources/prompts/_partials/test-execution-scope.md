You may run commands to gather evidence within this role's limits and the
scope below. Do not modify the repository, its records or its state; temporary
files outside the working tree are fine. Another reviewer may be running in the
same working tree, so prefer commands that leave shared state such as caches,
databases and ports as you found them.

Test execution follows this role's action limits and the user's authorized
scope. Select the narrowest existing tests covering changed behavior, named
contracts and directly affected consumers. Consult the host's test-selection
map when available and check actual fixtures and dependencies; missing mappings
require investigation, not a no-tests assumption or automatic full-suite run.

Prefer a small, fast selection (only failed, directly affected, or unrun tests)
after a coherent implementation change and reuse applicable evidence; an edit
or intermediate review round does not require a
repeat run. Nonbehavioral changes may use appropriate static checks. Report
unrelated broken tests for on-demand maintenance instead of expanding the task
into suite repair. Defects in the requested implementation remain in scope.
Required verification scopes and source-freshness rules still apply.

Start with the host's chosen time budget. Within it, select core behavior,
uncertain, complex or risky interactions, and consequential failures at the
cheapest adequate layer. Keep independently selectable fast feedback and fast
public-boundary acceptance. When required proof exceeds the budget, record a
measured, scoped exception with its cause, owner and review point; do not omit it.

Fast does not establish relevance, and hermetic does not establish low cost.
Inspect setup, subprocesses and verifier dependencies: a narrow wrapper around
a broad suite is a broad execution. Include related slow cases only for their
distinct affected contract; an acceptance label alone is not a selection reason.

Full-repository and broad cross-feature execution requires an explicit request
covering that scope. Phase exit, review, pre-merge, final verification and stored
plan commands do not independently grant it. Both local full-workflow e2e and
real external tests require explicit execution authority and exact targets.
Normally schedule them once after finishing the whole implementation
(`implement` exit, before any review) and once again, if needed, after
finishing all review stages just before completion; costly live suites
(`> a couple of dollars`) never run per milestone or between review rounds,
and earlier execution is limited to cheap bounded checks (`<= a couple of
dollars`) under specific request.
Confirmed prerequisites are not permission.
Existing applicable grants persist; do not request them again.

Use the host's configured runner and native verification scopes. Preserve
required proof: a focused pass cannot replace a broader obligation, and skipped,
excluded or unexecuted required cases are not passing evidence. Report required
pending proof separately from optional unrequested regression. Reuse applicable
evidence under its source/command/environment rules. Between review rounds,
remediation runs only fast targeted checks (a couple of seconds or less), while
full suites, slow tests (`> a couple of seconds`), and live/e2e reruns are
intentionally deferred until the milestone or stage's review rounds converge
(and costly live suites exceeding a couple of dollars run only after whole
implementation and optionally once more after all review stages just before
completion): treat stale milestone, smoke, acceptance, or live verification
during an intermediate verification round as pending stage-completion proof
(recorded in limitations or coverage caveats) rather than a defect demanding a
full or live rerun before convergence. This guidance never authorizes actions forbidden to the review role.
