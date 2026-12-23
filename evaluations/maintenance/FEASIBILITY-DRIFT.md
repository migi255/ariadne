# Offline feasibility: can Ariadne notice silent structural drift? (2026-10-15)

A check of existing machinery only: no model, no endpoint, no new Ariadne code. It does not change the Step 0 result, which stays negative under its pre-registered stopping rule, and it is not evidence that a maintenance mechanism works downstream.

Reproduce after installing Ariadne, with PyYAML available to `python3` on PATH: `PATH="$PWD/.venv/bin:$PATH" .venv/bin/python evaluations/maintenance/feasibility_drift.py`. The script reads the included synthetic before-state YAML and writes its report to stdout.

## Setup

Two kinds of drift, made from the ResearchKB "before" world. In both, outdated queries still return plausible but incomplete results:
- **In place.** The 317 publications from 2023 on lose their `dcterms:creator` links in the publications graph and get contribution records in a new contributions graph. Older publications keep `dcterms:creator`.
- **By addition.** The publications graph is untouched. 100 new publications, with `dcterms:creator`, go to a new graph.

Ariadne learns on "before": profiles of every graph, an exhaustive `dcterms:creator` occurrence Finding, and a publication → person bridge from 4 anchors. The same store is then assessed against "after", and rediscovery is tried. The conventional check runs the stale document's six examples on both states.

## Results

| | In place | By addition |
|---|---|---|
| **Ariadne detects the change** | **Yes.** The publications fingerprint changed, so the occurrence Findings, the bridge and that graph's profile are withheld with reasons. The 4 other profiles stay eligible. | **No.** All 8 Findings stay eligible. The occurrence Finding is exported with its true but now-partial scope ("within the 5 examined graphs"). The only signal is `coverage: unknown` for the new graph. |
| **Conventional check: results non-empty** | Catches 1 of 3 affected examples; the other two return plausible, wrong values (721 → 533 works; a different top author). | Catches 0; every example returns exactly what it did before. |
| **Conventional check: documented `row_count`** | Catches 1 of 3 | Catches 0 |
| **Golden values** (comparing results with recorded values, a stronger conventional baseline) | Would catch all 3 | Would catch 0 |
| **Ariadne finds a replacement** | **Only if asked with migrated anchors in a fresh store**: route `contributionTo` (in), then `agent` (out), 4 of 4 anchors, 14 probes. With 2 old and 2 migrated anchors it finds only the old `creator` route (2 of 4 anchors) and stops. With migrated anchors in the same store, it reuses the old route without testing them. | **Yes, when asked in the current 6-graph scope**: occurrence in both graphs, and the `creator` route with both graphs, 4 of 4 anchors, 12 probes in all. |
| **Semantic assumptions** | None made. The rediscovered route has no role filter: with editors present it would also return editors, and choosing to keep only authors is an operator's semantic decision. Ariadne does not merge the old and new routes. | None needed. |

## What this shows

- **In-place drift:** Ariadne detects the change and withholds stale guidance as designed. A golden-value example check detects it equally well, so detection alone is no advantage over a strong conventional baseline. Ariadne's possible advantage, a usable replacement route, is currently blocked by its own search and reuse rules.
- **Drift by addition:** neither the conventional checks nor Ariadne flag it. Ariadne answers correctly only when someone asks again in the new scope.

So a downstream experiment would not yet test a capability Ariadne has. **No experiment is proposed until the gaps below are closed.**

## Missing capabilities (specific, small)

1. **Scope growth is not a staleness signal.** Receipts already record the authorized scope at assessment time. A Finding assessed before the authorized scope gained graphs keeps its eligibility. It should carry a reason such as "authorized scope gained graphs since assessment; completeness in the current scope unknown", so a consumer re-observes in the current scope. About 15 lines in `finding_status`, and 1–2 tests.
2. **Partial anchor support does not prompt a deeper search.** `discover_bridge` stops at the shortest qualifying route. A route supported by only 2 of 4 anchors ends the search, so the 2-hop route that serves the other anchors is never proposed. Anchors left unsupported by every qualifying route should keep the search going to the depth bound, and the result should keep per-anchor coverage. Routes serving disjoint anchors remain alternatives, never a union. An estimated 30–60 lines.
3. **Bridge reuse ignores anchors.** `bridge_run` reuses the latest complete search for the same schemes and scope, whatever the anchors. Before reuse, the routes should be tested on anchors the earlier search never saw (one join witness each). An anchor no route serves should trigger capability 2. An estimated 20–30 lines.

After these three, this same script is the acceptance check:
- in place: the replacement route is found with mixed anchors, and the old route is never reused for migrated anchors;
- by addition: the old Findings carry the scope-growth reason.

Only then would a separately pre-registered downstream experiment make sense. It would compare stale documentation, golden-value validation and Ariadne-revalidated guidance on silent-drift questions, with the golden-value check as the conventional baseline.
