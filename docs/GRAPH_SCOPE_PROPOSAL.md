# Proposal: durable source knowledge with first-class graph scope

> **Intent:** Ariadne's project intent is defined in the approved [project charter](PROJECT_CHARTER.md). This document is architecture and design. Where it conflicts with the charter, the conflict is listed in the charter's [open conflicts](PROJECT_CHARTER.md#5-open-conflicts-with-existing-documents); it is not resolved here.

Status: **approved 2026-10-12 as the basis for the section 12 slice only, which is implemented and merged** (`d4aa915`). The rest is historical design reasoning. The revised [charter](PROJECT_CHARTER.md) and [architecture](ARCHITECTURE.md) are authoritative where they differ. The text below is unchanged from the original proposal.

| Section | Disposition under the approved architecture |
| --- | --- |
| §0 Scope invariants | **Adopted and normative** (charter invariant 10, architecture §9). Enforced offline by the section 12 slice. |
| §1 Summary | Historical. Items 1 and 5 are superseded as below. |
| §2 Canonical representation (acquisition, statement, assessment, requirement) | **Superseded** by the Finding model (architecture §7). No generalized statement store is planned. The distinction between observed, declared, supplied, configured and hypothesized knowledge carries over. |
| §3 Graph provenance and scope | Per-pattern `GRAPH ?gN` with `VALUES`, witness graphs and the occurrence probe are **adopted**. Named scopes and graph-role records are not scheduled. **The freshness paragraph is superseded**: counts and declared modified dates are weak indicators, never content fingerprints (charter invariant 8, architecture §7). |
| §4 How Ask chooses graph scope | Unknown occurrence as a requirement is **adopted**. Source cards are not scheduled. |
| §5 Explore coverage | **Superseded** by gap-driven exploration and the exploration log (architecture §4). |
| §6 Documents and structured or visual models | **Superseded.** Supplied-model extraction is deferred; generic modeling and ETL machinery is delegated (charter §3). |
| §7 Model view versus durable storage | **Superseded** for external consumers by the knowledge package and lint (architecture §10). |
| §8–§10 Raw evidence, storage, messy versus clean sources | Consistent with the architecture. |
| §11 Interim behaviour | Still current. |
| §12 Smallest next implementation slice | **Implemented** (`d4aa915`). |
| §13 Conflicts, approvals and what is unproven | Historical. |

Labels used throughout:
- **[observed]**: a live read-only query against the GlyCosmos Virtuoso mirror (private endpoint omitted from this snapshot) during operator-driven characterization on 2026-10-12. This is external evidence, not Ariadne runtime knowledge.
- **[code]**: code or docs inspected in this repository.
- **[proposal]**: design.

The live mirror has 159 named graphs **[observed]**. Relevant entities and predicates span multiple graphs. The union default graph is useful but includes metadata and system graphs and loses graph provenance. A single graph silently breaks legitimate joins. RDF graph scope must therefore be first-class.

## 0. Scope invariants

These are normative for this proposal. Every later section must be read consistently with them, and an implementation must enforce them in the runtime, not in model instructions.

1. **Query scope MUST be a subset of the authorized view.** No planner choice, named scope, reuse or fallback can produce a query scope containing a graph outside the authorized view. An empty intersection stops before compilation; it is never replaced by an omitted dataset clause.
2. **Witness graphs MUST come from the effective query scope.** A witness graph outside the effective query scope is a validation failure, not evidence. Compiled queries constrain each graph variable to that scope, and result validation rechecks it.
3. **Supplied, declared and model-derived claims cannot expand authorization.** Documents, YAML/JSON/OWL/SHACL/SVG models, in-band publisher metadata (SD, VoID) and model proposals may prioritize probes, narrow scope or support meaning. They never add a graph to the authorized view or to a query scope beyond it. Only operator configuration defines the authorized view.
4. **Unknown graph occurrence is an unresolved requirement, not silently widened scope.** When the graphs realizing a pattern are unknown, the planner records a `graph_occurrence` requirement. Any plan that runs over a broader enumerated scope to resolve it is an explicit, recorded and reported choice within the authorized view. It is never an implicit widening.
5. **`endpoint_union` is explicitly opaque and engine-dependent.** It must never be treated as equivalent to an enumerated named-graph set unless that equivalence has been qualified for the particular source, with the qualification recorded as endpoint-behaviour evidence carrying its own scope and freshness. Without qualification, results obtained in `endpoint_union` mode carry `endpoint_union` scope and cannot support graph-scoped claims.

## 1. Summary

1. **Canonical store:** a typed **statement store** in SQLite, plus immutable content-addressed raw payloads on disk. Every statement carries an explicit *basis* (observed, declared, supplied, configured, derived or hypothesis) and an explicit **graph scope**. RDF is an export format, not the authority.
2. **Three separate graph scopes:**
   - **Authorized view:** what may be queried. Only the operator sets it.
   - **Query scope:** what one plan touches. The runtime picks it, and it is always a subset of the authorized view (invariant 1).
   - **Witness graphs:** where evidence was actually found. This is recorded per triple pattern and drawn from the query scope (invariant 2).

   Today `SourceView` plus one `default_graph` merges all three **[code]**.
3. **Compile to per-pattern `GRAPH ?gN` with `VALUES`, not `default-graph-uri`/`FROM`.** `FROM` merges graphs into one anonymous default graph and loses provenance just as the union does. Per-pattern graph variables keep cross-graph joins and provenance. For one entity, per-pattern `GRAPH ?g1 … GRAPH ?g2` returned 8 graph combinations whose rows summed to the union's 65 **[observed]**.
4. **The model never sees all 159 graphs.** The planner derives scope from statements about which graphs each predicate and path occurs in. The model sees a compact source card with named scopes and warnings. Unknown graph occurrence becomes a missing requirement (invariant 4), the same way unknown relations are handled today.
5. **Documents, YAML, OWL, SHACL and SVG produce *supplied* statements.** These are test targets and meaning support. They never change the eligibility of an observed statement and never expand authorization (invariant 3). Disagreements become explicit discrepancy records.

## 2. Canonical representation

Architecture §6–7 already chose one SQLite store and warned against "a separate knowledge graph containing Ariadne's beliefs" **[code]**. This proposal keeps that and generalizes today's `Observation`/`Discovery` pair into four layers:

| Layer | Record | Mutability | Example from GlyCosmos |
|---|---|---|---|
| Raw | **Acquisition**: exact request, endpoint and proxy config digest, time, raw response bytes (hash plus file), source fingerprint at that moment | Immutable | The SD graph query response; `COUNT(*)` on `glycoprotein` |
| Assertions | **Statement**: typed kind, subject keys, *basis*, *graph scope*, locator into its acquisition or resource | Append-only; superseded, never edited | "`glycoprotein` has 18,803,376 triples" (observed); "…has 19,497,114" (declared by VoID) |
| Judgement | **Assessment**: statement × supporting/contradicting acquisitions, validator name and version, outcome `supports | contradicts | inconclusive` | Append-only | Declared count *contradicts* the observed count; the graph's `dct:modified` is 2025-03-24 |
| Work | **Question/Requirement**: an open item with target, reason and blocking status | Opened and closed | "Which graphs carry `glycan:has_taxon`?" |

**Eligibility is derived from assessments, freshness and dependencies, not stored as truth.** This matches today's design, where eligibility is checked rather than persisted as lifecycle state **[code: `eligible()`, revocation]**.

### Basis

| Basis | Meaning | Can it validate a structural claim? |
|---|---|---|
| `observed` | An admitted probe's validated result in this source and scope | Yes; it is the evidence |
| `declared` | In-band publisher metadata such as the SD graph, VoID, or OWL graphs inside the source. Two layers: *that the triples exist* is observed; *what they assert* is declared | No. It is a strong hint and test target |
| `supplied` | Extracted from a registered resource (document, YAML, OWL, SHACL, SVG), with locator and extractor version | No. It is a hint, test target, and meaning support after review |
| `configured` | Operator assertion: authorized view, named scopes, graph roles, trust policy | Grants authority, not evidence |
| `derived` | A named mechanical transformation of other statements | Only as strong as its inputs; invalidated with them |
| `hypothesis` | Proposed by a model or heuristic, not yet tested | No |

Only `configured` statements made by an operator can define the authorized view. No other basis can expand authorization (invariant 3).

**Contradictions** are assessments with outcome `contradicts`. Both sides stay visible and are never deleted or overwritten. **Unresolved questions** are open Requirement records. A missing statement is not a negative. A negative is an observed statement scoped to a probe, and it expires conservatively. This applies charter invariant 6 and architecture §3.3/§7 **[code/docs]**; it doesn't change them.

## 3. Graph provenance and scope

**Graph registry [proposal].** Per source, each graph IRI gets statements of different bases:
- `graph_exists`: observed.
- `graph_size` with method: observed. Counts took 0.04–0.16s on the mirror **[observed]**, but that is endpoint behaviour, not a general assumption.
- `graph_declared`: title, VoID counts, modified date (declared).
- `graph_role`: data, metadata, system, ontology or unknown.

Roles are claims with their own basis:
- `virtrdf`, `DAV` and `ldp` are system graphs by *configured* or engine-profile knowledge.
- `*/void` is metadata by *hypothesis* from naming, until confirmed by content.
- The 25 graphs absent from the SD **[observed]** are `role: unknown`. That doesn't make them unimportant: `glycans_literature` has 40M triples.

**Per-pattern graph occurrence is the core reusable knowledge.** Examples:
- `predicate_in_graph(p, g, count|witness)`.
- `class_in_graph(c, g)`.
- `join_witness(g1:p1 ⨝ g2:p2 on ?x)`.
- `path_realization(relation, hops[{pattern, graph_set}])`.

For example, `has_glycosequence` occurs in {glycosequence, wurcsrdf} and `has_resource_entry` in four graphs **[observed]**. A path realization stores each hop's graph set, so recombining hops can't silently drop or widen graphs.

**Named scopes ("dataset views") should exist [proposal].** These are reusable, versioned sets of graphs, but always *enumerated* when used:
- **Rules are only for authoring.** A rule such as "`rdf.glycosmos.org/*` minus `*/void`" is resolved against a recorded graph-list fingerprint, so a newly appearing graph never enters silently.
- **Operator-defined scopes** are configured, for example `glycan-core`.
- **Explore-derived scopes** are derived. For example, "graphs that witnessed this path" narrows a query but grants nothing.
- **Naming a scope** with scientific meaning ("the glycoprotein dataset") is an interpretation and needs support.

Every named scope, whatever its basis, is intersected with the authorized view when used (invariant 1).

**Union mode is a recognized but opaque scope (invariant 5).** `endpoint_union` has engine-defined membership. Prefer an enumerated named-graph scope instead, such as "all named graphs in the authorized view except system/metadata graphs", compiled with `GRAPH ?g`. That enumerated scope is *not* treated as equivalent to the union. On this Virtuoso build, union and `GRAPH ?g` agreed for one entity **[observed]**. That is a single data point toward a source-specific qualification, not the qualification itself. Other engines' default graphs need not equal the union of named graphs.

**Multiplicity.** The same predicate asserted in several graphs multiplies rows (5 × 13 = 65) **[observed]**. Distinct-entity answers use `DISTINCT` over projected variables. Witness graphs are kept as a separate aggregated column or evidence table, so duplicates never inflate counts. This is architecture §3.3 applied to graphs.

**Freshness.** Use a per-graph fingerprint (observed size plus declared modified date) rather than one source-wide revision. A change in one graph then invalidates only statements scoped to it. Most graphs on the mirror have no reliable revision token, so this is a time-bounded staleness signal, not proof of an unchanged graph (architecture §7).

## 4. How Ask chooses graph scope

1. **The model gets a source card, not a graph list.** It contains: source title; at most about 12 named scopes, each with title, size and freshness; relevant relation handles with meaning status and graph summary ("3 graphs, glycan-core"); and warnings. Graphs appear only as request-local handles (`graph_2`), as architecture §3.1 already proposes for entities.
2. **The user may name a dataset** ("in GlycoProtDB"). The model proposes it as a *scope mention*. The runtime resolves it like an entity, by lexical match against declared and supplied graph titles, or it asks for clarification. A resolved mention can only narrow scope (invariant 3).
3. **The planner computes the query scope** for each hop: the observed graph set ∩ the authorized view ∩ any user-requested scope.
4. **If a hop's graph occurrence is unknown**, the planner records a `graph_occurrence` requirement (invariant 4). Then:
   - If probing is allowed, it runs a bounded probe, e.g. `SELECT ?g (COUNT(*) …) { GRAPH ?g { ?s <p> ?o } } GROUP BY ?g` within `VALUES ?g`. Its cost across 159 graphs is **unqualified**.
   - Otherwise, the runtime may choose to execute over an explicitly enumerated data scope within the authorized view, with per-pattern `GRAPH ?gN`. This choice is recorded in the plan and reported in the answer as a resolution attempt, not a silent widening. The answer's witness graphs, which lie inside that scope (invariant 2), then become observed statements for later reuse. Ask improves the source model as a side effect.
5. **The answer reports** effective scope, excluded graphs, witness graphs per hop, and multiplicity handling, replacing today's `named_graph_coverage: "not established"` **[code: ask.py]**.

## 5. Explore coverage

**Coverage record [proposal].** Each record holds:
- the scope element: one graph *or a graph combination*;
- probe kind: graph list, size, predicate inventory, class inventory, anchored neighbourhood, presence across graphs, join test;
- parameters;
- completeness: `exhaustive | bounded | sampled(method)`;
- result digest and fingerprint at the time.

A coverage matrix (graphs × probe kinds, plus a graph-pair join table) is a **derived view**, not stored truth.

- **Sampling method is mandatory metadata.** During characterization, an index-order `LIMIT 20000` "sample" returned only `rdf:type` triples **[observed]**. It was biased, not representative, and coverage built on it must say so.
- **Cross-graph discovery starts from entity presence across graphs.** One IRI appeared in 10 graphs as subject and 5 as object **[observed]**. That produces *candidate* join edges, which join probes then witness or fail to witness, scoped and expiring. This generalizes the external three-graph GlyCosmos path experiment **[charter]** into a runtime mechanism.
- **Remote autonomous Explore stays gated** (charter §3). Coverage records serve local fixtures first.

## 6. Documents and structured or visual models

**Pipeline: Resource → Extraction → supplied statements, each with a locator.** The existing `Resource` model, with its review and dispute states and attribution, already covers the first step **[code: documents.py]**.

| Input | Extraction | Locator |
|---|---|---|
| Prose / Markdown | Excerpt retrieval only (as today); claims only via reviewed mapping | `chars:a:b` (exists) |
| YAML / JSON (e.g. rdf-config) | Deterministic, versioned parser into expectation statements (class, predicate, graph, example) | Key path |
| OWL | rdflib parse → declared domain/range/subclass as `supplied` expectations, *not* populated usage | Axiom IRI or triple |
| SHACL | Shapes → expectation statements (property, cardinality, datatype) and recheckable probe templates | Shape plus path |
| SVG | Structured element/label/edge extraction only when the file has addressable elements. Model extraction from a picture is a *hypothesis about the document* and needs review | Element `id` |

**Precedence.** A supplied or declared statement can:
- prioritize probes;
- supply meaning support after review;
- generate a discrepancy when contradicted.

It can never make an observed statement ineligible or eligible, and it can never expand authorization (invariant 3). A graph named in a supplied model but outside the authorized view stays unqueried. Architecture §10 already says a textbook may support an interpretation the graph contradicts **[docs]**.

## 7. Model view versus durable storage

| Kept durably (SQLite + payload files) | Provided to the model per request (derived, budgeted) |
|---|---|
| All acquisitions, raw bytes, statements of every basis, assessments, coverage, questions, superseded history | Source card: named scopes, sizes, freshness, warnings |
| Full graph registry (159) with roles and fingerprints | Only graphs relevant to resolved handles, as request-local handles |
| Per-hop graph sets, join witnesses, negatives | Relation handles: roles, meaning status, "N graphs" summary |
| Extracted supplied claims with locators | At most a few bounded excerpts or expectations relevant to unresolved terms |

The model view is regenerated from the store and has no authority of its own (architecture invariant 13). Mixed vocabularies such as three `Lectin` classes in one graph **[observed]** reach the model only as alternatives when a requirement needs disambiguation.

## 8. What remains raw evidence

Raw evidence includes:
- exact queries, raw response bytes and their hashes;
- endpoint and proxy configuration digest;
- source fingerprints;
- original resource bytes plus extractor or parser version;
- in-band SD and VoID responses.

Everything interpretive is re-derivable and therefore correctable: graph roles, extracted claims, assessments, scope definitions, coverage summaries. If an extractor or validator improves, its statements are re-derived, the old ones are superseded, and answers keep their original support (architecture §7).

## 9. Storage choice

- **SQLite is authoritative.** It provides transactions for admission, consumption and activation, which are already used **[code]**; indexed lookups by graph IRI, kind and status; and it's in the standard library. Today's tables store hashed JSON documents **[code]**. Evolve them into typed tables, or keep JSON plus indexed columns such as `statement_graphs(statement_id, graph_iri, role)`, with an explicit migration.
- **Content-addressed files** hold large raw payloads and original resources. The architecture §6 intent is not fully realized yet; receipts live inside SQLite today **[code]**.
- **RDF (PROV-O, VoID, SD-style) and JSONL** are *export* formats for inspection and interoperability.

Why RDF is not canonical:
- It needs reification or RDF-star for lifecycle and assessments.
- It has no transactional admission semantics.
- Ariadne's beliefs would use the same IRIs as the source data, which invites confusion and conflicts with the architecture §7 reduction rule.

rdflib is still used to *parse* OWL and SHACL.

## 10. Messy versus clean knowledge base

Both use the same machinery and differ only in operator policy: `declared_metadata: hint | trusted_for_planning`.
- **Messy (GlyCosmos):** declared metadata is a hint. Counts drift (18.8M against 19.5M), and the SD omits 25 graphs **[observed]**.
- **Clean:** with `trusted_for_planning`, declared schemas and graph maps let the planner build candidate plans immediately, and one cheap witness probe validates a reusable pattern.

A clean source gets fewer probes, not weaker evidence. Charter invariant 2 forbids letting declared schema substitute for observations. Neither policy lets declared metadata expand authorization (invariant 3).

## 11. Interim behaviour before this is implemented

1. **Leave `default_graph` unset.** A single graph silently breaks joins: 0 rows against 2 expected **[observed]**.
2. **State the warnings plainly**, in the profile comment now and in Ask output once code changes are approved:
   - unscoped queries include system graphs; the first smoke-test result came from `virtrdf` **[observed]**;
   - provenance is lost;
   - multi-graph assertions multiply rows;
   - `triple_exists` is satisfiable by system and metadata triples.
3. **"Broad discovery via the union" can only be operator-driven today.** Ariadne's own discovery doesn't run against HTTP sources: neighbourhood inspection rejects them, and the deployment sets `max_probes=0` **[code]**. Remote Explore remains gated by the charter. Operator-driven characterization is external evidence, not Ariadne knowledge.
4. **For manual work, prefer `GRAPH ?g` patterns over graph-less patterns.** They returned the same rows in the observed case and keep provenance. That is not a qualification of union equivalence (invariant 5).
5. **Don't persist union-mode findings as graph-scoped knowledge.** With today's settings, remote Ask creates no reusable discoveries **[code: `max_probes=0`]**, so nothing needs to change yet.

## 12. Smallest next implementation slice

**Prerequisite (docs, needs user approval under AGENTS rule 8 as an architectural change):** a short ARCHITECTURE §7/§9 addition defining graph scope, basis, the section 0 invariants, and the evidence requirements for `predicate_in_graph` and `path_realization`. IMPLEMENTATION_PLAN already lists this as "design work needed before implementation" **[docs]**.

**Code slice (offline only, local fixture):**
1. Add a `GraphScope` record (enumerated IRIs plus mode `local | named_set | endpoint_union`) to receipts and observations. Use an explicit schema migration; old records stay inspectable.
2. Build a small multi-graph rdflib `Dataset` fixture reproducing the GlyCosmos traits:
   - an entity spanning three graphs;
   - one predicate in two graphs;
   - a metadata graph with a wrong declared count;
   - a system graph.
3. Add one receipt-backed probe: predicate → graph occurrence within a scope.
4. Compile relation bindings with per-pattern `GRAPH ?gN` + `VALUES`, returning and retaining witness graphs.
5. Tests:
   - a single-graph default breaks the join;
   - per-pattern scope finds it with provenance;
   - `DISTINCT` entity answers are unaffected by multi-graph duplicates;
   - the system graph is excluded;
   - a scope change or graph-fingerprint change blocks reuse;
   - section 0 invariants 1, 2 and 4: a query scope outside the authorized view is rejected before compilation, a witness graph outside the query scope fails validation, and unknown occurrence yields a requirement rather than a wider scope.

The slice excludes declared or supplied ingestion, coverage records, the source card, remote probing, and Explore loop changes. It advances the version-one requirements "correct named-graph scoping" and "deterministic tests over two structurally different RDF domains" (the fixture's structure differs from `synthetic`).

## 13. Conflicts, approvals and what is unproven

- **Conflicts:** none with the charter. Graph scope is already in charter invariant 4 and the version-one scope. The design is consistent with architecture §6/§7 (one store, no belief graph) and §9 (keep graph roles through lowering).
- **Needs user approval:** the statement/basis/assessment generalization of `Discovery` is a major architectural change.
- **Unproven:**
  - Union ≡ `GRAPH ?g` equivalence is shown for one entity on one Virtuoso build. It is not qualified (invariant 5).
  - The cost of unbound `GRAPH ?g` and of `predicate_in_graph` probes across 159 graphs is untested.
  - Per-graph fingerprints depend on counts staying cheap.
  - SVG extraction value is unknown until there's a real diagram.
