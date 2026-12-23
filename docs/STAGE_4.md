# Stage 4: bounded investigation and reusable discovery

**Complete at the local synthetic gate. Stopped before Stage 5.** Stage 1 semantics, Stage 2 deterministic execution and Stage 3 proposal authority are unchanged. No live model or remote RDF endpoint was evaluated.

## Size and dependencies

Production Python is **1,544 physical lines**, **373 added** relative to the 1,171-line post-skill baseline. This uses the earlier stage convention: `wc -l src/ariadne/*.py`, including blank lines/comments/docstrings, excluding tests, profiles, resource text, documents and generated proof artifacts.

| Module | Before | After | Added |
|---|---:|---:|---:|
| `ask.py` | 271 | 456 | 185 |
| `evidence.py` | 74 | 219 | 145 |
| `sparql.py` | 297 | 319 | 22 |
| `web.py` | 170 | 189 | 19 |
| `__main__.py` | 26 | 28 | 2 |
| Unchanged IR, provider, package initializer | 333 | 333 | 0 |
| Total | 1,171 | 1,544 | 373 |

**No dependencies added.** Pydantic and pinned RDFLib remain the only production dependencies; SQLite and time handling use the standard library. No new production module was necessary.

New files: `tests/test_stage4.py` exercises the stage gate, and this report documents its scope and reductions. `profiles/synthetic.json` gains one optional investigable relation; no new domain package was created. Generated evidence and reports are retained under `artifacts/ariadne-stage4` (historical material retained outside this snapshot), outside the core package. Existing README, plan and skill documentation receive focused status corrections. The skill's obsolete Stage 3/no-dispatcher sentence is updated; it grants no proposal authority.

## Public API

- `ask.ReconLimits`: strict immutable bounds for the implemented observation sweep.
- `AskRuntime(..., knowledge_path=None, recon_limits=None)`: optional persistent store and bounds; `ask` remains the original interpretation entry point.
- `AskRuntime.explore(relations: tuple[str, ...], objective=..., on_state=..., run_id=...)`: explicit finite exploration of configured investigable relations; returns status, run ID, derived notes and investigation counters.
- `AskRuntime.notes(run_id)`: regenerate a retained report.
- `evidence.Observation`, `evidence.Discovery`: strict immutable records of actual execution and validated reusable relation mappings.
- `EvidenceStore.observation(id)`, `discoveries()`, `eligible(signature, view, revision, profile_sha256)`, `revoke(id, observation=False)`, `notes(id)`: inspection, eligibility and explicit revocation. Observation/activation writes remain private runtime methods, outside the provider interface.
- `LocalSource.revision`, `triple_count`; `prepare(..., max_rows=None, max_bytes=None)` permits only tighter bounds. `LocalSource(..., max_bytes=1048576)` adds a response cap. `CompiledRequest` pins `max_rows` and `max_bytes` along with the existing exact request; defaults allow inspection of older receipts. Consumption/admission still requires an in-memory issued request.
- `python -m ariadne notes DATABASE RUN_ID`: derived Markdown inspection/export.
- Existing loopback backend gains `POST /api/explore {"relations":[...]}` and `GET /api/runs/ID/notes`. Explore shares the existing one-active-run lock, progress state and worker with Ask. `--knowledge` selects the persistent database. No Documents route, endpoint UI or telemetry service exists.

## Shared resolution and execution

The model proposes the same strict Intent as before. Curated configuration exposes semantic signatures/descriptions and input aliases; predicate candidates, seed paths, budgets and persistent writes are never model-authored.

Grounding checks question cues, entity aliases, origins, exact scope and supported semantics **before** any probe. An unmapped configured signature produces the existing `Requirement(kind="relation_binding", target=...)`. A provisional mapping is used only to check compiler admissibility; it is not executed as the final answer or activated as knowledge.

Ask and Explore both call one deterministic resolver in `AskRuntime`. It first checks eligible profile discoveries. Otherwise it tests configured candidates, validates receipts, records observations and conditionally activates a discovery. Ask then passes the original, unchanged Intent and resolved mapping to the existing final deterministic pipeline. Its receipt basis cites the investigation, profile digest and discovery IDs. Explore terminates after resolving its selected objectives, without a final user-answer query or model call.

**Probe catalogue:** one/two-edge directed, fixed-predicate, binary entity **path existence/witness** tests, compiled as ordinary scoped ASK plans. One-edge existence and direction are special cases. Seeds are configured entity identities. No arbitrary predicate variables, property-path expressions, neighborhood SELECT compiler or graph crawling were needed.

This proves selection/qualification among **configured candidate representations**. It does not prove discovery of arbitrary unknown predicates, meaning induction from unlabeled topology, entity resolution or public endpoint behavior.

## Bounds and stopping

Default per-investigation bounds:

| Bound | Default / meaning |
|---|---|
| Probe attempts | 4 total across all missing requirements; configurable 0–32 |
| Rounds | One finite candidate sweep; configurable 0 disables investigation |
| Rows | One ASK boolean; configurable cap 1–16 but the implemented probes return only one boolean |
| Response bytes | 16,384 total; each issued probe also pins its remaining allowance |
| Path depth | At most two fixed edges; configurable maximum 1 or 2 |
| Local source size | At most 256 triples; configurable up to 4,096 |
| Deadline | 30 seconds for the investigation phase; configurable 1–120 |
| Model calls | Zero inside reconnaissance; Ask interpretation retains its one call |
| Configured candidates | 1–8 per investigable relation |

Limits cannot widen `LocalSource` response limits. Attempts include repeated candidates; an equivalent compiled probe stops instead of dispatching again. Attempts/bytes/deadline are shared across requirements. Exhaustion, unavailable/changed source, invalid scope/semantics, too-deep paths and repeated equivalent probes stop safely. A candidate search interrupted by a bound cannot activate its partial winner. Empty witnesses remain observations and unresolved requirements, not absence claims.

The deadline is **cooperative between probes and before activation**, not cancellation of an active RDFLib call and not an overall model-generation deadline. A late completed witness is retained but cannot activate a discovery. Cost protection also constrains source size, query shape, depth and seed identity; it does not rely on LIMIT. No remote endpoint cost/cancellation guarantees are inferred from this fixture.

Oversized serialized results fail validation without retaining the oversized body. A failed admission/execution receipt remains inspectable. Run/receipt references and completed observations are checkpointed; reopening never replays execution. A caught interruption retains earlier observations and produces an interrupted report. A process killed between separate commits can leave an observation outside its report list; the observation/receipt remains in the database, and no recovery/replay engine was introduced.

## Persistent profile and semantic discipline

One SQLite `EvidenceStore` holds checksummed JSON records in four tables: existing `receipts`, `observations`, `discoveries`, `investigations`. No separate path/entity/endpoint caches or dependency engine exist.

An Observation retains ID, receipt reference, exact source/view and snapshot revision, observed boolean, valid/revoked status and creation time. The receipt retains the exact seed plan, compiled request, source snapshot, raw SPARQL JSON and validated answer.

The sole Discovery kind is a **curated-supported structural relation/path mapping**, represented directly by the existing typed `RelationBinding`. It retains source/view/revision, supporting observation IDs, whole curated-profile digest, conditional semantic support text, `curated-seed-witness-v1` validator, active/revoked status and creation/validation time. Dependencies are ordinary observation references and a profile digest, not generic lifecycle objects.

Activation requires:

1. A complete bounded candidate sweep with exactly one positive candidate having curated semantic support.
2. A successful supporting receipt whose deterministic compilation and raw-result validation agree with the retained answer.
3. A positive matching seed witness under the exact source/view/revision.
4. Separate administrator-curated conditional support for what that representation means.

A positive path **without** curated semantic support stays a structural observation. The validator mechanically establishes occurrence and receipt consistency; it does **not** prove the curator's natural-language meaning or completeness across the domain. Meaning is trusted curated input, retained verbatim. Multiple supported positive candidates remain ambiguous. A negative candidate does not prove global non-occurrence. Probe seed constraints are observation scopes, never additional constraints on the user's answer.

Eligibility is checked again on each reuse: active status, exact signature/source/view/revision, unchanged profile digest, valid/non-revoked observations and revalidated execution receipts. Profile hashing deliberately over-invalidates unrelated configuration changes to keep the mechanism small. Revoking a discovery or supporting observation, changing source/view/profile identity, or corrupting/mismatching evidence prevents reuse. Historical records remain inspectable; revocation never deletes evidence. Changed dependencies become ineligible without a cascade of status writes.

Default layout:

```text
<parent>/knowledge/knowledge.sqlite          persistent probes, observations, discoveries, notes inputs
<artifact-root>/<ask-run>/...               existing expiring Ask artifacts and final-answer receipt
```

A configured knowledge path is rejected if it resolves inside the Ask artifact tree. Supporting discovery evidence never references the ephemeral final Ask receipt. Deleting the Ask tree was tested; a reopened runtime still reuses the discovery. No cleanup scheduler or general retention lifecycle was added.

## Reports

Notes are deterministic Markdown views: **Observed**, **Interpreted/validated**, **Unresolved**, **Limits / coverage**. They identify paths, configured seeds, observation/receipt IDs, conditional meanings, discovery IDs/statuses, budget counters and stopping conditions. Historical validation is visibly distinct from current reuse eligibility; invalid receipts are identified instead of represented as valid support. No model narration is stored as authoritative knowledge.

An actual generated Explore report and run summary accompany locally retained SQLite evidence. Reports can be regenerated through the API or CLI; downloads use the existing loopback surface.

## Tests and exit criteria

**33 Stage 4 tests added; 134 deterministic tests pass.** Run:

```sh
PYTHONPATH=ariadne/src .build-venv/bin/python -m unittest discover -s ariadne/tests -q
```

The Stage 1 test-only reference evaluator is unchanged and imports no compiler. Stage 4's expected relation extension is independently authored: contextual/human and shared/human. RDF duplicate witnesses collapse to two projected answers. Existing typed literal identity, scope, role and authority tests all still pass with the universal skill present.

| Gate | Result |
|---|---|
| Unknown configured relation → bounded observations → validated discovery → correct final answer | PASS; 2 probes + 1 final query |
| Later compatible Ask reuses without discovery probes | PASS; 0 probes + 1 final query |
| Revoke → no stale fast path → re-discovery | PASS; 2 probes + 1 final query, new discovery; old retained revoked |
| Supporting observation / source / view / profile / receipt invalidation | PASS |
| Independent explicitly initiated Explore | PASS; 0 model calls, 2 probes, cited notes, explicit termination |
| Structural evidence alone cannot establish semantic mapping | PASS; positive observation retained, no activation |
| Competing supported interpretations | PASS; unresolved/needs_user, no final dispatch |
| Attempts / rounds / bytes / depth / source size / deadline / equivalent probes | PASS |
| Interrupted run preserves prior valid observation, does not replay on reopen | PASS |
| Invalid semantics/scope, hostile proposals and changed source dispatch zero probes | PASS |
| User constraints retained despite empty final results | PASS |
| Ask artifact deletion cannot delete discovery support | PASS |
| Known curated Ask fast path | PASS; 1 provider call, 0 probes, 1 final query; no profile store opened |
| Explore progress and notes download backend | PASS using handler/thread tests; no live socket/browser qualification |

Exact scripted provider / real RDFLib executor counts, per Ask run:

| Run | Provider calls | Discovery probes | Final queries | Total executor calls |
|---|---:|---:|---:|---:|
| First discovery | 1 | 2 | 1 | 3 |
| Compatible reuse | 1 | 0 | 1 | 1 |
| Revoke and re-discover | 1 | 2 | 1 | 3 |
| Known curated question | 1 | 0 | 1 | 1 |
| Independent Explore | 0 | 2 | 0 | 2 |

These counts are asserted in tests and reproduced in retained proof artifacts. All model responses are scripted; **zero live model calls** occurred, and no model-effectiveness improvement is claimed. Execution is actual `rdflib.Graph.query` over a copied local N-Triples fixture, followed by SPARQL JSON serialization and the existing validator. No public/private network endpoint is qualified.

## Reductions before Stage 5

- Delete the earlier Stage 4 expectation of parallel probes, scoped non-existence and distinct counts. None is needed for the acceptance loop; bounded positive ASK witnesses suffice.
- Keep one finite sweep rather than a general iterative planner, separate recon engine or hypothesis-state hierarchy.
- Keep one Discovery record carrying the existing RelationBinding; do not add subclasses/caches for unimplemented discovery kinds.
- Keep profile invalidation as exact revision/digest/reference checks; do not add a dependency graph, opaque scores or background refresh.
- Keep deterministic answers and cited Markdown; no narration model or stored free-form "learning notes".
- Do not treat a seed witness as exhaustive semantic qualification. More diverse domains and curator support need explicit evidence before broadening validators.
- A source adapter with trustworthy revision/cost semantics is still necessary before claiming remote portability. The local snapshot/deadline mechanism cannot substitute for endpoint protections.

Documents / Explore / Ask remain compatible with the product shape. Explore and Ask now share real resolution machinery and distinct storage lifetimes. Documents registration/retrieval, live endpoint configuration, additional providers/backends and token-rate telemetry remain absent, with no placeholder interfaces. **No Stage 5 work began.**
