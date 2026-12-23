# Ariadne architecture proposal

> **Intent:** Ariadne's project intent is defined in the approved project charter. This document is architecture and design. Where it conflicts with the charter, the conflict is listed in the charter's open conflicts; it is not resolved here.

Status: **PROPOSED runtime architecture; Stages 1–5 complete at their scoped local gates; the version-one cold-start Explore slice is not started.** 2026-10-08. Implemented subsets and evidence-backed reductions are recorded in the stage reports, including STAGE_5.md. The focused product-shape delta governs mode, UI, storage-retention and progress details where this proposal differs.

> **Revision 2026-10-12.** The charter now centres persistent, evidence-backed structural learning for external consumers, with Ask as a focused consumer and proving ground, and two separate evaluation tracks. This document carries that revision in §1 (purpose), §4 (gap-driven exploration), §7 (Findings), §9 (graph scope), §10 (interoperability contract), §14 (invariants), §17 (evaluation tracks), §18 and §20. Everything added by the revision is **proposed**. The only related code is the offline graph-scope slice on the unmerged `feat/graph-scope-core` branch.

> **Revision 2026-10-14 (charter amendments A1–A8).** The charter now names two beneficiaries (providers and researchers or AI systems), a portable Core and a continuously available Service on the same Core, document auditing, and bounded graph-level profiling with stated evidence strength. This document carries that revision in §1 (Core and Service) and §10 (document auditing). Everything added is **proposed**; no code implements it yet.

> A grounded natural-language investigation runtime where language models propose semantic intent and hypotheses, while evidence, validation, and execution remain external and inspectable.

**The model proposes; the runtime resolves.** Start with one Python package, one bounded state machine, two replaceable interfaces, a typed semantic algebra, and a local evidence store. SPARQL is the first adapter. A question and an autonomous reconnaissance objective enter the same runtime; they differ in their completion criteria and budgets.

This document supersedes the initial query-generator-only framing. Source review distinguishes inspected implementations, historical test evidence and missing experiments. Implementation plan gives staged exit criteria. The architecture is a constraint, not a checklist: proposed later operators, fields, interfaces and lifecycles below must not become placeholders merely because they appear here.

## 1. Purpose and non-goals

**Revised purpose (charter §1, 2026-10-12).** Ariadne's central job is to build, validate, maintain and expose an evidence-backed operational understanding of unfamiliar sources, and to make other systems more effective with it: NL-to-SPARQL systems and MCP servers, modeling and ETL tools, and developers. Ask is a focused consumer of that knowledge and the proving ground for it, not a general-purpose NL-to-SPARQL application. Ariadne delegates mapping generation, transformation execution and RDF materialization to existing tools and supplies the evidence-backed interoperability knowledge they lack. The rest of this section still applies, read through that purpose.

Ariadne develops an inspectable, versioned **operational source model** of the particular data source it is connected to and uses that model to improve semantic grounding and query construction over time. Answering questions and investigating missing knowledge are uses of this model; Ariadne is not limited to NL-to-SPARQL conversion or schema inventory. It resolves entities, qualifies populated relations and useful paths, consults relevant domain material, compiles supported plans, and returns results with their limitations and provenance.

**Ask consumes the operational source model. Explore improves it.** Explore is bounded experimentation against a configured data source to reduce uncertainty and improve Ariadne's query-planning knowledge. Ask may invoke the same investigation when a specific requirement is missing; neither mode initiates perpetual crawling.

Three knowledge layers remain distinguishable:

| Layer | Contents and authority |
| --- | --- |
| Universal competence | Ariadne's operating contract, universal SPARQL principles/failure modes, and evidence/recon discipline. Language guidance helps proposals; only runtime-enforced contracts grant authority. It contains no active-source mappings. |
| Configured knowledge | Project/admin documentation, researcher-contributed documentation and notes, domain references/textbooks, reviewed semantic mappings, identifiers/seeds, registered skills and operational guidance. Kind is separate from review/trust. Preserve attribution, origin/version and review status; supplied text is not an observation of the populated source. |
| Learned source knowledge | Retained observations and eligible validated discoveries about the particular source, including supported semantic realizations and planning limitations. A model hypothesis or imported assertion does not become an observation by being persisted. |

These are separately versioned inputs and records, not three engines or stores. Each can be replaced independently within the accepted runtime contract. Independence does not erase dependencies: changing configured support or universal validator semantics can make learned discoveries ineligible. Preserve attribution when a learned mapping combines observed occurrence with configured meaning support. Domain knowledge remains outside the core, models remain replaceable, and bounded context includes only relevant eligible knowledge.

Ariadne must distinguish a vocabulary's declared meaning, its actual use in a source, and the user's intended meaning. An ontology can propose a search target; it cannot establish that the populated graph contains it. Observed co-occurrence cannot establish biological causation or identity.

**Core and Service (revision 2026-10-14, proposed).** The Core is this single-process runtime, its evidence store and its library and CLI. The Service is a deployment of the same Core that stays available and exposes it through APIs, MCP and a human-facing interface; it adds no second store and no second authority model. Continuous availability is a deployment property, not continuous probing: every investigation is still an authorized, bounded run (charter invariant 5). Audit scheduling belongs to the Service; an external scheduler may execute it, while providers configure, inspect, pause and budget it through Ariadne.

Version 1 is a single-process, read-only runtime. It is not an unrestricted autonomous agent, ontology reasoner, data warehouse, authentication platform, model-training system or framework for arbitrary tools. Bounded autonomous investigation of an unfamiliar RDF source's populated structure is in scope; exhaustive schema inventory and unbounded crawling are not. It does not promise complete graph discovery, universal natural-language understanding, scientific entailment checking or arbitrary SPARQL support. Unsupported meaning remains explicit and may require clarification.

Modeling and ETL support is limited to evidence-backed guidance: identifier schemes, validated join paths, graph layouts, model-gap reports and competency questions. Generic mapping generation, transformation execution and materialization are delegated (charter). Portability means replacing source/domain configuration and provider adapters while preserving contracts. It does not mean that every source supports every operation or that every model interprets equally well.

## 2. Components and strict boundaries

Logical responsibilities are distinct without requiring a package or class for each.

| Owner | Responsibilities | Forbidden authority |
| --- | --- | --- |
| Runtime | Request lifecycle, budgets, approved state transitions, cancellation, scheduling and answer completion. | Inventing facts or silently changing the question. |
| Interpretation, through ModelProvider | Propose intent, alternatives, hypotheses or a plan amendment in typed form. | Creating evidence, resolving identity conclusively, selecting arbitrary URLs or mutating state. |
| Planning | Resolve semantic symbols against eligible profile entries and evidence; calculate missing requirements; choose a supported plan or probe. | Treating a model assertion or a label match as a verified binding. |
| Evidence store | Preserve observations, document excerpts, derivations, revisions and the reusable profile; retrieve bounded relevant material. | Turning text into executable instructions or promoting a hypothesis by popularity. |
| Validation | Check types, bindings, evidence obligations, policy, capability envelope, budgets and result/answer contracts. | Treating a syntax check as semantic or authorization proof. |
| Executor adapter | Lower a grounded plan, check its backend realization, execute an admitted request, decode and validate the response. | Widening scope, changing the question, choosing an unregistered endpoint or approving itself. |
| Configuration/composition root | Load registered sources, capabilities, provider, policy and domain material; construct dependencies. | Letting model output register code, policies or trusted resources. |

Interpretation and planning share record types but not authority. Compilation and transport share an adapter but remain separate calls, with admission between them. Validation has a generic layer and backend-specific checks; there is no central validator containing SPARQL, SQL and every future protocol.

An admission pipeline is:

```text
proposal → type check → grounding/evidence check → policy and capability check
         → adapter compilation → realization check → durable admission record
         → dispatch → response check → evidence commit → answer check
```

Every reconnaissance probe uses the same pipeline. No privileged “discovery query” bypass exists.

**Reduction:** no separate interpreter service, planner service, recon engine, cache service, policy server or plugin manager. Most boundaries are pure functions over immutable records. Only `ModelProvider` and `Executor` need replaceable protocols in version 1; the evidence store is one concrete implementation.

## 3. Central data model and semantic IR

### 3.1 One semantic tree, progressively resolved

Avoid separate copies of intent, logical query and grounded logical query. Use a versioned semantic tree plus a resolution table and requirements. A `GroundedPlan` is a checked, immutable snapshot of that tree with resolved handles and evidence, not a second independently authored meaning.

| Record | Minimum content |
| --- | --- |
| Request | ID, question or reconnaissance objective, selected sources, externally supplied principal/scope, answer preferences and budget. |
| Intent | Schema version, semantic tree, question-span references, requested answer shape, explicit assumptions and alternatives. |
| Requirement | Derived missing obligation: kind and target. Add further content only when an actual resolution case needs it; no separate lifecycle record is required. |
| GroundedPlan | Intent hash, immutable tree/resolutions, selected capability, source/view binding, dependency versions, fulfilled obligations and remaining answer caveats. |
| CompiledRequest | Plan hash, adapter/version, exact payload and its hash, required features, effective resource scope, cost class and expected result schema. |
| Admission | Runtime-issued binding of request hash, source/view, policy revision, dependencies, remaining budget and expiry. Not model-writable. |
| Observation | Acquisition, validated payload reference, source/document scope, time, method, completeness and validation findings. |
| Discovery | Typed reusable statement, support/refutation links, applicability, validation recipe and lifecycle. |
| Answer | Structured claims or result table, evidence locators, scope, limitations and completion status. |

The model proposes an `Intent` or a narrow amendment, never an authoritative `GroundedPlan`, `Admission` or `Observation`. Unknown fields and unknown IR versions fail validation. Runtime IDs, provenance and timestamps are assigned outside the model.

Preserve whether each intent constraint was stated in the question, clarified by the user, introduced by a named domain rule, or inferred by the model. These are provenance categories, not correctness scores. An inferred constraint that materially narrows the question must not masquerade as the user's own requirement. Request-local references such as `entity_1` can identify candidates in model context; deterministic lookup maps them to source-scoped identities, rejects unknown references and expires the mapping with the request. This avoids asking a model to transcribe opaque identifiers without weakening identity checks. These two ideas are informed by the GEAS design review, not a dependency on GEAS.

### 3.2 Types and operators

Use a small, typed relational calculus/algebra with named, lexically scoped variables. The following is design notation, not a production grammar:

```text
Term       := Variable(id, type) | Literal(value, type) | EntityRef(source, key)
Symbol     := Mention(text, span, expected_signature) | Resolved(handle, signature)
Formula    := TypeIs(term, concept)
            | Rel(relation, named_arguments)
            | Compare(operator, left, right)
            | All(formulas) | Any(formulas)
            | Exists(bindings, formula)
            | NotExists(bindings, formula, observation_scope)
Selection  := Select(bindings, formula)
Result     := Project(selection, fields, distinct)
            | Aggregate(selection, group_keys, measures)
            | Boolean(formula)
AnswerSpec := shape, ordering, requested_limit, coverage_requirement
```

Concepts and relation names are semantic handles, not RDF class IRIs or predicate strings. Named arguments permit a relation such as `measurement(subject, value, unit, context)` without forcing it into a binary triple. Source-specific realization belongs to the adapter mapping. A concept can be realized by a tested population query rather than `rdf:type`.

Primitive types are entity references, string, boolean, integer, decimal, date/time and explicitly tagged source terms. Preserve original lexical form, datatype and language in source terms; a numeric comparison uses an explicit typed conversion, never destructive normalization of evidence. Entity references are source-scoped; an RDF blank-node reference is additionally scoped to its acquisition and cannot be cached as a persistent cross-query identity.

Relations have input/output signatures and explicit direction/roles. Comparisons are an enumerated supported set with defined type compatibility. Conjunction shares already bound variables; disjunction must produce compatible result bindings. Existential variables cannot escape their lexical scope. Non-projected witness variables do not silently inflate distinct-entity counts.

Required fields and variables must be bound before execution. A missing returned field is a result-validation issue, not evidence of negation. Optional enrichment and arbitrary expression languages are deferred. Presentations can display unavailable enrichment without inventing a nullable logical operator.

### 3.3 Quantification, negation and multiplicity

- **Existential:** bind witnesses with `Exists`; retain enough witness evidence when a claim requires it.
- **Universal:** represent a restricted domain and body as an intent extension, `ForAll(x, domain, body)`. Lowering to no-counterexample requires a qualified finite observational scope and complete evaluation. It is deferred from the first compiler; no implicit “all entities in reality.”
- **Negation:** `NotExists` means no matching record in the explicit queried view under the recorded execution conditions. It does not mean the fact is false in the world. Real-world negative claims require additional completeness evidence or clarification.
- **Counts:** a future measure must explicitly choose distinct entities, distinct tuples or observations. Counts remain deferred beyond the Stage 4 positive-witness proof; the first compiler must stay within the Stage 1 subset. A join's duplicate rows must not change a distinct-entity count.
- **Aggregation:** future group keys and input populations must be explicit. Min/max and sum/mean need separately justified contracts; sum/mean also require explicit units and multiplicity. A result limit after aggregation does not bound aggregate computation. No aggregate operator exists in Stage 1.
- **Unknown:** unresolved identity, relation, scope or completeness is a `Requirement`, not a false predicate or a guessed constant. Contradiction and missing knowledge remain different states.
- **Answer coverage:** “give examples,” “list all,” “how many” and “does any exist” impose different obligations. A runtime row cap cannot silently turn “all” into “all returned rows.”

Semantics are defined over a particular observed source view. Backend lowering must preserve the selected multiplicity, binding and comparison behavior. A small test-only evaluator gives these operators an executable reference meaning independent of SPARQL.

### 3.4 Requirements are the investigation boundary

Stages 1–4 derive `entity_identity`, `relation_binding` and `interpretation` requirements without lifecycle machinery. Additional obligations such as population binding, path witnesses, domain meaning, capability behavior or coverage may be added only for a demonstrated case. Supported, contradicted, unavailable and stale describe resolution outcomes; they do not require a status framework. Deterministic validators decide sufficiency. Model confidence is neither a validator nor a promotion threshold.

Structural requirements can be discharged mechanically. Domain interpretations generally need a curated mapping or cited definition plus evidence of populated usage. The validator can establish that these supports exist and meet a declared rule; it cannot prove that arbitrary scientific prose entails an interpretation. Ambiguous cases require user clarification or remain explicitly provisional.

Planning returns one of three outcomes: ready plan, prioritized missing requirements, or unsupported/clarification. This same return type drives question answering and recon.

### 3.5 Example: grounded meaning before syntax

Question: “Which glycans have recorded human associations?”

```text
Select(g: Entity,
  All(TypeIs(g, Mention("glycan")),
      Rel(Mention("recorded organism association"),
          subject=g, organism=Mention("human"))))
AnswerSpec(table=[g], distinct=true, coverage=examples)
```

The runtime must resolve “human,” establish which population realizes “glycan,” and distinguish direct organism annotation from a contextual association. Suppose a profile contains a **synthetic illustrative** two-step mapping `glycan → source record → organism`. It must carry observed path witnesses and separate support for interpreting that path as the requested association. Merely finding two connected predicates is insufficient.

The adapter expands the approved relation mapping into joins with fresh internal variables, then compiles a bounded distinct projection. The answer says “recorded human associations,” cites the executed query and returned rows, and does not claim exclusive human origin. If the original question said “human glycans,” the competing readings may require clarification before this plan is selected.

### 3.6 What to take from compositional semantics

Borrow typed arguments, explicit scope, variable binding, substitution without variable capture, and compositional meaning. A reusable relation mapping is a typed parameterized expression; instantiation renames its local variables. This captures the useful operational part of lambda abstraction without a general lambda evaluator.

Liang, Jordan and Klein's DCS paper motivates compact logical forms with joins, aggregation and explicit treatment of scope. It is a useful representation precedent, not a proposal to adopt its learning algorithm. [Primary paper](https://aclanthology.org/P11-1060/).

**Decision:** use the small typed algebra above. Do not add higher-order functions, beta-reduction machinery, CCG, a theorem prover or a probabilistic semantic parser. A general lambda calculus would add expressiveness whose execution and evidence obligations we have not defined. Add operators only when a reviewed question cannot be expressed and its semantics can be tested.

## 4. One investigation and reconnaissance loop

A user request starts with interpretation. An Explore request starts with an explicit scope and planning uncertainty, such as “which supported candidate path realizes this relation around these configured seeds?” Both use the operational source model and then run:

1. Load an authorized view and pin the relevant source/profile identities. Retrieve relevant eligible discoveries and, if triggered, bounded domain excerpts.
2. Resolve available bindings and calculate the exact remaining requirements.
3. If requirements are satisfied, validate and execute the answer plan, or finish the requested recon report.
4. Otherwise select the next admissible observation that could discriminate among the remaining alternatives. Prefer cheap existing evidence, then deterministic probes, then a model-proposed hypothesis or amendment.
5. Reserve call/cost/time budget atomically; compile and admit the probe through the ordinary execution pipeline.
6. Validate and commit observations. Apply mechanical validators to candidate discoveries; leave unsupported interpretations pending.
7. Recompute the missing requirements. Stop, clarify or repeat under the original bounds.

The probe catalogue is deliberately small: entity candidates; scoped neighbors; predicate/type occurrence; a fixed bounded path witness; existence/counterexample tests; and endpoint feature checks against an approved fixture where available. It is data plus adapter functions, not a second agent.

A probe is grounded in its registered observation operation, source, scope and well-typed test inputs; its hypothesis need not already be true. For example, `observe_predicate_occurrence(candidate_key)` treats the key as a candidate to test, not as an established semantic relation. Its observation may discharge the original requirement. Keeping probe input validity separate from the claim under investigation avoids a circular requirement to prove a path before testing it.

Recon begins from configured seeds, known identifiers or a cheap scoped sample. Exhaustive class/predicate inventory and global counts can be expensive even with a small returned table. They are not default startup probes. An unfamiliar graph with no configured seed starts from a cheap sample, such as a small triple or graph-identifier sample, rather than a scan. Every cold-start probe is admitted, scoped to the authorized view and its graphs, and charged to the run budget; a LIMIT bounds returned rows, not server work. When no safe probe can be constructed, Ariadne asks for clarification or stops with an explicit limitation such as “insufficient starting scope”.

Probe priority is deterministic: resolve blockers first, prefer lower configured cost, favor probes that distinguish named alternatives, break ties stably. A model may suggest what a useful discriminator would be; it cannot authorize a more expensive probe. Avoid an elaborate numerical information-gain model in version 1.

Bounds include wall deadline, model calls/tokens/spend, executor attempts, rows, bytes, path depth, candidate/frontier size, rounds, per-endpoint concurrency and backoff. Retried, failed and rejected dispatched attempts consume budgets. Per-endpoint circuit breakers and rate limits apply across requests, not just inside one investigation. A LIMIT bounds output, not server work; cancellation may stop the client without stopping the endpoint. Do not launch a replacement expensive query while cancellation is uncertain.

Stop on satisfied obligations, ambiguity requiring the user, unsupported capability, policy denial, exhausted budget, repeated plan/probe fingerprint without new evidence, no eligible useful probe, conflicting required evidence, endpoint backoff or cancellation. Each stop returns a structured reason and the evidence collected so far.

Autonomous means progress without a person choosing every probe within an explicit run's scope and policy. It does not mean perpetual background discovery. Explore completes with observed evidence, validated improvements to planning knowledge, unresolved requirements and coverage limits. An inventory can be useful evidence for a requirement, but is not its primary objective. Stage 4 implements one finite candidate sweep. Version one requires bounded, adaptive, multi-step investigation (the implementation plan's cold-start slice); keep its planning as small as that slice needs.

### Gap-driven exploration (revision 2026-10-12, proposed)

Exploration is triggered reactively, by requirements from an unfamiliar question or a failed plan, or proactively, by an explicitly started run with an objective and budget (for example "revalidate stale bridge Findings" or "cover the joins needed by these competency questions"). Both use one selector and the ordinary admission pipeline. Nothing runs in the background.

Candidate probes come from a small catalogue of generic templates, extending the one above:
- graph occurrence (implemented on the graph-scope branch);
- scoped multi-graph neighbourhood;
- key-namespace occurrence;
- bounded path search with a fixed maximum depth and frontier;
- join witness between two roles;
- near-miss checks that test whether an applicability condition matters.

Templates contain no source-specific predicates, graphs or identifiers. Candidates are derived only from the requirement and from earlier probe results.

The first selector is deterministic:

```text
priority = value(requirement) × uncertainty(target) / expected_cost(probe)
```

Value reflects whether the requirement blocks a request and how many pending competency questions it would unblock. Uncertainty is highest for unknown targets, then stale, then sampled. Expected cost comes from probe kind, scope size and recorded endpoint behaviour. Probes whose fingerprint (kind, parameters, scope, source fingerprint) was already answered are skipped. Hard budgets, stable tie-breaking and the stop rules above apply.

Every decision is appended to an **exploration log**: the requirement, the candidate set with features, the selector name and version, the chosen candidate with its selection probability (1.0 while selection is deterministic), its cost and its validated outcome. The log supports later offline evaluation of learned rankers, contextual bandits or reinforcement learning. Such policies would be optional replacements for the selector: they may only reorder admissible candidates, and never bypass admission, budgets, scope or validation. Deterministic logs alone cannot support unbiased evaluation of alternative policies; any budgeted randomization needed for that is a separate decision. No learned policy is part of the current scope.

## 5. Fast path and investigative path

```mermaid
flowchart TD
    Q[Question or recon objective] --> I[Typed intent or explicit discovery objective]
    I --> G[Resolve against eligible evidence and profile]
    G --> K{Required knowledge available?}
    K -->|Yes| V[Validate grounded plan]
    K -->|No| B{Safe useful probe within budget?}
    B -->|Yes| R[Compile, admit and execute probe]
    R --> E[Validate evidence and eligible discoveries]
    E --> G
    B -->|No| S[Clarify or stop with findings]
    V --> C[Compile and verify realization]
    C --> X[Admit and execute]
    X --> O[Validate result and coverage]
    O --> A[Answer with evidence]
    O -->|Discrepancy, budget remains| G
```

A fresh, applicable grounded relation pattern should go directly to compilation after intent interpretation. Reusing it does not require re-running its discovery probes. Authorization and dependency/freshness checks still run every time.

A zero result is an observation about that execution. It can trigger tests of identity, direction, type constraints, scope and source health. It cannot trigger silently dropping constraints until some rows appear. A revised interpretation produces a new intent revision and preserves the original question; a material semantic change needs clarification.

The result loop carries its own already-counted attempt fingerprint and shares the investigation budget. This prevents answer execution and recon from bouncing forever.

Persist only a small lifecycle: `new → resolving → ready → executing → assessing`, with `assessing → resolving` when further evidence is justified. Terminal/suspended outcomes are `answered`, `recon_complete`, `needs_user`, `stopped` and `interrupted`. A resumed request preserves consumed budgets and decisions; additional budget is an explicit new allowance. Model responses describe proposed content, never a lifecycle transition to apply directly.

## 6. Evidence and provenance

Use one local SQLite database for structured records, profile revisions and bounded document retrieval, plus files for retained evidence payloads. The product-shape delta separates persistent discovery support from expiring Ask query artifacts. SQLite is in the Python standard library; no service or ORM is required. Bounded local retrieval can use FTS5 where available, with a simple lexical fallback. JSON export keeps runs inspectable outside the application.

Write and fsync a payload before committing its referencing transaction. Crashes may leave unreferenced blobs, but cannot commit a reusable discovery whose payload was never retained. State, admission consumption, observations and profile activation use database transactions. Reports are derived views. Never infer state from a chat transcript.

An observation records:

- Source ID, effective view/scope and authorization partition; endpoint identity/configuration digest and any source release/revision signal.
- Acquisition time and method; exact compiled request, input parameters, adapter/compiler versions, admission ID, status and response metadata.
- Retained payload hash and encoding; validated projection/row or field locators; sampling, limits, pagination and truncation/partial-result status.
- Validation rule/version and its outcome; the hypothesis or requirement being tested; dependencies on earlier evidence.
- For documents: material ID, edition/version, original and extracted-text hashes, extraction-tool version, page/section/span locator and exact excerpt hash.

Keep three distinct records: a direct observation, an interpretation/hypothesis referencing observations, and a mechanically derived fact with a named transformation and support links. Referencing a valid evidence ID does not prove entailment. General model-written prose is never automatically promoted as an observed fact.

Answers use a structured table or claim list with evidence locators and bounded coverage. Default prose is a deterministic rendering of these records. Optional model-written narrative is a visibly interpretive supplement; it cannot add authoritative claims, invent references or replace the structured result. A model-based “fact checker” is not an authority boundary.

Evidence and provenance can contain private data. Retrieval, cache lookup, exports and answer citations enforce the same access partition as source access. External model providers may only receive context permitted by the domain profile's data-egress policy. Secret headers are not stored; redaction of retained data is explicitly recorded. Hashes describe the retained representation, not an imagined unredacted original.

**Caller-scoped authorization (user requirement, 2026-10-13; partly implemented).** The model is an untrusted query proposer, never an authenticated data principal. It never receives or holds user credentials. Execution uses the authenticated user's effective permissions through a trusted gateway (for TOHSA, AAII), which stays the authoritative enforcer of allow/deny rules, graph scope, purpose and project restrictions. Ariadne fails closed when effective authorization cannot be established. Findings, lint diagnostics, caches and exports disclose nothing outside the current caller's authorized view. Knowledge discovered under one authorization becomes visible to another caller only if all of its source graphs are within that caller's own authorization, and never executable without independent authorization. A model-proposed query cannot widen scope, and a lint result never bypasses execution-time enforcement. What is implemented today: the source object carries the caller's view and authorized scope, and the knowledge package and lint read only through it (see [SPARQL_LINT.md](SPARQL_LINT.md#caller-scoped-authorization)). Purpose, project and per-user identity are not modelled yet.

Replay means re-evaluating a recorded plan and validator against retained artifacts. Re-execution means contacting a source again. Exact re-execution reproducibility requires an available immutable source snapshot. Mutable endpoints allow reproducible procedure and historical evidence, not a promise of identical future results. Neither hashes nor pinned model settings guarantee factual truth or deterministic future model output.

## 7. Operational source model (persistent profile)

The persistent source profile is the **operational source model**: inspectable, versioned planning knowledge backed by retained observations, configured support and eligible discoveries in the evidence store. It helps choose semantic realizations, preserve constraints and multiplicity, qualify executable constructions and decide which uncertainty needs observation. It is not merely a schema cache, an embedding model, a prompt diary or an opaque second model. Ask reads applicable knowledge; Explore improves it through bounded experimentation. Human-readable notes are derived views, not another authority.

Permitted future learned knowledge is listed below; this is not an implementation checklist. Stage 4 implements only witnessed relation/path mappings with separate curated meaning support. Raw observations and hypotheses remain distinguishable from reusable validated conclusions.

| Kind | Supported statement | What it does not establish |
| --- | --- | --- |
| Entity resolution | This identifier or reviewed contextual rule resolves this mention under this namespace/view. | Global identity from matching labels. |
| Population/predicate occurrence | This pattern had witnesses in this source view at this time. | Complete schema, mandatory fields or universal typing. |
| Semantic path | A typed relation mapping has structural witnesses and separately recorded meaning support. | Meaning from topology alone, or validity for every instance. |
| Multiplicity and term/graph roles | A qualified construction has observed duplicate-witness, datatype or default/named-graph behavior under a stated view and method. | Universal cardinality, casual datatype normalization or unchanged behavior in another dataset/inference regime. |
| Endpoint behavior | A named feature/probe had a particular result under recorded engine/config conditions. | Full conformance from an advertised capability or one successful query. |
| Query pattern | A parameterized, supported plan passed named fixture/competency checks with explicit applicability. | Arbitrary executable text or an unrestricted query macro. |
| Limitation | A bounded probe failed, was unsupported or contradicted a proposed mapping. | Permanent absence everywhere. |

Every reusable discovery must answer: **what is asserted; what supports it; where/source/view/revision it applies; when/how it was observed and validated; its dependencies; what makes it stale or invalid; and how it can be rechecked.** Use typed statements/mappings, evidence references, acquisition/validation method and version, applicability, dependency checks and bounded recheck inputs. Positive support, negative qualification findings and contradictions retain their distinct scope. No uncalibrated confidence score replaces these answers. Obtain details from supporting receipts where possible instead of duplicating fields in every record.

Versioning can be discovery IDs and retained statement/support versions plus source/configuration digests; it does not require a separately materialized global model revision. Stage 4 uses active/revoked records and derives ineligibility from source, profile and evidence checks. Keep that smaller design: stale/disputed can be eligibility outcomes rather than mandatory persisted lifecycle states. Revalidation and revocation are normal operations; successful rechecking may create a new supported discovery while preserving historical statements and evidence. A model can propose a candidate but cannot activate it.

Validation recipes name built-in validators and bounded probe templates with typed parameters. They are inspectable data, never generated Python, arbitrary SPARQL or a second programmable rule engine. Old answers retain their original support and show when that support was subsequently revoked; historical text is not silently rewritten as if it had never been issued.

Activation requires retained validated acquisitions, successful kind-specific checks, matching access/source scope, sufficient meaning support for semantic mappings, and an explicit freshness rule. Runtime-validated structural findings (observations and patterns) can guide subsequent investigations and structural Ask requests without operator promotion. Reuse requires appropriate source/view and named-graph scope, current eligibility and freshness, retained evidence and revalidation. Structural reuse never automatically establishes scientific meaning, universal applicability or trusted status. The evidence and validation requirements for each structural kind belong in this section and must be defined before the cold-start slice is implemented. Promotion to a trusted scientific interpretation, trusted semantic mapping or other elevated-authority resource requires operator approval; semantic interpretations that lack a curated rule or defensible domain support remain candidates for that review. Administrator approval records an accountable assertion; it does not convert it into an empirical measurement. Arbitrary user ratings and conversational agreement have no promotion power.

Invalidate on source release/view or relevant endpoint configuration change, dependency revocation, material revision, validator/compiler incompatibility, explicit administrator action or contradictory new evidence. Ordinary references and checks in the same store suffice; a revoked dependency makes dependent paths/plans ineligible without a reverse dependency index or cascade engine. Re-check dependency validity before dispatch. A running result cannot silently activate discoveries under a changed source revision. Rechecking is a newly admitted, bounded observation run, never silent replay of interrupted execution.

**Endpoint URL is not source identity.** Preserve logical source, effective view/access partition, dataset revision, relevant configuration and inference regime where available. One URL can expose different views/revisions; different URLs may expose the same source. Treat these as applicability distinctions using ordinary configuration and evidence fields as needed, not a premature identity framework. Stage 4's exact SourceView, canonical local snapshot hash and curated-profile digest establish only local-fixture eligibility; they do not solve remote revision or inference-regime identity.

Many public endpoints expose no reliable revision token. Mark the revision unknown; use time-bounded eligibility and targeted revalidation for consequential reuse. TTL is a staleness policy, not proof the graph is unchanged. Negative observations expire conservatively and are never generalized beyond their recorded scope. A request requiring strong snapshot consistency must stop if the source cannot provide it.

Stage 4 demonstrates **unknown → investigate → validate → retain → reuse → invalidate/revalidate** for configured candidate paths: the first Ask uses two probes and one final query; reuse uses only one final query; revocation restores two probes before the final query. Each Ask makes one scripted provider call; independent Explore makes none. Changed source/profile or revoked support also prevents reuse. This is a scoped operational-model improvement, not proof of arbitrary discovery, live-model effectiveness or novel composition of several learned mappings. No weights or prompts train themselves.

**Reduction:** entity caches, endpoint profiles and semantic-pattern caches are indexed kinds in this one profile. Do not create three independent stores or a separate knowledge graph containing Ariadne's beliefs.

### Findings: the unit of persistent structural learning (revision 2026-10-12, proposed)

A **Finding** is a typed, scoped structural claim with a recipe that can re-check it:

```text
Finding = (kind, claim, evidence class, applicability, scope, recipe, evidence receipts, dependencies, supersedes)
```

| Kind | Claim |
| --- | --- |
| `occurrence` | A predicate or class has witnesses in stated graphs of a scope. |
| `path` | A semantic handle is realized by hops with per-hop graph sets, guards, datatypes and observed multiplicity. |
| `bridge` | Roles of two entity types join through an identifier scheme or shared node, with observed quality. |
| `scheme` | An identifier pattern or IRI template for an entity type. |
| `behavior` | An endpoint or engine behaviour under recorded conditions. |
| `absence` | No witness for a pattern within a stated scope and fingerprint. |
| `trap` | A near-miss variant fails silently in a stated way. |

**Evidence class** is explicit and limits how the claim is worded:
- `witness`: at least one instance exists.
- `sampled(k of n, method)`: k of n examined anchors satisfy the pattern, with the sampling method and any known bias (for example index-order samples).
- `exhaustive(scope, fingerprint)`: the pattern was evaluated completely within the stated scope and content fingerprint.

Two anchors produce a witness or sampled Finding about those anchors, never a universal relationship. **Applicability conditions** (class, namespace or other guards) are recorded only together with near-miss evidence that they matter; they are observations, not normative requirements. **Semantic meaning** is a separate `interpretation` record created only by an operator decision. Findings never carry it.

**Eligibility.** A Finding is reused only if all of these hold:
- it rests on validated receipts in this store;
- its scope is within the current authorized view;
- it is fresh (below);
- its dependencies are eligible;
- no unresolved contradiction exists;
- it is not revoked;
- when a use needs meaning, an approved interpretation exists. Otherwise the use is labelled structural.

**Freshness.** Local snapshots have per-graph **content fingerprints**. An unchanged fingerprint is evidence that content is unchanged, and a change invalidates only Findings whose scope includes that graph. Remote sources usually offer only **indicators**: triple counts, declared modified dates, VoID or service-description values. A changed indicator invalidates. An unchanged indicator yields only "no change detected"; such Findings still expire after a stated period and are revalidated, by re-running their recipe, before consequential use. Re-running a recipe revalidates only that claim.

**Lifecycle.** Persisted: the request and its requirements; the exploration log; receipts; assessments, including inconclusive and negative results with their scope; Findings and their status history; the Finding versions each plan or answer used; supersession and invalidation records. Transient: model context, candidate rankings, and unchosen candidate payloads beyond what the log records.

**No reinforced mistakes.**
- Returned rows, reuse counts, popularity and user approval never change a Finding's status.
- A plan that returns no rows does not create an `absence` until a dedicated probe confirms it within scope.
- A report that an answer was wrong marks only the Finding and plan versions it used for review. Their recipes are re-run, and a Finding is superseded only if the recheck contradicts it.
- Model-proposed relations are hypotheses that select probes. They never become Findings themselves.

**Planning knowledge versus results.** Findings, and compiled-plan templates keyed by intent shape and Finding versions, form the reusable planning knowledge; each use is still admitted. Query results are not cached or exported by default.

**Relationship to existing records.** Findings reference existing receipts and observations; they do not replace them. The Stage 4 curated discovery path remains until a ported behavioural-parity suite passes on the new mechanism and its retirement is approved separately.

**Configured path witnesses and Interpretations (user-approved 2026-10-13; foundation implemented, not yet used by Ask or Explore).**
- **Path Findings.** A `path` Finding records an operator-configured, role-typed candidate path tested on configured seeds in one plain local graph. Its scope uses `GraphScope`'s `local` mode, never named graphs or an endpoint union. Its freshness is the strong content hash of the copied local snapshot, which a remote descriptor can never match. One supporting seed is witness-level evidence; two or more are sampled. Neither claims the path holds for other entities. Autonomous bridge discovery keeps its two-anchor rule.
- **Interpretations.** An `Interpretation` records a named relation's typed roles, its meaning, the realizing path Finding and its authority:
  - `configured`: a trusted curated profile, bound to the profile's digest;
  - `operator`: an explicit operator decision.

  A model may be recorded as proposer but can never approve. Interpretations exist only where a relation needs investigated evidence or explicit approval; fixed profile relations stay plain configuration.
- **Using meaning.** Meaning is usable only when all of these hold:
  - the authority is current, and the profile is unchanged for configured meaning;
  - reviewed document support is valid;
  - the realizing Finding is structurally eligible;
  - no competing interpretation realizes the relation differently.

  An Interpretation never strengthens evidence, overrides failed eligibility or widens scope.
- **Consolidation (done at M1d, 2026-10-13).** These records replaced Stage 4's ASK-witness `Observation` and the semantic part of `Discovery`, so there is one structural-evidence mechanism and one semantic-authority mechanism. The old records stay readable but carry no authority.

## 8. Model-provider abstraction

One protocol: `propose(task, bounded_context, expected_schema, call_budget) → ProposalEnvelope`.

Tasks are interpretation and, only when useful, hypothesis/plan amendment. The envelope includes parsed proposal or typed failure, provider/model identity, usage, finish reason and artifact references. Runtime validation remains independent of provider-native structured output. Plain schema-constrained JSON is the portable baseline; native constrained generation is an adapter optimization.

Local inference, llama.cpp-style serving and hosted API providers each translate this contract into their transport. The runtime never imports vendor SDK types or assumes a vendor's tool-calling format, conversation history or reasoning mode. Credentials, retries and response-size limits stay in provider adapters; retries remain visible to and bounded by the runtime budget. Provider output cannot call tools directly.

Capability differences are explicit: context budget, structured-output support, cancellation and usage reporting. Unknown monetary cost prevents dispatch if a hard spending cap cannot be conservatively enforced. A provider failure does not silently switch private context to a different provider.

Use a deterministic scripted provider for contract tests. Swapping models changes quality and latency; it cannot expand permissions, accepted IR operators or execution authority. An exact replay may bypass interpretation using the recorded intent; ordinary new language generally still needs a model call.

## 9. Executors, capabilities and deterministic compilation

One `Executor` protocol has three lifecycle operations:

| Operation | Result | Boundary |
| --- | --- | --- |
| `prepare(grounded_plan, authorized_view, limits)` | CompiledRequest or Unsupported with unmet feature requirements. | Pure lowering/validation; no network side effects. |
| `execute(compiled_request, admission)` | Bounded raw response envelope. | Reject mismatched/expired admission; registered transport only. |
| `validate_result(compiled_request, response)` | Typed result, validation/coverage metadata, or failure. | No profile promotion or runtime mutation. |

Backend realization verification runs after preparation and before admission. It may be an internal pure adapter function; it need not become a third public protocol. Contracts and tests must inspect the actual compiled payload, not just trust self-reported scope metadata. Code is trusted local code, not sandboxed third-party plugins; these Python interfaces do not provide process isolation.

In a local single-operator deployment, the authorized view comes from trusted administrator configuration and endpoint credentials. In a shared/private deployment, identity and effective access come from a trusted upstream authorization boundary; the question cannot supply its own principal or graph permissions. Version 1 does not implement that identity service. Admissions are immutable runtime records checked against persisted state, not cryptographic tokens or a substitute for endpoint access enforcement.

The capability registry is configuration loaded at startup. Entries describe semantic operation/signature, executor binding, accepted input and output types, required evidence, source/view, effect class, policy constraints, cost class and versions. Runtime eligibility is the intersection of configured permission, adapter support and sufficient observed/qualified behavior. Advertisement and observation never grant authorization.

A missing requirement can match a registered capability by signature and scope. Zero matches produces unavailable; multiple eligible matches use an explicit configuration priority or require clarification. The model can suggest the desired information, not freely browse and invoke a tool catalogue. Capability results pass the same result/evidence gates.

For example, a grounded organism identifier may leave a current classification requirement that the graph cannot satisfy. A registered taxonomy lookup could satisfy it with a typed input and provenance. Without a validated identifier mapping the tool is ineligible. Sending private graph identifiers to a public tool also requires permitted egress.

Future MCP is an adapter from selected registry entries to a pinned tool name/schema/server. Server descriptions and tool annotations are untrusted claims; local policy controls effects and permissions. A schema change invalidates preparation. REST, SQL, Cypher and fixed local tools follow the same interface. Generic shell execution, arbitrary URLs and automatic tool installation are excluded. All version-1 capabilities are read-only; effectful actions require a later explicit approval/idempotency design and cannot be enabled by a configuration flag alone.

MCP remains an optional external adapter or facade on top of the standalone runtime. Neither the internal IR, operational source model nor investigation loop depends on MCP client/server types, tool descriptions or transport. Removing that integration must leave Ask/Explore functional.

### SPARQL lowering

Use deterministic compilation for the admitted subset: grounded population/relation patterns, finite joins, compatible unions, comparisons, existence, supported scoped non-existence, distinct projections, supported grouping/counts and ordering/limits. Relations expand through typed, versioned templates whose terms and placeholders are serialized safely. User strings are never inserted as SPARQL fragments. Template-local variables are freshly allocated.

SPARQL-specific planning holds RDF terms, triple patterns, graph/dataset roles, inference regime and feature requirements. None belongs in the semantic tree. Compilation is followed by structural parsing and invariant checks: projected variables and constraints preserved, no forbidden operations, exact scope realization, no hidden SERVICE or extension functions, qualified features only, safe limits. Client/model endpoint overrides and raw dataset clauses are absent from the semantic API.

For the supported subset, realization checking compares a normalized parsed structure against the expected lowered structure. This is a bounded compiler contract, not a general SPARQL equivalence prover. Semantic preservation is additionally tested against the independent fixture evaluator. An unfamiliar engine may be probed without claiming qualification; unsupported or unqualified features cannot support stronger claims merely because a probe returned HTTP 200.

Retain default versus named graph roles and the effective authorized view through lowering. An empty authorized scope is not an omitted dataset. Selecting an engine cannot expand the authorized view. Backend admission may reject known problematic shapes. Private graph isolation must be provided by a qualified gateway or endpoint enforcement; query rewriting alone is not a general security boundary.

**Graph scope (revision 2026-10-12).** The normative scope invariants are those of GRAPH_SCOPE_PROPOSAL.md §0, carried into charter invariant 10:
- query scope within the authorized view;
- witness graphs from the effective query scope;
- no widening by supplied, declared or model-derived claims;
- unknown graph occurrence as a requirement;
- `endpoint_union` treated as opaque unless qualified for the source.

Relations are lowered with per-pattern `GRAPH ?gN` plus `VALUES`, retaining witness graphs. An offline implementation of that slice exists on the unmerged `feat/graph-scope-core` branch; HTTP sources still reject graph-scoped plans. Answers will also need entities validated by identifier scheme, not only curated entity keys (proposed).

SPARQL's defined semantics include distinctions between correlated non-existence and MINUS, duplicate solutions, dataset construction and aggregation. These are reasons to test lowering rather than equate similar-looking query strings. [W3C query specification](https://www.w3.org/TR/sparql11-query/).

Model assistance remains useful for semantic ambiguity, suggesting relation compositions, identifying missing evidence and proposing a next discriminator. It should propose the same typed structures that deterministic planning accepts. Raw model-generated SPARQL is deferred: accepting it would require reverse-checking its meaning against the IR, largely defeating the smaller compiler boundary. Unsupported operators produce an explicit unsupported result, not an escape hatch.

Version 1 executes one source plan at a time. A later registered lookup can supply a typed missing input without implementing arbitrary federated joins. Full cross-source planning, identity reconciliation and distributed aggregation remain deferred.

## 10. Domain profiles and bounded material retrieval

Keep configured knowledge separate from learned source knowledge and universal competence as defined in section 1. A domain bundle is files, not executable plugin code:

| Configuration area | Contents |
| --- | --- |
| Sources | Logical IDs, adapter, endpoint reference, credentials reference, authorized-view strategy, revision signals and inference assumptions. |
| Domain vocabulary | Aliases, identifier conventions, candidate concept/relation mappings, approved templates, examples and their evidence/status. |
| Materials | Versioned manifest, local documents or approved extracted text, provenance, access labels and relevance tags. |
| Operational policy | Enabled read capabilities, supported operator envelope, limits, freshness, egress and review requirements. |
| Model | Provider reference, model name, credential reference and per-call/context budget. |
| Evaluation | Competency questions, expected interpretations/results on fixtures, known ambiguities and limitations. |

A clone can point to a GlyCosmos, Wikidata, UniProt or private RDF domain bundle. Each may map the same conceptual relation differently, define different identifier resolution and require different query features. Example bundles are onboarding examples, not claims of endpoint qualification. A new source is not activated merely because its URL accepts SPARQL.

Minimum onboarding: configure one source and access mode; select a model; supply optional seed identifiers and domain material; run bounded capability checks; review the first scoped observations. No ontology is mandatory. Omit domain material entirely when unnecessary. Unknown private authorization semantics stop onboarding rather than falling back to administrator-wide access.

### Material ingestion and retrieval

Approved project participants register text/Markdown with stable section locators and hashes, without default manual approval. Participant names are attribution, not authentication. Stage 5 uses project-shared access at the deployment boundary; it offers no private per-user documents or ownership checks. Review, deactivation/supersession and instruction-bearing skill activation are separate trusted local operator controls. PDF/textbook extraction happens as explicit offline preparation; retain original identity and extraction method in provenance. Do not build a general crawling, OCR or document-management product. Only bounded excerpts enter runtime context.

Trigger retrieval when terminology is unresolved, several interpretations compete, a meaning obligation lacks support, or a known domain rule requires consultation. A small pre-interpretation lexical search may supply likely definitions; a later requirement-focused search may refine it. Runtime combines question terms, profile aliases and unresolved requirement labels, filters by access/domain/version, and selects bounded diverse excerpts using lexical search first.

Initial configurable bounds: at most two retrieval rounds, four excerpts per round, 750 tokens per excerpt and 4,000 total material tokens per request, also bounded by the overall context budget. A model can suggest search terms, but cannot expand directories, download arbitrary material or remove these caps.

Retain retrieval inputs, selected excerpt IDs, rankings and inclusion decisions. The actual context manifest records all supplied excerpts; a proposed mapping additionally names which excerpts support it. This records inspectable influence, not inaccessible internal model reasoning. Conflicting sources stay visible and may trigger clarification. Administrator trust controls provenance and admissibility; scientific text still acts as evidence, never executable policy.

A statement in a textbook may support an interpretation while the graph contradicts the expected topology. Preserve both observations and test the mapping; do not treat the document as a populated-schema oracle.

Optional external systems such as **TogoMCP/MIE** may later supply priors or bootstrap knowledge through reviewed imports. Ariadne must work without them. Retain imported origin/version separately from Ariadne's own acquisitions; validate claims against the active source where appropriate before learned-discovery activation or reuse. Imported support remains an explicit dependency, not a renamed Ariadne observation. No external source-understanding system becomes load-bearing, and no importer is required merely by documenting this seam.

**Reduction:** ordinary files plus one local text index. No default vector database, embedding pipeline, ontology reasoner or global document dump. Add retrieval complexity only after a measured failure on a bounded corpus.

### Interoperability contract (revision 2026-10-12, proposed)

Ariadne exposes knowledge through a library and CLI first:
- a versioned **knowledge package** (JSON) of eligible Findings within a scope, with evidence class, applicability conditions, scope, fingerprints or indicators, checks, warnings and receipt hashes. Raw results are excluded by default;
- a compile-only `plan` operation for typed intents;
- a narrow `lint` operation (below).

Consumer-specific formats are thin projections outside the core. The first is an MIE-compatible projection onto existing MIE v3 sections, so TogoMCP can consume it without being redesigned. Supplied MIE files may later be imported as attributed claims that select probes; they are never trusted as observations.

**Document auditing (revision 2026-10-14, proposed).** Supplied documents (MIE files, schemas, ontology notes, query examples) are audited with the existing Findings, receipts and document resources, not a second store or a document-management subsystem. Each audited claim keeps five parts: the original statement and its document location; its extracted structural interpretation (a model proposal, recorded so a reviewer sees what was tested); the verification probes, compiled by Ariadne like any other; their evidence; and the verdict (supported, contradicted, unestablished, stale or not structurally checkable), derived from existing Finding eligibility and evidence strength. A supported structural claim never certifies a broader scientific statement. Contradictions and gaps found by exploration are reported as proposals; model rewrites of a document stay proposals until an operator with document-approval authority accepts them, and Ariadne never publishes provider documentation.

**Lint is narrow and evidence-backed.** It reports only what eligible Findings support:
- a pattern pinned to a graph where an `exhaustive` occurrence Finding shows no witness;
- a documented trap;
- dependence on stale knowledge;
- multiplicity warnings backed by observed fan-out.

The absence of a relevant Finding is reported as "no knowledge", never as an error. Lint does not execute queries and is not a general SPARQL static analyzer.

**MCP.** A later MCP adapter would be a thin layer over the same Python core and SQLite store. It would expose authorized, eligible Findings, export, lint and compile-only planning. It grants no probe execution or unrestricted graph exploration; any exploration through it would need separate approval and would pass through the same admission, budgets and scope checks.

## 11. Proposed repository structure

This is the target standalone Ariadne repository layout, not a request to create these modules now. The current implementation is smaller and organized differently; the [README code map](../README.md#code-map) lists its actual modules.

```text
ariadne/
  pyproject.toml
  README.md
  src/ariadne/
    types.py                 IR and boundary records; two protocols
    runtime.py               One request/recon state machine
    planning.py              Grounding, requirements, probe selection
    validation.py            Generic invariants and admission checks
    evidence.py              SQLite, artifacts, retrieval, profile lifecycle
    config.py                Domain/source/policy loading and composition inputs
    models.py                Provider adapters and provider error mapping
    capabilities.py          Registry eligibility and deterministic routing
    cli.py                   Composition root and inspect/export commands
    backends/
      sparql.py              Lowering, realization checks, transport/results
  tests/
    fixtures/                Small synthetic graphs, documents, scripted proposals
    contracts/               Provider/executor and IR semantics tests
    integration/             Offline end-to-end and opt-in engine qualification
  profiles/
    synthetic/               Fully exercised reference profile
    examples/                Small bring-your-own-source examples
  docs/
    ARCHITECTURE.md
    IMPLEMENTATION_PLAN.md
    SOURCE_REVIEW.md
```

Ten functional modules are a starting budget, not ten mandatory abstractions. Split `sparql.py` into compiler and transport only when readability demands it. Likewise split provider adapters only when a second incompatible API is implemented. Domain corpora, credentials, generated evidence and local databases live outside package source. No runtime imports from Data Recon or TOHSA.

## 12. Dependency direction

Arrows mean **may import/depend on**, not runtime information flow:

```mermaid
flowchart TD
    CLI[cli / composition root] --> RT[runtime]
    CLI --> CFG[config]
    CLI --> MOD[models]
    CLI --> SP[backends.sparql]
    RT --> PL[planning]
    RT --> VA[validation]
    RT --> EV[evidence]
    RT --> CA[capabilities]
    PL --> TY[types and protocols]
    VA --> TY
    EV --> TY
    CA --> TY
    CFG --> TY
    MOD --> TY
    SP --> TY
    RT --> TY
```

Planning receives immutable evidence/profile snapshots and capability descriptions as values. It does not import the database, provider implementations or SPARQL parser. Runtime invokes injected protocols defined in `types`; it does not import their concrete implementations. Only the composition root assembles implementations. `types` depends on the standard library and the chosen schema-validation library, never on a provider SDK or backend parser.

Profile activation is decided by validation functions and committed by runtime/store, not by a dependency from evidence storage back into planning. Configuration contains data and selects explicitly registered built-in implementations; it does not evaluate arbitrary code paths from untrusted profiles.

## 13. Size budget and repeated reduction

Estimates are advisory planning guides, not limits or measured outcomes. They never justify narrowing an intended capability. Use readable lines of Python, excluding generated files, tests, fixtures and documentation; do not compress statements to meet a count.

| Area | Estimated production LOC |
| --- | ---: |
| Types, IR and schemas | 350–550 |
| Runtime and budgets | 250–400 |
| Grounding/planning/probes | 300–500 |
| Generic validation/admission | 200–350 |
| Evidence/profile/retrieval | 400–650 |
| Registry, configuration and CLI | 250–450 |
| One real provider adapter | 100–180 |
| SPARQL compiler/executor | 450–750 |
| **Small useful version 1** | **2,300–3,830** |

Allow roughly 1,500–3,000 lines of interface/semantic tests and small fixtures. A second incompatible model adapter should cost roughly 100–200 additional lines, not a new orchestration framework. Target fewer than 15 production modules. Crossing about 4,000 production lines before a second executor is a design-review trigger, not a reason to cut checks.

Direct third-party dependencies should initially be a schema validator, HTTP client and RDF/SPARQL parser. SQLite, configuration parsing, hashing and CLI support can use the standard library. Pin the parser/compiler versions used in validation. No vector database, ORM, workflow framework or vendor SDK is required by the core.

| Responsibility under challenge | Smallest adequate choice |
| --- | --- |
| Separate recon subsystem? | Remove it; recon resolves missing requirements in the existing loop. |
| Generic workflow engine? | One explicit state machine. |
| Separate cache layers? | Indexed eligible discoveries and bounded artifact reuse in one store. |
| LLM query writer and LLM query fixer? | Typed proposal plus deterministic compiler; unsupported means unsupported. |
| LLM evidence critic? | Mechanical checks and reviewed meaning bindings; acknowledge remaining semantic uncertainty. |
| Custom policy language? | Fixed policy fields and external authorization/view binding. |
| Domain-specific subclasses? | Configuration and evidence-backed relation templates. |
| General query optimizer? | Known templates and simple deterministic plan preference; the endpoint optimizes its query. |
| Full event sourcing? | Transactional current state plus append-only audit records; no event bus or replay framework. |
| Many adapter layers? | One executor interface with lifecycle phases. |

The evidence store is the likeliest growth point. Restrict it to bounded local storage, retrieval and lifecycle operations. Complex multi-user sharing, ingestion and retention infrastructure belongs in deployment/integration work, not the initial core.

## 14. Major invariants

1. Only the runtime mutates authoritative state; only validators can justify readiness or profile activation.
2. No required unresolved, stale or contradicted binding reaches compilation as if resolved.
3. Every resolved semantic mapping distinguishes evidence of occurrence from evidence of meaning.
4. Every execution is tied to the exact admitted payload, view, dependencies, policy and budget; a changed plan requires new admission.
5. Authorization precedes retrieval, grounding, probing and execution. Compilers and caches cannot widen it.
6. No model-selected URLs, credentials, executable snippets or new capabilities cross a boundary unchecked.
7. Query validity, engine feature qualification, source grounding and answer entailment are different claims.
8. Samples, partial results and unknown completeness cannot support exhaustive or real-world negative conclusions.
9. Exact source terms and row multiplicity survive evidence retention. Deliberate transformations retain lineage.
10. Profile entries are inspectable, versioned and revocable; dependent eligibility is checked transitively.
11. Resource limits apply to all attempts and parallel branches; source protection cannot depend solely on a returned-row LIMIT.
12. A provider or executor failure cannot silently relax meaning, change source, change access scope or choose a less restrictive backend.
13. Reports can be regenerated from retained state/evidence without invoking the original model.
14. Domain documents and source literals cannot redefine runtime policy, even when supplied by an administrator.
15. Every query scope is within the authorized view, witness graphs come from the effective query scope, and unknown graph occurrence never widens scope (charter invariant 10).
16. Query execution, exploration, ETL recommendation, ETL execution and publication are separately authorized; one never implies another (charter invariant 11).
17. Knowledge states its evidence strength and freshness honestly; returned rows, reuse and popularity never strengthen it (charter invariants 7–9).

## 15. Failure modes and fail-closed behavior

| Failure | Behavior |
| --- | --- |
| Invalid model JSON, unsupported operator or unbound variable | Reject before planning/execution; at most one budgeted repair attempt, then typed failure. |
| Ambiguous identity or relation meaning | Preserve alternatives; targeted evidence or user clarification. No top-label auto-commit. |
| Ontology/populated-graph mismatch | Record disagreement, invalidate affected candidate mapping and probe observed usage. |
| Empty result | Report the scoped empty observation; diagnose within budget without broadening intent. |
| Source revision, view, credential scope or profile dependency changed | Reject stale admission; re-resolve or stop. Never reuse private cached discoveries under a broader sharing scope. |
| Endpoint feature unknown or known incorrect for the plan | Reject that shape or use an already qualified equivalent lowering. No opportunistic fallback. |
| Unauthorized or empty effective view | Stop before retrieval/probes; do not compile an implicit unrestricted dataset. |
| Timeout, rate limit, oversized or malformed response | Retain failure metadata; bounded retry only where safe. Do not mark as evidence of absence. |
| Partial result or unknown completeness | Permit clearly labeled examples only when the request allows them; withhold exact counts/absence/exhaustive claims. |
| Evidence hash mismatch, missing blob or conflicting support | Quarantine relevant records and invalidate dependent reuse; retain audit history. |
| Crash during execution | Mark dispatched-without-result as interrupted on recovery. Do not replay automatically; a fresh read retry needs new admission and budget. |
| Disk full / transaction failure | No new discovery activation or final supported answer without durable evidence; return storage failure. |
| Prompt injection in data/materials | Keep text in evidence channels, apply schemas and registered actions; it cannot grant permissions even if interpretation is misled. |
| Provider unavailable or egress forbidden | Use already grounded deterministic work if possible; otherwise stop without switching data recipients. |
| Unsupported source/tool response semantics | Return unavailable/unsupported, not a generic successful text blob treated as verified fact. |

Fail-closed applies to execution authority and claimed certainty. It need not discard valid partial findings: a stopped investigation can still return a clearly incomplete, cited report.

## 16. Performance and call counts

Counts are design targets, not benchmarks. Executor counts include grounding probes; document retrieval is local and counted separately. Retries consume the stated budgets rather than adding invisible calls.

| Path | Model calls | Remote executor calls | Notes |
| --- | ---:| ---:| --- |
| Exact replay or explicit structured request with fresh bindings | 0 | 1 | Revalidate authorization/dependencies; execute fresh data. |
| Ordinary question using a known grounded pattern | 1 | 1 | Interpretation only; deterministic answer rendering. |
| Known relation, unresolved entity | 1–2 | 2–3 | Candidate lookup and possibly a disambiguation probe, then answer. |
| Meaning resolved by local material only | 1–2 | 1 | One bounded retrieval; no remote recon if population/path already grounded. |
| New relation/path within a small scope | 2–3 | 3–6 | Two to five probes plus answer; stop if ambiguity remains. |
| Unambiguous deterministic recon objective | 0 | 1–6 | Fixed probe recipes; no model needed for structural observations. |
| Broader explicitly requested recon | 0–4 | Up to 12 | Separate explicit run budget, not normal request default. |
| Policy denial before interpretation | 0 | 0 | Do not disclose retrieved private material. |

Initial interactive hard ceilings might be 4 model calls including repair, 8 executor attempts including answer, 3 investigation rounds, path depth 2 and 2 concurrent safe probes. These are conservative starting configuration values, not evidence of endpoint affordability. Enforce a wall deadline independently. Expensive aggregate/scan classes may require stricter policy despite consuming one call.

Likely latency drivers are model inference/prefill, serial dependent probes, graph joins/counts and network/endpoint queues. Optimize by avoiding the calls, not by weakening validation:

- Retrieve only applicable profile entries and material excerpts. Avoid full investigation history in prompts.
- Cache entity resolution and typed semantic mappings by source/view, context, dependencies and freshness. Do not cache entity labels globally.
- Reuse compiled plans by normalized intent, mapping versions, adapter version, operator profile and scope; still re-admit each execution.
- Prefer prepared deterministic probes. Parallelize only independent read probes with atomic budget reservations and per-endpoint concurrency limits.
- Reuse HTTP connections. Return structured results without a final model call. Offer optional narrative only when useful and budgeted.
- Prefer explicit plan templates over open-ended model replanning. Do not rebuild endpoint capabilities on every request.
- Keep answer-result caching disabled initially; grounding reuse offers speed without quietly serving old answers. Add result caching only with explicit freshness semantics.

Measure interpretation, retrieval, grounding, compilation, queue, execution and persistence separately. Track fast-path rate, calls, bytes, time-to-first-useful-result and time-to-final-answer. Correctness and scope qualification precede performance tuning; no latency promise follows from these estimates.

## 17. Testing strategy

Tests should prove boundary behavior and semantic meaning, not mirror internal method calls.

| Test layer | Essential cases |
| --- | --- |
| IR semantics | Bound/free variables, capture-free template substitution, type errors, conjunction/disjunction, distinct-count grain, scoped negation, unresolved requirements and unsupported operators. |
| Compiler contracts | Compare generated-query results against a tiny independent reference evaluator over finite fixtures; inspect preservation of constraints, scope, projection and limits. |
| Metamorphic tests | Variable renaming changes no meaning; adding duplicate witnesses does not change distinct-entity counts; revoking a dependency makes reuse ineligible. Restrict monotonicity tests to positive fragments. |
| Provider contracts | Scripted malformed/extra fields, truncation, timeout, usage bounds and identical proposal shape across providers. Native structured output never bypasses local validation. |
| Executor contracts | Admission mismatch/expiry, rejected scope expansion, failed feature admission, unexpected result types, bytes/rows, partial responses, cancellation and transport failures. |
| Evidence/profile contracts | Tamper detection, original term retention, false evidence references, unsupported interpretation promotion, contradiction, revocation cascades, source change and cross-principal cache isolation. |
| Retrieval contracts | Access filtering before ranking, bounded context, exact excerpt locators, material revision and conflicting evidence. |
| Runtime scenarios | Fast path has no recon calls; unknown path resolves through bounded probes; repeated empty queries stop; clarification preserves intent; crash recovery cannot replay silently. |
| Backend qualification | A small supported-feature corpus against each target engine/configuration; same corpus through the actual compiler/gateway path. Direct-engine success does not qualify the whole path. |
| Real-model evaluation | Reviewed questions with alternative acceptable IRs and answers, ambiguity/abstention scoring, adversarial source text; opt-in, versioned and separate from deterministic tests. |

**Long-term evaluation principle: Ariadne should demonstrate measurable improvement in query construction as validated source knowledge accumulates.** Compare an initially unqualified operational source model with a model improved by retained validated observations under the same source/view/revision, configured knowledge, model/settings, questions and bounds. Record recon probes, model calls, executor calls, latency, hallucinated/unsupported mappings, successful grounding, independently checked query correctness and discovery reuse. Keep correctness and appropriate ambiguity/unsupported outcomes visible alongside cost; fewer calls cannot justify weaker constraints or wrong answers. Use repeated runs for latency claims and retain compared model snapshots/evidence; scripted boundary tests do not establish real-model improvement.

Include held-out novel complex questions requiring composition of **multiple previously validated mappings**, without a stored complete query template for those questions. Check relation roles, entity identity, variable scope/capture, multiplicity, datatype and source applicability through the independent semantic oracle. This distinguishes transferable planning knowledge from template replay. Revoke/change a component dependency and verify that the composition becomes ineligible or requires bounded revalidation. Stage 4 demonstrates probe reduction for one learned relation; general composition and the broader improvement metrics remain future evaluation, not a passed gate.

Use representative counterexample graphs, not a single fixture on which several wrong queries coincidentally return the same answer. Compare result identity, multiplicity, ordering where requested and source term types. Blank-node labels require result-wide bijection, not string equality. Parser success and agreement between two engines are not semantic oracles.

No live public endpoints in the default test suite. Keep a small independently authored expectation set. Bring over relevant historical regressions after checking their semantics; do not import huge evidence archives or broad test counts as certification of Ariadne.

### Evaluation tracks (revision 2026-10-12)

The charter's two evaluation goals are kept separate. Neither substitutes for the other.

**Track A, internal learning mechanism.** On deterministic local fixtures generated from seeded variants (randomized identifiers, varied bridge shapes, some shapes held out), Ariadne must:
- acquire a genuinely missing relationship through authorized probes, with no hard-coded bridge and no solution handed to the selector;
- reuse it for a structurally different question without repeating the investigation;
- refuse stale reuse after the source changes.

Baselines: static schema and examples, no-memory Ariadne, and a naive cache without invalidation.

**Track B, external usefulness.** Does Ariadne's accumulated knowledge improve an existing NL-to-SPARQL system, TogoMCP first, without redesigning it? All conditions use the same model, frozen endpoint snapshot, questions and budgets:
- the existing MIE guidance;
- MIE plus Ariadne Findings through the projection;
- MIE plus a matched amount of extra static context, to separate the benefit of knowledge from the benefit of more context;
- optionally, MIE plus Findings plus lint.

Questions emphasize unseen compositions, undocumented graph regions and changed relationships. Measures: correctness against independently established reference results, query-construction errors, scope and provenance correctness, unnecessary query attempts, latency and tokens.

- **Leakage rule.** Ariadne never sees held-out questions, reference answers or task-specific solution hints during learning. It may, and is expected to, discover underlying relationships that later help answer them. What is held out is question compositions and task-specific solutions, not every structural component.
- **Pilot.** A small first run is a feasibility pilot. It tests the harness, cost and obvious problems; a small or uncertain difference is not proof of effectiveness or ineffectiveness.
- **Harm.** Extra context can make results worse. Any regression is reported.

## 18. Staged implementation

The detailed milestones are in IMPLEMENTATION_PLAN.md. The intended progression is:

1. **Contracts and semantics:** typed IR subset, requirements, explicit meaning/multiplicity and tiny fixtures. No natural-language model needed.
2. **Deterministic proof of concept:** manually grounded plans → compiler → synthetic RDF results → retained evidence and deterministic answers.
3. **Natural-language fast path:** one provider, a small curated domain bundle, ambiguity handling and the same compiled execution boundary.
4. **Bounded investigation:** missing requirements, deterministic probes, profile lifecycle/revocation and autonomous recon entry point using the same loop.
5. **Domain and model portability:** bounded material retrieval, a second incompatible model provider and a second RDF domain; qualified target-engine slice.
6. **Generalized capability proof:** only when needed, implement one read-only non-SPARQL capability behind the existing executor protocol. MCP is an optional transport choice for that experiment.

Each milestone must delete placeholders it disproves. Do not implement all future operators or adapters to validate an interface. Version 1 requires the delivered stages 1–5 and the cold-start Explore slice with a small supported operator envelope, plus correct named-graph scoping, deterministic tests over two structurally different RDF domains and one qualified real SPARQL endpoint for advertised operations. A second live RDF domain and a second real model provider are post-version-one portability milestones; stage 6 tests the evolution seam when a concrete use case exists.

**Revision 2026-10-12.** The progression above is historical context. Current milestones are defined in the milestone plan, each with acceptance criteria and its own approval gate: documentation, a local development baseline, Track A (M1a–M1d), the export and lint bridge (M2), and Track B (B0–B5).

## 19. Migration and consolidation map

Source review contains paths and the limits of inspection. This is a concept migration, not a repository merge.

| Existing work | Reuse | Rewrite smaller / discard | Outside core |
| --- | --- | --- | --- |
| Data Recon schemas and engine | Strict proposals, evidence references, bounded execution, interruption behavior, explicit user decisions. | Replace model-written SPARQL/action dispatch and many overlapping prose records with Intent, Requirement, Observation and Discovery. Replace growing full-state prompts with bounded context. | Existing UI/deployment and old investigation format remain Data Recon's responsibility. |
| Data Recon SPARQL adapter | Structural denial tests, registered endpoint boundary, bounded transport and response validation. | Make semantic-plan compilation the entry point; strengthen feature qualification, complete/partial handling and scope binding. Do not copy settings dependencies or assume outer LIMIT controls cost. | Bulk extraction and deployment setup. |
| Data Recon persistence/resources | Hash pinning, no self-promotion, traceable results, recovery semantics. | One transactional evidence/profile store; retrieved excerpts instead of injecting every document and result. Simplify report-only categories. | Historical run archives and release bundles. |
| AAII authorized dataset seam | Preserve structured authorization/view until backend realization; verify actual payload before dispatch; adapter can refuse but not widen. | Small Python records/checks appropriate to Ariadne. Do not transplant Spring, Java/Jena object graphs or the gateway service. | Identity, policy decision point, credentials and organization governance stay external. |
| AAII engine admission/remediation | Known-bad shapes fail closed; no silent rerouting. | Adapter feature envelopes tested for Ariadne's generated subset. | TOHSA-specific graph classifications and business policy. |
| Engine conformance work | Independent expected results, lexical/type/multiplicity preservation, blank-node-aware comparison, platform-versus-source qualification and retained negative findings. | Extract a small contract corpus and minimal comparison helpers after review. Discard response-normalization “fixes” that alter query meaning. | Full materialization, multi-engine lab, release/governance machinery and large evidence archives. |
| GlyCosmos rdf-config and query examples | Configured graph patterns, identifiers and competency examples as candidate domain material; deterministic generation precedent. | Compile Ariadne's typed grounded plans; do not import a parallel Ruby configuration/compiler stack. Text matches only propose retrieval candidates. | GlyCosmos-specific mappings, corpora and query libraries live in domain bundles. |
| GEAS design material | Intent provenance, bounded context, request-local references, proposal-versus-resolution authority and deterministic semantic capabilities. | Architectural inspiration only. Ariadne routes missing requirements through its registry; it does not copy free model tool selection or certify factual claims with common-sense plausibility. | All game/world state, narrative, outcome selection, soft policy and action-effect machinery. |
| Separate NL/SPARQL harness | Not located; the user clarified that none beyond the concrete GlyCosmos/query work need exist. Data Recon is the available NL→SPARQL harness reference. | No assumed migration or compatibility promise. | Any later review is recorded as new evidence. |
| Semantic/lambda experiments | The user clarified that no standalone implementation should be assumed. GEAS offers design inspiration; the primary paper informs compositional representation. | Do not fabricate an existing algebra or import a general interpreter. | Research prototypes can remain separate. |

Do not copy production source across repositories before license/ownership and dependency review. Nothing in this proposal requires modifying or retiring Data Recon, AAII or TOHSA.

## 20. DELETE OR DEFER

| Idea | Decision and reconsideration trigger |
| --- | --- |
| General lambda calculus, CCG, theorem prover | Defer until a concrete necessary question defeats the typed algebra and has testable semantics. |
| Ontology reasoner/materialization | Outside core; consume a declared source inference regime. Revisit only with evidence that query grounding requires more. |
| LLM-generated final SPARQL and automatic query repair | Defer; extend a deterministic supported operator only with semantics and compiler tests. |
| Model-written executable profile macros or skills | Delete from the design. Profile improvements are validated records and supported templates. |
| Arbitrary ratings, opaque confidence updates, self-training | Delete. Corrections trigger evidence review; they are not truth labels. |
| Autonomous background learning | Defer indefinitely; explicit bounded recon runs provide the capability. |
| Vector database/embeddings by default | Defer until lexical retrieval fails a measured domain-material evaluation. |
| Framework/plugin marketplace and auto tool discovery | Delete from version 1; static registry and ordinary module interfaces suffice. |
| Multi-agent orchestration | Delete from version 1; independent probes can run concurrently in one runtime. |
| Distributed services, queues and workflow engine | Defer until single-process deployment demonstrably fails an actual workload. |
| Cross-source federation and general optimizer | Defer; begin with one source plan plus future typed lookups. |
| Arbitrary code/local shell or effectful tools | Exclude from version 1; later effects require a new authorization and recovery contract. |
| Full RDF query language, recursive/unbounded paths, DESCRIBE/CONSTRUCT | Defer; supported answers begin with SELECT/ASK and finite grounded relations. |
| Generic auth framework and deployment platform | Outside the runtime; the required small Documents/Explore/Ask UI is specified in the product-shape delta. |
| Default answer-result caching and global entity merging | Defer; first reuse validated grounding and source-scoped resolution. |
| Exhaustive graph profiling on connect | Delete; inspect only bounded scopes justified by a request or explicit recon objective. |
| Mapping generation, transformation execution and RDF materialization, including the earlier mapping-spec and dry-run proposals | Delegate to existing tools such as Asterism or Morph-KGC; Ariadne supplies evidence-backed interoperability knowledge (revision 2026-10-12). |
| SHACL engine; complete SPARQL static analyzer | Delete; use existing engines where needed; lint stays narrow and evidence-backed. |
| MCP server built for evaluation | Defer; a file export or thin Python adapter suffices. A later MCP adapter stays thin and read-only. |
| Learned exploration policies, contextual bandits, reinforcement learning | Defer; log decisions first; adopt only if offline evaluation shows benefit over the deterministic selector. |
| Query-result caching and export of results | Delete as default; cache and export structural and plan knowledge only. |
| Generalized statement store and supplied-model extraction (YAML, OWL, SHACL, SVG) | Defer; Findings plus attributed resources first. |
| Dozens of domain classes and schema-specific branches | Delete; put vocabulary and supported mappings in domain bundles. |

The final reduction test for every new component is: **Could this responsibility be removed, merged, made deterministic, or moved into configuration while preserving the intended capability?** A “yes” should normally remove production code. A “no” must name the invariant or concrete question that earns the component its place.
