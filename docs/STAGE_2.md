# Stage 2: deterministic synthetic SPARQL proof

**Complete. Stop before Stage 3.** This report describes the implemented subset of the [staged plan](IMPLEMENTATION_PLAN.md), not the later product design. The focused Data Recon evidence pass is in SOURCE_REVIEW.md (historical material retained outside this snapshot).

## Scope and execution path

A trusted caller supplies a `GroundedPlan`: the Stage 1 `Intent`, explicit relation-to-triple bindings, source-scoped entity IRIs, and a nonempty manual grounding basis. `LocalSource.prepare` revalidates the full record, checks the exact `SourceView`, compiles the supported subset to SPARQL, parses the compiled query, and issues a single-use `CompiledRequest` pinned to the source snapshot. `LocalSource.execute` checks that exact issued request and source hash, durably records admission, invokes RDFLib's real `Graph.query`, validates serialized SPARQL JSON, commits the raw response and a deterministic structured `Answer`, or records a failure without an answer. `EvidenceStore.inspect/export` and `python -m ariadne inspect|export` expose the retained record without contacting the graph.

The test graph is one [N-Triples fixture](../tests/fixtures/source.nt), parsed into a plain RDFLib `Graph` and copied into `LocalSource`. There is no HTTP server, remote endpoint, provider, model call, recon loop, UI, document retrieval, discovery profile or query-artifact retention lifecycle. A passing fixture establishes only this supported compiler/RDFLib slice.

## Measured implementation size

Physical Python lines include comments, docstrings and blanks, matching the Stage 1 measurement method.

| Production file | Lines |
| --- | ---: |
| Existing `ir.py` and `__init__.py` | 257 |
| New `sparql.py` | 297 |
| New `evidence.py` | 74 |
| New `__main__.py` | 26 |
| **Stage 2 added / total** | **397 / 654** |

One direct runtime dependency was added: **`rdflib==7.1.4`**, tested with RDFLib 7.1.4 and Pydantic 2.11.4 on the available Python 3.13 environment. SQLite, JSON, hashing and CLI parsing use the standard library. There are no model, HTTP, web, ORM or framework dependencies. RDFLib's normal transitive dependencies come with RDFLib.

## New public API

- `ariadne.sparql.RelationBinding`: manually asserted named-role triple template.
- `ariadne.sparql.GroundedPlan`: exact intent, mappings, entity identities and manual basis.
- `ariadne.sparql.CompiledRequest`: issued request containing exact SPARQL, source snapshot hash and projected variables.
- `ariadne.sparql.Answer`: validated boolean or distinct table with scoped evidence reference.
- `ariadne.sparql.LocalSource`: one copied local RDF graph/view; `prepare` and single-use `execute` form the Stage 2 execution boundary.
- `ariadne.evidence.EvidenceStore`: transactional receipt store with `inspect`, `export` and `close`; the CLI exposes read-only inspection/export.

No provider/executor protocol, generic backend registry, admission class, recon state, resource type or ephemeral-artifact model was added. The `Answer` is deterministic structured data; natural-language rendering belongs to Stage 3.

## Tests and exit criteria

Run from the workspace root:

```sh
PYTHONPATH=ariadne/src .build-venv/bin/python -m unittest discover -s ariadne/tests -v
```

**82 tests passed, zero failures/errors:** 43 Stage 1 contract tests and 39 Stage 2 tests. Stage 2 tests use the independent Stage 1 finite evaluator and separately authored fixture relation extensions as the semantic oracle; they do not import compiler logic into that evaluator. Tested paths include unary membership versus explicit type, direct/contextual relations, role order, existential scope, all six comparisons, typed literal identity (`True` versus `1`), duplicate witnesses versus distinct projection, empty results, and tamper/invalid-scope zero dispatch. Fake malformed SPARQL JSON tests validate failure behavior. There were **zero model calls**.

| Stage 2 exit criterion | Status |
| --- | --- |
| Manually grounded intent to deterministic supported SPARQL | **Pass.** Exact mappings and entity IRIs are supplied by the test caller; unsupported IR fails validation. |
| Actual synthetic RDF/SPARQL execution | **Pass.** `Graph.query` executes compiled SELECT/ASK on the copied N-Triples graph; no endpoint compatibility claim follows. |
| Results agree with independent semantics | **Pass.** End-to-end answers are compared with the test-only finite evaluator and authored fixture expectations. |
| Scope and compiled-request integrity | **Pass.** Wrong source/view, changed source, altered plan/query/hash/variables, or unissued/consumed request fails before dispatch. |
| Typed response and distinct-answer validation | **Pass.** Exact projection, canonical datatype/lexical form, entity identity, row bound, duplicate semantic rows and ASK boolean shape are checked. |
| Durable, inspectable/replayable evidence | **Pass.** SQLite retains exact plan/request/query, source snapshot/view, raw response, engine version, answer or error; read-only inspect/export survives reopen. Replay requires an explicit new request and never silently re-executes an interrupted admission. |
| Incorrect scope or unsupported features dispatch zero queries | **Pass.** Tests assert `query_count == 0` for rejected preparation/execution paths, including storage admission failure. |
| No imports from existing projects | **Pass.** Ariadne production and tests do not import Data Recon, AAII, GlyCosmos or GEAS code. |

The test suite does not qualify network SPARQL engines, RDF datasets with blank nodes/language tags/noncanonical literal lexical forms, multi-view dataset isolation, endpoint cost protection, or concurrent writers. Those are outside this Stage 2 local fixture boundary.

## Reductions before Stage 3

Stage 2 needed one small compiler/source module and one SQLite receipt module, not the proposed generic executor hierarchy or full knowledge-profile lifecycle. Single-use issued requests plus a durable pre-dispatch receipt were enough for local tamper and interruption behavior; no separate admission object was necessary. The source snapshot is intentionally redundant storage for replayability on this tiny fixture and should not be assumed viable for large remote graphs. `Answer` remains a typed table/boolean; adding prose now would duplicate Stage 3's answering work. The future Documents/Explore/Ask product shape remains possible because these modules do not own provider, UI, recon or retention policy. None of those future capabilities has a placeholder implementation here.
