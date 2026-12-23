# Standards metadata and documentation maintenance: evaluation protocol

**Status: proposal, 2026-10-15. The offline D1 first slice (section 3) was approved and implemented on 2026-10-15: see [results](../evaluations/standards/RESULTS.md). Everything else is not implemented unless marked "demonstrated".** It does not change the [charter](PROJECT_CHARTER.md) or the [implementation plan](IMPLEMENTATION_PLAN.md). Each step that needs a live request, a new authorized resource or new code is marked as needing approval.

Two complementary studies:

1. **Standards baseline:** what VoID, SPARQL Service Description, SHACL and OWL/RDFS metadata give a consumer, compared with Ariadne's observed structural evidence, and what Ariadne adds when such metadata is accurate, wrong or missing.
2. **Persistent evidence and documentation maintenance:** whether revalidated knowledge helps a consumer after a source changes, compared with static documentation, conventional checks and regenerated metadata.

The aim is the smallest experiments that could show a downstream benefit, or its absence, under scrutiny from experienced Semantic Web researchers. Cases where standards or static documentation do equally well are valid, reportable results.

## 1. Principles

- **Domain and consumer independence.** GlyCosmos and TogoMCP are validation examples. Every capability below is generic RDF/SPARQL behaviour, applicable to other RDF knowledge bases. Results on one source or one consumer are reported as such.
- **Standards metadata is supplied claims.** VoID, Service Description, SHACL and OWL/RDFS content is ingested as attributed supplied claims (charter: *Documents*). It never becomes an observation by being stored, and it never certifies a broader statement.
- **Verification, not validation.** Ariadne checks the structural content of a claim with its own bounded probes: does the class have instances, does the predicate occur, do objects have the stated form, does the stated join have witnesses. Full SHACL validation of every focus node, and OWL reasoning, stay delegated to existing engines (charter §3). A claim that bounded probes cannot settle is reported as not structurally checkable.
- **Absence is normal.** Without metadata, Ariadne behaves exactly as it does today: it profiles and explores the source. Missing metadata is a gap to report, never an error.
- **Authorization.** Metadata is read only from sources the operator declares: a supplied file, or a named graph or Service Description URL declared in the source profile and within the caller's authorization. Ariadne never fetches undeclared metadata locations on its own: no `/.well-known/void`, no plain GET of an endpoint, no `<graph>/void` guesses. A declared location outside the authorized scope is refused like any other out-of-scope graph.
- **Separation from consumers.** Ingestion and verification write to the store and the versioned knowledge package. Consumer adapters, such as the MIE projection, read only the package. No standards code depends on MIE or TogoMCP.

## 2. What exists today

**Demonstrated** (code inspected; tests pass):
- Findings with change detection: content fingerprints locally, and remote indicators (triple counts, sample digests) that can only fail to detect change (`freshness_state`; `tests/test_findings.py`, `tests/test_remote_findings.py`).
- Stale, revoked or tampered Findings are withheld from guidance with reasons (`tests/test_package.py`). `package --recheck` re-runs remote join witnesses before projection (one live run, 2026-10-14).
- Bounded graph profiling (E1) with stated evidence strength: sampled, witnessed or exhaustive (`tests/test_profiles.py`; live on six GlyCosmos graphs).
- Persistent memory with invalidation stays correct after a bridge moves between graphs, while naive reuse goes stale: M1c, on synthetic worlds, with a deterministic consumer only (Track A, [M1C_EVALUATION.md](M1C_EVALUATION.md)).
- Documents: registration with digest, attribution and provenance, operator review and dispute, and supersede-with-replacement (`src/ariadne/documents.py`).
- RDF parsing: `rdflib` is already a dependency.

**Not implemented:** reading standards vocabularies, claim records, per-claim verdicts, an audit section in the package, gap reports and correction proposals. These are D1/D2 in the plan.

**Desk findings for GlyCosmos** (public web pages and our own records, 2026-10-15; no live probe):
- The [Programmatic Access](https://glycosmos.org/programmatic) and [RDF](https://glycosmos.org/rdf) pages link no VoID, Service Description, SHACL or ShEx. The "RDF Schemas" heading has no entries. GlycoRDF and GlycoCoO are listed as graphs with 0 triples.
- The HTML catalogue gives graph IRIs, descriptions, triple counts, update dates and dumps for 3 of the 6 authorized graphs (`glycoprotein`, `glycogenes`, `Rhea`), with counts that equal Ariadne's step-4 counts. `protein_egf`, `glycans_glycoshape` and GlyTouCan `core` are not listed.
- The original TogoMCP MIE states that the endpoint has "148 [graphs] incl. paired /void size descriptors". This is an unverified supplied claim; such graphs would lie outside the current allowlist.
- E1's samples of the six graphs show no `void:`, `sd:` or `sh:` terms. Sampled, so "not observed", not "absent".

So GlyCosmos is, as far as is known, a **sparse-metadata resource**. It cannot on its own test ingestion and verification of rich metadata.

## 3. Minimum capability increment (needs approval; D1, first slice)

Standards metadata is the most machine-checkable kind of supplied documentation: its claims can be extracted deterministically, without a model. That makes it the natural first input to D1, ahead of MIE prose.

**One claim record type** (one explicit store migration), keeping the original statement (triples and their source document digest), the declared source and attribution, the structural interpretation, the probes used, the evidence and the verdict.

**Extraction** from a fixed mapping of W3C vocabulary terms to structural claims. These are standard vocabularies, not source-specific predicate mappings, so charter rule 5 is not affected.

| Vocabulary | Terms in the first slice | Structural claim |
|---|---|---|
| VoID | `void:Dataset` with graph or `sd:name`, `void:triples`, `void:classPartition`/`void:class`/`void:entities`, `void:propertyPartition`/`void:property`/`void:triples`, `void:uriSpace`, `void:Linkset` (`void:linkPredicate`, `void:subjectsTarget`, `void:objectsTarget`), `void:exampleResource` | graph exists; size; class populated (with count); predicate occurs (with count); IRI form; link predicate joins two datasets; anchor |
| Service Description | `sd:namedGraph`/`sd:name`, `sd:defaultDataset` | graph exists in the endpoint's dataset |
| SHACL | `sh:targetClass`, `sh:property`/`sh:path` (IRI paths only), `sh:datatype`, `sh:class`, `sh:nodeKind` | class populated; predicate used on that class; object form |
| OWL/RDFS | `owl:Class`, `owl:ObjectProperty`, `owl:DatatypeProperty`, `rdfs:domain`, `rdfs:range` | declared term is used in the data; observed subject and object forms agree with domain and range |

Deferred: SHACL cardinality and SPARQL-based constraints, complex property paths, OWL axioms beyond domain and range, and SHACL-encoded query examples. These are reported as not structurally checkable until they are added.

**Verdicts**, taken from existing Finding status:
- **supported:** within the stated scope;
- **contradicted:** exhaustive evidence or a witnessed counterexample;
- **unestablished:** sampled and not seen, never "absent";
- **stale:** the evidence behind the recorded verdict is no longer current (the source changed, or a supporting Finding expired or was revoked), so the claim needs checking again. A claimed count that differs from exhaustive current evidence is **contradicted**: the evidence cannot say whether the metadata was stale or wrong;
- **not structurally checkable.**

Counts are compared only when Ariadne has an exhaustive count within budget; otherwise the claim is unestablished.

**Gaps:** E1 observations that no supplied claim covers are listed as undocumented structure. This is the first part of D2.

**Package:** an audit section listing claims, verdicts, discrepancies and gaps, with every limitation. The MIE projection may render verified claims and discrepancies as a consumer adapter, separately.

**Size budget:** roughly 300–400 production lines, about half of it the vocabulary extraction. The plan put production code at about 3,990 lines after M1b, just under the architecture's 4,000-line design-review trigger, and it has grown since. So this slice is a design-review point.

## 4. Test resources

| Resource | Metadata | Purpose | Ground truth | Access |
|---|---|---|---|---|
| **R1: synthetic fixture** (offline, deterministic) | Complete VoID, Service Description, SHACL and OWL, with seeded discrepancies: one stale count, one property partition with no data, one SHACL path on the wrong class, one broken linkset, one IRI-form mismatch, one undeclared predicate (gap); the remaining claims are correct | Ingestion, verification, discrepancy and gap detection | By construction | None |
| **R1′: the same fixture without metadata** | None, then partial (VoID only) | Graceful fallback: identical behaviour and results without metadata | By construction | None |
| **R2: a real resource with rich metadata** (candidate, needs approval) | Published VoID with class and property partitions, ideally SHACL or OWL. Candidates to desk-check first: an endpoint that publishes VoID in a graph it declares, or a public dataset dump that ships VoID, loaded on the operator's own store | Verification against real, independently produced metadata | Claims verified by bounded probes; disagreements inspected by hand | Explicitly declared and authorized endpoint or graph |
| **R3: GlyCosmos (six graphs)** | Sparse: an HTML catalogue for 3 of 6 graphs; `/void` descriptors claimed by the MIE and unverified | Independent discovery and fallback on a real resource | E1 evidence and reference queries | Existing allowlist. The `/void` graphs only if the operator declares and authorizes them |

R1 and R1′ need no approval beyond the code. R2 needs the operator to choose and authorize a resource. R3's `/void` graphs need an explicit declaration. Until then they stay unread, and R3 is run as metadata-absent.

## 5. Study 1: standards baseline

**Questions.**
1. When accurate standards metadata exists, does it give a consumer what Ariadne's profiles give?
2. Does Ariadne's verification add value when metadata is wrong or stale?
3. Does Ariadne's discovery add value when metadata is missing?

**Phase 1: offline mechanism (R1, R1′; Track A).**
- Seeded discrepancies detected; correct claims supported; unestablished never reported as absent.
- Results identical with and without metadata.
- No request is made to any undeclared location: the test asserts the request log.
- Exit: every seeded discrepancy and gap found, no false contradiction, fallback identical.

**Phase 2: desk audit, no consumer (R2, then R3).**
- Ingest R2's metadata. Report claim counts per verdict, discrepancies with their evidence, gaps, probe cost and time.
- For R3, report what each graph's published metadata states next to what E1 observed. Say plainly where the metadata is simply better: for example, VoID partition counts are exhaustive where E1 is sampled.
- Exit: a table per graph of metadata against evidence. Each discrepancy is inspected by hand before it is reported as real.

**Phase 3: consumer trials** (Track B; only if Phase 2 finds discrepancies or gaps that bear on plausible questions).

| Condition | Context given to the consumer | Built from |
|---|---|---|
| A | existing guidance | provider |
| G | A + names of the authorized graphs | operator configuration |
| S | A + the published standards metadata, verbatim and unfiltered | provider; never Ariadne output |
| B | A + Ariadne's observed profiles | Ariadne |
| V | A + Ariadne-verified metadata claims with verdicts, discrepancies and gaps | Ariadne over S's metadata (only where metadata exists) |

- **Questions:** written before any trial by an independent author who sees only the provider's guidance and the published metadata, never Ariadne's output. At least half touch a region where Phase 2 found a discrepancy or gap, and the rest do not, to measure harm.
- **Smallest size:** 4 questions × 5 conditions × 2 runs = 40 sessions on R2. On R3 S equals G, so 3 conditions (A, G, B) on 4 new structure-dependent questions × 2 runs = 24 sessions.
- **Reading the results:**
  - S ≈ V: accurate standards suffice.
  - V > S only on discrepancy questions: verification adds value.
  - B > G on R3: discovery adds value beyond graph names.
- **Fairness:** report context sizes. G and S are not size-matched to B or V. Note this as a limitation (charter: matched static context) rather than padding.

## 6. Study 2: persistent evidence and documentation maintenance

**Question:** after a source changes, does evidence-backed revalidation give a consumer more correct answers at lower total cost than the alternatives? Total cost includes maintenance.

**World.**
- A "before" snapshot of a few graphs, and an "after" state made by one scripted mutation, fixed before any trial and recorded as ground truth. The mutation follows a real kind of change, for example the MIE's record that a join leg "moved here 2026-08":
  - move one join predicate to another graph, or
  - change one IRI pattern.
- Run it once on R3 (sparse metadata) and, where feasible, once on R2 or R1 (rich metadata, which then goes stale too).
- **Serving (needs approval):** preferably, the operator loads the mutated copies on their own mirror under new graph IRIs, and the evaluation gateway maps the original IRIs to them (about 30 lines of evaluation tooling, no core change). The alternative is a local Docker triple store, which needs a new image.

**Step 0: harm test (no D1).** On the after-world, compare:
- stale documentation (the before MIE, and the before VoID where it exists), against
- ground-truth-corrected documentation (the ceiling).

Use 4 questions: 2 touching the change, 2 not, with 2 runs each. If the two tie, stop: maintenance has no downstream benefit for this consumer and question type, and that result is reported.

**Step 1: pre-D1 pilot.** Same questions, on the after-world.

| Condition | Description |
|---|---|
| Static | before documentation + before E1 profiles, unchanged |
| CI baseline | before documentation with failing example queries automatically flagged (the conventional smoke test) |
| Regenerated metadata | before documentation + VoID regenerated from the after-world by a standard generator (the conventional best practice; only where the resource has VoID) |
| Ariadne revalidated | before documentation + Ariadne's profiles and Findings after re-profiling, `--recheck` and withholding of stale Findings |

Add a **no-change control**: run the revalidation with no mutation, to count false alarms and the overhead when nothing changed.

**Step 2: with D1** (only if Steps 0–1 show benefit).
- Add **Ariadne audit + operator-approved corrections**. The audit flags the provider documentation's claims (standards claims first, then MIE claims through model-proposed interpretations). Corrections stay proposals until an operator approves them through supersede.
- Add **Fresh LLM rewrite**: a tool-using research session regenerates the documentation. This is the conventional maintenance route.

**Measures, every condition:**
- exact correctness, separately for changed-region and untouched questions;
- stale or incorrect claims delivered to the consumer, counted against the mutation's ground truth;
- consumer SPARQL queries, refusals, server and wall time, and LLM tokens (ITE);
- maintenance overhead: probes, server time, LLM tokens and operator minutes for revalidation, audit, review, regeneration or rewriting;
- total cost per correct answer, with maintenance amortized over the question set and reported at 1, 10 and 100 questions.

**Reading the results:**
- Ariadne below the CI or regenerated-metadata baseline at equal correctness: no advantage.
- Ariadne better only on changed-region questions, with no harm elsewhere and lower maintenance cost than a rewrite: preliminary evidence for evidence-backed maintenance.

## 7. What each step can show

| Step | Needs D1 | Shows |
|---|---|---|
| Study 1 Phase 1 | first slice (section 3) | ingestion, verification, gaps and fallback work (internal mechanism) |
| Study 1 Phase 2 | first slice | how real metadata compares with observed evidence |
| Study 1 Phase 3 | first slice (V only) | downstream value of standards, verification and discovery |
| Study 2 Step 0 | no | whether stale documentation harms this consumer at all |
| Study 2 Step 1 | no | downstream value of revalidating Ariadne's own knowledge |
| Study 2 Step 2 | yes | downstream value of auditing and correcting provider documentation |

**Recommended order:**
1. Study 2 Step 0 and Study 1 Phase 1 can start in parallel. The first needs no new core code; the second is offline.
2. Then Study 1 Phase 2, and Study 2 Step 1.
3. Consumer trials and Study 2 Step 2 only when earlier steps justify them.

## 8. Approvals needed

1. **The D1 first slice** (section 3): one migration and roughly 300–400 lines. A design-review point.
2. **R2:** choosing and authorizing one real resource with rich metadata.
3. **Optionally, declaring R3's `/void` descriptor graphs** as authorized metadata sources. Otherwise R3 stays metadata-absent.
4. **The Study 2 world:** mutated graphs on the operator's mirror with a gateway graph mapping, or a local Docker store.
5. **Freezing questions and mutations** before each trial phase, as in rounds 2 and 3.

## 9. Possible conflict with the charter (for review)

The charter delegates "SHACL validation engines" to existing tools (§3). This protocol reads SHACL shapes as structural claims and checks a bounded subset with Ariadne's own probes. It does not validate focus nodes or implement SHACL semantics. This is intended to stay within the delegation, but the boundary should be confirmed before the SHACL rows of section 3 are implemented.
