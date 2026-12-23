# Ariadne project charter

**Status: Approved** by the user on 2026-10-09. Sections 1–3 were revised with the user's approval on 2026-10-12 (continual-learning mission, two-track evaluation) and on 2026-10-14 (Core and Service, two beneficiaries, document auditing, graph-level profiling, staged Track B; amendments A1–A8). Any further change to sections 1–3 needs explicit user approval.

The charter states what Ariadne is meant to become. It is not a design document or a status report, and it does not claim that any capability described here is implemented. The README's current-implementation section and the code record what exists today. Section 4 explains how the other documents relate to the charter.

## 1. Project intent

Section 1 is the user's wording, lightly condensed.

**Ariadne is a small, model-agnostic engine for persistent, evidence-backed structural discovery and knowledge maintenance about unfamiliar data sources and knowledge bases. RDF and SPARQL are its initial domain and execution technology.**

Ariadne exists as a portable, self-hostable **Core** and as a continuously available **Service** built on the same Core. The Service exposes the Core through APIs, MCP and a human-facing interface. MCP is one interface, not Ariadne's identity, and the Core works without it. Continuous availability does not mean continuous probing: investigations remain authorized, bounded and cost-controlled.

Ariadne incrementally builds and maintains, validates and exposes an operational understanding of a source. It serves two beneficiaries.
- **Providers** of knowledge resources improve the accuracy, completeness and maintainability of the documentation AI systems use to understand and query those resources.
- **Researchers and AI systems** avoid repeated structural exploration, unnecessary queries, tokens and time, lowering the cost of obtaining correct answers.

It makes existing NL-to-query tools, agents and services, RDF explorers, semantic-modeling and ETL tools, and human developers progressively more effective. It is not meant to replace them. Knowledge acquisition, verification and persistence are independent of any consumer, data domain or documentation format. Consumer-specific formats belong in adapters.

**Persistent evidence-based learning.** Ariadne retains structured, versioned, provenance-aware knowledge acquired through exploration, query execution, successful and failed planning, supplied documentation, profiling and validation. Examples:
- observed classes, predicates, named graphs and populated relationships;
- verified multi-hop and cross-graph joins;
- identifier schemes and entity-resolution conventions;
- applicability conditions, cardinality and multiplicity;
- reusable compositions;
- endpoint behavior and limitations;
- failed hypotheses, negative observations and silent-failure modes;
- source changes and evidence invalidation;
- interoperability guidance for modeling and ETL.

This is not accumulated conversation history, embeddings or example-query text. Knowledge becomes eligible for reuse only when its evidence, scope, validation and semantic status justify it. Ariadne distinguishes observations, hypotheses, supplied claims, verified structural findings and human-approved semantic decisions.

**Adaptive autonomous exploration.** Ariadne identifies gaps in its own knowledge and chooses bounded investigations likely to improve future usefulness, both proactively and when an unfamiliar question needs them. Exploration includes bounded graph-level profiling, such as what each authorized graph contains, its identifier schemes and the joins between graphs, as well as targeted investigation, and aims to find what existing documentation does not describe. Profiles state the strength of each observation: witnessed, sampled or exhaustive within a stated scope. Missing evidence is never taken as absence, particularly on large endpoints. Examples: which graph holds a missing predicate, whether two relations can be joined, which identifier bridge connects two entity types, why a previously working query now returns nothing. Investigations are cost-bounded, authorization-aware and evidence-retaining. Ariadne avoids rediscovering what it already knows, and recognizes when what it learned is stale or incomplete. Inconclusive and negative outcomes are valid results.

**Learned exploration and planning policies (eventual, optional).** Ariadne may later learn which probes and plans are likely to succeed, but starts with deterministic heuristics and evidence-based selection. Learned policies are replaceable components evaluated on retained feedback. They never bypass authorization, validation, budgets or semantic-correctness checks. A query that returns rows has not thereby been shown to answer the intended question.

**How Ariadne provides value.**
- **External tools:** NL-to-SPARQL systems and MCP servers receive verified relationship paths, graph scopes, entity-resolution conventions, failure warnings and competency checks. The aim is better unfamiliar-query generalization, not retrieval of similar examples.
- **Documents:** documentation supplied by providers or researchers, such as MIE files, schemas, ontology notes and query examples, is treated as supplied claims.
  - A model may rewrite, reorganize and expand it on request. Model-authored content stays a proposal until an authorized operator approves it.
  - Ariadne audits documentation with its existing Findings and evidence store. For each claim it keeps the original statement, its extracted structural interpretation, the verification probes, the evidence and the verdict: supported, contradicted, unestablished, stale or not structurally checkable.
  - A supported structural claim never certifies a broader scientific statement.
  - Ariadne reports corrections and gaps found by exploration. It may flag problems with evidence, but it never rewrites or publishes provider documentation on its own.
  - Audits run on demand, or when authorized investigations meet relevant evidence. In the Service, they can also run on a schedule that providers configure, inspect, pause and budget. The schedule is a Service function, not a Core function; an external scheduler may execute it.
- **Planning knowledge:** structural and plan knowledge is cached, scoped and invalidated. This is distinct from caching query results, which is not done by default.
- **Ask:** retained as a focused consumer of the learned knowledge and the proving ground for it, not a general-purpose NL-to-SPARQL application.
- **Modeling and ETL:** Ariadne supplies evidence-backed interoperability guidance (compatible classes, predicates, identifiers, graph layouts, validated join paths, model-gap reports, competency questions). Generic mapping generation, transformation execution and RDF materialization are delegated to existing tools.
- **Export:** compact, verifiable knowledge artifacts through a simple versioned data contract and a CLI or library interface. An MCP adapter may follow as a thin layer over the same core and store.

**The model proposes; the runtime resolves; humans decide what is trusted.**
- Models may propose question interpretations, hypotheses, exploration steps and plan amendments.
- The runtime enforces operational authority: grounding, admissible operations, query compilation, authorization and scope, execution, validation, evidence persistence and state transitions.
- Human operators retain authority over approvals, policy, and promotion to trusted status. Promotion to a trusted scientific interpretation, trusted semantic mapping or other resource with elevated authority requires operator approval. Retaining and reusing supported structural evidence does not.
- An operator is an explicitly authorized human principal. Researchers may propose findings. Owning or running an investigation does not grant promotion authority.
- Model-generated assertions are not scientific evidence by themselves.

**Ariadne stays small.** Implementation size, conceptual complexity, dependency count and maintenance burden are first-class costs. Reuse existing libraries and tools for commodity RDF, ETL, validation and query-rendering machinery. Prefer small adapters and interoperable formats over inheriting large frameworks.

## 2. Invariants

These follow directly from section 1. The design documents may refine how they are enforced but must not weaken them.

1. **Authority.** Model output is a proposal. Only the runtime grounds, admits, compiles, executes, validates, persists and changes state. Only a human operator approves, sets policy or promotes knowledge to trusted status. Neither model output nor the runtime can widen authorization, scope or the set of admissible operations by itself.
2. **Evidence.** Validated claims about a source rest on sufficient retained observations of that source. Hypotheses stay labelled as hypotheses until then. Model text, documents and configuration are not observations. What counts as sufficient for each kind of claim is defined in the architecture and design documents.
3. **Structure is not meaning.** Observed graph structure (occurrence, paths, identifiers, graph organization) is recorded as structure. A scientific interpretation of that structure needs separate, attributable support. It is never inferred from topology, labels or names alone.
4. **Scoped, revocable knowledge.** Reusable knowledge records its provenance, source/view and named-graph scope, supporting evidence, validation status, freshness assumptions and limitations. It can be revalidated and revoked.
5. **Bounded.** Explore and Ask both run within explicit limits and stop with a reported reason. Autonomy is progress within a bounded run, not unbounded background activity. A Service or a scheduled audit starts bounded runs; it never performs unbounded probing.
6. **Visible limits.** Results distinguish what was observed, what was inferred and what remains unknown. Samples and empty results are not taken as proof of completeness or absence. Inconclusive and negative findings are reported as such, not forced into a positive result.
7. **Evidence strength.** Knowledge states the strength of its evidence: an existence witness, a sampled observation (with its method), or an exhaustive observation within a stated scope. Conditions under which a pattern was observed to apply are recorded as observations, not requirements. A few anchors never justify a universal relationship claim.
8. **Freshness honesty.** Only a reliable content fingerprint can establish that content is unchanged. Weaker indicators such as triple counts, timestamps or declared metadata can only fail to detect change; they never prove its absence.
9. **No reinforcement by success.** Returned rows, reuse frequency, popularity and user approval of an answer never strengthen structural knowledge. Only validators change structural status, and only human operators establish semantic meaning. Feedback on one answer affects only the specific knowledge and plan it used, and only by triggering review or revalidation.
10. **Scope enforcement.** Every query scope is a subset of the authorized view. Witness graphs come from the effective query scope. Supplied, declared or model-derived claims cannot expand authorization. Unknown graph occurrence is an unresolved requirement, never a silently widened scope. An engine-defined union dataset is not treated as equivalent to an enumerated set of graphs unless that equivalence has been qualified for the source.
11. **Separate authorizations.** Query execution, exploration, document approval, ETL recommendation, ETL execution and publication are separately authorized. Authorization for one never implies another. Proposing a mapping does not authorize executing it.

## 3. Scope and non-goals

**Long-term goals:**
- Persistent, evidence-backed structural learning and its reuse across questions, investigations and external tools.
- Adaptive, bounded, cold-start exploration of unfamiliar sources without curated predicate mappings or predefined queries.
- Interoperable export of validated knowledge for external NL-to-SPARQL systems, MCP servers, and modeling and ETL tools.
- Portability across models and structured knowledge sources, with RDF/SPARQL as the first implementation.
- Optionally, learned exploration and planning policies, adopted only if retained evidence shows they outperform deterministic heuristics.
- Evidence-backed auditing and maintenance of supplied documentation, reporting contradictions, staleness and gaps.
- A Service deployment of the same Core, including provider-controlled, budgeted audit scheduling.

**Evaluation goals.** Two separate tracks; a result in one does not establish the other.
- **Track A, internal learning mechanism:** Ariadne acquires missing structural knowledge through authorized probes, reuses it for structurally different later questions without repeating the investigation, and does not reuse it once the source changes. It is compared with static, no-memory and naive-cache baselines on deterministic fixtures.
- **Track B, external usefulness:** whether Ariadne's accumulated, validated knowledge measurably improves existing NL-to-query systems without redesigning them.
  - It starts with a manageable, rigorous study on one source (GlyCosmos with TogoMCP), compared against the system's existing guidance and a matched amount of extra static context. The questions require unseen compositions, undocumented graph regions and changed relationships.
  - Portability is then tested on a second RDF domain with an independent NL-to-query consumer. Wider studies follow only when results justify their cost.
  - Each of these is measured and reported separately:
    - correctness;
    - query, token and time costs;
    - amortized preparation costs (discovery and documentation maintenance);
    - the benefits of auditing and revalidation.
  - The key economic measure is cost per correct answer over repeated questions.
  - An improvement is not assumed; no improvement, or harm, is a valid result. TogoMCP, MIE and GlyCosmos are validation examples, not architectural dependencies.

**Version one requires:**
- persistent structural learning with eligibility, reuse and invalidation, demonstrated by Track A;
- bounded, adaptive, multi-step cold-start exploration;
- correct source/view and named-graph scoping;
- evidence-grounded Ask as a consumer of the learned knowledge;
- a versioned export of validated knowledge usable without MCP;
- deterministic tests over at least two structurally different RDF domains;
- at least one qualified real SPARQL endpoint for the operations advertised as usable in version one.

This does not mean unlimited graph exploration or support for every RDF topology. The [implementation plan](IMPLEMENTATION_PLAN.md) holds the milestones and acceptance tests. Remote autonomous Explore stays gated behind separate security qualification and operator approval.

**After version one:** a second live RDF domain and a second real model provider (portability milestones); thin adapters for external tools, including MCP; evaluation of learned policies; generalized discovery and extensive endpoint support.

**Delegated to existing tools:** mapping generation, transformation execution and RDF materialization (for example Asterism or Morph-KGC); SHACL validation engines; broad query-platform and chat functionality.

**Non-goals.** Ariadne is not:
- an unrestricted autonomous coding agent;
- an arbitrary SPARQL generator or a general-purpose NL-to-SPARQL application;
- a system that treats inferred graph topology as established biological meaning;
- an ETL engine, RDF materializer or SHACL engine;
- a vector store, embedding pipeline, background crawler or workflow framework;
- a cache or redistributor of query results by default;
- a document-management system, or an autonomous editor or publisher of provider documentation;
- an MCP-first system;
- a complete SPARQL static analyzer.

Reinforcement learning is not part of the current scope.

## 4. Intent, design and status are separate

| Category | What it says | Where it lives | Who can change it |
| --- | --- | --- | --- |
| **Project intent** | What Ariadne is meant to become | This charter | The user, explicitly |
| **Architecture and design** | How we currently propose to achieve the intent | `ARCHITECTURE.md`, `PRODUCT_DELTA.md`, `IMPLEMENTATION_PLAN.md` | Through documented technical reasoning, within the intent |
| **Implementation status** | What code, tests and experiments show today | Code and tests, the README's current-implementation section, milestone reports (historical) | Only by inspecting code and running it |

Rules:
- An incomplete implementation is not a reason to narrow the intent.
- A capability is not implemented just because a design document describes it.
- Milestone reports (`STAGE_*.md`, `ASK_*.md`, `DEPLOYMENT_RESULTS.md`, `RESEARCHER_UI.md`) are accurate records of their milestone. They do not define intent.
- **Explore today versus intended Explore.** Current Explore checks curated candidate paths around configured seeds. Intended Explore is adaptive, multi-step and cold-start. The first is not an implementation of the second.
- **External evidence.** An operator-driven investigation outside Ariadne verified a three-graph structural path. This is external proof of concept, not an Ariadne runtime capability or integration test. Internal references and artifacts are retained in the original development repository.
- **Evaluation claims.** A Track A result does not show Track B usefulness. A small feasibility pilot is not evidence of effectiveness or ineffectiveness.

## 5. Open conflicts with existing documents

These were found by comparing existing documents against section 1. They are recorded here so they are not resolved silently. Resolve each by user decision, then delete it from this list.

1. **Older framing outside this repository.** A related internal document uses the earlier project framing. Left unchanged by user decision (2026-10-09); local reference omitted from this copy.
Conflicts 2–5 found on 2026-10-12 (README, `AGENTS.md`, `PRODUCT_DELTA.md` and `GRAPH_SCOPE_PROPOSAL.md`) were resolved the same day by user decision and aligning those documents.

Milestone reports keep their original statements (for example `STAGE_4.md` on deferring an iterative planner). They are historical records, not conflicts.
