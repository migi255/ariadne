# D1 first slice: standards metadata as supplied claims (2026-10-15)

An offline demonstration on a synthetic fixture. It shows that the mechanism works: ingestion, verification, discrepancy and gap reporting, and fallback without metadata. It says nothing yet about downstream benefit to a consumer, about real metadata, or about remote endpoints. Protocol: [STANDARDS_AND_MAINTENANCE_PROTOCOL.md](../../docs/STANDARDS_AND_MAINTENANCE_PROTOCOL.md), Study 1 Phase 1.

Reproduce: `.venv/bin/python evaluations/standards/demo.py` (exit status 0 only if every verdict matches the fixture's ground truth). Tests: `tests/test_claims.py`.

## What was implemented

- **`src/ariadne/claims.py`.** Reads an operator-supplied metadata document with rdflib and records each claim:
  - the supplied triples it was read from, the document's SHA-256 and the attribution;
  - its structural reading;
  - the probe receipts and Findings that checked it;
  - the evidence class (`none`, `witness`, `sampled` or `exhaustive`) and an explicit verdict: `supported`, `contradicted`, `divergent`, `unestablished` or `not_checkable`.
- **Vocabularies read:**
  - **Service Description:** `sd:name`, with `sd:graph` to tie a VoID dataset to a named graph.
  - **VoID:** `void:triples`, class partitions (`void:class`, `void:entities`) and property partitions (`void:property`, `void:triples`).
  - **SHACL:** `sh:targetClass`, simple IRI `sh:path`, `sh:datatype` and `sh:nodeKind`.
  - **OWL/RDFS:** declared classes and properties, and `rdfs:range` with an XSD datatype.
  - **Kept but not checked**, as `not_checkable` with the reason: `void:uriSpace`, `void:Linkset`, `rdfs:domain`, `sh:class`, `sh:minCount` and `sh:maxCount`.
- **Checks use existing probes only:** graph profiles (E1), exhaustive graph-occurrence Findings, and one-row `rdf:type` samples per graph, reused within a run. There is no new probe type and no SHACL or OWL engine.
- **Stances.** VoID statistics and partitions are **asserted**: they say the data has something, so exhaustive evidence of absence contradicts them. Service Description graph names, SHACL and OWL/RDFS are **declared**: a declared term with no observed use, or a declared graph observed empty, is `unestablished`, never `contradicted`.
- **Ranges are not constraints.** Values that differ from an RDFS/OWL range are `divergent`: the data departs from the documented reading, but a range licenses inferences rather than constraining data, so it is not a violation. Class checks use asserted `rdf:type` triples only, without entailment.
- **SHACL value checks** cover all uses of the predicate in the examined graphs, not the shape's focus nodes. They are therefore never `contradicted`, and a supported one says it is not a conformance result.
- **Authorization.** Only the source's authorized graphs are probed. A claim naming any other graph is `not_checkable`, never probed, and omitted from the package; only its count appears.
- **Freshness.** `claim_status` re-reads a claim's receipts and Findings against the current source. If the source changed, the verdict becomes `stale`.
- **`audit`** checks a document if one is given, then profiles every authorized graph and lists what no claim names (gaps). Without a document it is exactly the existing profiling.
- **Store and package.** Store migration 5 adds a `claims` table (additive). Knowledge package 1.5 adds an `audit` section ([format](../../docs/KNOWLEDGE_PACKAGE.md#supplied-claim-audit-version-15)).

## Fixture

Domain-neutral synthetic data in four authorized graphs and one unauthorized graph ([fixture.py](fixture.py)):

| Graph | Content | Profile |
|---|---|---|
| people | 30 persons: type, name, age, worksFor; plus 3 undocumented `internalNote` triples (123 triples) | read whole |
| orgs | 6 organizations: type, label, size; one size value is the string "large" (18 triples) | read whole |
| events | 150 events: type, date, organizer (450 triples) | sampled (beyond the 200-row bound) |
| archive | empty, but declared by the metadata | read whole |
| private | data, not authorized | never read |

The rich metadata document is mostly correct, with planted errors:
- a stale triple count (20, actual 18);
- a wrong entity count (7, actual 6);
- a property partition with no data (`formerCode`);
- a declared empty graph (`archive`);
- an `rdfs:range xsd:integer` that one value breaks;
- a graph outside authorization (`private`);
- a declared class with no instances (`Reviewer`).

It also leaves two predicates undocumented: `internalNote` and `organizer`.

## Results

| Scenario | Claims | supported | contradicted | unestablished | not checkable | Queries | Wall time |
|---|---|---|---|---|---|---|---|
| Rich metadata with planted errors | 44 | 28 | 4 (+1 divergent) | 6 | 5 | 29 | 1.4 s |
| Graph names only (Service Description) | 5 | 3 | 0 | 1 | 1 | 6 | 0.35 s |
| No metadata | 0 | — | — | — | — | 6 | 0.30 s |

- **All 44 verdicts match the constructed ground truth.**
- **Queries** are local rdflib queries. In the rich case: 6 profiling probes, 10 graph-occurrence probes and 13 one-row `rdf:type` samples. Before samples were reused within a run, the same audit took 40 queries. Wall times are from one run on this machine with rdflib and say nothing about a real endpoint.
- **Every planted discrepancy was found, and classified by what the vocabulary actually commits to:**

| Claim | Vocabulary | Verdict | Evidence | Reason |
|---|---|---|---|---|
| named graph `archive` is in the dataset | sd | unestablished | exhaustive | observed empty; an empty named graph is a valid declaration, and SPARQL cannot tell it from an absent one |
| graph `private` holds data | sd | not_checkable | none | outside the authorized scope; not probed |
| orgs holds 20 triples | void | contradicted | exhaustive | claimed 20, observed 18 (whole graph read) |
| orgs has 7 Organization instances | void | contradicted | exhaustive | claimed 7, observed 6 |
| orgs uses `formerCode` | void | contradicted | exhaustive | no triple with it in the examined graph |
| orgs has 6 `formerCode` triples | void | contradicted | exhaustive | claimed 6, observed 0 |
| `size` has range `xsd:integer` | rdfs-owl | divergent | witness | 1 of 6 observed values has another form; a range is not an integrity constraint |
| events holds 450 triples; 150 Event instances | void | unestablished | sampled | no exhaustive count within the row bound |
| `date` values are `xsd:date` | shacl | unestablished | sampled | all observed values agree; a sample cannot establish every value |
| `Reviewer` has instances | shacl, rdfs-owl | unestablished | exhaustive | no instance in the 4 examined graphs; declared, not asserted |

- **Gaps.** With the rich metadata, the audit lists `internalNote` (people) and `organizer` (events) as observed but named by no claim.
- **Partial and missing metadata.** With graph names only, or with none, the same 6 profiling queries discover each graph's predicates and classes. The test checks that the profiles are identical with and without metadata.
- **Stale verdicts.** When the data changes (the string `size` value fixed), claims resting on the `orgs` graph become `stale`, and claims about other graphs keep their verdicts.

## Limitations

- **Synthetic, small and local.** The fixture is small enough that three of four graphs are read whole, so most counts are settled exhaustively. On a large real graph, count and universal claims would mostly be `unestablished` until a bounded count probe exists. There is no real metadata-rich resource yet, and no remote source: the package audit is local only.
- **No consumer and no downstream measure.** Whether verified claims help an NL-to-SPARQL consumer is Study 1 Phase 3, and it is untested.
- **Value forms come from the profile,** which keeps at most five forms per predicate. If a predicate has more, a value-form claim stays unestablished, even when the graph was read whole.
- **Sampled observation counts vary between runs** (for example 62 or 66 agreeing `date` values), because rdflib's engine order depends on Python's hash seed. Verdicts do not change.
- **Gaps are by term name across graphs:** a predicate named for one graph is not reported as a gap in another.
- **Deferred:** `void:uriSpace`, linksets, `rdfs:domain`, `sh:class` and cardinality are recorded, not checked. The protocol listed `uriSpace` and linksets in the first slice; they were deferred to keep it small.
- **Size.** Production code is now about 4,840 code lines (excluding comments and docstrings) in 15 modules, up about 330 from this slice. That is past the architecture's 4,000-line design-review trigger and at its module target. This slice was the review point recorded in the protocol.

## Semantics corrections (2026-10-15, after the first version)

Two verdicts in the first version over-read the vocabularies, and were corrected before any use:
- An empty graph declared by a Service Description was `contradicted`. A named graph can be empty, and SPARQL cannot tell an empty graph from an absent one, so it is now `unestablished`.
- Values outside an `rdfs:range` were `contradicted`. RDFS and OWL ranges license inferences and are not integrity constraints, so this is now the separate verdict `divergent`.
