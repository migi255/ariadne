# TogoMCP MIE projection (M2c)

Status: **implemented (M2c, 2026-10-13)** as a thin adapter outside Ariadne's core: [`adapters/mie/ariadne_mie.py`](../adapters/mie/ariadne_mie.py). It reads only a knowledge package ([KNOWLEDGE_PACKAGE.md](KNOWLEDGE_PACKAGE.md), format 1.x) and imports nothing from Ariadne. It never opens the SQLite store, executes a query or contacts an endpoint.

The boundaries stay as agreed:
- Ariadne's SQLite store is authoritative.
- The JSON package is the consumer-neutral interchange format.
- MIE YAML is only a TogoMCP-specific output.

```
python adapters/mie/ariadne_mie.py PACKAGE.json                        # supplement fragment
python adapters/mie/ariadne_mie.py PACKAGE.json --merge CURATED.yaml   # curated MIE + Ariadne additions
python adapters/mie/ariadne_mie.py PACKAGE.json --report               # joins, and what was not projected and why
```

## Compatibility review

This review read TogoMCP at commit `847a90a` (2026-10-09), read-only: `togo_mcp/data/docs/MIE_v3_spec.md`, `togo_mcp/data/mie/glycosmos.yaml`, `togo_mcp/rdf_portal.py`, `togo_mcp/server.py` and `scripts/check_mie_examples.py`. Nothing was installed or executed, and no maintainer was contacted.

- **Officially supported keys (spec §2–3).** Required: `mie_spec` (must be `3`), `database`, `discovery`, `endpoint`, `graphs`, `examples`, `id_join_map`. Optional: `base_uri`, `entity_counts`, `global_gotchas`, `schema_delta`.
  - An example has `id`, `intent`, `question`, `complexity`, `sparql` and `verified`. `verified` needs a `date` plus one of `n` / `row_count` / `min_rows` / `has_values`. An example may also have `teaches`, `traps_avoided` and `endpoint_name` (cross_db only).
  - A trap can be a string or `{say, check}`, where `check.kind` is `count`, `ratio`, `zero_rows`, `absent` or `error`.
  - Additive optional keys do not bump `mie_spec`.
- **What the consumer reads.** `get_MIE_file(database)` serves `mie/<database>.yaml` **as text**. It removes `check:` blocks (they are CI fixtures, never shown to the model) and prepends a banner built from `global_gotchas[].say` and `graphs.co_hosted`. Nothing else is parsed at serving time, so the model sees every other key and comment verbatim.
  - The CI scripts (`check_mie_examples.py`, `check_mie_gotchas.py`) execute examples and checks against live endpoints and assert the `verified` keys.
  - `stats.load_mie_dates` skips files whose `mie_spec` is not exactly 3.
- **Supplementing without replacing.** There is one file per database, and no include or overlay mechanism. However, `TOGOMCP_MIE_DIR` (`server.py`) points `get_MIE_file` at an alternative corpus. A comparison can therefore serve merged copies from a separate directory, leaving TogoMCP's code and its shipped files untouched.
- **How source information reaches the model.** The model calls `get_MIE_file` per database before writing SPARQL. Its tool description tells it to start from the closest example and adapt it. That makes examples the load-bearing channel, as the spec's ablation says.
- **The GlyCosmos MIE** already contains hand-written route knowledge of the same shape Ariadne discovers. Its `gene_protein_bridge` example is a three-graph join with `STRSTARTS` namespace filters, plus a dated trap that the bridge moved from the glycoprotein graph to the Rhea graph.

No change to TogoMCP is needed. Two spec rules constrain the output:
- every falsifiable trap must carry a `check` (§4.1);
- an example's subject must not be a benchmark entity (§4.6).

## What is projected, and how

| Ariadne knowledge (package) | MIE form |
| --- | --- |
| Guidance-eligible bridge with `witnessed_paths` | One `examples` item per witnessed graph combination. The SPARQL pins each hop with `GRAPH <g>` (or VALUES when that row's hop matched in several graphs), keeps every recorded guard and the two scheme prefixes as `STRSTARTS` filters, and enumerates `SELECT DISTINCT ?from ?to … ORDER BY … LIMIT 100`. `complexity: advanced`. A hop with a value map (`convert`, package 1.3) is rendered with the same `BIND` Ariadne's witness plans used. For a map on the first hop, `?from` is derived from the plain literal the hop matched. `teaches` names each map as a configured identifier rule, confirmed only where the witnessed joins used the converted value. |
| Supporting anchors for that combination | `verified: {min_rows: k, date}`. Each of the k supporting runs reached at least one target, so at least k distinct rows exist at the assessed revision. No anchor or target is named, so no benchmark entity can leak (§4.6). |
| Evidence statement, sample, witnessed versus observed graphs | `teaches`, ending with the statement that the route is structure only and not an established biological relationship. |
| Guard set and its near-miss evidence | A sentence in `teaches`: keep the namespace filters together; near-miss runs without the whole set reached additional targets for tested anchors, and no single filter was shown to matter alone. It is explanation, not a trap (see below). |
| Eligible exhaustive occurrence of a hop's predicate | A `traps_avoided` entry `{say, check: {kind: absent, query}}` naming the scope graphs where the predicate does not occur, once per predicate (§4.2). The query is a `UNION` of `GRAPH <iri>` blocks, with no graph variable, so a gateway that admits only pinned graphs can run it. The check is endpoint-decidable and true on the fixture. |
| The route | One `id_join_map.same_endpoint_joins` entry naming the hops, the evidence class and the sample. |
| Package source, revision, freshness, bridge ID | A YAML comment above the example. The model sees it; no key is invented. |

## What is not projected (reported by `--report`)

- **Bridges that are not answer-safe** (ambiguous, from an incomplete search, or with an inconsistent search record), and **withheld knowledge** (stale, revoked, tampered, contradicted). None of these becomes an example.
- **Format 1.0 packages**, whose hop graphs are only possible locations.
- **Path Findings and their Interpretations.** They are witnessed in one local plain graph and cannot be pinned to endpoint graphs without relying on default-graph behaviour. Today no Interpretation can realize a bridge, so **the projection never carries meaning**. Attaching operator-approved meaning to bridges would be a change to semantic authority and needs separate approval.
- **Occurrence facts for predicates outside a projected route.** `schema_delta` is a list of plain strings that cannot carry a `check`, and graph-location claims are falsifiable.

## What MIE cannot express faithfully

- **Anchor-scoped evidence.** MIE `check` kinds settle endpoint-wide claims. Ariadne's guard and sample evidence holds for the tested anchors only, so no honest check exists without measurements Ariadne does not have. Since the B0 correction (verified against the pinned checkout), the guard-set observation lives in `teaches`. The spec's check rule binds `global_gotchas[].say` and `traps_avoided`; `check_mie_gotchas.py` scans only those two (`iter_claims`). So every emitted trap now carries a runnable check, and nothing falsifiable is left unchecked in a field the spec governs. M2c had emitted it as an unchecked trap string.
- **Freshness and revocation.** MIE has `verified.date` but no source revision, content fingerprint or revocation. A merged file is a snapshot; TogoMCP's CI re-verification against the live endpoint is the only freshness mechanism on that side.
- **Evidence classes.** `sampled 2 of 3` survives only as prose in `teaches` and in the join entry.
- **Multiplicity** (targets per anchor) is not in the package, so it is not projected.

## Validation (tests in `tests/test_mie_adapter.py`; example in [`examples/mie-projection.yaml`](examples/mie-projection.yaml))

- The merge only inserts lines. Every curated line, comment and value is unchanged, which is checked by a line diff and a YAML parse. Double merges and non-v3 files are refused.
- On the fixture, the generated query returns exactly the (anchor, target) pairs that Ariadne's own admitted join-witness plans return. The `absent` checks return zero rows. Dropping the guard set returns the decoy too. Ariadne's lint reports the generated query as within scope and as realizing the recorded route, with no evidence of problems.
- Ambiguous, incomplete, stale and format-1.0 inputs give no examples. Path Findings and Interpretations are skipped, and their meaning text never appears.
- A second caller's projection contains none of the first caller's graphs or route IDs. The adapter runs under a Python interpreter without Ariadne installed.
- YAML parsing in tests uses PyYAML only if available (the system interpreter here). It is not an Ariadne dependency.

## Security and its current limits

The projection inherits the package's authorization: it contains only what the package's caller was authorized to see. The package itself is produced from a source object that a trusted component should construct from the authenticated caller's permissions (for TOHSA, AAII; see [ARCHITECTURE.md §6](ARCHITECTURE.md)). A merged MIE file is a static artifact. Anyone who can read it sees its graphs and routes, and it grants no execution authority or freshness guarantee.

**Not implemented:** caller identity, purpose and project are not modelled in Ariadne, and an MIE corpus served through `TOGOMCP_MIE_DIR` is visible to every user of that TogoMCP instance. A projection built from one caller's package must therefore only be served to consumers with at least that caller's authorization.

## Minimum integration for the TogoMCP comparison (recommendation, not done)

1. Produce the package for the evaluated source under the authorization the evaluation is approved for. This needs graph-scoped evidence on the real endpoint, which HTTP sources do not qualify today (see the plan's Track B dependencies).
2. Merge the projection into a copy of TogoMCP's MIE for that database, in a separate directory.
3. Run the same TogoMCP build, model and pre-registered questions twice: once with the shipped corpus and once with `TOGOMCP_MIE_DIR` pointing at the merged copy. Add a third condition with a matched amount of extra static text, as the charter's Track B requires.
4. Before running, check the projected examples against TogoMCP's benchmark questions (§4.6 leakage) and run TogoMCP's own `check_mie_examples.py --lint-only` on the merged file. Both are third-party execution and need approval.
