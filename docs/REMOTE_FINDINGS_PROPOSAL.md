# Proposal: graph-scoped Findings over HTTP, for one approved source and scope (implemented offline, not yet used live)

Status: **approved in principle by the user (2026-10-13); implemented 2026-10-14 and tested offline against mocked HTTP (`tests/test_remote_findings.py`). No live endpoint has been queried.** Live probing stays off until the preflight is reviewed. Conditions of the approval:
- source identity and authorized graph scope are fixed in each recorded receipt (the qualified descriptor and the scope block are part of the checksummed receipt, with its validation time);
- counts are explicitly weak freshness indicators;
- Findings never transfer silently between sources or views;
- a bounded witness recheck is required before remote Findings are projected into an MIE;
- no model-generated query can widen the graph scope.

Nothing is enabled until an operator sets `source.graphs` in a local profile. It is the smallest change that lets Ariadne learn bridges from the GlyCosmos mirror for the TogoMCP proof of concept (runbook). It widens a security boundary, so it needs explicit approval (AGENTS.md rule 8).

## Why it is needed

Today, an HTTP source:
- admits no graph-scoped plan (`LocalSource._admit_scope` rejects them for subclasses);
- has an authorized scope of `local`;
- records a configuration descriptor instead of a content snapshot, so `_validated_receipt` rejects every HTTP receipt as evidence.

Bridge Findings also accept only content fingerprints. No Finding can therefore come from the mirror.

## Design

1. **Operator-approved scope.**
   - A new optional `source.graphs = [...]` in the local, git-ignored TOML is the authorized `named_set`. It is never taken from a model, a question or a query.
   - `HttpSource.authorized_scope` returns it. `_admit_scope` admits only plans whose scope is within it, exactly as for local datasets. Without the key, behaviour is unchanged: no graph-scoped plans.
2. **Exact source identity.**
   - The source descriptor gains the sorted graph list. Its hash is the source identity.
   - Every HTTP Finding carries an `("@source", descriptor hash)` entry among its fingerprints. `finding_status` then reports `source changed` if the endpoint, view, proxy-independent descriptor or graph list differs.
   - A Finding is never reusable with another source or a wider or different scope. View and `scope.within(authorized)` checks stay as they are.
3. **Weak freshness, labelled as weak.**
   - At construction, under the same admission, one bounded `COUNT` per authorized graph is measured. These are change indicators, never fingerprints.
   - Findings over HTTP have `freshness: "indicator"` and a `max_age_seconds` (proposed 24 h). Their state can only be `changed`, `expired` or `no change detected`, never `unchanged`. This needs one schema relaxation: `BridgeFinding.freshness` becomes `content | indicator`, with `max_age_seconds`.
4. **Receipt validation.**
   - `_validated_receipt` accepts an HTTP receipt only when its descriptor is the qualified form (graph list present), and its compiled query and answer re-derive exactly as today.
   - Raw results, byte limits and checksum checks are unchanged. Receipts keep the validation time.
5. **Witness recheck before an authoritative example.**
   - Indicator freshness cannot show that a relationship still holds. For HTTP bridges, the package gains a recheck, `knowledge_package(..., recheck=True)`, and the CLI gets `ariadne package --recheck` as an explicit operator flag.
   - It re-runs the bridge's join-witness plan once per supporting anchor, at most 8 queries per bridge under the same admission and budgets. It records those receipts with their time.
   - `guidance.eligible` for such a bridge requires a recheck from the same packaging run that reproduces every supporting anchor's targets. Otherwise the bridge is exported as structure with the reason.
   - The MIE adapter already projects only guidance-eligible bridges, so nothing unrechecked becomes an example.
6. **Unchanged invariants.**
   - Only Ariadne's compiler writes the queries.
   - Single-use issuance, byte, row and time bounds, and the explicit proxy that ignores environment proxies all stay.
   - There is no model-proposed endpoint, graph or scope.
   - Lint and the package read only through the caller's source object.
   - Stage 4 Explore over HTTP stays unqualified (`triple_count` still raises).

Estimated size: about +80 to +120 core lines.

## Acceptance tests (to be written with the implementation; all offline, mocked HTTP)

1. Without `source.graphs`, HTTP behaviour is unchanged: graph-scoped plans are rejected, and existing deployment tests pass.
2. With it, plans within the list are admitted. A plan naming any other graph, `endpoint_union` or `local`, is rejected before any request.
3. The authorized graphs come only from configuration. A `GroundedPlan` cannot widen them, and a changed list changes the source identity.
4. Receipts from an unqualified HTTP source are still rejected as evidence. Qualified receipts re-derive their claim, and tampering with the request, answer, raw result or descriptor makes them ineligible.
5. A Finding learned through source S is ineligible through S′, where S′ differs in endpoint, view or graph list, and is never shown in S′'s package or lint output. A caller whose scope is narrower than the Finding's sees nothing of it.
6. Indicator freshness:
   - a changed count gives `source changed`;
   - an equal count gives `no change detected`, never `unchanged`;
   - past `max_age_seconds` gives `expired`.
7. Bridges discovered over the mocked HTTP source are `sampled`, with `witnessed_paths`. Ambiguity and incomplete search rules apply as for local data.
8. Recheck before projection:
   - without `--recheck`, HTTP bridges are not guidance-eligible;
   - a recheck that reproduces the targets makes them eligible and records its receipts and time;
   - a recheck returning different targets, or hitting a budget, leaves them ineligible with a reason, and the adapter projects nothing from them.
9. Every existing test keeps passing.

## Initial exploration (once implemented and approved)

- **Allowlist for Ariadne:** six graphs.
  - `http://rdf.glycosmos.org/glycoprotein`
  - `http://rdf.glycosmos.org/glycans_glycoshape` (not in the upstream MIE)
  - `http://rdf.glycosmos.org/protein_egf` (not in the upstream MIE)
  - `http://rdf.glycosmos.org/glycogenes`
  - `http://rdf.glycosmos.org/Rhea`
  - `http://rdf.glytoucan.org/core`
- **Targets:**
  - **T1 (primary, undocumented):** GlyTouCan glycan (`http://rdf.glycoinfo.org/glycan/`) to UniProt protein (`http://purl.uniprot.org/uniprot/`), within the first three graphs and core. Does anything beyond the MIE's documented glycoprotein-site route link glycans to proteins?
  - **T2 (calibration, optional):** glycogene (`http://glycosmos.org/glycogene/`) to glycoprotein (`http://glycosmos.org/glycoprotein/`), within glycogenes, Rhea and glycoprotein. Does the mirror match the MIE's dated claim that the geneid leg is in Rhea?
- **Budget:** at most 50 queries in total:
  - 6 indicator counts;
  - 2 seeded anchor samples, 4 anchors each;
  - at most 16 discovery probes per target;
  - at most 8 recheck queries.

  Each query is limited to 30 s, 1 MB and 64 rows. The run stops at the first query over 30 s or at the second failure.
- **The scheme prefixes** come from the public MIE's identifier conventions. If T1's graphs turn out to use other IRI schemes, that is reported, not guessed at.

## Implementation notes (2026-10-14)

Where the implementation fills in or differs from the design above:

- **Unscoped plans are refused** on a source with `source.graphs`, as for local datasets. That includes legacy Ask mappings without a graph scope, so Ask is not qualified on such a source. The deployment preflight's constant-false probe carries the authorized scope.
- **Indicators** are `count:N` strings, from one fixed `SELECT (COUNT(*) AS ?n) WHERE { GRAPH <g> { ?s ?p ?o } }` per configured graph, issued by `HttpSource` at construction (one row, responses up to 4 KiB). This query is not compiled from IR and has no receipt of its own. Its values are recorded in the scope block of every receipt and in each Finding's fingerprints, beside `@source`. Plain `literal` and Virtuoso's `typed-literal` cells are both accepted, if the datatype is `xsd:integer`.
- **Occurrence Findings** learned over HTTP also have `indicator` freshness. So do the `exhaustive` occurrences that bridge discovery depends on, with the same 24-hour maximum age (`evidence.INDICATOR_MAX_AGE`).
- **Disclosure.** The package and lint read only Findings whose `@source` matches the caller's source identity, or that have no `@source` when the caller is a local source. A Finding from another source is omitted entirely, not listed as withheld.
- **Lint** may still warn about a remote route that has not been rechecked. Lint only reports issues, never endorses a query, and it issues no queries.
- **Untested risk for live use.** The general result validators accept only `literal` cells. If the mirror returns `typed-literal` in structural results (for example, literal neighbours in an expansion), those probes will fail closed. They will not be misread. This should be checked at the preflight.
