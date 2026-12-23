# Ariadne Knowledge Package, format version 1.6

Status: **implemented (M2a, 2026-10-13; version 1.1 with per-hop witnessed graphs, M2c; version 1.2 with remote-route rechecks and 1.3 with value-mapped hops, 2026-10-14; 1.4 with graph profiles and coverage; 1.5 with the supplied-claim audit, 2026-10-15; 1.6 with optional exhaustive inventories, 2026-10-16)**. Produced by `ariadne.package.knowledge_package(store, source, *, profile_sha256=None, recheck=False)` and by the `ariadne package` CLI command. Serialization (`ariadne.package.dumps`) is deterministic: sorted keys, two-space indentation, and lists ordered by identifier. Given the same store state, source content and authorized scope, the output bytes are the same.

The package is a portable snapshot of structural knowledge Ariadne has assessed. It does not depend on any model, MCP server or semantic-web application. Ariadne's SQLite evidence store stays authoritative. A package carries no execution, scope or persistence authority, and it is not proof that its contents are still valid: a consumer should revalidate against the source (compare `source.revision` and the Findings' fingerprints) before relying on it.

Consumer-specific projections, such as TogoMCP's MIE YAML (M2c, not implemented), are derived from this package or from the same Findings. They are not part of this format.

## What a package contains

Three things are kept apart:

| Question | Where | Decided by |
| --- | --- | --- |
| Is this structure supported by evidence? | an entry in `findings` | the store's `finding_status`: receipts re-derive the claim, it is in scope, the content is unchanged, dependencies are valid, it is not revoked or contradicted |
| Does an authority give it a meaning? | an entry in `interpretations` | `interpretation_status`: authority is current, document support is valid, the realizing Finding is eligible, there is no competing interpretation |
| May it guide query planning or answering? | `findings[].guidance` | the one use the store can qualify for that kind of Finding (below) |

A valid structural Finding is not an answer strategy, and it has no meaning. Only an Interpretation carries meaning, under its recorded authority.

## Authorization and exclusion

- The package covers exactly the `source` object it is built for: that object's `view` and `authorized_scope`. If either, or the source revision, cannot be established, nothing is exported (`ValueError`). The CLI then exits with status 1.
- Findings with another view, or whose scope is not within the authorized scope, are **omitted entirely**: not listed, not counted, not named in any reason.
- In-scope Findings and Interpretations that fail eligibility (revoked, tampered or unsupported receipts, changed source, ineligible dependency, unresolved contradiction, profile change, lost document support, competing meaning) appear only in `withheld`, with their identifier, kind and reasons. Their structure is not exported, so it cannot be mistaken for valid knowledge.
- A stored record that fails its checksum or schema has no establishable scope, so it is omitted.
- No query results, anchors, seeds or receipt contents are exported. Receipts are referenced by identifier and the SHA-256 of the stored receipt document, which lets a holder of the store verify them.
- Local evidence never vouches for an HTTP source. HTTP sources produce no Findings, so their packages are empty.
- Profile-configured meaning needs the current curated profile digest from a trusted caller (`profile_sha256`). Without it, configured Interpretations are withheld ("current curated profile not supplied"). The CLI does not take a digest, so only operator-approved Interpretations can appear in CLI output.

## Top level

| Field | Meaning |
| --- | --- |
| `format`, `version` | `"ariadne-knowledge-package"` and `"major.minor"`, currently `"1.6"`. A minor version only adds fields; readers check the major version and reject unknown majors. Packages written as `"1"` (1.0) lack `witnessed_paths`. |
| `notice` | The limits above, in one sentence each. |
| `source` | `source`, `view`, `revision` (content hash of the authorized graphs, or of the local graph), `authorized_scope` (`mode` and `graphs`) and `profile_sha256` (the digest supplied, or `null`). |
| `findings` | Eligible structural Findings in scope. |
| `interpretations` | Eligible Interpretations whose realizing Finding is in scope. |
| `withheld` | `{id, kind, reasons}` for in-scope knowledge that failed eligibility. |
| `audit` | Version 1.5: supplied claims checked against this source, and gaps. See below. |

There is no generation timestamp, so the output stays deterministic. The `revision` identifies the source state that was assessed.

## Findings

Every entry has `id`, `kind`, `structure`, `evidence`, `freshness`, `provenance` and `guidance`. Bridges also have `search`.

`structure` by kind:
- `occurrence`: `predicate` and the `graphs` of the scope where it has witnesses.
- `bridge`: `from_scheme` and `to_scheme` (`name`, IRI `prefix`, `local` pattern) and `hops`, each with a `predicate`, a `direction` (`out` follows subject → object; `in` follows object → subject) and `graphs`: the graphs of the scope where that predicate was observed, which are also the graphs the join-witness plans selected for that hop. They are possible locations, not the graphs that witnessed the join. Hops join end to end: each hop's end node is the next hop's start node, except that a hop with `convert` (version 1.3) starts from that node converted by an operator-configured value map. The map is `{scheme: {name, prefix, local}, to}`. `to: "iri"` turns a literal into the IRI `prefix + lexical form`. `to: "literal"` turns a scheme IRI into its local part as a plain literal, which matches only plain (xsd:string) literals. A map is a rule supplied to discovery (`discover_bridge(..., value_maps=...)`), never inferred. A converted value supports the route only where the hop joined on it in a real triple, and a route never ends on a converted value. Lint does not match value-mapped routes. `guards` are applicability conditions: `{after_hop: i, prefix}` means the node reached after hop *i* must have an IRI starting with `prefix`. The guards are recorded as a set, only when near-miss runs without any of them reached more targets for some anchor; no guard is shown to matter on its own.
- `path`: the operator-configured `relation` (name and typed roles) and its `triples`, in one local graph.

`evidence`: `class` is `witness` (at least one witness; the rest of the scope was not examined), `sampled` (k of n; `sample` is `[k, n]` with a `method`) or `exhaustive` (complete within the stated `scope` only). `statement` is the claim worded at that strength. It is never universal, and it claims nothing about other entities, unexamined graphs or meaning.

`freshness`: `basis` is `content` (fingerprints of the assessed content) or `indicator` (change indicators with `max_age_seconds`). `state` is the state when assessed. `fingerprints` are the per-graph hashes. An indicator's "no change detected" never means "unchanged". Findings learned through a graph-scoped HTTP source have `indicator` freshness: their `fingerprints` are an `@source` entry (the hash of the source descriptor, which includes the endpoint, view and configured graph list) and one `count:N` triple count per scope graph, measured when the source was constructed. They appear only in packages for that exact source identity, never (not even as withheld) for another endpoint, view, graph list or a local source.

`profile` (version 1.4): what bounded probes observed in one authorized graph. `structure` holds `graph`, `triples_observed`, `predicates` (each with its observation count and up to five `object_forms`), `classes`, `subject_forms` and `limits`. `evidence.class` is `exhaustive` only when an unordered sample read the whole graph within its row bound. Otherwise it is `sampled`: an engine-order triple prefix plus instance samples of the observed classes, expanded. That is not a random sample, and its counts are observations, not frequencies. `limits` names every truncated probe and every observed class that was not sampled. Forms are IRI namespaces, literal datatypes with a coarse lexical shape, or `bnode`. They are observations, not mappings, equivalences or joins, which need their own Findings. Profiles are not projected into MIE.

`coverage` (version 1.4, top level): one entry per graph of the authorized scope, with the latest eligible profile and its coverage: `exhaustive`, `sampled` or `unknown`. `unknown` means not profiled; it never means empty.

`provenance`: `observed_at`, plus `receipts` and, for bridges, `near_miss` as `{id, sha256}`, and `dependencies` (identifiers of Findings this one relies on).

`witnessed_paths` (bridges, version 1.1): the graphs that actually witnessed the hops, derived from the validated join-witness receipts. Each entry is one combination that a single result row showed together, with `graphs` (one list per hop: the graphs whose triples matched that hop in that row), `runs` (how many supporting anchor runs showed it) and `receipts` (those runs). Combinations from different rows or anchors are never merged, so no listed path joins hops that were not witnessed together. No anchors, targets or other values are included.

`search` (bridges only): `run`, `complete` (within `depth` and the recorded limits only), `depth`, `notes` (why the search was cut short) and `alternatives` (other qualifying routes found by the same search; each is its own entry or appears in `withheld`).

`guidance`: `use`, `eligible`, `reasons` and `notes`:
- bridge, "answer route between the two schemes": the store's answer-suitability check. Ambiguous routes (alternatives that disagree on a tested anchor), incomplete searches and inconsistent search records make it ineligible. `notes` record agreement on tested anchors only, which is not equivalence elsewhere.
- occurrence, "pinning this predicate's patterns to graphs within this exact scope": eligible only for exhaustive evidence.
- path, "binding a named relation, through an eligible Interpretation": eligible only when an eligible Interpretation in this package gives it a meaning.

## Interpretations

`id`, `relation` (name and typed roles), `meaning`, `realized_by` (the path Finding's `id`), `authority` (`basis` is `configured` or `operator`; `approved_by` names an operator; `proposed_by` may name a model, which can never approve; `profile_sha256` is set for configured meaning), `document_support` (`resource_id`, `digest`, `locator`) and `notes`. An Interpretation never strengthens its Finding's evidence or widens its scope.

## Example

[`examples/knowledge-package.json`](examples/knowledge-package.json) is generated from the deterministic bridge fixture (`tests/fixtures/bridges.trig`), with fixed identifiers and clock. A test regenerates it and compares it, ignoring receipt hashes, which depend on the rdflib version recorded in each receipt. Regenerate it with `python tests/test_package.py --write-example`.

Ariadne was given three gene identifiers, the gene and protein IRI schemes, and six authorized named graphs. It was not told any predicate or path. The package shows what it found:

- **One bridge**, gene → protein: `urn:p:link` out, then in, then in, across the `genes`, `bridge` and `proteins` graphs. Its `witnessed_paths` entry pins the three hops to `genes`, `bridge` and `proteins`, shown together by both supporting runs; the predicate itself occurs in all three graphs. The guards say the first intermediate node must be a `urn:key:` node and the second a `urn:acc:` node. Without them, a near-miss run reached a decoy protein through a `urn:ext:` node (dropping only the `urn:acc:` guard changes nothing here).
- **Its strength is sampled, 2 of 3** supplied anchors. One gene has a key but no protein, so the route is not claimed to be universal.
- **The search was complete** within depth 3 and found no competing route, so `guidance.eligible` is true for use as an answer route between the two schemes. A consumer should still treat it as holding for these graphs at this `revision`.
- **It depends on an exhaustive occurrence Finding** for `urn:p:link`, which is also listed.
- **Nothing outside the authorized scope appears.** The fixture's unauthorized `urn:g:system` graph holds a direct gene → protein shortcut that the package never mentions. No anchors, targets or receipt contents are included.
- **No Interpretation is listed**, because no authority has given this route a meaning. It is structure, not a statement that genes encode those proteins.

A consumer such as an NL-to-SPARQL system can use the hops and guards to write a join from gene to protein IRIs restricted to those graphs. It can quote the evidence statement and the sample as the limitation, and it can tell from `revision` and the fingerprints when the package is out of date. It needs no access to the SQLite store to do any of this.

`guidance.recheck` (version 1.2; bridges with `indicator` freshness only): change indicators cannot show that a route still holds, so such a bridge is guidance-eligible only after a recheck in the same packaging run. Without `recheck=True` the reason `remote route not rechecked in this packaging run` is given. With it, each otherwise answer-eligible remote route has its join-witness plan re-run once per supporting anchor (at most 8 queries per route) under the source's admission and bounds. The entry records `checked_at`, `anchors`, `receipts` (`{id, sha256}`, retained in the store), `reproduced` and `reason`. Any different target set, failed query or exceeded limit leaves the route ineligible with that reason. The MIE adapter projects only guidance-eligible bridges, so nothing unrechecked becomes an example.

## CLI

```
ariadne package DATABASE DATA --source ID --view NAME [--graph IRI ...]
ariadne package DATABASE --profile PROFILE [--recheck]
```

`DATA` is the local RDF of the source. It is read to check freshness and to copy only the authorized graphs; it is never written. With one or more `--graph` options, the named graphs are the authorized scope (TriG or N-Quads input). Without them, `DATA` is one plain local graph. The store is opened read-only and is never migrated.

With `--profile`, the source is the profile's graph-scoped HTTP source (`source.graphs` must be set; see deployment). Constructing it issues one COUNT per configured graph. `--recheck` additionally runs the rechecks above; only then is the store opened for writing, to retain their receipts.

## Optional exhaustive inventories (version 1.6)

A profile requested with `profile_graph(..., inventory=("predicates", "classes"))` adds one grouped aggregate per kind over the whole graph: every distinct predicate (or class) with its triple count. It is off by default, counts against the profile's probe budget, is bounded by the source's row and time limits, and is never retried.

- The profile entry's `structure.inventory` holds `status`, `notes`, `predicates` and `classes`. `coverage` repeats the status per graph.
- **Status values:**
  - `reconciled`: the predicate counts sum to the graph's triple total measured with the same receipt (a remote `count:N` indicator or the local snapshot size);
  - `complete`: completed within bounds but not reconciled (no exact total available, or a class inventory);
  - `inconsistent`: completed, but the counts do not sum to the measured total;
  - `incomplete`: the row bound was reached, or the probe failed (refused, timed out, malformed).
- **Failures** keep their failed receipts. They are listed in the Finding's `inventory_failures` and described in `notes`.
- **Only `reconciled` or `complete` inventories are used as exhaustive evidence**, for example by supplied-claim count checks and the gap report.
- **An inventory establishes which predicates and classes exist in one graph and how often.** It says nothing about paths, values, IRI forms or which subjects use a predicate; those need path or value probes.

## Supplied-claim audit (version 1.5)

`audit` holds `claims`, `omitted` and `gaps`, produced by `ariadne.claims` (D1, first slice) from standards metadata an operator supplied: VoID, SPARQL Service Description, and a bounded subset of SHACL and OWL/RDFS.

- Each entry of `claims` keeps the claim (`vocabulary`, `stance`, `claim`, `graphs`, `term`, `value`), the structural `reading`, the supplied triples (`statement`), the `attribution` (who supplied it and the document's SHA-256), and the `check`: evidence class, recorded verdict, reason, probe receipts with their hashes, and Findings.
- `verdict` is the verdict now: the recorded one while its evidence is intact and current, otherwise `stale`, with `stale_reasons`. Verdicts are `supported`, `contradicted`, `divergent`, `unestablished` (never "absent") and `not_checkable`. `divergent` means the data departs from a documented reading that is not an integrity constraint: an RDFS/OWL range licenses inferences and does not constrain data.
- `stance` is `asserted` for VoID statistics and partitions, which say the data has something, and `declared` for Service Description graph names, SHACL and OWL/RDFS. A declared term with no observed use, or a declared named graph observed empty, is `unestablished`, never `contradicted`: an empty named graph is a valid declaration, and SPARQL cannot tell it from an absent one. Class checks use asserted `rdf:type` triples only, without RDFS/OWL entailment.
- A supported SHACL check is an observation over bounded probes, not a SHACL conformance result.
- Claims naming a graph outside the authorized scope are counted in `omitted` and never listed. Remote sources are not audited in this version.
- `gaps`, per authorized graph, lists the predicates and classes the latest eligible profile observed that no supplied claim names. It is empty when no metadata was supplied, since then everything observed is undocumented.

## Limits of version 1.3

- HTTP Findings rest on weak change indicators (triple counts) and a 24-hour maximum age; a recheck covers the tested anchors only. No live endpoint has been used yet; the behaviour is tested offline against mocked HTTP.
- Witnessed paths cover the tested anchors only; other entities may join through other graphs.
- There are no multiplicity figures (targets per anchor) in the package; lint reads them from the store.
- Below-threshold hypotheses from a bridge search (routes supported by fewer than two anchors) are not exported; they stay in the exploration log.
- Contradiction checks cover occurrence Findings only, as in the store.
- There is no signature: integrity rests on receipt hashes, which only a holder of the store can verify.

## Query-time advice (consumer interface, 2026-10-17)

A consumer need not load a whole package into a model's context. `ariadne.advice.advise(package, sparql)` (CLI: `python -m ariadne advise PACKAGE.json QUERY.rq`) parses one draft query with the existing lint parser and returns at most 8 one-sentence items. Each item cites the Finding behind it:

- **`absent_predicate` / `absent_class`:** a predicate or class used in the query does not occur in an exhaustive (reconciled or complete) inventory of the queried graph, plus the profiled graphs where it does occur.
- **`route_coverage`:** the query follows one side of a path-coverage comparison whose other side connects more (start, end) pairs. The item states that coverage is structural and that which route a question needs is not established.
- **`value_form`:** a constant's IRI namespace or literal datatype, or a plain string's lexical shape, differs from the forms observed for its predicate. Typed literals compare by value, so their lexical shapes are not compared.
- **`known_route`:** a witnessed bridge route uses a predicate in the query.
- **`scope`:** the query names a graph outside the package's authorized scope.

Only entries whose guidance is eligible and whose indicator age is within its maximum at query time are used. The others are counted under `omitted` (stale, ineligible, outside scope), never silently dropped. The advice is not a rewrite, an authorization or a scientific interpretation. `ariadne.advice.evidence(package, id)` (CLI: `python -m ariadne evidence PACKAGE.json ID`) returns one Finding's full entry, receipts included, on request.
