"""Offline feasibility check: can Ariadne's existing machinery notice silent structural drift? (evaluation tooling)

    .venv/bin/python evaluations/maintenance/feasibility_drift.py

Two kinds of drift, each made from the ResearchKB "before" world (world.py), where outdated queries still return
plausible but incomplete results:
- in place: publications from 2023 on lose their dcterms:creator links in the publications graph and get
  contribution records in a new contributions graph; older publications keep dcterms:creator.
- by addition: the publications graph is untouched; 100 new publications, with dcterms:creator, go to a new graph.

For each, Ariadne learns on "before" (profiles, a dcterms:creator occurrence Finding, a publication -> person bridge),
then the data changes and the same store is assessed against "after". It then tries to rediscover a route. For
comparison, the stale documentation's example queries are run on both states, as a conventional check would.
No model, no endpoint, no new Ariadne code.
"""

import json
from pathlib import Path
import random
import subprocess
import sys
import tempfile

import rdflib.plugins.sparql
from rdflib import Dataset, Literal, URIRef, XSD
from rdflib.namespace import DCTERMS, RDF

from ariadne.evidence import EvidenceStore
from ariadne.exploration import discover_bridge, observe_graph_occurrence, profile_graph
from ariadne.ir import GraphScope, IdentifierScheme, SourceView
from ariadne.package import knowledge_package
from ariadne.sparql import LocalDatasetSource

sys.path.insert(0, str(Path(__file__).parent))
from world import BASE, GRAPH, KB, build  # noqa: E402

rdflib.plugins.sparql.SPARQL_LOAD_GRAPHS = False
rdflib.plugins.sparql.SPARQL_DEFAULT_GRAPH_UNION = False
VIEW = SourceView(source="researchkb-drift", view="authorized")
WORK, PERSON = IdentifierScheme(name="publication", prefix=BASE + "work/"), IdentifierScheme(name="person", prefix=BASE + "person/")
NEW_GRAPH = URIRef(BASE + "graph/publications-2026")
DOC = Path(__file__).parent / "docs" / "researchkb-before.yaml"


def copy(data):
    out = Dataset()
    for g in data.graphs():
        target = out.graph(g.identifier)
        for t in g:
            target.add(t)
    return out


def in_place(before):
    after, pubs = copy(before), before.graph(GRAPH["publications"])
    contributions, moved = after.graph(GRAPH["contributions"]), []
    for work, _, year in pubs.triples((None, KB.year, None)):
        if int(year) < 2023:
            continue
        moved.append(work)
        for position, person in enumerate(sorted(pubs.objects(work, DCTERMS.creator)), 1):
            after.graph(GRAPH["publications"]).remove((work, DCTERMS.creator, person))
            record = URIRef(f"{work}-c{position}".replace("/work/", "/contribution/"))
            for t in ((record, RDF.type, KB.Contribution), (record, KB.contributionTo, work), (record, KB.agent, person),
                      (record, KB.role, KB.Author), (record, KB.position, Literal(position, datatype=XSD.integer))):
                contributions.add(t)
    return after, sorted(moved)


def by_addition(before):
    after, rng = copy(before), random.Random(7)
    people = sorted(set(before.graph(GRAPH["people"]).subjects(RDF.type, None)))
    venues = sorted(set(before.graph(GRAPH["venues"]).subjects(RDF.type, None)))
    new, added = after.graph(NEW_GRAPH), []
    for i in range(1200, 1300):
        work = URIRef(f"{BASE}work/W{i:05d}")
        added.append(work)
        for t in ((work, RDF.type, KB.Publication), (work, DCTERMS.title, Literal(f"Study {i}")),
                  (work, KB.year, Literal(2026, datatype=XSD.integer)), (work, KB.publishedIn, rng.choice(venues))):
            new.add(t)
        for person in rng.sample(people, rng.randrange(1, 5)):
            new.add((work, DCTERMS.creator, person))
    return after, added


def scope(data):
    return GraphScope(mode="named_set", graphs=tuple(sorted(str(g.identifier) for g in data.graphs() if len(g))))


def examples(data):
    loaded = subprocess.run(["python3", "-I", "-c", "import json, sys, yaml; print(json.dumps(yaml.safe_load(open(sys.argv[1]))))",
                             str(DOC)], check=True, capture_output=True, text=True).stdout
    out = {}
    for e in json.loads(loaded)["examples"]:
        rows = [tuple(str(v) for v in r) for r in data.query(e["sparql"])]
        out[e["id"]] = {"rows": len(rows), "first": rows[0] if rows else None, "documented_rows": e["verified"]["row_count"]}
    return out


def run(name, mutate):
    before = build()[0]
    after, changed = mutate(before)
    report = {"drift": name, "changed_publications": len(changed)}
    with tempfile.TemporaryDirectory() as folder:
        store = EvidenceStore(Path(folder) / "evidence.sqlite")
        old = LocalDatasetSource(VIEW, before, scope(before))
        for graph in old.authorized_scope.graphs:
            profile_graph(old, store, graph)
        creator = observe_graph_occurrence(old, store, str(DCTERMS.creator), old.authorized_scope)["finding"]
        unchanged = sorted(set(before.graph(GRAPH["publications"]).subjects(RDF.type, KB.Publication)) - set(changed))
        anchors_old = [str(w) for w in unchanged[:4]]
        learned = discover_bridge(old, store, old.authorized_scope, anchors_old, WORK, PERSON)
        report["learned"] = {"creator_graphs": list(creator.graphs), "bridge": learned["outcome"],
                             "routes": [[(h.predicate.split("/")[-1].split("#")[-1], h.direction, len(h.graphs)) for h in f.hops]
                                        for f in learned["findings"]],
                             "eligible_before": sum(store.finding_status(f.id, old).eligible for f in store.findings())}
        new = LocalDatasetSource(VIEW, after, scope(after))
        statuses = {f.id: store.finding_status(f.id, new) for f in store.findings()}
        kinds = {f.id: (f.kind, getattr(f, "graph", None) or getattr(f, "predicate", None)) for f in store.findings()}
        report["after"] = {
            "authorized_graphs": len(new.authorized_scope.graphs),
            "still_eligible": sorted(f"{k} {v.split('/')[-1] if v else ''}" for i, (k, v) in kinds.items() if statuses[i].eligible),
            "withheld": sorted(f"{kinds[i][0]} {(kinds[i][1] or '').split('/')[-1]}: {', '.join(s.reasons)}"
                               for i, s in statuses.items() if not s.eligible)}
        package = knowledge_package(store, new)
        report["after"]["package_coverage_unknown"] = [c["graph"].split("/")[-1] for c in package["coverage"] if c["coverage"] == "unknown"]
        report["after"]["package_creator_scope_graphs"] = [len(e["evidence"]["scope"]["graphs"]) for e in package["findings"]
                                                           if e["kind"] == "occurrence"]
        probes = 0
        for graph in new.authorized_scope.graphs:
            probes += profile_graph(new, store, graph)["probes"]
        recheck = observe_graph_occurrence(new, store, str(DCTERMS.creator), new.authorized_scope)
        probes += recheck["probes"]
        mixed = anchors_old[:2] + [str(w) for w in changed[:2]]
        found = discover_bridge(new, store, new.authorized_scope, mixed, WORK, PERSON)
        only_new = discover_bridge(new, store, new.authorized_scope, [str(w) for w in changed[:4]], WORK, PERSON)
        probes += found["probes"] + only_new["probes"]
        describe = lambda r: {"outcome": r["outcome"], "routes": [
            {"hops": [(h.predicate.split("/")[-1].split("#")[-1], h.direction, [g.split("/")[-1] for g in h.graphs]) for h in f.hops],
             "support": list(f.sample)} for f in r["findings"]], "notes": list(r.get("notes", ()))[:2]}
        report["rediscovery"] = {"probes": probes, "creator_graphs_now": [g.split("/")[-1] for g in recheck["finding"].graphs],
                                 "old_and_new_anchors": describe(found), "new_anchors_only": describe(only_new)}
        store.close()
    b, a = examples(before), examples(after)
    report["example_check"] = {k: {"rows_before": b[k]["rows"], "rows_after": a[k]["rows"], "documented_rows": b[k]["documented_rows"],
                                   "first_before": b[k]["first"], "first_after": a[k]["first"],
                                   "nonempty_check_passes": a[k]["rows"] > 0 and a[k]["first"] != ("0",),
                                   "row_count_check_passes": a[k]["rows"] == b[k]["documented_rows"]} for k in b}
    return report


if __name__ == "__main__":
    print(json.dumps([run("in place", in_place), run("by addition", by_addition)], indent=1, default=str))
