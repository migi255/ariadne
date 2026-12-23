"""Explicit local structural inspection; no model, crawling or semantic promotion."""

from uuid import uuid4

import re

from .ir import (CoverageIntent, ExpansionIntent, GraphOccurrenceIntent, GraphScope, Hop, InventoryIntent, IRI_PATTERN, NeighborhoodIntent,
                 Requirement, SampleIntent, ValueMap)
from .sparql import GroundedPlan, RDFTerm, RelationBinding, RowBoundExceeded, path_plan

SELECTOR = "bridge-selector-v1"
RDF_TYPE = "http://www.w3.org/1999/02/22-rdf-syntax-ns#type"


def inspect_neighborhood(source, store, intent: NeighborhoodIntent, *, max_rows=32, max_bytes=16384):
    """Reuse an exact valid sample, or issue one admitted probe of a copied local view.

    Each direction is a separate request. An incomplete sample is reusable only as
    that sample, never as evidence of absence. No domain profile is required.
    """
    intent = NeighborhoodIntent.model_validate_json(intent.model_dump_json())
    if type(max_rows) is not int or type(max_bytes) is not int:
        raise ValueError("Inspection limits must be integers")
    if max_rows > source.max_rows or max_bytes > source.max_bytes:
        raise ValueError("Inspection limits must tighten source bounds")
    source._admit_inspection(intent, max_rows, max_bytes)
    cached = store.eligible_neighborhood(intent, source.revision, max_rows, max_bytes)
    if cached:
        observation, answer = cached
        return {"observation": observation, "answer": answer, "reused": True, "probes": 0}
    plan = GroundedPlan(intent=intent, relations=(), entities=(), basis="Explicit local structural inspection")
    request = source.prepare(plan, max_rows=max_rows, max_bytes=max_bytes)
    answer = source.execute(request, store)
    observation = store._observe_neighborhood(request.id)
    return {"observation": observation, "answer": answer, "reused": False, "probes": 1}


def observe_graph_occurrence(source, store, predicate, scope: GraphScope, *, max_rows=64, max_bytes=16384):
    """Reuse an eligible occurrence Finding for this exact scope, or issue one admitted probe.

    The probe reads only the enumerated scope, which must lie in the authorized view.
    Its result becomes an exhaustive-within-scope Finding linked to the receipt and
    observation. An empty result is an observation for that scope, not absence elsewhere.
    """
    scope = GraphScope.model_validate_json(scope.model_dump_json())
    cached = store.eligible_occurrence(source, predicate, scope)
    if cached:
        finding, answer = cached
        return {"observation": store.observation(finding.observation), "finding": finding, "answer": answer,
                "reused": True, "probes": 0}
    plan = GroundedPlan(intent=GraphOccurrenceIntent(view=source.view, predicate=predicate), relations=(),
                        entities=(), basis="Explicit local graph-occurrence probe", graph_scope=scope)
    request = source.prepare(plan, max_rows=max_rows, max_bytes=max_bytes)
    answer = source.execute(request, store)
    observation = store._observe_graph_occurrence(request.id)
    finding = store._record_findings(request.id, observation=observation.id)[0]
    return {"observation": observation, "finding": finding, "answer": answer, "reused": False, "probes": 1}


def scope_binding(binding: RelationBinding, source, store, scope: GraphScope):
    """Attach per-pattern graph sets from eligible exhaustive occurrence Findings; never widen scope.

    Each pattern's set is the observed occurrence within ``scope``, itself within the
    authorized view. An unobserved predicate yields a graph_occurrence requirement and
    no binding (section 0 invariant 4). A predicate observed in no scope graph makes the
    binding unrealizable in this scope; that is reported, not retried more broadly.
    """
    requirements, unrealizable, sets = [], [], []
    for _, predicate, _ in binding.triples:
        cached = store.eligible_occurrence(source, predicate, scope)
        if cached is None:
            requirement = Requirement(kind="graph_occurrence", target=predicate)
            if requirement not in requirements:
                requirements.append(requirement)
        elif not cached[1].graphs:
            unrealizable.append(predicate)
        else:
            sets.append(cached[1].graphs)
    if requirements or unrealizable:
        return {"binding": None, "requirements": tuple(requirements), "unrealizable": tuple(unrealizable)}
    return {"binding": RelationBinding(signature=binding.signature, triples=binding.triples, graphs=tuple(sets)),
            "requirements": (), "unrealizable": ()}


def profile_graph(source, store, graph, *, sample_rows=200, classes=8, instances=4, max_rows=64, max_probes=17,
                  walk_hops=0, walk_nodes=4, inventory=(), inventory_rows=None):
    """Bounded profile of one authorized graph: what it contains, never what it lacks.

    Reuses an eligible profile of this graph. Otherwise one unordered triple sample; if it read the whole graph
    the profile is exhaustive. If not, the classes it observed are sampled (``instances`` each, most observed
    first, at most ``classes``) and each class's instances are expanded, all within ``max_probes``. Every probe
    streams under a row bound with no DISTINCT, ordering or counting over the graph; an expansion orders only
    the edges of its few nodes. Unsampled classes and truncated probes are recorded as limits, and so is a class
    sample or expansion that fails (timed out, refused, or an answer with a term that cannot be stored safely): its
    failed receipt is kept, it is never retried, and profiling continues with the next class.

    A sorted store streams its prefix as one run of similar subjects, so a bounded structural walk can follow:
    up to ``walk_hops`` expansions of at most ``walk_nodes`` nodes each, incoming and outgoing, choosing one node
    per observed namespace not yet expanded (those reached by not-yet-expanded predicates first) and never class
    IRIs, which are likely hubs. It stops when nothing new is left, the budget is spent, or a step fails; what
    earlier probes observed is still recorded. Nothing assumes a hop reaches anything in particular.

    ``inventory`` (off by default) names exhaustive inventories to add, from ``("predicates", "classes")``: one
    grouped aggregate each over the whole graph, bounded by ``inventory_rows`` (default: the source's row bound) and
    counted in ``max_probes``. Its cost depends on the engine. A probe that fails (refused, timed out, malformed) is
    kept as a failed receipt and the inventory reported incomplete; it is never retried.
    """
    scope = GraphScope(mode="named_set", graphs=(graph,))
    if not scope.within(source.authorized_scope):
        raise ValueError("Query scope exceeds the authorized view")
    inventory = tuple(dict.fromkeys(inventory))
    if not set(inventory) <= {"predicates", "classes"}:
        raise ValueError("Inventories are of predicates or classes")
    for finding in reversed(store.findings()):
        if (finding.kind == "profile" and finding.graph == graph and finding.view == source.view
                and set(inventory) <= {of for of, _ in finding.inventory_status}
                and store.finding_status(finding.id, source).eligible):
            return {"finding": finding, "reused": True, "probes": 0}
    receipts, expanded, types, seen, local = [], set(), set(), {}, set()  # seen: IRI -> predicates that reached it
    failures, probe_failures, populated = [], [], None  # populated: classes by inventory count, if one answered
    spent = lambda: len(receipts) + len(failures) + len(probe_failures)

    def observe(s, p, o):
        if p.value == RDF_TYPE and o.type == "uri":
            types.add(o.value)
        if s.type == "uri":
            local.add(_namespace(s.value))  # Namespaces seen as subjects: the graph's own entities.
        for node, other in ((s, o), (o, s)):
            if node.type == "uri" and other.type == "uri":
                seen.setdefault(node.value, set()).add(p.value)

    def probe(intent, rows, *, tolerate=False):
        """The validated answer; with ``tolerate``, None for a failed probe, whose failed receipt is kept as a limit."""
        plan = GroundedPlan(intent=intent, relations=(), entities=(), basis="Bounded graph profiling", graph_scope=scope)
        request = source.prepare(plan, max_rows=rows)
        try:
            answer = source.execute(request, store)
        except ValueError:  # Includes a time limit, a partial answer or a term that cannot be stored safely.
            if not tolerate:
                raise
            try:  # A failed receipt is evidence of the failure; without one, nothing was sent.
                store.inspect(request.id)
                probe_failures.append(request.id)
            except KeyError:
                pass
            return None
        receipts.append(request.id)
        return answer

    def walk(nodes):
        """Expand these nodes in both directions; False when the step fails (its failed receipt is kept)."""
        answer = probe(ExpansionIntent(view=source.view, nodes=tuple(sorted(nodes))), max_rows, tolerate=True)
        if answer is None:  # The walk stops here.
            return False
        expanded.update(nodes)
        for edge in answer.edges:
            node, other = RDFTerm(type="uri", value=edge.node), edge.neighbor
            observe(*((node, RDFTerm(type="uri", value=edge.predicate), other) if edge.direction == "out"
                      else (other, RDFTerm(type="uri", value=edge.predicate), node)))
        return True

    for of in inventory:  # First, so a tight budget still spends on the exhaustive evidence that was asked for.
        plan = GroundedPlan(intent=InventoryIntent(view=source.view, of=of), relations=(), entities=(),
                            basis="Bounded graph profiling: exhaustive inventory", graph_scope=scope)
        request = source.prepare(plan, max_rows=inventory_rows or source.max_rows)
        try:
            answer = source.execute(request, store)
            receipts.append(request.id)
            if of == "classes":
                populated = [k for k, _ in sorted(answer.items, key=lambda item: (-item[1], item[0]))]
        except ValueError:
            try:  # A failed receipt is evidence of the failure; without one, nothing was sent.
                store.inspect(request.id)
                failures.append(request.id)
            except KeyError:
                pass
    first = probe(SampleIntent(view=source.view), sample_rows)
    for s, p, o in first.triples:
        observe(s, p, o)
    if first.incomplete:
        observed = {}
        for _, p, o in first.triples:
            if p.value == RDF_TYPE and o.type == "uri":
                observed[o.value] = observed.get(o.value, 0) + 1
        seeds = populated if populated is not None else sorted(observed, key=lambda c: (-observed[c], c))
        for cls in seeds[:classes]:
            if spent() + 2 > max_probes:
                break
            sample = probe(SampleIntent(view=source.view, predicate=RDF_TYPE, object=cls), instances, tolerate=True)
            if sample is None:  # Recorded as a limit; the other classes are still sampled.
                continue
            nodes = sorted({s.value for s, _, _ in sample.triples if s.type == "uri"})
            if nodes:
                walk(nodes)
        for _ in range(walk_hops):
            used = {p for preds in (seen[n] for n in expanded if n in seen) for p in preds}
            fresh = {}
            for node in sorted(seen):  # One representative per unexpanded namespace; never a class IRI.
                if node in expanded or node in types or any(_namespace(node) == _namespace(e) for e in expanded):
                    continue
                fresh.setdefault(_namespace(node), node)
            # Local entities first, then those reached by novel predicates; object-only namespaces (usually
            # external references or vocabularies, often high-degree hubs) come last.
            ranked = sorted(fresh.values(), key=lambda n: (_namespace(n) not in local, not (seen[n] - used), n))[:walk_nodes]
            if not ranked or spent() + 1 > max_probes or not walk(ranked):
                break
    return {"finding": store._record_profile(source.view, graph, receipts, failures, probe_failures), "reused": False,
            "probes": spent()}


def compare_paths(source, store, path_a, path_b, *, anchors=(), examples=None, population=None, prefix_a=None, prefix_b=None):
    """Exhaustive pair counts for two operator-supplied paths, plus up to ``examples`` unmatched pairs (one Finding).

    The population is every (start, end) pair either path connects within the hops' graphs, or only those whose start
    is one of ``anchors``. With ``population`` (graph, "class" or "subject_of", IRI), the counts are of that population's
    start nodes instead, by whether each path reaches anything (``prefix_a`` / ``prefix_b`` restrict end namespaces). The
    counts probe must succeed; the unmatched-pair probe (default bound: the source's row
    bound) may fail, which is kept as a failed receipt and recorded as a limit. Nothing infers that the paths mean the
    same thing, and no path is chosen here.
    """
    path_a, path_b, anchors = tuple(path_a), tuple(path_b), tuple(sorted(set(anchors)))
    population = tuple(population) if population else None
    graphs = {g for hop in path_a + path_b for g in hop.graphs} | ({population[0]} if population else set())
    scope = GraphScope(mode="named_set", graphs=tuple(sorted(graphs)))
    if not scope.within(source.authorized_scope):
        raise ValueError("Query scope exceeds the authorized view")
    receipts, failures = [], []
    for mode, rows in (("presence" if population else "counts", None), ("unmatched", examples)):
        if mode == "unmatched" and examples == 0:  # Counts only; the Finding records that no pairs were listed.
            continue
        intent = CoverageIntent(view=source.view, path_a=path_a, path_b=path_b, anchors=anchors, mode=mode,
                                population=population, prefix_a=prefix_a, prefix_b=prefix_b)
        plan = GroundedPlan(intent=intent,
                            relations=(), entities=(), basis="Bounded path-coverage comparison", graph_scope=scope)
        request = source.prepare(plan, max_rows=rows)
        try:
            source.execute(request, store)
            receipts.append(request.id)
        except ValueError:
            if mode == "counts":
                raise
            try:  # A failed receipt is evidence of the failure; without one, nothing was sent.
                store.inspect(request.id)
                failures.append(request.id)
            except KeyError:
                pass
    return store._record_coverage(source.view, receipts, failures)


def _namespace(iri):
    return iri[:max(iri.rfind("/"), iri.rfind("#"), iri.rfind(":")) + 1]


def _literal(key):
    """Search nodes are IRIs or plain literals; a literal's key is its lexical form in double quotes."""
    return key.startswith('"')


def discover_bridge(source, store, scope: GraphScope, anchors, from_scheme, to_scheme, *,
                    max_depth=3, max_probes=32, frontier=16, max_rows=64, max_routes=32, value_maps=()):
    """Bounded, gap-driven discovery of paths from one identifier scheme to another.

    Candidates come only from probe results. Expansions of the anchors' neighbourhoods
    propose every shortest route that reaches the target scheme; join-witness probes test
    each route on every supplied anchor; near-miss probes test whether an
    intermediate-namespace guard changes the result. A route becomes a Finding only when at
    least two anchors support it; anything less stays a logged hypothesis.

    The search does not stop at the first qualifying route. It continues, within the same
    budgets, until every route no longer than the shortest qualifying one has been tested
    from every anchor. Structural validity (each recorded route's witnesses) is kept apart
    from answer suitability: the search is ``complete`` only within its recorded depth and
    limits, and never when a budget, truncation or an unfollowed blank node cut it short.
    Outcomes: ``reused``, ``found``, ``ambiguous`` (qualifying routes disagree on a tested
    anchor), ``incomplete`` (routes found, search cut short), ``not_found`` (nothing within a
    complete search), ``inconclusive`` (nothing qualified; truncation or blank nodes cut the
    search short) or ``budget_exhausted`` (nothing qualified before the budget ran out).

    A join witness with more rows than its bound is an unbounded fan-out, typical of a route through a
    high-degree hub such as a shared species: that route is rejected, never support, and the search goes on.

    A cut-off counts against completeness only where it could hide a route within the final depth: a
    truncated expansion at depth d may hide targets at depth d + 1; an unfollowed blank node, or a frontier
    node dropped at depth d + 1, can only lead to routes of length d + 2 or more.

    ``value_maps`` are operator-configured identifier schemes whose IRIs correspond to literals of their
    local part. They are never inferred from data. A literal neighbour matching a scheme's local pattern
    proposes the scheme IRI, and an IRI matching a scheme proposes its plain literal; either is only a
    candidate node, never a target. A converted value supports a route only where the next hop joins on it
    in a real triple, so a route never ends on one. Mapped values that did or did not show records in the
    scope when expanded are reported as positive and negative evidence for each rule.
    """
    anchors = tuple(sorted(set(anchors)))
    if not anchors or not all(from_scheme.matches(a) for a in anchors) or not 1 <= max_depth <= 4:
        raise ValueError("Anchors must match the source scheme; depth is bounded to 1-4 hops")
    maps = {scheme.name: scheme for scheme in value_maps}
    if len(maps) != len(value_maps):
        raise ValueError("Value map scheme names must be unique")
    scope = GraphScope.model_validate_json(scope.model_dump_json())
    if not scope.within(source.authorized_scope):
        raise ValueError("Query scope exceeds the authorized view")
    requirement = Requirement(kind="bridge", target=f"{from_scheme.name}->{to_scheme.name}")
    known = store.bridge_run(source, from_scheme, to_scheme, scope)
    if known:  # Reused only when that earlier search was complete within its bounds.
        return {"outcome": "reused", "findings": known, "hypotheses": (), "requirement": None, "probes": 0, "run": None}

    run, probes, view = uuid4().hex, 0, source.view
    level = {a: (0, (a,)) for a in anchors}               # anchor -> (expansions done, frontier nodes)
    depth_of = {a: {a: 0} for a in anchors}                # node -> shortest distance from the anchor
    parents = {a: {} for a in anchors}                     # node -> every same-depth (previous, predicate, direction)
    namespaces = {a: {} for a in anchors}                  # (node, predicate, direction) -> neighbour namespaces
    patterns, runs, rejected, notes = {}, {}, set(), []    # notes: (shortest route length it could hide, text)
    mapped, expanded, recorded = {}, set(), set()          # converted node -> rule; expanded and edge-bearing nodes
    fanned = set()                                         # routes whose join witness overflowed its row bound

    def reach(a, node, link, depth):
        """Record a shortest-route link to ``node``; False if it is already reached by a shorter route."""
        if depth_of[a].get(node, depth) < depth:
            return False
        depth_of[a][node] = depth
        if link not in parents[a].setdefault(node, []):
            parents[a][node].append(link)
        return True

    def conversions(a, node, depth):
        """Candidate nodes from the configured value maps; a converted node is never converted back."""
        found = []
        if any(previous for previous in parents[a].get(node, ()) if previous[1] is None):
            return found
        for name, scheme in sorted(maps.items()):
            if (_literal(node) and re.fullmatch(scheme.local, node[1:-1]) and scheme.matches(scheme.prefix + node[1:-1])
                    and re.fullmatch(IRI_PATTERN, scheme.prefix + node[1:-1])):
                other, to = scheme.prefix + node[1:-1], "iri"
            elif not _literal(node) and scheme.matches(node):
                other, to = '"' + node[len(scheme.prefix):] + '"', "literal"
            else:
                continue
            if reach(a, other, (node, None, f"{to}:{name}"), depth):
                mapped[other] = name
                found.append(other)
        return found

    for a in anchors:  # An anchor in a mapped scheme may continue as its literal.
        level[a] = (0, tuple(sorted({a, *conversions(a, a, 0)})))

    def routes(a, node):
        """Every shortest route from the anchor to this node, capped."""
        if node == a:
            return [[]]
        found = []
        for previous, predicate, direction in parents[a][node]:  # predicate None: a value-map conversion.
            found += [steps + [(previous, predicate, direction, node)] for steps in routes(a, previous)]
            if len(found) > max_routes:
                notes.append((0, f"More than {max_routes} shortest routes reach {node}; some were not proposed."))
                return found[:max_routes]
        return found

    def expand(a):
        nonlocal probes
        depth, nodes = level[a]
        literals = tuple(sorted(n[1:-1] for n in nodes if _literal(n)))
        intent = ExpansionIntent(view=view, nodes=tuple(n for n in nodes if not _literal(n)), literals=literals or None)
        plan = GroundedPlan(intent=intent, relations=(), entities=(), basis="Bounded structural expansion", graph_scope=scope)
        answer = source.execute(source.prepare(plan, max_rows=max_rows), store)
        probes += 1
        expanded.update(nodes)
        key = lambda edge: '"' + edge.node + '"' if edge.node_kind == "literal" else edge.node
        for edge in answer.edges:
            recorded.add(key(edge))
            if edge.neighbor.type == "uri":
                namespaces[a].setdefault((key(edge), edge.predicate, edge.direction), set()).add(_namespace(edge.neighbor.value))
            elif edge.neighbor.type == "bnode":
                notes.append((depth + 2, f"Blank-node neighbours of {key(edge)} were not followed."))
        following, targets = set(), set()
        for edge in answer.edges:
            node = edge.neighbor.value if edge.neighbor.type == "uri" else '"' + edge.neighbor.value + '"'
            if (edge.neighbor.type == "bnode" or edge.neighbor.type == "literal" and not maps
                    or not reach(a, node, (key(edge), edge.predicate, edge.direction), depth + 1)):
                continue  # Blank nodes, unmapped literals and nodes already reached by a shorter route.
            candidates = conversions(a, node, depth + 1)
            if edge.neighbor.type == "uri" and to_scheme.matches(node):
                targets.add(node)
            elif edge.neighbor.type == "uri" and depth + 1 < max_depth:
                following.add(node)
            if depth + 1 < max_depth:  # Converted values are followed, never targets.
                following.update(candidates)
        for node in sorted(targets):
            for steps in routes(a, node):
                hops, pending = [], None
                for _, p, d, _ in steps:  # A conversion applies to the start of the next real hop.
                    if p is None:
                        pending = tuple(d.split(":", 1))
                    else:
                        hops.append((p, d, pending))
                        pending = None
                real = [step for step in steps if step[1] is not None]
                guards = tuple((i, _namespace(target)) for i, (start, p, d, target) in enumerate(real[:-1], start=1)
                               if len(namespaces[a].get((start, p, d), ())) > 1  # Only where the step is polymorphic,
                               and not _literal(target) and hops[i][2] is None)  # and no value map constrains the node.
                patterns.setdefault((tuple(hops), guards), a)
        if answer.incomplete:
            notes.append((depth + 1, f"Expansion of {a} at depth {depth} was truncated; unexplored edges remain."))
        if len(following) > frontier:
            notes.append((depth + 2, f"Expansion of {a} at depth {depth} was truncated; unexplored edges remain."))
        level[a] = (depth + 1, tuple(sorted(following))[:frontier])
        return {"edges": len(answer.edges), "incomplete": answer.incomplete, "patterns": len(patterns)}

    def hops_for(key):
        nonlocal probes
        hops, dependencies = [], []
        for predicate, direction, conversion in key[0]:
            result = observe_graph_occurrence(source, store, predicate, scope)
            probes += result["probes"]
            dependencies.append(result["finding"].id)
            convert = ValueMap(scheme=maps[conversion[1]], to=conversion[0]) if conversion else None
            hops.append(Hop(predicate=predicate, direction=direction, graphs=result["finding"].graphs, convert=convert))
        return tuple(hops), tuple(dict.fromkeys(dependencies))

    def ran(key, a, guarded=True):
        """Runs are keyed by the plan actually executed, so identical plans are never re-run."""
        return key[0], key[1] if guarded else (), a

    def test(key, a, guarded):
        nonlocal probes
        hops, _ = hops_for(key)
        plan = path_plan(view, hops, key[1] if guarded else (), a, to_scheme, scope)
        request = source.prepare(plan)
        probes += 1
        try:
            answer = source.execute(request, store)
        except RowBoundExceeded:  # The failed receipt is retained; the route is rejected as hub-like fan-out.
            fanned.add(key)
            notes.append((len(key[0]), f"Route {[h[:2] for h in key[0]]} fanned out beyond {request.max_rows} rows for "
                                       f"{a}; rejected as unbounded fan-out (hub-like)."))
            return {"targets": None, "fan_out": True}
        runs[ran(key, a, guarded)] = (answer.evidence.key, {v[0].key for v in answer.values})
        return {"targets": len(answer.values)}

    def support(key, guarded=True):
        return sum(bool(runs[ran(key, a, guarded)][1]) for a in anchors if ran(key, a, guarded) in runs)

    def tested(key, guarded=True):
        return all(ran(key, a, guarded) in runs for a in anchors)

    def mattered(key):
        return bool(key[1]) and any(runs[ran(key, a, False)][1] > runs[ran(key, a)][1] for a in anchors)

    def qualifies(key):
        return tested(key) and support(key) >= 2 and (not key[1] or tested(key, False))

    def missing(key):
        return sum(store.eligible_occurrence(source, p, scope) is None for p in {p for p, _, _ in key[0]})

    def log(step, chosen, outcome, candidates=(), admissible=()):
        store._log({"id": uuid4().hex, "run": run, "step": step, "requirement": requirement.model_dump(),
                    "selector": SELECTOR, "propensity": 1.0,
                    "candidates": [{"action": c[0], "pattern": repr(c[1]), "anchor": c[2], "priority": c[3],
                                    "cost": c[4], "admissible": c in admissible} for c in candidates],
                    "chosen": chosen, "outcome": outcome})

    bound, step, exhausted = max_depth, 0, False  # bound: length of the shortest qualifying route so far.
    while True:
        rejected.update(k for k in patterns if k in fanned or tested(k) and support(k) < 2)
        bound = min([bound] + [len(k[0]) for k in patterns if k not in rejected and qualifies(k)])
        candidates = []
        for key in sorted(patterns, key=repr):
            if key in rejected or len(key[0]) > bound:
                continue
            cost = 1 + missing(key)
            candidates += [("test", key, a, 1.0 / cost, cost) for a in anchors if ran(key, a) not in runs]
            if key[1] and tested(key) and support(key) >= 2:
                candidates += [("near_miss", key, a, 0.5, 1) for a in anchors if ran(key, a, False) not in runs]
        # Later anchors are expanded after earlier ones, but every anchor is expanded to the
        # bound: a route visible only from another anchor would otherwise be missed.
        candidates += [("expand", None, a, 0.4 / ((1 + level[a][0]) * (1 + rank)), 1)
                       for rank, a in enumerate(anchors) if level[a][1] and level[a][0] < bound]
        admissible = [c for c in candidates if probes + c[4] <= max_probes]
        if not admissible:
            exhausted = bool(candidates)
            break
        chosen = min(admissible, key=lambda c: (-c[3], ("test", "near_miss", "expand").index(c[0]), repr(c[1]), c[2]))
        kind, key, anchor = chosen[:3]
        before = probes
        result = expand(anchor) if kind == "expand" else test(key, anchor, kind == "test")
        step += 1
        log(step, {"action": kind, "pattern": repr(key), "anchor": anchor},
            result | {"probes": probes - before}, candidates, admissible)

    qualifying = [k for k in sorted(patterns, key=repr) if k not in rejected and len(k[0]) <= bound and qualifies(k)]
    # Variants of one hop sequence are one family. Its concrete routes are the namespace-guarded
    # variants; a broader variant returns their union. Once some guard is shown to matter, a
    # broader variant adds only targets of routes that did not qualify on their own, so it is
    # that guard's near-miss, not a competing route. Distinct guarded variants that both
    # qualify remain genuine alternatives.
    refined = {k[0] for k in qualifying if mattered(k)}
    qualifying = [k for k in qualifying if mattered(k) or k[0] not in refined]
    reasons = tuple(dict.fromkeys([text for length, text in notes if length <= bound]
                                  + (["Probe budget exhausted before the search finished."] if exhausted else [])))
    search = {"complete": not reasons, "depth": bound, "notes": reasons}
    specs = []
    for key in qualifying:
        hops, dependencies = hops_for(key)
        # A guard is kept only if dropping it changed some anchor's result; otherwise the
        # unguarded runs are the evidence and no guard is claimed.
        guarded = mattered(key)
        specs.append({"hops": hops, "guards": key[1] if guarded else (), "dependencies": dependencies,
                      "receipts": [runs[ran(key, a, not key[1] or guarded)][0] for a in anchors],
                      "near_miss": [runs[ran(key, a, False)][0] for a in anchors] if guarded else [],
                      "targets": [runs[ran(key, a, not key[1] or guarded)][1] for a in anchors]})
    # Unguarded variants left after refinement can duplicate one another; keep each plan once.
    specs = [spec for i, spec in enumerate(specs) if (spec["hops"], spec["guards"]) not in
             [(o["hops"], o["guards"]) for o in specs[:i]]]
    differ = any(s["targets"] != specs[0]["targets"] for s in specs[1:])
    findings = store._record_bridges(view, from_scheme, to_scheme, scope, specs, search, run) if specs else ()
    outcome = ("ambiguous" if differ else "incomplete" if specs and reasons else "found" if specs
               else "budget_exhausted" if exhausted else "inconclusive" if reasons else "not_found")
    # Per rule: converted values whose expansion showed records in the scope, and those whose expansion showed none.
    evidence = {name: {"with_records": sorted(n for n, r in mapped.items() if r == name and n in recorded),
                       "without_records": sorted(n for n, r in mapped.items() if r == name and n in expanded - recorded),
                       "not_expanded": sorted(n for n, r in mapped.items() if r == name and n not in expanded)}
                for name in sorted(maps)}
    log(step + 1, {"action": "finish", "pattern": None, "anchor": None},
        {"probes": 0, "search": search, "findings": [f.id for f in findings], "outcome": outcome}
        | ({"value_maps": evidence} if maps else {}))
    hypotheses = tuple({"hops": tuple(h[:2] if h[2] is None else h for h in key[0]), "guards": key[1],
                        "status": "rejected: unbounded fan-out" if key in fanned else "rejected" if key in rejected
                        else "beyond searched depth" if len(key[0]) > bound
                        else "untested or incomplete",
                        "support": f"{support(key)} of {sum(ran(key, a) in runs for a in anchors)} tested anchors"}
                       for key in sorted(patterns, key=repr) if key not in qualifying)
    return {"outcome": outcome, "findings": findings, "hypotheses": hypotheses, "search": search,
            "requirement": None if outcome == "found" else requirement, "probes": probes, "run": run,
            "notes": reasons} | ({"value_maps": evidence} if maps else {})
