"""M1c comparative evaluation of persistent structural learning (Track A). Local and deterministic.

Each world is a generated multi-graph dataset with randomized namespaces, predicates and graph
names. A narrow evaluation consumer answers two structurally different questions:

    Q1  which <protein> entities does a <gene> correspond to?          (needs the gene->protein bridge)
    Q2  which <site> entities belong to the proteins of another gene?  (bridge + one documented hop)

then a relevant graph changes (a bridge leg moves to another graph) and Q1 is asked again.
Reference answers come from the generator's ground truth, not from SPARQL or Ariadne.

Conditions, all with the same discovery budget:
    static      documented hops only (the site hop); no discovery and no memory
    no_memory   Ariadne discovery with a fresh store for every question
    persistent  Ariadne discovery with one store; reuse only eligible Findings
    naive       one store; reuse the latest bridge record without any eligibility check
"""

from dataclasses import dataclass, field
import random
from pathlib import Path
import tempfile
import time

from rdflib import BNode, Dataset, Literal, URIRef

from ariadne.evidence import EvidenceStore
from ariadne.exploration import discover_bridge
from ariadne.ir import GraphScope, Hop, IdentifierScheme, SourceView

from ariadne.sparql import LocalDatasetSource, path_plan

CONDITIONS = ("static", "no_memory", "persistent", "naive")
LAYOUTS = ("key_node", "chain", "mixed")
HELD_OUT = {"mixed"}  # Never used while developing M1b; evaluated only here.
CONTROLS = ("blank_node", "ambiguous", "agreeing", "agree_tested_only", "missing", "incomplete")
BUDGET = 40  # Same for every condition; a complete bounded search expands every anchor to the bound.


@dataclass
class World:
    seed: int
    layout: str
    graphs: dict          # graph IRI -> list of (s, p, o) terms (strings or BNode)
    changed: dict         # the same world after a bridge leg moved to another graph
    gene: IdentifierScheme
    protein: IdentifierScheme
    site: IdentifierScheme
    pool: tuple           # gene anchors supplied for discovery
    q1: str               # gene asked in Q1 (a discovery anchor)
    q2: str               # gene asked in Q2 (not a discovery anchor)
    proteins: dict        # ground truth: gene -> set of proteins
    sites: dict           # ground truth: protein -> set of sites
    site_hop: tuple       # documented hop: (predicate, graph)
    notes: list = field(default_factory=list)


def generate(seed, layout):
    """A world with one gene->protein bridge of the given layout plus decoys and a documented site hop."""
    rng = random.Random(f"{seed}-{layout}")
    token = lambda: "".join(rng.choice("bcdfghjklmnpqrstvwxz") for _ in range(6))
    ns = {kind: f"urn:{token()}:" for kind in ("gene", "protein", "site", "key", "ext", "acc", "rec", "mid")}
    pred = {name: f"urn:{token()}:{token()}" for name in ("a", "b", "c", "has_site", "decoy", "label")}
    graph = {name: f"urn:{token()}:{token()}" for name in ("left", "middle", "right", "sites", "noise")}
    genes = [f"{ns['gene']}{i}" for i in range(5)]
    protein = lambda i: f"{ns['protein']}{i}"
    g = {iri: [] for iri in graph.values()}
    proteins = {gene: set() for gene in genes}
    covered = [0, 1, 3, 4]  # gene 2 has a bridge start but no protein: anchor coverage is incomplete.
    for i in range(5):
        gene = genes[i]
        if layout == "key_node":    # gene -a-> key <-b- acc <-c- protein (inverse legs, three graphs)
            g[graph["left"]].append((gene, pred["a"], f"{ns['key']}{i}"))
            if i in covered:
                g[graph["middle"]].append((f"{ns['acc']}{i}", pred["b"], f"{ns['key']}{i}"))
                g[graph["right"]].append((protein(i), pred["c"], f"{ns['acc']}{i}"))
        elif layout == "chain":     # gene -a-> mid -b-> protein (forward, two graphs)
            g[graph["left"]].append((gene, pred["a"], f"{ns['mid']}{i}"))
            if i in covered:
                g[graph["middle"]].append((f"{ns['mid']}{i}", pred["b"], protein(i)))
        else:                       # mixed: gene <-a- record -b-> protein (record points both ways)
            g[graph["left"]].append((f"{ns['rec']}{i}", pred["a"], gene))
            if i in covered:
                g[graph["middle"]].append((f"{ns['rec']}{i}", pred["b"], protein(i)))
        if i in covered:
            proteins[gene].add(protein(i))
        g[graph["noise"]].append((gene, pred["label"], f"label {i}"))
    # Decoys: a polymorphic first step for gene 0, and a one-hop shortcut for gene 1, each reaching a wrong protein.
    if layout == "key_node":
        g[graph["left"]].append((genes[0], pred["a"], f"{ns['ext']}0"))
        g[graph["middle"]].append((f"{ns['acc']}z", pred["b"], f"{ns['ext']}0"))
        g[graph["right"]].append((protein("z"), pred["c"], f"{ns['acc']}z"))
    g[graph["noise"]].append((genes[1], pred["decoy"], protein("y")))
    sites = {}
    for i in covered + ["z", "y"]:
        sites[protein(i)] = {f"{ns['site']}{i}a", f"{ns['site']}{i}b"} if i in covered else {f"{ns['site']}{i}"}
        for s in sorted(sites[protein(i)]):
            g[graph["sites"]].append((protein(i), pred["has_site"], s))
    changed = {k: list(v) for k, v in g.items()}  # Move the bridge's middle leg into the noise graph.
    changed[graph["noise"]] += changed[graph["middle"]]
    changed[graph["middle"]] = []
    scheme = lambda name: IdentifierScheme(name=name, prefix=ns[name])
    return World(seed, layout, g, changed, scheme("gene"), scheme("protein"), scheme("site"), tuple(genes[:3]),
                 genes[1], genes[3], proteins, sites, (pred["has_site"], graph["sites"]))


def control(seed, kind):
    """Negative-control worlds outside the supported bridge forms."""
    world = generate(seed, "chain")
    g = {k: [] for k in world.graphs}
    ns_gene, ns_protein = world.gene.prefix, world.protein.prefix
    a, b, c = (f"urn:ctl:{kind}:{n}" for n in "abc")
    graphs = sorted(g)
    for i in range(5):
        gene, protein = f"{ns_gene}{i}", f"{ns_protein}{i}"
        if kind == "blank_node":            # The only bridge passes through a blank node.
            node = BNode()
            g[graphs[0]].append((gene, a, node))
            g[graphs[1]].append((node, b, protein))
            world.proteins[gene] = {protein}
        elif kind in ("ambiguous", "agreeing", "agree_tested_only"):  # Two independent qualifying routes.
            other = protein if kind == "agreeing" or (kind == "agree_tested_only" and i < 3) else f"{ns_protein}iso{i}"
            g[graphs[0]].append((gene, a, f"urn:ctl:k1:{i}"))
            g[graphs[1]].append((f"urn:ctl:k1:{i}", b, protein))
            g[graphs[2]].append((gene, c, f"urn:ctl:k2:{i}"))
            g[graphs[3]].append((f"urn:ctl:k2:{i}", b, other))
            world.proteins[gene] = {protein, other}
            if kind == "agree_tested_only":
                world.q1 = f"{ns_gene}3"  # Asked about an anchor the routes were never tested on.
        elif kind == "missing":             # No relationship between genes and proteins at all.
            g[graphs[0]].append((gene, a, f"urn:ctl:k:{i}"))
            world.proteins[gene] = set()
        else:                               # incomplete: only gene 0 has the relationship.
            g[graphs[0]].append((gene, a, f"urn:ctl:k:{i}"))
            if i == 0:
                g[graphs[1]].append((f"urn:ctl:k:{i}", b, protein))
            world.proteins[gene] = {protein} if i == 0 else set()
    world.graphs, world.changed, world.layout = g, g, kind
    return world


def dataset(graphs):
    data = Dataset()
    term = lambda t: t if isinstance(t, BNode) else URIRef(t) if t.startswith("urn:") else Literal(t)
    for name, triples in graphs.items():
        target = data.graph(URIRef(name))
        for s, p, o in triples:
            target.add((term(s), term(p), term(o)))
    return data


def _scope(world):
    return GraphScope(mode="named_set", graphs=tuple(sorted(world.graphs)))


def _routes(condition, world, source, store, scope):
    """The gene->protein routes a condition may answer with, and how they were obtained."""
    if condition == "static":
        return (), {"outcome": "no_discovery", "probes": 0, "blocked": ()}
    if condition == "naive":  # Latest search's routes, with no eligibility or answer-safety check.
        cached = [f for f in store.findings() if f.kind == "bridge" and f.from_scheme == world.gene and f.to_scheme == world.protein]
        if cached:
            return tuple(f for f in cached if f.run == cached[-1].run), {"outcome": "cached_unchecked", "probes": 0, "blocked": ()}
        result = discover_bridge(source, store, scope, world.pool, world.gene, world.protein, max_probes=BUDGET)
        return result["findings"], result | {"blocked": ()}
    result = discover_bridge(source, store, scope, world.pool, world.gene, world.protein, max_probes=BUDGET)
    gate = store.answer_routes(source, world.gene, world.protein, scope)  # The answer-safety gate.
    return gate["routes"], result | {"blocked": gate["reasons"]}


def _answer(world, source, store, routes, question, scope):
    """Run every route for this anchor; abstain when they disagree here (tested-anchor agreement is not equivalence)."""
    answers = [_ask(world, source, store, route, question, scope) for route in routes]
    return answers[0] if answers and all(a == answers[0] for a in answers) else None


def _ask(world, source, store, bridge, question, scope):
    """Execute Q1 or Q2 by composing the bridge (and, for Q2, the documented site hop)."""
    view = source.view
    if question == "Q2":
        predicate, graph = world.site_hop
        hops = bridge.hops + (Hop(predicate=predicate, direction="out", graphs=(graph,)),)
        guards = bridge.guards + ((len(bridge.hops), world.protein.prefix),)  # Keep the bridge's own endpoint.
        plan = path_plan(view, hops, guards, world.q2, world.site, scope)
    else:
        plan = path_plan(view, bridge.hops, bridge.guards, world.q1, world.protein, scope)
    return {v[0].key for v in source.execute(source.prepare(plan), store).values}


def reference(world, question):
    if question == "Q2":
        return set().union(*(world.sites.get(p, set()) for p in world.proteins[world.q2]))
    return world.proteins[world.q1]


def run(world, condition, workdir):
    """Answer Q1, Q2, then Q1 after the graph change; one record per question."""
    records, stores = [], []
    scope = _scope(world)
    shared = EvidenceStore(Path(workdir) / f"{condition}.sqlite") if condition in ("persistent", "naive") else None
    first = ("Q1",) if world.layout in CONTROLS else ("Q1", "Q2")  # Controls have no site relation.
    for phase, graphs, questions in (("before", world.graphs, first), ("after", world.changed, ("Q1",))):
        source = LocalDatasetSource(SourceView(source="m1c", view="authorized"), dataset(graphs), scope)
        for question in questions:
            store = shared or EvidenceStore(Path(workdir) / f"{condition}-{phase}-{question}.sqlite")
            stores.append(store)
            start, queries = time.perf_counter(), source.query_count
            routes, how = _routes(condition, world, source, store, scope)
            answer, stale = None, False
            if routes:
                stale = any(store.finding_status(r.id, source).freshness == "changed" for r in routes)
                answer = _answer(world, source, store, routes, question, scope)
            expected = reference(world, question)
            records.append({
                "seed": world.seed, "layout": world.layout, "held_out": world.layout in HELD_OUT,
                "condition": condition, "phase": phase, "question": question,
                "outcome": how["outcome"], "discovery_probes": how["probes"],
                "answer_queries": source.query_count - queries - how["probes"], "reused": how["outcome"] == "reused",
                "answered": answer is not None, "correct": answer == expected,
                "stale_use": stale, "stale_error": stale and answer != expected,
                "routes": [{"id": r.id, "sample": r.sample, "search_complete": r.search_complete,
                            "hops": [[h.predicate, h.direction, list(h.graphs)] for h in r.hops],
                            "guards": [list(gd) for gd in r.guards]} for r in routes],
                "blocked": list(how["blocked"]),
                "answer": sorted(answer or ()), "reference": sorted(expected),
                "seconds": round(time.perf_counter() - start, 4),
                "decisions": [{"step": e["step"], "chosen": e["chosen"], "outcome": e["outcome"],
                               "candidates": len(e["candidates"])}
                              for e in store.explorations(how.get("run"))] if how.get("run") else [],
                "notes": world.notes,
            })
    records.append({"condition": condition, "seed": world.seed, "layout": world.layout,
                    "scope_violations": sum(_violations(store, scope) for store in set(stores))})
    for store in set(stores):
        store.close()
    return records


def _violations(store, authorized):
    """Receipts whose query scope left the authorized view or whose witnesses left the query scope."""
    count = 0
    for (identifier,) in store._db.execute("SELECT id FROM receipts").fetchall():
        try:
            request, _ = store._validated_receipt(identifier)  # Re-checks witness graphs against the query scope.
            count += not request.plan.graph_scope.within(authorized)
        except ValueError:
            count += 1
    return count


def evaluate(seeds=range(5), layouts=LAYOUTS, controls=CONTROLS):
    records = []
    with tempfile.TemporaryDirectory() as workdir:
        for seed in seeds:
            for world in [generate(seed, layout) for layout in layouts] + [control(seed, kind) for kind in controls]:
                for condition in CONDITIONS:
                    path = Path(workdir) / f"{seed}-{world.layout}-{condition}"
                    path.mkdir()
                    records += run(world, condition, path)
    return records


def summarize(records):
    """Per-condition totals for the supported layouts, and outcomes for the negative controls."""
    rows = [r for r in records if "question" in r]
    out = {"supported": {}, "controls": {}, "scope_violations": sum(r.get("scope_violations", 0) for r in records)}
    for condition in CONDITIONS:
        mine = [r for r in rows if r["condition"] == condition and r["layout"] in LAYOUTS]
        out["supported"][condition] = {
            "questions": len(mine), "correct": sum(r["correct"] for r in mine),
            "abstained": sum(not r["answered"] for r in mine),
            "correct_held_out": sum(r["correct"] for r in mine if r["held_out"]),
            "held_out": sum(r["held_out"] for r in mine),
            "discovery_probes": sum(r["discovery_probes"] for r in mine),
            "answer_queries": sum(r["answer_queries"] for r in mine),
            "reused": sum(r["reused"] for r in mine),
            "q2_bridge_probes": sum(r["discovery_probes"] for r in mine if r["question"] == "Q2"),
            "stale_uses": sum(r["stale_use"] for r in mine), "stale_errors": sum(r["stale_error"] for r in mine),
            "seconds": round(sum(r["seconds"] for r in mine), 2),
        }
        for kind in CONTROLS:
            ctl = [r for r in rows if r["condition"] == condition and r["layout"] == kind]
            out["controls"].setdefault(kind, {})[condition] = {
                "questions": len(ctl), "answered": sum(r["answered"] for r in ctl),
                "matches_reference": sum(r["correct"] for r in ctl),
                "outcomes": sorted({r["outcome"] for r in ctl}),
            }
    return out
