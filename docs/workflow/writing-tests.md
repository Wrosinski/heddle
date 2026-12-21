---
status: ratified
ratified: 2026-12-10
amended: 2026-12-21
---

# Writing tests

_Status: ratified._

This document says how to design, write and review one test. The [testing strategy](testing-strategy.md) governs it: the strategy says which kinds of checks exist, how fast they must be and who judges them, and this document says how to write one well. The examples come from Heddle, but the rules are meant for any repository.

Write few tests, and make each one count. A test earns its place when it covers a real risk or something we need to be sure about: the core behavior a criterion promises, or a failure that would be silent or hard to undo. A test that cannot fail for a real defect is not harmless. It proves nothing, and it still has to be run, read and repaired every time the code around it moves. Do not write it, and remove it when you find it.

## Three questions for every test

Answer these before writing a test and again after. A reviewer should be able to answer them from the test alone.

1. **Which defect?** Say in one sentence what a user or caller would see go wrong: a wrong result or exit code, lost or changed state, a refusal that does not happen. "The constant changed" and "the helper was not called" are not things a caller sees. If you cannot write the sentence, do not write the test.
2. **Where does the expected value come from?** From the contract: an example in the acceptance criterion, an invariant, or a value worked out by hand and written as a literal. Not from running the code, from the same rule written again in the test, or from a value the test supplied itself, such as a mock's return value or a fixture field read back.
3. **Which wrong implementation still passes?** Try the one that does nothing, returns a constant, accepts everything, refuses everything, or ignores the input the criterion says matters. If any of them passes, add the nearest case where the outcome must differ.

An earlier test copied the stage constant directly.

```python
assert PER_MILESTONE_GATE_STAGES == frozenset({"implement"})
```

The production line holds the same literal, so the test fails only when someone edits the constant, and that person edits both copies. The stronger test asserts what the constant decides: at `implement`, an unconverged review is reported for the milestone; at any other stage, it is reported for the feature. The [orient scope test](../../tests/runtime/test_sealed_review_boundaries.py) now checks those results. A literal copy is right only as a structural check of a public surface that is hard to undo, such as a wire vocabulary, an exit-code set or a stored format.

A strong test, `tests/kernel/test_sealed_review_boundaries.py::test_ac5_receipt_record_digest_is_canonical_and_content_sensitive`, asserts that a reordered record keeps its digest and a changed record does not. A constant digest fails one assertion and an order-dependent digest fails the other. The test computes no hash.

## From one criterion to its tests

1. **Core case.** Take the criterion's main example through the public boundary and assert every clause of the expected result with exact values: result, exit code, effect on state. `tests/runtime/test_commands_set.py::test_commands_set_records_one_exact_command` does this.
2. **The other side.** For each decision the criterion makes (accepted or refused, included or excluded, below or above a limit), add the nearest case with the opposite outcome.
3. **Named failures.** For each failure the contract names, assert the specific error and, where the command writes, that nothing was written.
4. **Stop.** A further case earns a place when the contract names it, when it is where two stated rules meet, when it reproduces a real defect, or when getting it wrong is silent or hard to undo: lost data, damaged stored state, success reported falsely.

These do not earn a place: every combination of parameters, a test per helper, a case that can only fail together with another, an input the contract does not name. If an unnamed input seems to matter, raise it as a gap in the spec. A test that settles it would extend the contract without the owner.

Steps 1 to 3 go through the public boundary. The public boundary is what a caller can reach and the contract promises: a command, its result, its exit code, its effect on state, and any function that the spec or the reviewed plan names. Further values and combinations go in a table against pure logic on plain data, where a row costs milliseconds.

## Writing before the implementation

At scaffold, the code does not exist yet, and the test author will not be the one to write it. That gives three things for free: there is no output to copy, so question 2 is answered as long as you work from the contract; there are no new internals to depend on; and every new test starts red.

Writing first does not solve four things.

- **Red does not show that the assertion can fail.** Before the feature exists, `assert False` is red too. If the command or function already exists, the test should fail at its assertion. If it does not, the test fails with an import or usage error, so answer question 3 by reading instead.
- **A refusal, an absence or "no change" passes against code that does nothing.** A missing command is also refused. Such a check may pass from the start, and it counts as a contract check only when the same test first shows the accepted case, as `tests/runtime/test_owns_append.py::test_append_refusals_are_atomic_after_operation_activation` does.
- **The author and the implementer can misread the spec the same way.** Use the ratified examples exactly. If a criterion gives no concrete expected result, raise it and do not invent one.
- **A guessed interface binds the implementer.** Use only names the spec or the reviewed plan promises: a command, a flag, a field, an error code, a declared function.

Work from these sources, in this order: the criterion and its ratified examples; invariants, named failures and non-goals; the public interface as the code and the plan declare it; existing fixtures and helpers. Do not work from implementation sketches or from what the current code returns.

An author test is written with the code in view, and it passes at once. Do not paste in what the code returned as the expected value. When you are unsure of the answer to question 3, briefly undo the behavior and watch the test fail.

When the implementer finds a criterion case that scaffold missed, the implementer writes the test. The close page lists it as a contract check written by the implementer, so the owner can see where independence was reduced.

## Keeping tests cheap

**To run.** Build an expensive immutable input once and share it, and keep it out of tests that do not use it. Mutable state belongs to a single test. Wait on events, not on sleeps. Use real time, locks or processes only when they are the property under test. A test leaves nothing behind and needs no other test to run first. Any multi-step or multi-scenario harness (especially live, integration, or slow end-to-end scripts) must expose explicit selection flags (such as `--scenarios` or `--steps`) so a single failing or pending scenario can run in isolation without repeating unchanged passing cases.

**To read.** Test one behavior per test, and name the test for its condition and outcome. Keep inputs and expected values visible in the test. A helper may build setup, but it does not compute the expected value or hide the assertion. Keep branches and calculations out of the test body: they are unchecked code that decides the result.

**To keep.** Ask whether a refactor that keeps behavior would break the test. If so, it asserts something the contract does not promise, such as message wording, an ordering or a private name. Shared helpers live in support modules, not in another test file.
