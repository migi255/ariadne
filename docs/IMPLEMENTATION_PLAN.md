# Ariadne staged implementation plan

> **Intent:** Ariadne's project intent is defined in the approved [project charter](PROJECT_CHARTER.md). This document is a design-level plan with recorded milestone status. Where it conflicts with the charter, the conflict is listed in the charter's [open conflicts](PROJECT_CHARTER.md#5-open-conflicts-with-existing-documents); it is not resolved here.

**Stages 1–5 complete at their scoped local gates; they are historical.** Current work follows the [milestone plan](#milestone-plan-2026-10-12) adopted with the revised charter on 2026-10-12. M0 (documentation), M1a (Finding lifecycle), M1b (bounded bridge discovery), M1c (comparative evaluation), ambiguity safety, the Interpretation foundation and M1d (Stage 4 consolidation) are complete; every other milestone is **not started**. The stages' measured implementations, tests and reductions are recorded in the stage reports, including [STAGE_5.md](STAGE_5.md). This plan follows [ARCHITECTURE.md](ARCHITECTURE.md); the focused [product-shape delta](PRODUCT_DELTA.md) updates modes, UI, storage and later staging. Existing source lessons and their limits are recorded in SOURCE_REVIEW.md (historical material retained outside this snapshot).

The build should demonstrate one invariant at a time. Do not create empty plugin interfaces, backend packages or future-feature models merely to match the target diagram.

The long-term target is an inspectable, versioned **operational source model** that improves semantic grounding and query construction. Ask consumes it; Explore improves it through bounded experimentation. Universal competence, configured knowledge and learned source knowledge remain distinct inputs/records with explicit dependencies. Later knowledge kinds do not authorize new implementation or a second learning engine. Under the revised charter, that model is held as **Findings** ([architecture §7](ARCHITECTURE.md#7-operational-source-model-persistent-profile)). Its main beneficiaries include external tools; Ask is a focused consumer and proving ground.

## Stage 1 — Freeze a small semantic contract

Status: **complete**, with 43 passing contract/semantic tests. See [exit-criteria evidence](STAGE_1.md#test-results-and-exit-criteria).

Define versioned boundary records, explicit scope/binding rules, intent provenance and missing requirements. Start with type/population membership, fixed-arity relations, conjunction, existence, typed comparisons, distinct projection and boolean answers. Record the meanings of deferred quantifiers, negation and aggregates without accepting them as executable operators.

Author small synthetic graphs and questions with reviewed meanings, including ambiguous labels, duplicate path witnesses, direct versus contextual associations, absent type declarations and misleading ontology descriptions. Include counterexample graphs that distinguish superficially similar interpretations.

Build a tiny test-only evaluator for the admitted operators, not a general query engine. Define source/view and evidence references without implementing a second authorization service.

**Exit:** every admitted operator has explicit reference semantics and at least one discriminating contract case. Invalid binding/type/scope and unsupported operators fail before execution. Decide whether a responsibility can be removed before creating another module.

## Stage 2 — Deterministic end-to-end proof of concept

Status: **complete**, with 39 Stage 2 tests passing and 82 tests total. See [exit-criteria evidence](STAGE_2.md#tests-and-exit-criteria).

Accept manually grounded plans and compile them to a supported SPARQL subset over the synthetic fixture. Preserve scope and constraints through preparation, realization checking, admission and result validation. Retain query/results and their provenance; render deterministic answers. Implement the minimal transactional evidence store and inspect/export CLI.

Start with one local fixture executor environment and the actual SPARQL boundary. Test from compiled plan through result comparison, including tampered compiled requests and unavailable scope. Do not claim that the fixture qualifies a public or private endpoint deployment.

The product-shape delta adds no Stage 2 requirements. Keep this stage model-free and without UI, administrator endpoint configuration or ephemeral Ask-artifact retention.

**Exit:** model-free end-to-end runs agree with the independent reference evaluator and retain replayable evidence. Incorrect scope or unsupported features dispatch zero queries. The package has no imports from the existing projects.

## Stage 3 — Natural-language fast path

Status: **complete for the scripted local-fixture gate**, with 12 Stage 3 tests passing and 94 tests total. Live-model evaluation and live HTTP binding remain unverified in this workspace; see [Stage 3 evidence and limits](STAGE_3.md).

Add one real provider adapter and a scripted provider. Interpret into the same IR, retain original question spans and assumptions, and use request-local candidate references where helpful. Add one small curated domain bundle with evidence-backed mappings and source-scoped entity resolution. Handle clarification without changing execution authority.

Keep context bounded and use deterministic answer rendering. Provider-native structured output is optional; runtime schema validation is mandatory. Real-model evaluation is separate from deterministic tests.

Add the smallest Ask-facing backend/UI slice: submit a question, show current state and answer, inspect/download the exact executed SPARQL and raw/tabular results. Store these in a separate query-artifact directory with configurable retention (24 hours by default); cleanup must not remove persistent evidence. Show actual runtime state. The user explicitly deferred token-rate telemetry for this stage; retain that product requirement for a later UI pass. Until Stage 4, an ungrounded question can stop with `Needs input`.

**Exit:** a known grounded question normally needs one model call and one executor call; it performs no recon. Ambiguous intent produces alternatives or clarification. Switching to a scripted proposal with malicious fields cannot change endpoints, permissions or runtime state. Ask artifacts are downloadable until expiry and isolated from persistent discovery evidence; no cleanup scheduler or token-rate display is implemented in this stage.

## Stage 4 — Bounded investigation and reusable discoveries

Status: **complete at the local synthetic gate**, with 33 Stage 4 tests and 134 total passing tests. See [exact scope, call counts and exit evidence](STAGE_4.md). Stop before Stage 5.

Missing configured relation requirements drive one finite sweep of deterministic fixed-depth ASK witnesses through the existing compiler/execution boundary. Ask and explicit Explore share bounds, receipts, observations and one persistent profile. Activation requires mechanical occurrence validation plus separate curated conditional meaning; source/view/revision, profile digest and evidence references govern reuse and revocation.

Empty witnesses remain observations rather than absence claims. Interrupted runs preserve earlier observations and never replay automatically. Parallel probes, scoped non-existence, distinct counts and a general iterative planner were removed from this stage: the bounded positive-witness proof needs none of them.

This is the first operational-source-model proof: **unknown → investigate → validate → retain → reuse → invalidate/revalidate**. Executor calls per compatible Ask are 3 → 1 → 3, with one scripted provider call each. Stage 4 confirms scoped reuse and ordinary dependency checks; it does not qualify arbitrary graph discovery, live-model improvement, remote identity/revisions or composition of several learned mappings.

Expose an explicitly initiated Explore entry point and a small progress/notes view. Produce human-readable, cited notes as derived views of persisted validated observations. Ask may invoke the same bounded investigation for a missing requirement. No perpetual crawler starts on its own.

**Exit:** an unfamiliar relation requires bounded observation; validated reuse removes those probes on a later compatible request; revocation restores the need for grounding. Repeated empty/no-progress probes stop. Evidence of topology alone cannot activate a semantic equivalence. Autonomous recon produces a scope-limited, cited report without an open-ended background process. Deleting expired Ask artifacts leaves validated discoveries and their supporting evidence intact.

## Stage 5 — Domain material and portability

**Complete for the refined collaborative Documents gate.** Researchers can immediately register attributed project-shared documentation/reference/note/skill resources. Bounded lexical excerpts remain claims; trusted local controls separately review meaning support and activate skills. Required document references participate in existing discovery eligibility, with historical versions/excerpts retained. Identity is supplied by the deployment boundary, not contributor names. See [STAGE_5.md](STAGE_5.md) for API, UI, tests and reductions. The earlier broader portability goals below remain open (classified as version-one requirements or post-version-one milestones after this stage): a second provider protocol/domain bundle and live endpoint qualification were not part of this refined offline gate. Existing GPT-OSS/GlyCosmos deployment configuration remains compatible and untouched.

Add registered text material, bounded lexical retrieval and exact excerpt provenance. Keep document extraction offline. Test conflicting material and populated-graph mismatch. Add a second provider with a genuinely different request/response protocol and a second RDF domain bundle with different relation shapes.

Build on the existing core: configured resources can support interpretation and validated semantic realizations; they do not become source observations or executable policy. Pin relevant resource support and apply ordinary eligibility/revalidation checks when it changes. Keep source/view/revision/configuration/inference distinctions available without equating endpoint URL with source identity. No MCP layer, TogoMCP/MIE importer or additional discovery kind is required for this stage.

Expose Documents registration/removal through one resource type with usage distinctions for references, source documentation and reviewed querying skills. Complete the three-action UI and administrator-editable endpoint/model/resource configuration without source edits. Resource registration does not grant executable or evidentiary authority by itself.

Qualify the supported compiler/adapter/engine slice through the real access path on administrator-selected test infrastructure. Report unsupported features and source-revision uncertainty explicitly. Private profiles must enforce retrieval/evidence partitioning and model-egress policy.

**Exit:** changing model, endpoint and domain uses configuration/adapters rather than runtime forks. Material context remains within budget and its influence is inspectable. The two domains do not require domain-specific branches in runtime or planning. The UI's major workflows are Ask and Explore, with Documents as a supporting workspace. Review the advisory 2,300–3,830 production-line estimate before adding more features.

Carry forward the long-term improvement evaluation from [architecture section 17](ARCHITECTURE.md#17-testing-strategy): compare recon/model/executor calls, latency, unsupported or invented mappings, grounding, correctness and reuse under fixed source/configuration/model conditions. Add a small held-out composition case within the admitted operator subset using multiple validated mappings and no stored complete query template; test component invalidation. This extends evidence for planning transfer without a new planner or IR operators. Report deterministic and real-model results separately, and do not claim broad improvement from Stage 4's one-relation probe reduction.

**Version one requires** ([charter](PROJECT_CHARTER.md#3-scope-and-non-goals), revised 2026-10-12): persistent structural learning with eligibility, reuse and invalidation, demonstrated by Track A; bounded, adaptive, multi-step cold-start exploration; correct source/view and named-graph scoping; evidence-grounded Ask as a consumer; a versioned export of validated knowledge usable without MCP; deterministic tests over at least two structurally different RDF domains; and at least one qualified real SPARQL endpoint for the operations advertised as usable in version one. The delivered Stage 1–5 gates cover part of evidence-grounded Ask; none of the other requirements is complete yet.

**Post-version-one portability milestones:** a second live RDF domain and a second real model provider with a genuinely different protocol. They remain objectives of Stage 5 above. Remote autonomous Explore stays gated behind separate security qualification and operator approval. Public endpoint examples remain examples until their configured deployment is tested; no universal endpoint compatibility claim is required.

## Version-one slice — Minimal adaptive cold-start Explore and structural reuse

Status: **superseded on 2026-10-12** by Track A (M1a–M1c) in the [milestone plan](#milestone-plan-2026-10-12). Nothing in this section was implemented.

Track A keeps this slice's acceptance test: an investigation without a predefined predicate path discovers and validates a structural pattern, persists it, and a separate investigation or Ask retrieves and reuses that stored record with targeted revalidation, without replaying the original investigation. Track A adds evidence classes, freshness rules, gap-driven probe selection and comparisons with static, no-memory and naive-cache baselines.

The external Codex + Data Recon GlyCosmos investigation (`INV-062a446dbd48445e`, claim `C-54a19152639442a7`) remains reference evidence only. Its findings are not imported as Ariadne knowledge and do not count toward any milestone.

## Stage 6 — Test the capability boundary with a concrete second executor

Status: **not scheduled** in the 2026-10-12 milestone plan. Reconsider only when a concrete requirement appears.

After a real information requirement justifies it, add one read-only REST, SQL or explicitly registered MCP lookup. Match a typed missing requirement to that capability; validate its input, permitted source/egress, admission and output provenance. Demonstrate an explicit unsupported result when identity mapping or permissions are missing.

Do not build every backend, federated joins, a general tool catalogue or a plugin SDK. If the second executor needs changes, extend the smallest boundary record that expresses the actual missing concept, with a schema version and contract tests.

**Exit:** a registered non-SPARQL capability resolves one real requirement without SPARQL strings entering core semantics or vendor/tool logic entering the state machine.

## Milestone plan (2026-10-12)

### Direction after the TogoMCP study (approved 2026-10-14)

**D0 — Documentation (complete, 2026-10-14).** Charter amendments A1–A8 applied (Core and Service, two beneficiaries, document auditing, graph-level profiling, staged Track B, cost per correct answer); architecture §1 and §10 aligned. No code changes.

Proposed next milestones, in order. **Each needs its own approval**; none is started. Estimates are advisory.
- **E1 — Bounded graph-capability profiling (offline part complete, 2026-10-14; live profiling awaits approval of its budget and safety constraints).** Per authorized graph: predicates, classes and identifier schemes with stated evidence strength (witnessed, sampled, or exhaustive within scope), reusing the existing occurrence and expansion intents, budgets and receipts. Missing evidence is reported as unknown, never absent. A coverage section in the knowledge package.
- **D1 — Document claim audit, on demand.** One claim record type in the existing store (one explicit migration) preserving claim, structural interpretation, probes, evidence and verdict; verdicts from existing Finding status; an audit section in the package.
- **D2 — Gaps and evidence-triggered flags.** Compare E1 profiles with D1 claims; flag contradictions, staleness and gaps after authorized investigations. Scheduling stays in the Service (S1).
- **A1 — A second, generic consumer projection** beside the MIE adapter, outside the core.
- **S1 — Service interfaces.** A read-only MCP adapter, the UI for audits, and provider-controlled audit scheduling. Needs separate security approval.
- **Track B** then follows the charter's staged scope: a rigorous GlyCosmos study, then a second RDF domain with an independent consumer.

### Where work stopped (updated 2026-10-16)

- **2026-10-16, optional exhaustive graph inventory** (approved): `profile_graph(..., inventory=...)`, package 1.6, D1 count checks and gaps use complete inventories; +143 production lines. Live on 14 GlyCosmos graphs (60 queries): 13 predicate inventories reconciled and identical to independent censuses; one rejected for a relative predicate IRI. Results: evaluations/glycosmos-inventory/RESULTS.md (historical material retained outside this snapshot). The three drift capabilities stay pending.

- **2026-10-15, Study 2 Step 0** (results (historical material retained outside this snapshot)): on a synthetic knowledge base with a discoverable authorship-model change, stale and corrected documentation were both 4/4 exact; stale cost 1.21× ITE on affected questions, below the pre-registered 1.5× harm threshold. No harm, so Step 1 was not run. The suite has 395 tests.
- **2026-10-15, D1 first slice (offline):** standards metadata (VoID, Service Description, a bounded subset of SHACL and OWL/RDFS) read as attributed supplied claims and checked with existing probes; store migration 5 and package 1.5 ([results](../evaluations/standards/RESULTS.md), [protocol](STANDARDS_AND_MAINTENANCE_PROTOCOL.md)). On a synthetic fixture all 44 verdicts match ground truth in 29 local queries. The suite has 393 tests, all passing. Not yet shown: real metadata, remote sources, any downstream benefit.
- **2026-10-15:** the round-3 control (results (historical material retained outside this snapshot)). Knowing the six graph names removed every refusal and answered q3 and q5; the E1 profiles added value beyond that on q4 only (one control run). The suite has 383 tests, all passing.

### Where work stopped (2026-10-14)

- **Since 2026-10-13, on local `main`:**
  - M3a, graph-scoped HTTP Findings;
  - M3b, value-mapped hops;
  - D0, charter amendments A1–A8;
  - E1, bounded graph profiling, live on six GlyCosmos graphs (results (historical material retained outside this snapshot));
  - the TogoMCP rounds 2 and 3 (round 3 (historical material retained outside this snapshot)).

  The suite has 379 tests, all passing. The next milestone, D1 (document claim audit), needs approval.

### Where work stopped (2026-10-13)

- **Done and on local `main`:** M0, M1a (with schema version 2/3 and atomic witness recording), M1b, M1c, ambiguity safety, the Interpretation foundation (schema version 4), M1d, M2a (knowledge package), M2b (lint), M2c (MIE projection) and B0 (Track B protocol draft). The suite has 330 tests, all passing.
- **Track B proof of concept (2026-10-13):** 4 MIE conditions × 3 questions in interactive Claude Code; procedure in evaluations/togomcp/RUNBOOK.md (historical material retained outside this snapshot). The isolated launcher, gateway and workspace are built and validated against mocks only.
- **Next approval gate:** the [remote-Findings proposal](REMOTE_FINDINGS_PROPOSAL.md), the gateway's mirror configuration and allowlist, and the first bounded mirror queries.
- **Open items to decide:**
  - production code is about 4,750 lines in the core, plus the 165-line MIE adapter outside it; M1d removed far less than estimated (see its status);
  - the full suite takes about 50 s, mostly the M1c evaluation test;
  - the session-model proposal (SESSION_MODEL_OPTIONS.md (historical material retained outside this snapshot)) reached `main` through the remote and stays a deferred, unapproved proposal.
- **Not started:** Track B, MCP work, remote probing on the operator-configured mirror, third-party execution.

Approved by the user on 2026-10-12 as a plan structure for both tracks. **Each milestone's execution needs its own approval gate** (listed at the end of this section). Every milestone keeps all existing tests passing and adds no runtime dependency unless separately approved. Track A establishes that Ariadne learns, reuses and invalidates structural knowledge correctly. Track B establishes whether that knowledge helps external systems. A result in one track does not establish the other.

```text
M0 docs ─ M0.5 baseline ─ M1a ─ M1b ─ M1c ─┬─ M2 export + lint ─ B2 ─ B3 pilot ─ B4 full run ─ B5 report
                                           └─ M1d retire Stage 4 (separate approval)
B0 design ─ B1 snapshot and references   (may proceed in parallel with Track A once approved)
```

Code estimates below are approximate production lines and are not limits.

### M0 — Documentation

Revise the charter (sections 1–3, open conflicts), this plan and the architecture for the continual-learning mission and the two evaluation tracks.

**Exit:** the user approves the text. No code changes. Status: **complete** (this revision).

### M0.5 — Local development baseline

On a new local branch from `feat/graph-scope-core`, merge `feat/sparql-source-proxy` without fast-forward, and resolve only the README test-count line, setting it to the measured count. Do not include `docs/session-model-options`. Merge or carry forward the M0 documentation. Do not rebase, rewrite or push. Original branches stay unchanged.

**Exit:** the full suite (expected 266 tests) and the UI script checks pass; original branches are unchanged; nothing is pushed.

### Track A — internal learning mechanism

#### M1a — Finding lifecycle on existing graph-occurrence evidence (about +200–280 lines)

Status: **complete** (2026-10-12): net +203 production lines, 9 focused tests (275 in total). Limits: no producer of `sampled` evidence exists yet (anchor probes arrive in M1b); remote-indicator freshness is modelled and tested as a rule but cannot be backed by receipts until remote probing is qualified; semantic interpretations are not implemented, so semantic use is always ineligible.

Add the Finding record (additive migration), occurrence Findings derived from graph-occurrence receipts, eligibility, persistence, reuse, invalidation, lineage to receipts, and the local-fingerprint versus remote-indicator freshness distinction. No remote probing.

**Exit:**
1. No Finding exists without a validated receipt from the same store; a tampered receipt makes the Finding ineligible.
2. Evidence class (`witness`, `sampled(k/n, method)`, `exhaustive(scope, fingerprint)`) is stored and enforced. A weaker class can never be read back as a stronger one, and claim wording is generated from the class.
3. Eligibility fails when the authorized scope narrows, a fingerprint of a graph in scope changes, a dependency is revoked, a contradiction is unresolved, or the Finding is revoked. It still holds when only an unrelated graph changed.
4. A remote-style Finding with unchanged indicators reports "no change detected", never "unchanged", and requires revalidation after its stated period.
5. Reuse after reopening the store issues no probes.
6. Non-empty answers, repeated reuse and positive user marks never change a Finding's status.
7. All existing tests pass unchanged, including graph-scope, Stage 4, neighbourhood and deployment tests.

#### M1b — Bounded path and bridge discovery with deterministic selection (about +250–350 lines)

Status: **complete** (2026-10-12): net **+437** production lines, above the estimate (total now about 3,990, just under the architecture's 4,000-line design-review trigger; M1d's planned deletion offsets part of it). 8 focused tests (284 in total). One Finding kind, `bridge`, covers both path and bridge discovery between two identifier schemes. Limits: blank nodes are not followed, so paths through blank-node scaffolds are not discovered; the expansion keeps one parent per node, so alternative paths into an already reached node are not proposed; only intermediate-namespace guards exist; anchors and schemes are supplied by the caller; the first qualifying path is recorded and other candidates stay hypotheses; contradiction checks cover occurrence Findings only; Ask does not use bridges yet. Dataset snapshots now encode every RDF term structurally, so blank-node labels make re-parsed data read as changed (conservative).

Add generic probe templates (scoped multi-graph neighbourhood, key-namespace occurrence, bounded path search, join witness, near-miss check), requirement-to-candidate generation, the deterministic selector, the exploration log, path and bridge Findings with applicability conditions, and identifier-scheme-validated open entity results.

**Exit:**
1. Selector and probe code contain no fixture-specific IRIs, predicates or graph names; a test scans `src/` for fixture identifiers.
2. Every path or bridge Finding's evidence consists only of receipts from probes in the same run, starting from a store with no such Findings.
3. Two anchors yield only anchor-scoped witness or sampled Findings, never universal claims. Each applicability condition is backed by near-miss evidence.
4. Every probe stays within a query scope inside the authorized view; the no-silent-widening rule holds.
5. Budget exhaustion and "no admissible candidate" stop with a reported reason.
6. The same seed and fixture give the same probe sequence.
7. Each decision is logged with candidate set, features, selector version, choice and propensity, cost and validated outcome.
8. Existing curated-key answer behaviour is unchanged.

#### M1c — Mechanism evaluation (tests and report; about 0–30 production lines)

Status: **complete** (2026-10-12), no production code changed. Persistent Ariadne answered 45/45 questions (15/15 held-out) with 340 discovery probes against 510 for no-memory, reused learned bridges in structurally different Q2 queries with zero probes, and had 0 stale errors against 15 for the naive cache; static guidance abstained on all 45. Ambiguous bridges are not detected (0/10 negative-control matches), blank-node bridges are unsupported, and rediscovery after a change is not cheaper than first discovery. See [M1C_EVALUATION.md](M1C_EVALUATION.md).

A seeded fixture generator produces bridge variants with randomized identifiers and predicate names: shared key node, two legs across graphs, inverse direction, decoy namespace, staging twin. Some shapes are held out from development. Questions are scripted intents that name only entity types and anchors, never paths. Gold answers come from an independent reference evaluator. Conditions: static schema and examples, no-memory Ariadne, persistent Ariadne, naive cache without invalidation. Protocol: Q1 needs a missing bridge; Q2 is structurally different and needs the same bridge; the bridge then moves to another graph; Q1 is asked again.

**Exit:**
1. Persistent Ariadne answers Q1, Q2 and the post-change Q1 correctly across the variant family, including held-out shapes.
2. Q2 issues zero bridge-discovery probes.
3. Total probes are below the no-memory baseline.
4. There are zero stale-reuse errors after the change, while the naive-cache baseline shows them.
5. The static baseline abstains or fails where expected.
6. A short report records results, limitations and raw logs.

#### Ambiguity safety (approved 2026-10-12; inserted before M1d)

Status: **complete** (2026-10-12): net **+125** production lines (above the +50–70 proposal), 5 focused tests (295 in total). Production code is now about 4,110 lines, **past the architecture's 4,000-line design-review trigger**.

Semantics:
- **Structural validity and answer suitability are separate.** Every qualifying route stays a structurally valid, reusable Finding. Using one for an answer requires `use="answer"` eligibility, checked through `answer_routes()`.
- **The search continues past the first qualifying route.** It tests every shortest route up to that route's length, from every anchor, enumerating all same-depth parents (capped).
- **"Complete" is bounded.** It means complete within the recorded scope, depth and limits, never global. Budget exhaustion, truncation, a route cap or an unfollowed blank node always leaves it incomplete.
- **Disagreement means abstention.** Qualifying routes that disagree on any tested anchor make the outcome `ambiguous`; the routes are recorded as alternatives and withheld from answers.
- **Agreement is scoped.** Routes that agree on the tested anchors are recorded with that scope only, and a consumer must still run each route for its own anchor.
- **Guard variants are one family.** When a namespace guard is shown to matter, the broader variant is that guard's near-miss, not a competing route.
- **New outcomes:** `incomplete` (routes found, search cut short) and `inconclusive` (nothing found, search cut short).
- **Budget:** the default discovery budget rose from 16 to 32 probes.

Limits: the search record is checked against the integrity-hashed exploration log, but a consistent rewrite of both is not detectable. Ask does not use bridges. There are no wall-clock or byte budgets for bridge discovery (Stage 4 has them; M1d needs them).

#### Interpretation foundation (approved 2026-10-13; inserted before M1d)

Status: **complete** (2026-10-13): net **+203** production lines (4,111 → 4,314; estimate +200–240), 7 focused tests (302 in total). All 33 Stage 4 tests pass unchanged. Schema step 4 adds an `interpretations` table; versions 0–3 upgrade on a write open, read-only opens never migrate, and newer stores are refused.

What was added:
- **`PathFinding`.** Local scope, a strong content fingerprint, one seed giving witness-level evidence and two or more giving sampled evidence. It is re-derived from its receipts on every eligibility check.
- **`Interpretation`.** Configured or operator authority, profile digest, document support, the realizing Finding, an optional proposer. It has its own eligibility check, `interpretation_status`, and blocks use on competing realizations.

| New code | Replaces at M1d |
| --- | --- |
| `PathFinding`, `_derive_path`, `_record_path`, `witness_plan` | Stage 4's ASK-witness `Observation`, `_observe` and `_probe` |
| `Interpretation`, `_record_interpretation`, `interpretation_status` | `Discovery`, `_activate`, `eligible` and Ask's `_learned_context` reuse |

#### M1d — Retire Stage 4 curated discovery (approved 2026-10-13)

Status: **complete** (2026-10-13): net **−43** production lines (4,314 → 4,271), far below every earlier estimate (−200 to −450). Ask's candidate sweep, `explore`, notes and the `notes` CLI now write and read path Findings and Interpretations only. `_observe`, `_activate`, `eligible` and the foundation's `witness_configured_path` (a second execution pathway) are deleted. One semantic-authority writer remains (`_record_interpretation`, called by the sweep or by an operator) and one reader (`eligible_interpretation`).

Why the reduction is small: the estimates assumed the candidate sweep was superseded. It is not: it is still the only path that joins configured meaning to structural evidence, so `_resolve`, `ReconLimits` and `explore` stay, now writing the new records. `Observation` and `Discovery` stay as read-only classes, and notes keep a branch for historical runs, so existing stores stay readable. Taken together, the foundation and M1d are about +160 lines, against the −100 to −200 forecast. What was gained is one evidence mechanism and one authority mechanism instead of two of each.

Parity evidence:
- all 33 Stage 4 tests pass with their original probe, query and call counts; only record names in assertions changed (`discoveries()` → `interpretations()`, observation lookups → the run's `witnesses`);
- 17 recorded behaviour scenarios, run before and after the migration, give identical results;
- 13 mutations of the activation, reuse and eligibility guards are each caught by a test.

Intentional changes:
- a witness probe against an HTTP source is now rejected when the request is prepared ("exceeds the authorized view"), not after execution when the observation is recorded. This is strictly stronger, and remote Explore still ends `unresolved` without probing;
- run records and diagnostics use `witnesses`, `findings` and `interpretations` (`interpretation_id`, `finding_id`) instead of `observations`, `discoveries` and `discovery_id`;
- a positive witness without curated meaning is now kept as a path Finding (structure only); before, it was an `Observation`;
- an interpretation bound to a superseded profile no longer counts as a rival of a current one; operator-approved rivals still block.

Compatibility: historical `Observation` and `Discovery` records and old-format runs remain readable in notes and the CLI (tested with hand-written historical records, read-only). They are never reused as authority: an active historical `Discovery` activates nothing. Nothing is rewritten. The schema version stays 4.

Timeouts: `deadline_seconds` is a soft deadline, checked between probes and before activation; HTTP has a per-request socket timeout; a local rdflib query cannot be cancelled once started.


Remaining dependencies after the Interpretation foundation (2026-10-13):
1. **Move `_resolve` onto the new records.** Configured candidates are tested with `witness_plan` probes, which record path Findings; configured interpretations are created from profile meaning. Stage 4's rule that exactly one supported candidate activates stays. `ReconLimits` stays authoritative for the shared probe, round, wall-clock and byte budgets. The deadline is checked between probes; HTTP has a per-request socket timeout, and local rdflib queries cannot be cancelled.
2. **Ask grounding and learned context** read eligible Interpretations instead of `Discovery`.
3. **Explore results, notes and `ariadne notes`** are generated from Findings, Interpretations and the run record. Existing `investigations`, `Observation` and `Discovery` records stay readable.
4. **Port the 33 Stage 4 behavioural tests,** then delete the replaced code.

HTTP blockers: HTTP sources produce no Findings, by design (remote probing is unqualified). Over HTTP, Stage 4 Explore already ends `unresolved` without probing, and deployed Ask has investigation disabled. After migration this stays true. Notes for such runs need the run record kept (or an equivalent), so `/api/explore` and `/api/runs/<id>/notes` keep working for unresolved remote runs. No HTTP feature needs Findings to keep current behaviour.


Earlier status: **started and stopped before any deletion** (2026-10-12). Stage 4 was not yet redundant: it is the only implemented path joining operator-configured meaning to structural evidence, and Ask's investigable relations, Explore, investigation notes and the `notes` CLI depend on it. About 16 of its 33 behavioural tests are not covered by Findings. The original estimate (−200 to −300 here; −300 to −400 in the M1c report) is superseded. M1d now depends on two earlier steps, each separately approved:
1. **Ambiguity safety** for bridge discovery: keep searching qualifying routes within bounds, report competing routes and incomplete searches, and keep them out of answers.
2. **Interpretation records**: operator-approved links from structural Findings to named, role-typed semantic relations, replacing the semantic part of `Discovery`.

Revised net size across both steps and M1d: roughly −100 to −200 lines. Until M1d passes, Stage 4 stays as a configured-semantics consumer.

**Exit:** a ported Stage 4 behavioural-parity suite (unknown, probe, validate, retain, reuse, revoke, re-probe; probe counts; profile and source change blocking reuse) passes on the new mechanism before any deletion. Historical records stay inspectable, and Ask passes its tests.

### M2 — Generic export, narrow lint and MIE projection (about +250–350 lines)

Split on 2026-10-13 into three separately approved stages: **M2a** generic knowledge export, **M2b** evidence-backed SPARQL lint, **M2c** thin MIE projection for the TogoMCP evaluation.

M2a status: **complete** (2026-10-13). `ariadne/package.py` and the `ariadne package` command export format version 1, documented with a generated example in [KNOWLEDGE_PACKAGE.md](KNOWLEDGE_PACKAGE.md). It reuses `finding_status`, `interpretation_status`, `describe` and the sources' authorized scopes; there is no new evidence, authority or serialization model, and no dependency. 8 focused tests (311 in total). It is local-only in practice, because HTTP sources have no qualified Findings.

M2b status: **complete** (2026-10-13). `ariadne/lint.py` and `ariadne lint` ([SPARQL_LINT.md](SPARQL_LINT.md)): blocked / warning / unknown diagnostics from the existing rdflib parser and algebra, `finding_status`, bridge receipts and the package's fail-closed authorization helper. There are no new records and no operator traps. Net **+302** production lines, above the 120–180 estimate (and the 200–230 re-estimate at the start): six blocked rules, six warning kinds and five unknown kinds, each with false-positive controls, per-hop provenance derived from receipts, and the walk into EXISTS needed to keep scope checks complete. 10 focused tests (321 in total). Graph provenance: join-witness receipts already record the graph that witnessed each hop, so no discovery or receipt change was needed. **Before M2c**, the package should export these per-hop witnessed graphs; format v1 exports only possible predicate locations.

M2c status: **complete** (2026-10-13). The TogoMCP compatibility review (MIE v3 spec, the GlyCosmos MIE and the consumer code, read-only at TogoMCP commit `847a90a`) found that no TogoMCP change is needed: `get_MIE_file` serves the YAML text, and `TOGOMCP_MIE_DIR` can select a merged corpus. Package format 1.1 adds `witnessed_paths`, per-row graph combinations derived from join-witness receipts and never merged across anchors; lint now shares this code. `adapters/mie/ariadne_mie.py` (165 lines, outside the core, reading only the package JSON) projects answer-safe bridges into pinned, guarded MIE examples with `min_rows` and `absent` checks, merged as text into a curated file. Details and the gaps MIE cannot express are in [MIE_PROJECTION.md](MIE_PROJECTION.md). Core change **+12** lines (4,741 → 4,753). 8 focused tests (329 in total). **Correction to M2b:** near-miss runs drop the whole guard set, so lint now warns (`bridge-guard-missing`) only when every guard is missing; a partial omission is `bridge-guard-partial` (unknown). The M2a document's claim that each guard was individually justified is corrected.

Add a versioned knowledge package (JSON) of eligible Findings in a scope, with evidence class, applicability, fingerprints or indicators, checks, warnings and receipt hashes, and no raw results by default. Add a `lint(query, scope)` library function and CLI command. Add an MIE projection adapter outside the core, mapping onto existing MIE v3 sections without inventing keys unless TogoMCP is confirmed to pass them through.

Lint stays narrow and evidence-backed. It reports only known graph-scope violations (a pattern pinned to a graph where an exhaustive occurrence Finding shows no witness), documented traps, dependence on stale knowledge, and multiplicity warnings backed by observed fan-out. A missing Finding is reported as "no knowledge", never as an error. No complete SPARQL static analyzer is built.

**Exit:**
1. The package and the projection derive from the same Findings; ineligible Findings are excluded, and stale ones are excluded or marked.
2. The projection matches the MIE v3 specification structure.
3. Lint flags seeded faults on fixtures (wrong graph, documented trap, stale dependency, supported fan-out), stays silent on known-good queries, and reports "no knowledge" where none exists.
4. Nothing in the core imports TogoMCP-specific code.

### Track B — external consumer usefulness

#### B0 — Evaluation design and pre-registration (documentation only)

Status: **drafted (2026-10-13), awaiting approval; reduced the same day to an exploratory smoke test (2 questions × 5 conditions × 1 run) and pilot (10 × 5 × 3), with no larger run unless separately approved, and with no additional model spending (protocol §8).** TRACK_B_PROTOCOL.md (historical material retained outside this snapshot) is the pre-registration draft. It now includes C3 (C1 plus lint and one correction turn), controlled by C1-R (the same turn without lint). evaluations/togomcp/README.md (historical material retained outside this snapshot) is the environment plan. The official TogoMCP repository is cloned read-only, pinned at `847a90a`, under the git-ignored `.local-eval/`. Nothing was installed or executed. The M2c adapter correction moved the guard-set observation from an unchecked trap into `teaches`.

- **Question set:** 45–60 questions, written before any condition is run, across three categories with at least 15 each: unseen compositions of individually documented relations; undocumented graph regions; relationships changed between the documented state and the snapshot variant. The moved-bridge case is an initial example.
- **Conditions:** C0, TogoMCP with existing MIE; C1, MIE plus Ariadne Findings via the projection; C2, MIE plus a matched amount of extra static context; C3 (optional), C1 plus lint. All use the same model, snapshot, questions, tool-call and token budgets.
- **Leakage rule:** Ariadne never sees held-out questions, reference answers or task-specific solution hints during learning. It may, and is expected to, discover underlying relationships that later help answer them. Question compositions and task-specific solutions are held out, not every structural component. The baseline MIE and C2 material are checked the same way.
- **Metrics:** correctness against independently established, human-reviewed reference results; query-construction errors by type; scope and provenance correctness; unnecessary query attempts; latency; tokens.
- **Analysis:** at least three runs per question per condition, paired per-question comparisons, results per category, explicit per-question regressions. No improvement, or harm, is a valid result.

**Exit:** the user approves the design, budgets and cost estimate.

#### B1 — Frozen local snapshot and reference answers

A hash-pinned GlyCosmos subset served by a local SPARQL engine, plus a changed variant. The data source (an existing extraction bundle, a new extract, or both) is a user decision.

**Exit:** the snapshot is reproducible; every reference answer is reproduced from its stored query on the snapshot; the question set passes the leakage check.

#### B2 — Ariadne learning phase on the snapshot

Needs M1c, M2, and graph-scoped probing over HTTP qualified against the local endpoint only. HTTP sources reject graph-scoped plans today.

**Exit:** Findings rest only on receipts from the snapshot; learning budgets are recorded; no leakage is found; the projection and lint are produced.

#### B3 — Feasibility pilot (about 10 questions)

TogoMCP runs against the local endpoint through its existing endpoint configuration, with only the tools needed for the evaluation enabled. The pilot establishes whether the harness works, whether costs are acceptable, and whether obvious problems emerge. A small or statistically uncertain difference is not evidence that Ariadne is or is not effective.

**Exit:** all conditions run end to end under equal budgets, metrics are captured, and a go/no-go recommendation for B4 is made from feasibility, error analysis, cost and the strength of the observed signal.

#### B4 — Full run

**Exit:** all pre-registered runs are complete and their data retained.

#### B5 — Report

**Exit:** results per category, including regressions, effect sizes with uncertainty and cost per condition. Claims of usefulness are limited to what the data supports.

### Approval gates

| Gate | Needs explicit user approval |
| --- | --- |
| M0.5 | Creating the local baseline as above |
| M1a, M1b, M1c | Plan structure approved; each stage is reviewed before the next begins |
| M1d | Retiring Stage 4 curated discovery after parity passes |
| M2 | Export contract, lint scope and MIE projection |
| B0 | Evaluation design, budgets and cost estimate |
| B1 | Snapshot data source, including any remote extraction; running a local SPARQL engine |
| B2 | Graph-scoped HTTP probing against the local endpoint only |
| B3, B4 | Running third-party software (TogoMCP); model provider, credentials and spending |
| External contact | Contacting TogoMCP or other maintainers (deferred) |

## Stage gates throughout

- Code-size estimates are advisory. No size target excuses deleting an invariant, weakening tests or narrowing an intended capability; simplify the implementation or stage the work instead.
- Do not add a new LLM call when a deterministic function or retrieved validated observation suffices.
- Unsupported meaning is an acceptable result. Falling back to raw model-authored executable text is not.
- Do not replace scientific ambiguity with a confidence threshold or user rating.
- Retain negative qualification results and test against independently authored expected meaning.
- Every reusable discovery must have a concrete invalidation story before activation is implemented.
- Schema migrations must be explicit. Old records can remain inspectable even when their plans are no longer executable.
- Stop each stage when its exit criteria pass; the existence of this plan does not authorize unrequested implementation.
