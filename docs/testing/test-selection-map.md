# Contract-to-test selection map

Status: bounded, manually maintained map of current representative witnesses.
This map is deliberately not exhaustive.

Use the [testing strategy](../workflow/testing-strategy.md) before execution.
Select the row matching the changed contract, then read test definitions,
fixtures, and direct consumers. A row is a discovery route, not a command to
run every listed file. During edit loops and between review rounds, run only
the failed, directly affected, or unrun fast nodes (a couple of seconds or
less); defer full suites and slower tests to a single pass once the milestone
or stage's review rounds converge, and run costly live suites (`> a couple of
dollars`) only once after finishing the whole implementation and once again, if
needed, after finishing all review stages just before completion. Historical
activation records are not executable selections or standing test
authorization. Inspect the current files and helpers before choosing nodes.

The one-minute wall-clock target covers the complete fast and toolchain bands together. Time required local end-to-end journeys separately. For recovery, unchanged inputs must reuse the installed publication without another provider call. The AC-22 cases in [lane capabilities](../../tests/gate/test_lane_capabilities.py) distinguish identity-only drift from incompatible bindings.

For a change spanning all four Antigravity gate-test modules, two local proof processes have been timed on a single physical core with two logical CPUs. Give each process a separate pytest base temp directory and cache directory. Keep the audit and preparation files together in one process, and the runner and classification files together in the other. All 208 cases passed in each of three paired comparisons. The median wall times including startup were 3.89s with one process and 3.54s with two. A change to one boundary still selects its own cases. Keep directed live observations from one admission in the same process so they share the provider call.

| Changed contract | Start with | Inspect direct consumers / cost boundary |
| --- | --- | --- |
| Project configuration and layout | [kernel config](../../tests/kernel/test_project_config.py), [kernel boundaries](../../tests/kernel/test_boundaries.py) | Runtime config validation and installed discovery; acceptance labels do not establish relevance |
| Runtime-to-gate import boundaries | [canonical runtime boundary](../../tests/runtime/test_boundaries.py), [normal-selection binding](../../tests/runtime/test_schemas.py) | Select the canonical boundary node whenever a change alters imports from `heddle.runtime` to gate, IO, driver, or third-party modules. The repository's normal and autopilot verification commands include this node; update the shared edge policy in `policy_helpers.py` only with the owning contract change. |
| State/model decisions and completion | [current policy/state](../../tests/kernel/test_tiering_policy.py), [completion boundary](../../tests/runtime/test_tiering_completion.py), [completion repairs](../../tests/runtime/test_completion_repairs.py) | For milestone versus feature review scope, select `test_orient_reports_unconverged_reviews_at_the_declared_scope` in the [review boundary cases](../../tests/runtime/test_sealed_review_boundaries.py). Select retained-report roles and ordering, terminal read parity, pending/conflict routing, cleanup-candidate versus archive-revalidation failure, legacy omission, and workspace-aware review-record repair as applicable. The [installed repair journey](../../tests/runtime/test_completion_repairs_installed.py) and other installed journeys are opt-in e2e. |
| Review policy and registry | [gate policy](../../tests/gate/test_gate_execution_transport.py), [current role codecs](../../tests/gate/test_tiering_roles.py) | Runtime policy resolution and controlled adapters; pure policy checks launch no provider |
| Proof continuity | [declarations](../../tests/runtime/test_proof_declarations.py), [early coverage](../../tests/runtime/test_coverage_observation.py), [ownership append](../../tests/runtime/test_owns_append.py), [verification rounds](../../tests/runtime/test_verification_rounds.py), [reaffirmation](../../tests/runtime/test_disposition_reaffirm.py), [source advice](../../tests/gate/test_review_source_advisory.py) | Fast synthetic component boundaries for exact proof declarations, coverage observation, ownership append, target-complete verification rounds, evidence-preserving reaffirmation and selected-source advice. Close-suite reporting cases live in `test_workflow_completion_visibility.py`; help/guidance cases in `test_briefing_corpus.py`. Preserve byte freshness, originating coverage/inspection, stopped/capped/sealed review and attribution-integrity survivors. The [single installed journey](../../tests/runtime/test_proof_continuity_installed.py) is acceptance + e2e + toolchain, not fast and not live. It uses a candidate wheel, native workflow and controlled external transport; exact execution authority is separate from this discovery map. |
| Confirmed feature policy and qualified review closure | [pure policy and state](../../tests/kernel/test_tiering_policy.py), [qualified closure](../../tests/kernel/test_review_closure.py) | Hermetic contracts/kernel tests: closed wire vocabulary, recommended model/effort tuples, override preservation, round/call arithmetic, inactive reviewer selections on Off roles, originating obligations and evidence-based stops. Check the execution matrix in `tests/gate/test_tiering_roles.py`, the Off-role refusal and slot-refusal nodes in `tests/runtime/test_tiering_dispositions.py`, and the secondary-window slot table in `tests/kernel/test_secondary_rounds.py` when reviewer defaults or windows change; `tests/runtime/test_secondary_rounds.py` is the fast acceptance for windows, pre-change history and amendment refusal. Inspect prior-format state/model and review-accounting consumers. Runtime admission and installed journeys are separate downstream proof. |
| Confirmed intake, current role execution and native dispositions | [intake/admission](../../tests/runtime/test_tiering_intake.py), [versioned role codecs](../../tests/gate/test_tiering_roles.py), [native review integration](../../tests/runtime/test_tiering_dispositions.py) | In-process temporary hosts with real recording, policy-selected adapters and provider transport doubles. Covers create-only recovery, owner/CAS checks, exact original refs, rounds, capabilities and read-only driver projections. Include the exact Low/High milestone node in `tests/runtime/test_document_altitude.py` and relevant historical milestone nodes. Structural imports/write seams are in `tests/runtime/test_boundaries.py` and `test_policy_locks.py`. Installed journeys and real-provider prompt qualification remain separately authorized proof. |
| CLI routing and envelopes | [dispatch](../../tests/runtime/test_dispatch.py), [contracts](../../tests/runtime/test_contracts.py), [schemas](../../tests/runtime/test_schemas.py), [pending-intake CLI rendering](../../tests/runtime/test_action_contracts.py) | Direct application operations, driver callers, cold subprocess imports. The two pending-intake admission scenarios cover text/JSON parity, confirmed and unconfirmed intakes, multiple-intake selection, explicit selection, next actions, diagnostics and read-only behavior; they also check absent-intake and admitted-feature rendering. |
| Readiness assessment and typed action routing | [typed action scenarios](../../tests/runtime/test_action_contracts.py), [evidence explanations](../../tests/runtime/test_evidence_explanations.py), [action-routing acceptance](../../tests/runtime/test_action_routing_acceptance.py) | Select the exact assessment, wire, driver, freshness, or explanation node first. Controlled provider doubles remain hermetic; the installed lifecycle and the declared one-node controlled-provider E2E witness retain their separate execution authority. |
| Review launch sets and `run-gates` | [launch-set resolver](../../tests/runtime/test_review_launch.py), [slot-keyed batch](../../tests/runtime/test_concurrent_reviews.py), [pair survivors](../../tests/runtime/test_distinct_gate_concurrency.py) | The resolver and readiness projection read only state and config; batch tests use synthetic hosts, real recording and fork-inherited engine doubles keyed by role and slot, with no provider. Add `tests/driver/test_gate_verdict_fold.py` when result payloads or exit codes change and `tests/runtime/test_secondary_rounds.py` (pinned to `sequential`) for slot windows. The [installed concurrent journey](../../tests/runtime/test_concurrent_reviews_installed.py) and the partial-publication node in `test_completion_installed.py` are explicit e2e with separate execution authority. |
| Truthful phase and milestone transitions | [focused acceptance](../../tests/runtime/test_truthful_transitions.py), [installed journeys](../../tests/runtime/test_truthful_transitions_installed.py) | Select focused cases for Off-robustness qualification, human exit guidance with the driver still awaiting authorization, retained duties, preview/apply/no-op attribution, unrelated command preview compatibility, post-write readback races and complete-stage driver handoff. Stale-proof refusal covers both pending and already-granted boundary authorization. Add affected readiness, revision, receipt, help and import-boundary survivors. The two installed candidate-wheel journeys are explicit E2E and retain separate exact execution authority. |
| Native verification-command removal | [command removal](../../tests/runtime/test_commands_unset.py), [command setting](../../tests/runtime/test_commands_set.py), the `commands unset` cases in `test_contracts.py` | Real current-state CLI/typed writes, dry-run, exact selected-key delta, absent/blank behavior, stale/concurrent CAS, historical/accepted refusal, retained logs and mandatory acceptance/smoke after removal. Terminal fixtures run only their tiny local assertion commands, not a full workflow/provider. Older-format fixtures are read/refusal witnesses, not permission to execute archived workflows. |
| Content identity and readiness | [kernel identity](../../tests/kernel/test_content_identity.py), [current completion](../../tests/runtime/test_tiering_completion.py), [review freshness](../../tests/runtime/test_review_freshness.py) | [runtime identity](../../tests/runtime/test_content_identity.py) mixes local assertions with installed execution; inspect exact nodes |
| Review equivalence and change impact | [identity rules](../../tests/kernel/test_review_equivalence.py), [review-evidence currency](../../tests/runtime/test_review_equivalence_currency.py), [upgrade](../../tests/runtime/test_equivalence_upgrade.py), [reviewed-test subject](../../tests/runtime/test_reviewed_test_subject.py), [baseline re-point](../../tests/runtime/test_feature_baseline.py), [batch refresh](../../tests/runtime/test_verify_stale.py) | Fast band. The Python rule test runs the pinned `ruff format` once as a subprocess and fails, never skips, without it; Markdown pairs are Prettier-shaped fixtures. Closure consumers (status, orient, sync, phase exit, milestone advance and the driver) read the runtime's per-basis currency: inspect `tests/kernel/test_review_closure.py`, `tests/runtime/test_evidence_explanations.py`, `tests/runtime/test_disposition_reaffirm.py`, `tests/driver/test_change_impact_routing.py` and `tests/driver/test_verify_attempt_cap.py`. The upgrade cases replay a host recorded by the pre-change build and checked by sha256; nothing regenerates it, and the edge workspaces stay on source evidence v1. The replay carries the recorded robustness prompt inputs as a host override (`tests/fixtures/workspaces/change-impact-upgrade-prompts/`), because a reviewer basis includes its gate instructions; packaged gate-prompt edits therefore leave these pins alone. Verification freshness stays raw, so its survivor pins remain in the verification rows. The installed change-impact journey in `test_proof_continuity_installed.py` is acceptance + e2e + toolchain and needs its own grant. |
| Verification command execution and evidence | [shell semantics](../../tests/runtime/test_verify_shell_semantics.py), [kernel evidence](../../tests/kernel/test_verification_provenance.py), [runtime evidence](../../tests/runtime/test_verification_provenance.py) | Acceptance, readiness and completion consumers; inspect source-evidence manifest publication and binding, nested subprocess scope, and skipped proof |
| Attribution of merged outside-feature changes | [native attribution](../../tests/runtime/test_source_attribution.py), [command contract](../../tests/runtime/test_contracts.py) | Exact source and evidence binding, atomic append-only mutation, stale rejection, ownership precedence and unchanged verification requirements; use synthetic Git histories. No full lifecycle or provider run is implied. |
| Prompt partials and effective prompt identity | [partials](../../tests/gate/test_prompt_partials.py), [prompt corpus](../../tests/gate/test_prompt_corpus.py), [generation trigger](../../tests/gate/test_prompt_generation_trigger.py), [shared review partials](../../tests/gate/test_verification_hygiene_rules.py), [convention markers](../../tests/gate/test_scope_discipline_rules.py) | [runtime integrity](../../tests/runtime/test_gate_prompt_integrity.py), installed packaged floor; preserve flat expansion and resource identity |
| Structured review parsing/results | [extraction](../../tests/gate/test_extraction.py), [current role codecs](../../tests/gate/test_tiering_roles.py), [native review integration](../../tests/runtime/test_tiering_dispositions.py), [coverage disposition admission](../../tests/runtime/test_review_coverage.py) | Runtime and driver structured-review consumers; controlled provider transports are hermetic. Coverage checks preserve native assignment origins, frozen captures, required independent inspection and source freshness without a provider retry. |
| Free-form decision recommendations | [recommendation contracts](../../tests/gate/test_review_recommendations.py), [current role codecs](../../tests/gate/test_tiering_roles.py), [runtime recommendation recording](../../tests/runtime/test_review_recommendations.py) | Current v3 content accepts recommendation prose. Controlled adapters exercise publication, decision ownership and exact replay without a real provider or full workflow. |
| Completed imperfect review retention and lead interpretation | [retained-response integration](../../tests/runtime/test_review_retention.py) | All eight current roles; both real adapters with controlled transport. Exact bytes, warning/restart/recovery, native CLI/CAS/dry-run, original slot credit, immutable provenance, REPORT/dual-slot preservation, source drift, reporting, full retained-role projection, terminal surface parity and actual final-boundary archive/cleanup. The driver case stops at a fake lead-session transport. Historical codecs remain covered by `test_review_recommendations.py`; native ownership/reporting consumers are `test_tiering_dispositions.py` and `test_tiering_reporting.py`. No full workflow, live provider, wheel install or final-proof qualification. |
| Reviewer command execution and timeouts | [Claude runner](../../tests/gate/test_claude_runner.py), [execution matrix](../../tests/runtime/test_gate_execution_matrix.py), [phase-session envelope](../../tests/driver/test_gate_verdict_fold.py) | A controlled `claude` shim records the argv and environment of every Claude-supporting gate; the public case records `auto` and reads a retired `read-only-tools` record. Check the argv indices in `tests/runtime/test_portability_lane.py` when flags change. Classifier behavior and stream activity during long commands need an authorized live probe, not these tests. |
| Antigravity reviewer launch, outcomes and stream audit | [Runner](../../tests/gate/test_antigravity_runner.py), [failure classification](../../tests/gate/test_antigravity_classification.py), [stream audit](../../tests/gate/test_antigravity_audit.py), [live canary](../../tests/live/test_antigravity_canary_e2e.py) | Run the clean launch and quota refusal for adapter wiring. Exercise stream and monitor decisions at the classifier, and audit and redaction at their Heddle boundaries. The [concurrent reviews](../../tests/runtime/test_concurrent_reviews.py) cases cover member publication and remedies. Real flags, input fidelity, tools and review behavior need the separately authorized live canary. Its directed launch supplies the AC-21 observed-entry proof for each tool that returns visible entries. |
| Refusals and the model fallback | [gate runs and round reviewer](../../tests/runtime/test_model_fallback.py), [refusal classification](../../tests/gate/test_claude_classification.py), [drive sessions](../../tests/driver/test_session_model_fallback.py) | Provider doubles refuse by model in process; the gate tests record real runs and validate state, and the drive tests replace `spawn_phase_session`. Add `tests/runtime/test_concurrent_reviews.py` for a `run-gates` member's fallback and `tests/gate/test_claude_runner.py` when the Claude command or its log lines change. For Gemini quota handling, select the `test_neon_quota_*` and `test_neon_api_failure_keeps_milestone_on_neon` nodes in the [Antigravity runner tests](../../tests/gate/test_antigravity_runner.py) and `test_drive_reports_neon_quota_when_it_continues_after_peer_review` in the [drive tests](../../tests/driver/test_driver_loop.py). Whether Claude Code honors `CLAUDE_CODE_DISABLE_REFUSAL_FALLBACK` needs an authorized live probe. |
| Process monitoring and cancellation | [Monitor](../../tests/gate/test_monitor.py), [Codex runner](../../tests/gate/test_codex_runner.py), [concurrent reviews](../../tests/runtime/test_concurrent_reviews.py) | Check timeouts, process groups, launch tokens, recovery and protection of a live sibling. The coordinator cases cover cleanup when a worker dies. |
| Scaffold contract evidence and post-remediation consumer selection | [scaffold prompt delivery](../../tests/gate/test_document_altitude.py), [kickoff briefing delivery](../../tests/runtime/test_document_altitude.py) | Inspect captured plan sections, imported test helpers and the changed contract's first-order consumers. Installed close and cancellation topology are conditional on the affected behavior; their E2E/live execution remains separately authorized. |
| Scaffold primary test bindings | [pure resolver](../../tests/kernel/test_primary_test_bindings.py), [capture and admission](../../tests/gate/test_scaffold_primary_bindings.py), [runtime refusal and retained reviews](../../tests/runtime/test_scaffold_binding_admission.py) | Prove native strict selectors, shared captured bytes and full/basis identity, binding-only missing inputs, refusal before provider/attempt changes, and historical interpretation. The AC-checker nodes in [repository hooks](../../tests/guardrails/test_repository_hooks.py) preserve legacy script selectors and selection in the toolchain band. The [installed reject/repair/review journey](../../tests/runtime/test_scaffold_primary_bindings_installed.py) is acceptance + e2e + toolchain and needs its own exact execution grant. Structural linkage does not establish assertion quality or semantic coverage. |
| Integrated witness authoring, checkpoint, scaffold and final assessment | [scaffold prompt delivery](../../tests/gate/test_document_altitude.py), [admission and assessment freshness](../../tests/runtime/test_document_altitude.py), [kickoff corpus](../../tests/runtime/test_briefing_corpus.py) | Synthetic plans carry the witness design and exact ruling reference; check delivered content and frozen/fresh input identity. Review-stage Kickoff guidance uses Orient's configured workspace and distinguishes optional workflow review records from owned product assessments. A controlled-review scenario verifies that an Assessment edit invalidates review-backed closure and cannot bypass required originating inspection. Inspect scope and prompt-identity consumers. Installed delivery uses the exact packaged-floor toolchain node below; no full lifecycle or provider permission is implied. Semantic coherence and judgment need explicit review evidence, not token assertions. |
| Witness timing and post-review rerun waiver | [waiver binding and completion](../../tests/runtime/test_witness_waiver.py), [required scope order and implement exit](../../tests/runtime/test_verification_provenance.py) | Routing and completion cases can start with source-bound synthetic passing facts. Verification, rerun and failure cases run local assertion commands. Covers implement-exit refusal for stale acceptance, missing declared live and empty milestones; default rerun guidance in readiness and refusals, and its ordering behind open review work through the driver's action selection; class-5 binding at proposal and resolution; one lane per waiver; invalidation by later edits, ownership changes or reruns; refusal of failed, missing, unstable, command-stale and current evidence, and of implement-stage evidence unless every change since the passing run is formatting-only; currency across formatting-only changes, with legacy waivers kept exact; acceptance and live waivers recorded together at completion; validity across R Off peer review and robustness and at an R On robustness boundary; rejection of a waived lane as disposition evidence; historical decision receipt identity; and the completion and journal records. Driver attempt caps on a witness lane and the e2e write-path exit (`tests/live/test_write_path_e2e.py`) are not exercised here. Kickoff delivery of the stage duties is in `test_briefing_corpus.py`. No full lifecycle or provider run is implied. |
| Concept note and specification checkpoint | [delivery checks](../../tests/gate/test_scope_discipline_rules.py) (`TestL3ConceptNote`, `TestL3SpecificationCheckpoint`); stage render pins in [kickoff corpus](../../tests/runtime/test_briefing_corpus.py) | Token checks: both brief formats ask the three concept questions with the five labeled How parts, including Footprint; specify treats a concept in the bound research as approved, folds an unapproved concept into the specification checkpoint in driven sessions, exempts work drafted earlier, delivers the opt-in concept review, and retains the How answer with a labeled delta; specify closes with the overview, scope and footprint-and-complexity checks, the class-8 checkpoint question and class-5 live question, and approval-only resolution; spec review starts from that ruling, an off record, or a green light it records, and each document review closes with the review change confirmation; the shared policy defines the approval of prepared work; the briefings honor the per-feature and host opt-outs; the spec-review gate cites the ruling instead of a standing scope REPORT; plan review flags owned paths outside the footprint; implement and review fixes ask before widening `owns` past the approved footprint. They establish delivery, not how reviewers or leads act on it, and not driver behavior. The concept-review checks also pin local sandbox preflight before the provider call, explicit wider-access authority, content comparisons and supplied-text coverage limits. They establish guidance delivery only; OS sandbox enforcement and a nested parent-session launch require separate host qualification, with explicit authority for provider calls. |
| Codex oversized captured-input delivery | [Codex runner](../../tests/gate/test_codex_runner.py), [pure input navigation](../../tests/gate/test_input_navigation.py) | Exact character boundary, UTF-8 partition, reading order, capture/index bindings and tamper refusal. The local process shim launches no real provider or full workflow. |
| Review session inputs, private pages and trial evidence | [Preparation and delivery](../../tests/gate/test_review_session_inputs.py), [preview and recovery](../../tests/runtime/test_review_session_inputs.py), [dispatch checks](../../tests/runtime/test_review_session_live_guard.py), [Antigravity](../../tests/gate/test_review_session_antigravity.py), [Claude Code](../../tests/gate/test_review_session_claude.py), [Codex](../../tests/gate/test_review_session_codex.py) | Select TestPreparation for unchanged launches, the proposal and grant sources, captured scope, role duties, assignment and list growth, and Unicode piece limits. Include TestDelivery and runtime cases for manifest or paging changes. Check prompt integrity with and without a private index, access after later events, and quota fallback and retry rules after cleanup faults. Check the compact history and secondary-round readers, identity pins and managed instructions. Trial cases and guard tests use process doubles. The [installed journey](../../tests/runtime/test_review_session_inputs_installed.py) and [live cases](../../tests/live/test_review_session_inputs_e2e.py) require separate exact authority and stage prerequisites. |
| Compact review history and on-demand reports | [Ledger](../../tests/gate/test_compact_review_ledger.py), [delivery](../../tests/gate/test_review_report_references.py), [public runtime](../../tests/runtime/test_compact_review_inputs.py) | Select ledger cases for obligations and fallback, delivery for private files and launch integrity, and runtime for preview, source drift, retries and recovery. The [installed journey](../../tests/runtime/test_compact_review_inputs_installed.py) uses provider doubles. The [live sample](../../tests/live/test_compact_review_inputs_e2e.py) checks attributed retrieval on real CLIs. Each needs separate execution authority for its exact selection. |
| Antigravity captured-input routing and ceiling | [Pure input navigation](../../tests/gate/test_input_navigation.py), [preparation](../../tests/gate/test_antigravity_preparation.py), [live canary](../../tests/live/test_antigravity_canary_e2e.py) | Check the 160,000-byte inline limit, chunking and 250,000-byte ceiling at the routing function. Check frozen identity and refusal before launch at preparation. The live canary verifies how the real executable receives inline and chunked input. |
| Driver authorization and session decisions | [authorization seam](../../tests/driver/test_authorization_seam.py), [completion](../../tests/driver/test_completion.py) | Fake-session boundaries and runtime state mutations; [host permissions](../../tests/driver/test_supported_host_permissions.py) includes a live case |
| Repository / packaged hooks | [repository hooks](../../tests/guardrails/test_repository_hooks.py), [packaged hooks](../../tests/guardrails/test_packaged_hooks.py) | Some tests invoke actual pre-commit/toolchain; inspect helper fan-out and configuration before running |
| Wheel packaging and installed-host behavior | [wheel harness](../../tests/runtime/wheel_harness.py), [portability](../../tests/runtime/test_portability_lane.py), [packaged floor](../../tests/runtime/test_packaged_prompt_floor.py) | Each pytest worker builds and installs the candidate wheel once. Consumers read the installed package and use private homes, hosts and audit logs. Tests that change the installed package need their own installation. Select a packaging witness for artifact changes and the affected journey for a lifecycle change. |
| Installed feature lifecycle | [completion installed](../../tests/runtime/test_completion_installed.py), [identity/readiness installed](../../tests/runtime/test_identity_readiness_installed.py), [completion feedback contract](../../tests/runtime/test_completion_feedback_installed.py) | Explicit local e2e execution. The completion-feedback witness builds and installs the candidate wheel, uses a nondefault workspace, exercises retained-response interpretation without provider retry, legal record repair, full retained-report and terminal parity, archive conflict/recovery, and publishes fixture evidence before disposable-host cleanup. Controlled providers do not remove the e2e requirement. |
| Product performance | [performance](../../tests/runtime/test_performance.py) | The warm CLI case checks the published 2s ceiling. The [constant contract](../../tests/runtime/test_contracts.py) separately pins the 300ms target and 2s ceiling. Select structural hot-path or scale cases when those properties change. |

For local-development-history changes, start with admission, baseline diff,
source inventory or completion owners according to the affected contract. The
installed completion witness begins from an initial source commit, checks the
stored source baseline, and keeps every workflow record commit optional. Its
`completion.tar.gz` archive is the local retention and interruption recovery
boundary. Execute that installed witness only with exact E2E authority.

## Maintaining the map

Update paths and classifications with their owning contract. Do not copy old
feature grants or rollout claims into this map. Supported state versions are
owned by `heddle/contracts/schemas.py`; compatibility and refusal witnesses start
with `tests/runtime/test_source_evidence.py` and
`tests/kernel/test_tiering_policy.py`. There is no active v6 migration command.

Review closure, dispositions and current-source applicability start with
`tests/kernel/test_review_closure.py`, `tests/runtime/test_tiering_dispositions.py`
and `tests/runtime/test_review_freshness.py`. Boundary receipt tests in
`tests/runtime/test_sealed_review_boundaries.py` distinguish accepted predecessors
from live final evidence. Inspect exact nodes before executing these files.

The reviewed collection inventory is
`tests/fixtures/pytest-inventory-current.txt.gz.b64`. Update it only after an
intentional test-corpus change through the preview/write procedure in the
[testing strategy](../workflow/testing-strategy.md#long-term-maintenance).
Historical fixtures retain their original meaning; they are not templates for
current state or claims that an old workflow can execute.

## Runner and proof selections

These focused selections exercise execution denial and strict proof through
controlled child pytest processes. They do not launch real providers or a full
feature lifecycle. Read shared helpers before using them for a changed contract.

Run the relevant recipe from the repository root:

```bash
# Selection and denial
.venv/bin/python -m tests.proof_runner \
  tests/guardrails/test_pytest_selection.py::test_ac1_default_and_old_environment_cannot_execute_forbidden_items \
  tests/guardrails/test_pytest_selection.py::test_ac2_denial_precedes_every_fixture

# Proof integrity
.venv/bin/python -m tests.proof_runner \
  tests/guardrails/test_pytest_proof.py::test_ac4_complete_parameter_set_and_overlap_count_once \
  tests/guardrails/test_pytest_proof.py::test_ac4_configuration_override_cannot_remove_fixture_witnesses \
  tests/guardrails/test_pytest_proof.py::test_ac5_incomplete_or_nonpassing_outcomes_cannot_prove

# Native fast acceptance
.venv/bin/python -m tests.proof_runner \
  tests/guardrails/test_pytest_proof.py::test_ac6_native_fact_records_incomplete_proof_and_runner_staleness
```

Measure these recipes locally when timing matters. Native verification remains
the proof owner; recipes do not replace the complete affected proof selection or
separately authorized installed journeys. Add the exact existing witness when
changing a related failure mechanism.

## Selection examples

For documentation and prompt edits, select the actual reader and rendering
checks. `test_document_altitude.py` in the runtime and gate areas covers document
ownership, captured inputs and kickoff delivery. Prompt/briefing corpus tests
cover supported commands and the current role catalog. These checks establish
local contracts, not model quality.

- A change to flat prompt expansion starts with the relevant cases in
  `tests/gate/test_prompt_partials.py`; inspect effective identity consumers
  before adding their nodes. It does not imply a live model comparison.
- A shell-chain execution fix starts with the chain, failure and publication
  cases in `tests/runtime/test_verify_shell_semantics.py`; widen to native
  provenance/recording only when that contract can change.
- A shared wheel-harness change needs representative installation/isolation
  cases and any affected e2e consumers. Request e2e execution for those exact
  cases; an ordinary fast selection cannot qualify the harness by excluding them.
- A registry or schema change needs representative producer and consumer
  witnesses. Python imports alone do not reveal all dynamic/configuration users.
- An AGENTS/README-only navigation edit needs link/content checks for the changed
  guidance. It does not require a runtime suite or a provider gate merely because
  runtime filenames are mentioned.
- A host-integration guide or linked README entry change starts with
  `tests/runtime/test_host_integration_guidance.py`. Add
  `tests/runtime/test_portability_lane.py::test_ac14_red_readme_install_and_update_contract`
  when installation commands or the public update contract change.

Use `rg` to find actual test definitions and focused `--collect-only` to resolve
parameterized IDs when needed. Do not guess node IDs or use root `-k` collection
as the default discovery mechanism. Collection must remain side-effect free.

### Representative selections

These are inspected selection routes, not claims that all example tests ran.
Resolve parameterized IDs with focused collection before executing them.

| Example change | Initial witness | Expansion and cost decision |
| --- | --- | --- |
| New public CLI feature | Start with the cheapest owner-level contract test plus the relevant public dispatch case in `tests/runtime/test_dispatch.py` | Within the host budget select core behavior, one uncertain adapter interaction, a consequential invalid-input/refusal case and fast public-boundary acceptance. Keep an installed lifecycle witness separate and pending until its exact e2e run is authorized; a passing component route does not satisfy it. |
| Pure configuration default | `tests/kernel/test_project_config.py::TestAC2DefaultsDiagnosticsDiscovery::test_empty_config_applies_full_defaults` | Read config producers and runtime discovery callers; add affected diagnostics/default consumers, not the whole runtime area |
| Shared state vocabulary | `tests/runtime/test_schemas.py::TestAC14StateVocabularyValueLock::test_state_required_keys` | Pair with affected typed-reader cases in `tests/kernel/test_tiering_policy.py` and actual runtime/driver consumers; schema shape alone does not prove interpretation |
| Prompt leaf insertion | `tests/gate/test_prompt_partials.py::TestExpandPartials`, `tests/gate/test_prompt_partials.py::TestComputePromptVersion` | Add rendered corpus and briefing checks for propagation; a model-quality claim needs separate evidence, not these local contracts |
| Shared installed fixture | `tests/runtime/wheel_harness.py::install_candidate_wheel` is the changed helper, not a runnable node | Inspect its first-order callers with `rg "install_wheel\(" tests/runtime`; select one representative build/install consumer for the changed contract and a distinct consequential failure consumer. Account for wheel build, venv creation and offline-install lifecycle cost. Keep each affected full lifecycle journey separately selectable and pending until its exact e2e execution is authorized; fixture sharing alone does not justify the whole suite. |
| Installed resource packaging | `tests/runtime/test_packaged_prompt_floor.py::test_built_wheel_renders_every_gate_prompt_outside_the_checkout` | Toolchain witness with a real build/install; add `tests/runtime/test_portability_lane.py::test_ac10_red_installed_ratified_journey_honors_nondefault_plans_layout` only if the lifecycle contract is affected and exact e2e execution is authorized |

## Maintenance contract

The contributor changing a source contract, fixture, test path, or classification
updates the affected row and owning `Verified-by:` references. A reviewer checks
the row against actual fixture and consumer dependencies. Record any unresolved
coverage gap in the active plan; do not label the map complete while it persists.

Add rows for new shared contracts, not every local helper. A useful row identifies
the contract, initial witnesses, direct consumers, cost/effects, and any special
execution authority. When measuring costs, retain the source and environment alongside the result
rather than treating one duration as a permanent promise. Quarantine and skip ownership live with their
owning tests/issues, with the map pointing to a substitute witness when required.

Automated selection, import graphs as completeness proof, and automatic broad
fallback are not supplied by this map. This map supports agent judgment.

### Shared decision policy

Initial fast proof uses `tests/kernel/test_decision_guidance.py`,
`tests/runtime/test_decision_routing.py`, and `tests/gate/test_decision_routing.py`.
They cover tiered capture/invalid inputs, exact kickoff-to-driver delivery,
conflict admission and transaction recovery, mixed policy/template tiers,
preview/doctor provenance, and identity invalidation. Synthetic temporary hosts
and injected filesystem failure are hermetic; no provider or full workflow runs.
The initial 19-case selection took 0.76 seconds on Python 3.13 with one worker;
that observation is not a permanent budget or proof of later added cases.

Prompt-partial fast classes and the toolchain `TestConventionCheckerExpansion`
class are separate strict selections: selecting their mixed-band file as a whole
cannot prove complete collection. Installed delivery uses the existing explicit
`--test-band toolchain` node
`tests/runtime/test_packaged_prompt_floor.py::test_built_wheel_renders_every_gate_prompt_outside_the_checkout`,
which builds/installs offline and checks the common policy in all eight public
reviewer previews and kickoff. It is not a full lifecycle or provider test.
Rendered corpus, skill mirrors and native permission/closure witnesses complement
these behavior checks. A custom fresh-context coherence review assesses judgment
rules; deterministic tests do not demonstrate measured model-behavior improvement.
