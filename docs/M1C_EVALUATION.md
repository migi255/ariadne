# M1c evaluation: persistent structural learning (Track A)

Milestone report, 2026-10-12. It records what was measured. It does not define intent (charter) and makes no claim about natural-language question answering, which is Track B.

## Question

Do accumulated, eligible Findings make later work cheaper while staying correct, compared with having no discovery, no memory, or memory without invalidation?

## Method

- **Worlds.** A seeded generator ([harness](../evaluations/m1c/harness.py)) builds multi-graph datasets with randomized namespaces, predicates and graph names. Three bridge layouts connect a gene scheme to a protein scheme:
  - `key_node`: gene → key ← accession ← protein. Three graphs, inverse legs, a polymorphic first step with a decoy path.
  - `chain`: gene → intermediate → protein. Two graphs, forward.
  - `mixed`: gene ← record → protein. Two graphs. **Held out**: this layout was never used while M1b was developed.

  Every world also has a one-hop decoy shortcut, a gene with a bridge start but no protein (incomplete coverage), a documented protein → site hop, and noise.
- **Questions.**
  - **Q1:** which proteins correspond to gene *g₁*? *g₁* is one of the three discovery anchors.
  - **Q2:** which sites belong to the proteins of gene *g₃*? *g₃* is not a discovery anchor. Answering Q2 means composing the gene → protein bridge with the documented site hop: a structurally different query.
  - The bridge's middle leg is then moved into another graph, and **Q1 is asked again**.
- **Reference answers** come from the generator's own ground-truth tables, not from SPARQL or Ariadne.
- **Consumer.** A narrow deterministic consumer in `evaluations/m1c/` executes the questions through the production API: `path_plan`, then `prepare` (admission), then `execute`. For Q2 it appends the site hop to the bridge's hops and keeps the bridge's endpoint as a guard. No production code was changed for the evaluation.
- **Conditions**, all with the same discovery budget (24 probes per discovery) and the same anchors:

  | Condition | Behaviour |
  | --- | --- |
  | static | Documented site hop only; no discovery, no memory |
  | no_memory | Ariadne discovery with a fresh store for every question |
  | persistent | One store; reuses only eligible Findings |
  | naive | One store; reuses the latest bridge record without any eligibility check |

- **Scale.** 5 seeds × 3 layouts × 3 questions = 45 questions per condition, plus 4 negative-control kinds × 5 seeds.
- **Reproduce:** `.venv/bin/python evaluations/m1c/run.py` writes [results.json](../evaluations/m1c/results.json): the summary plus every record, including each exploration decision. `tests/test_m1c_evaluation.py` re-checks the criteria on a different seed.

## Results on supported layouts

| Condition | Correct | Held-out correct | Abstained | Discovery probes | Q2 bridge probes | Reused | Stale uses / errors | Seconds* |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| static | 0 / 45 | 0 / 15 | 45 | 0 | 0 | 0 | 0 / 0 | 0.0 |
| no_memory | 45 / 45 | 15 / 15 | 0 | 510 | 170 | 0 | 0 / 0 | 19.0 |
| **persistent** | **45 / 45** | **15 / 15** | 0 | **340** | **0** | 15 | **0 / 0** | 12.6 |
| naive | 30 / 45 | 10 / 15 | 0 | 170 | 0 | 0 | 15 / 15 | 6.5 |

\*Single run on one development machine; elapsed time is indicative, not a performance claim. Every condition also ran exactly one answer query per question (45 each). Scope violations across all receipts in all stores: **0**.

Discovery probes per question, summed over 5 seeds:

| Layout | Condition | Q1 | Q2 | Q1 after change |
| --- | --- | ---: | ---: | ---: |
| key_node | no_memory | 100 | 100 | 100 |
| key_node | persistent | 100 | **0** | 100 |
| chain, mixed (each) | no_memory | 35 | 35 | 35 |
| chain, mixed (each) | persistent | 35 | **0** | 35 |

Every learned bridge recorded "2 of 3 supplied anchors" (sampled evidence), because the third anchor has no protein. `key_node` bridges kept one justified namespace guard; the other layouts kept none.

**Reading the results:**
- **Efficiency, not accuracy.** No-memory and persistent Ariadne were equally correct. Persistence saved one third of the discovery probes, all of them on Q2.
- **The learned bridge did real work in a different query.** In every world, Q2 for a gene outside the discovery anchors was answered by composing the stored bridge with another hop, with zero discovery probes, and matched the independent reference. This applies an anchor-scoped Finding to an unseen entity: a planning assumption the reference confirmed here, not a guarantee.
- **Invalidation matters.** After the graph change, persistent Ariadne rejected the stale bridge and rediscovered it at its new location in all 15 worlds. The naive cache reused it and answered wrongly every time (15 stale errors: empty results), while spending the fewest probes.
- **Rediscovery is not cheaper than first discovery.** All occurrence Findings span the whole scope, so one changed graph invalidates all of them, and nothing partial is reused.
- **Static guidance alone never answered.** It has no bridge and abstains.

## Negative controls (all conditions, 10 questions each)

| Control | Outcome | Assessment |
| --- | --- | --- |
| Blank-node intermediate | `not_found`; no answers | **Unsupported.** Blank nodes are not followed. Abstention, not discovery |
| Missing relationship | `not_found`; no answers | Correct abstention |
| Incomplete anchor coverage (one anchor of three) | `not_found`; no answers | Correct: one anchor never yields a Finding |
| Ambiguous: two qualifying paths reaching different proteins | **Answered; 0 of 10 match the reference** | **Failure.** Ambiguity is not detected; the first qualifying path is recorded and answers contain 1 of the 2 reference proteins |

## Compilation cache review

The M1b cache memoizes only the pure lowering of a plan to query text, variables and witness slots, keyed by the full plan JSON and row bound. Every authorization and admission check runs outside it:
- **In `prepare`, before compilation:** view, authorized scope, rejection of graph scope on HTTP sources, row and byte bounds, inspection admission.
- **At preparation:** the source revision is bound and a single-use request is issued.
- **In `execute`:** the issued request, scope and revision are re-checked.

Exceptions are not cached. [tests/test_compile_cache.py](../tests/test_compile_cache.py) shows that a cached plan is still refused by a narrower authorized view and by an HTTP source. A cache hit still yields distinct single-use requests, which another source cannot execute. A source changed after preparation is refused. Invalid plans fail every time. Cached compilation is not cached permission.

## Production-code complexity (3,986 lines at M1b)

| Area | Lines (approx.) | Status |
| --- | ---: | --- |
| Discovery core: IR records, compiler and sources (`ir.py`, `sparql.py`), Findings and bridges (part of `evidence.py`), exploration | ~2,000 | Essential |
| Legacy Stage 4 curated discovery: `ask.py` candidate sweep (`_resolve`, `_probe`, `explore`, `ReconLimits`, learned-context reuse), `evidence.py` `Observation`, `Discovery`, `_activate`, `eligible`, `notes` | ~250–300 | Remove after M1d parity |
| Single-graph neighbourhood inspection (`NeighborhoodIntent`, `inspect_neighborhood`, its answer and admission, `StructuralObservation`) | ~90 | Superseded by the multi-graph expansion probe; candidate for M1d |
| Ask consumer, web UI, documents, deployment, provider, HTTP source, CLI | ~1,500 | Frozen consumer and infrastructure |

The evaluation needed no new production abstractions or dependencies.

**Recommendations for M1d:**
- Port Stage 4's behavioural expectations to Findings and bridges, then delete the curated sweep and its records' write paths. Keep reads, so historical stores stay inspectable.
- Evaluate whether neighbourhood inspection can be retired in favour of expansion; its tests would need equivalents.
- Expected net change is −300 to −400 lines.

**Correction (2026-10-12, after M1d was started and stopped before any deletion).** The estimate above was wrong. It treated Stage 4 as superseded internals. Stage 4 is still the only implemented path that joins operator-configured meaning (the curated profile's named relations, candidates, seeds and semantic support) to structural evidence, and Ask's investigable relations, the Explore tab, `/api/explore`, investigation notes and `ariadne notes` depend on it. A behavioural-parity review of its 33 tests found about 10 already covered by Findings, about 7 partly covered, and about 16 not covered, including activation with curated meaning, named-role relations, single-seed witnesses, wall-clock and byte budgets, shared budgets across requirements, and two ambiguity-safety rules (competing supported paths stay unresolved; a partial search never activates).

The user-approved sequence (option A) is now:
1. ambiguity safety for bridge discovery;
2. operator-approved interpretation records linking structural Findings to named semantic relations;
3. M1d itself: move Ask and Explore onto Findings, pass the ported Stage 4 tests, then delete.

Until step 3, Stage 4 is a legitimate configured-semantics consumer, not legacy code. Revised estimate for the whole sequence: about +60 lines (ambiguity safety) and +150–200 (interpretation records and adapter), then −350 to −450 at M1d, so **roughly −100 to −200 net**.

## What is proven, and what is not

**Proven on local, deterministic, synthetic fixtures:**
- Ariadne acquires missing bridges of three structurally different forms from probes alone, including a held-out form, with no fixture knowledge in production code.
- It reuses a learned bridge in a structurally different later query, without rediscovery, with results matching independent references.
- It refuses stale knowledge after a relevant graph change and recovers by rediscovery, where a naive cache fails silently.
- It abstains rather than fabricating when the relationship is missing, covered by only one anchor, or passes through blank nodes.
- It keeps every query within the authorized scope.

**Not proven:**
- Behaviour on real or large sources.
- Any natural-language or end-to-end improvement (Track B).
- Detection of ambiguous bridges (this fails today).
- Blank-node traversal.
- Partial revalidation after change (all-or-nothing today).
- Robustness to generator choices: the layouts, decoys and coverage pattern are hand-designed.
- Whether the probe savings matter at realistic scale.

## Addendum: ambiguity-safety rerun (2026-10-12)

The results above are the original M1c measurements, kept as recorded; [results.json](../evaluations/m1c/results.json) is reproducible at commit `e849256`. After the ambiguity-safety milestone, the same harness was rerun ([results-ambiguity.json](../evaluations/m1c/results-ambiguity.json)). Three things changed:
- **Discovery no longer stops at the first qualifying route.** It tests every route up to the length of the shortest qualifying one, from every anchor, and records the search's completeness, depth and limits.
- **The consumer answers only through `answer_routes()`.** It runs every returned route for its anchor and abstains when they disagree.
- **The common discovery budget was raised from 24 to 40 probes** for all conditions, because a complete bounded search expands every anchor to the bound.

Supported layouts, 45 questions per condition:

| Condition | Correct | Held-out correct | Discovery probes | Q2 bridge probes | Stale errors |
| --- | ---: | ---: | ---: | ---: | ---: |
| static | 0 | 0 / 15 | 0 | 0 | 0 |
| no_memory | 45 | 15 / 15 | 810 | 270 | 0 |
| persistent | 45 | 15 / 15 | 540 | 0 | 0 |
| naive | 30 | 10 / 15 | 270 | 0 | 15 |

No supported case regressed. Exhaustive searching costs more probes (persistent 340 → 540), and persistence still saves one third.

Negative controls (persistent outcomes; other conditions agree):

| Control | Before | After |
| --- | --- | --- |
| Two routes with different targets | 10 answered, 0 matched the reference | `ambiguous`; 0 answered |
| Two routes agreeing everywhere (new) | — | Answered, 10 / 10 matched |
| Two routes agreeing on tested anchors only, asked about an untested anchor (new) | — | 0 answered: the routes disagree there |
| Blank-node intermediate | `not_found` | `inconclusive`: the search was not complete |
| Missing relationship; one supporting anchor | `not_found` | `not_found` (complete searches) |

Scope violations: 0.
