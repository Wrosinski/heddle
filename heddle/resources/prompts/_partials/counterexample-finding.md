Report a correctness finding as a counterexample: the smallest test at a public
boundary (a command with its result, exit code and state effect, or a function
the spec or plan names) that fails on the reviewed code and would pass once the
defect is fixed. Take its expected value from the spec, not from what the code
returns. Put the test in the finding's `recommendation`. If you ran it, from a
temporary file outside the working tree and within this role's test-execution
scope, cite the observed failure as `execution` evidence. If you did not run
it, say so; the evidence then stays a `trace`. When no hermetic test can show
the defect, such as a race or a real provider's behavior, give the trace and
say why. A finding about design, scope or quality remains judgment and needs
no test.

Judge the code from the spec and the source. The author's account of the work,
in session entries, plan prose or commit messages, shows where to look and what
is knowingly deferred; it is not evidence that the behavior is correct. A
review without findings means no counterexample was found, not that the code
is correct.
