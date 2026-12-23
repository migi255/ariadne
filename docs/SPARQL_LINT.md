# Evidence-backed SPARQL lint, report version 1

Status: **implemented (M2b, 2026-10-13)**. Produced by `ariadne.lint.lint(query, store, source)` and by `ariadne lint`. It helps an external query proposer (an NL-to-SPARQL system or an LLM) find structural problems using knowledge Ariadne has already recorded. It is not a general SPARQL validator.

Lint parses the query with rdflib's SPARQL parser and algebra, the same library admission uses. It never executes the query, contacts an endpoint, calls a model or writes to the store.

**A lint report is not execution authorization.** Every query must still pass the executing system's admission and access control: Ariadne's own admission for its compiled plans, and, for external systems, their trusted gateway. A report with no warnings is not evidence that a query is correct, complete or scientifically meaningful.

## Interface

```
lint(query: str, store: EvidenceStore, source) -> dict
ariadne lint DATABASE DATA --source ID --view NAME [--graph IRI ...] --query FILE|-
```

The `source` object is the caller's authorization: its `view` and `authorized_scope`, with the source content used to judge freshness. If either cannot be established, lint raises `ValueError` (the CLI exits 1), the same fail-closed check the knowledge package uses. The CLI's `DATA`, `--graph` and store options match `ariadne package` ([KNOWLEDGE_PACKAGE.md](KNOWLEDGE_PACKAGE.md)). The store is opened read-only.

## Report

| Field | Meaning |
| --- | --- |
| `format`, `version` | `"ariadne-lint"`, `"1"` |
| `notice` | The two limits above |
| `source` | `source`, `view`, `revision`, `authorized_scope` |
| `status` | `blocked` if any diagnostic is blocked; otherwise `warning` if any is a warning; otherwise `not_fully_analysed` if the query used constructs outside the analysed subset (or did not parse); otherwise `no_evidence_based_issues` |
| `analysis` | `complete` (every construct was in the analysed subset) and the `unsupported` construct names |
| `recognized_routes` | Identifiers of recorded bridge Findings the query's conjunctive patterns realize |
| `diagnostics` | Sorted by level, code and message. Each has `level`, `code` and `message`, plus `pattern` or `patterns`, `graph`, `route`, `evidence` (Finding and receipt identifiers) and `scope` where applicable |

Output is deterministic for the same query, store state, source content and authorized scope.

### Codes

| Level | Code | When |
| --- | --- | --- |
| blocked | `graph-outside-authorized-scope` | `GRAPH <iri>`, a VALUES member of a graph variable, or a dataset clause names a graph outside the authorized scope (for a `local` or `endpoint_union` authorization, any named graph). The message is the same whether or not the graph exists. |
| blocked | `dataset-clause-not-admitted` | `FROM` / `FROM NAMED` naming an authorized graph: raw dataset clauses are not admitted; scope comes from the authorized view. |
| blocked | `unrestricted-graph-variable` | `GRAPH ?g` with no VALUES restricting `?g` to IRIs. |
| blocked | `unscoped-pattern` | Under an enumerated (`named_set`) authorization, a pattern outside any GRAPH: admission requires every pattern to name its graphs. |
| blocked | `service-not-admitted` | `SERVICE`. |
| blocked | `update-not-admitted` | SPARQL Update. |
| warning | `predicate-not-in-graph` | A pattern is pinned to graphs where an eligible **exhaustive** occurrence Finding, whose scope covers all of them, shows the predicate has no witness. |
| warning | `predicate-case-mismatch` | Eligible exhaustive evidence shows the predicate nowhere in its scope, and a predicate differing only in case is observed. |
| warning | `bridge-guard-missing` | The query realizes a recorded route but omits its **whole** guard set: no intermediate node is restricted to its recorded namespace (as `STRSTARTS(STR(?v), "prefix")`, or a constant IRI with that prefix). Near-miss runs, which dropped every guard, reached additional targets. |
| warning | `relationship-evidence-ineligible` | The query realizes a recorded route whose evidence is no longer valid: stale, revoked, tampered or contradicted. |
| warning | `relationship-not-answer-safe` | The query realizes a structurally valid route that is not safe as an answer: ambiguous (a competing route disagrees on a tested anchor), from an incomplete search, or with an inconsistent search record. |
| warning | `fan-out-observed` | On some supporting tested anchors, the recorded route reached more than one target. The count is reported; nothing is claimed about other entities. |
| unknown | `no-occurrence-evidence` | No current, complete occurrence evidence for the predicate in those graphs. A case variant, if observed, is mentioned without a verdict. |
| unknown | `bridge-guard-partial` | The query keeps some guards and omits others. Near-miss runs dropped all guards together, so whether the omitted ones matter alone is not established. (Corrected in M2c: M2b warned here, which overclaimed; on the fixture, dropping only the `urn:acc:` guard returns the same rows.) |
| unknown | `guard-unrecognized` | A demonstrated guard is missing in recognized form, but the variable is filtered in some other form. |
| unknown | `hop-graph-unwitnessed` | A recognized route's hop is pinned to a graph in which no tested anchor's join was witnessed. Absence is not established. |
| unknown | `construct-not-analysed` | OPTIONAL, UNION, MINUS, EXISTS, property paths, subqueries, aggregates, CONSTRUCT or DESCRIBE. |
| unknown | `not-parsed` | The text is neither a parseable query nor an update. |

Warnings come only from eligible evidence that the store re-derives from receipts, within the caller's view and authorized scope. Without such evidence, the result is `unknown`, never a pass.

## Analysed subset

- **Fully analysed:** SELECT and ASK with basic graph patterns, `GRAPH <iri>`, `GRAPH ?g` with VALUES, FILTER, BIND, VALUES, DISTINCT/REDUCED, ORDER BY, LIMIT/OFFSET.
- **Partly analysed:** for every other construct, scope rules still apply everywhere (including inside OPTIONAL, UNION, EXISTS and subqueries), and occurrence evidence still applies to any pattern with an explicit graph. A pattern pinned to a graph that cannot hold its predicate can never match, wherever it appears. Relationship recognition (guards, route safety, fan-out) covers only plain conjunctive patterns.
- **Property-path patterns** are not judged at all.
- **SERVICE** is blocked, and its body is not inspected.
- **Comments and string literals** never count: diagnostics come from the parsed algebra, not from the query text.

## Graph provenance

Three kinds of graph information are kept separate:

1. **Observed predicate locations.** Occurrence Findings record which graphs of a scope contain a predicate: exhaustively, or as witnesses. A bridge hop's `graphs` field is also of this kind. It is the set of graphs where the hop's predicate may occur, taken from occurrence evidence before the join was tested.
2. **Graphs that witnessed a specific hop.** Join-witness probes bind each hop's pattern with `GRAPH ?gN`, and the validated receipt records, for every result row, the graph that witnessed each hop. Lint derives these from the bridge's receipts on each use (in the fixture, hop 3 was witnessed only in `urn:g:proteins`, although its predicate also occurs in two other graphs). This needed no change to discovery or to the receipt format.
3. **Graphs selected by the query.** The `GRAPH` IRIs, or VALUES members, in the query under lint.

Lint warns about (3) against (1) only when (1) is exhaustive for a scope covering the selected graphs. It compares (3) with (2) only to report `hop-graph-unwitnessed`, because (2) covers the tested anchors only and does not establish absence. Possible predicate locations are never used as evidence of a witnessed join.

Since M2c, package format 1.1 exports (2) as `witnessed_paths`: per-row combinations, never merged across anchors. Lint and the package share one implementation of it.

## Caller-scoped authorization

Ariadne treats the source object as the caller's effective authorization. It does not authenticate anyone. A trusted gateway (for TOHSA, AAII) is expected to construct that object from the authenticated user's effective permissions and to enforce them again at execution time. A model is only an untrusted proposer: it supplies query text, never the view or the scope.

- Lint and the knowledge package disclose only Findings of the caller's view whose recorded scope lies within the caller's authorized scope. Diagnostics for restricted graphs do not reveal whether those graphs exist.
- Knowledge is visible to a second caller only if every graph it was derived from is within that caller's own authorization; such a caller could derive it independently. It never becomes executable through lint: lint executes nothing.
- Tested: two callers with overlapping graph sets each see their own routes and none of the other's route identifiers or private graph names, in both lint reports and knowledge packages.
- **Not modelled yet:** purpose and project restrictions, per-user stores, and the identity of who discovered a Finding. A shared store and the operator CLI (`inspect`, `export`, `notes`) still read everything. Before multi-user deployment, purpose and project would need to become part of the authorization object, and the operator commands would need to stay operator-only.

## Examples (from the bridge fixture; `source` and `notice` omitted)

**Correct route, with its guards and graphs:** `"status": "no_evidence_based_issues"`, `"diagnostics": []`, `"recognized_routes": ["…2e"]`. This means no recorded evidence shows a problem, not that the query is correct.

**Incorrect: both guards are dropped and the last hop is pinned to `urn:g:pathways`:** `"status": "warning"`

```json
{"level": "warning", "code": "bridge-guard-missing", "route": "…2e", "evidence": ["…2e", "…1a", "…1c", "…1e"],
 "message": "Without restricting ?key to urn:key:, ?acc to urn:acc:, recorded near-miss runs reached additional targets for tested anchors."}
{"level": "warning", "code": "predicate-not-in-graph", "evidence": ["…0c"], "scope": {"mode": "named_set", "graphs": ["urn:g:bridge", "…"]},
 "pattern": {"subject": "?protein", "predicate": "urn:p:link", "object": "?acc", "graph": "urn:g:pathways"},
 "message": "Complete evidence shows no urn:p:link in urn:g:pathways; within its scope it occurs only in: urn:g:bridge, urn:g:genes, urn:g:proteins."}
{"level": "unknown", "code": "hop-graph-unwitnessed", "route": "…2e",
 "message": "No tested anchor's join was witnessed with hop 3 in urn:g:pathways (witnessed in: urn:g:proteins); absence is not established."}
```

**Unknown and blocked: a case variant, an OPTIONAL, and an unauthorized graph:** `"status": "blocked"`, `"analysis": {"complete": false, "unsupported": ["OPTIONAL"]}`

```json
{"level": "blocked", "code": "graph-outside-authorized-scope", "graph": "urn:g:system",
 "message": "Graph urn:g:system is not within the authorized scope; whether it exists is not disclosed."}
{"level": "unknown", "code": "construct-not-analysed", "constructs": ["OPTIONAL"], "message": "…"}
{"level": "unknown", "code": "no-occurrence-evidence", "pattern": {"predicate": "urn:p:Link", "graph": "urn:g:genes", "…": "…"},
 "message": "No current, complete occurrence evidence for urn:p:Link in these graphs; absence is not established. A predicate differing only in case is observed: urn:p:link."}
```

The case variant becomes the warning `predicate-case-mismatch` only after a complete occurrence probe shows `urn:p:Link` absent from the scope.

## Limits

- Lint knows only what Ariadne has recorded for this view: occurrence Findings, bridges, and their receipts. Most predicates in an external query have no evidence, so most outcomes are `unknown`.
- Route recognition matches exact hop predicates and directions over plain conjunctive patterns, and only routes from each requirement's latest search. Rewritten equivalents (property paths, UNION branches, subqueries) are not recognized.
- Guards are recognized only as `STRSTARTS(STR(?v), "prefix")`, or as a constant IRI with that prefix. Any other filter on the variable gives `guard-unrecognized`.
- Multiplicity evidence exists only for recorded bridges (targets per tested anchor). There is no general cardinality knowledge.
- HTTP sources: their authorization is `local` today, so every named-graph reference is blocked. This mirrors admission, which rejects graph-scoped plans over HTTP, and no evidence is available for them.
- There are no operator-recorded traps (excluded by design in M2b). A documented trap that no Finding supports cannot be reported.
