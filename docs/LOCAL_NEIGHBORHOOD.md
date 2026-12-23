# Local cold-start neighborhood inspection

This slice discovers predicates and adjacent RDF terms from one known IRI without
a predicate catalogue, domain profile or model call. It is a Python API; Ask and
the browser Explore workflow do not expose it.

```python
from ariadne.ir import NeighborhoodIntent, SourceView
from ariadne.sparql import LocalSource
from ariadne.evidence import EvidenceStore
from ariadne.exploration import inspect_neighborhood

# authorized_graph must be the operator-selected plain rdflib.Graph, not a Dataset.
view = SourceView(source="local-source", view="authorized-view")
source = LocalSource(view, authorized_graph, allow_inspection=True)
store = EvidenceStore("local-evidence.sqlite")
try:
    intent = NeighborhoodIntent(view=view, anchor=known_iri, direction="outgoing")
    result = inspect_neighborhood(source, store, intent)
    print(result["answer"].model_dump_json(indent=2))
    print("probes:", result["probes"], "reused:", result["reused"])
finally:
    store.close()
```

Use `direction="incoming"` for a separate incoming probe. Anchors must be absolute,
safely serializable IRIs occurring as a subject or object in the copied authorized
graph. Dataset/view selection belongs to trusted local construction. HTTP sources
reject this operation at both preparation and execution; no deployment flag enables it.

Admission limits: at most 256 source triples, 65,536 bytes of serialized snapshot,
64 returned edges and 16,384 response bytes per request. Defaults return at most
32 edges. Source limits can tighten these bounds. The compiler fixes one anchored
pattern and fetches one extra row to detect incomplete samples. LIMIT is not the
work guarantee: the small immutable local graph is the qualification boundary.

Answers retain predicate IRIs, neighbor term types, literal lexical forms,
datatypes/languages and acquisition-scoped blank-node labels. Plain literals are
represented as xsd:string. No datatype value conversion or scientific inference
occurs. `incomplete=False` applies only to this anchor/direction in this local view;
it does not establish real-world absence or coverage of other graphs. Sample order
is unspecified. RDFLib ingestion normalization is outside this API; inspection
preserves terms already stored in the supplied graph.

Existing SQLite receipts retain the authorized local snapshot, compiled request,
raw bounded result and validated answer. Structural observations reference those
receipts in the existing observations table, separately from semantic discoveries.
Reuse requires the same intent, source/view, snapshot digest and bounds, a valid
observation, and a revalidated supporting receipt. Incomplete samples remain
incomplete when reused. Revoke with `store.revoke(observation_id, observation=True)`.
Changes to the source or revocation require a new probe. Re-parsing blank nodes may
change the snapshot digest and conservatively prevent reuse.

The synthetic test uses opaque IRIs, misleading labels, two literal languages,
distinct datatypes, blank nodes, both directions and an excluded named graph.
Cold outgoing/incoming inspection executes **2 probes**; reopened-store reuse
executes **0**; revoking outgoing evidence executes **1** new probe while incoming
remains reusable. These are deterministic runtime tests, not autonomous learning.

Deferred: model-driven exploration, traversal, blank-node anchors, semantic mapping
promotion, Ask consumption and remote execution. Before remote exposure, qualify
server-enforced work/time limits, graph visibility, result completeness and term
handling, and a remote freshness/evidence contract. An administrator-supplied
revision or LIMIT alone is insufficient. No new dependencies or storage service.

Local verification from the repository root:

```sh
PYTHONPATH=src ../.build-venv/bin/python -m unittest discover -s tests -p test_neighborhood.py -v
PYTHONPATH=src ../.build-venv/bin/python -m unittest discover -s tests -q
node tests/researcher_ui_checks.js src/ariadne/resources/researcher.html
```
