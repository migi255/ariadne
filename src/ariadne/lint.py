"""Narrow, evidence-backed SPARQL lint for external query proposers; never executes or authorizes anything.

The query is parsed with rdflib's SPARQL parser and algebra, the same library admission uses.
Diagnostics are ``blocked`` (an explicit admission rule is violated), ``warning`` (recorded,
eligible evidence in the caller's scope shows a problem) or ``unknown`` (no evidence either way,
or a construct outside the analysed subset). Format: docs/SPARQL_LINT.md.
"""

from rdflib import URIRef, Variable
from rdflib.plugins.sparql.algebra import translateQuery
from rdflib.plugins.sparql.parser import parseQuery, parseUpdate
from rdflib.plugins.sparql.parserutils import CompValue

from .package import authorization, identity, in_scope, witnessed_paths

FORMAT, VERSION = "ariadne-lint", "1"
NOTICE = ("Lint is not execution authorization: every query must still pass the executing system's admission and "
          "access control. No warning is not evidence that a query is correct, complete or scientifically meaningful.")
_PLAIN = {"SelectQuery", "AskQuery", "Project", "Distinct", "Reduced", "Slice", "OrderBy", "Filter", "Join", "BGP",
          "Graph", "Extend", "ToMultiSet"}
_NAMES = {"LeftJoin": "OPTIONAL", "Union": "UNION", "Minus": "MINUS", "ServiceGraphPattern": "SERVICE",
          "Group": "aggregate", "AggregateJoin": "aggregate", "ConstructQuery": "CONSTRUCT", "DescribeQuery": "DESCRIBE"}


def _term(term):
    return "?" + term if isinstance(term, Variable) else str(term)


def _parse(query):
    """Triple patterns with their graph context, VALUES, filters and constructs outside the analysed subset."""
    found = {"triples": [], "graphs": [], "values": {}, "filters": [], "unsupported": set(), "service": False}
    def walk(node, graph, nested):
        if isinstance(node, list):
            for item in node:
                walk(item, graph, nested)
            return
        if not isinstance(node, CompValue):
            return
        name = node.name
        if name == "ToMultiSet" and getattr(node.p, "name", None) == "values":
            for row in node.p.res:
                for var, value in row.items():
                    found["values"].setdefault(var, set()).add(value)
            return
        if name == "ToMultiSet" or name not in _PLAIN | {"Builtin_EXISTS", "Builtin_NOTEXISTS"}:
            found["unsupported"].add(_NAMES.get(name, "subquery" if name == "ToMultiSet" else name))
            found["service"] |= name == "ServiceGraphPattern"
            nested = True
        if name == "Graph":
            graph = node.term
            found["graphs"].append(graph)
        if name == "Filter" and not nested:
            found["filters"].append(node.expr)
        if name in ("Builtin_EXISTS", "Builtin_NOTEXISTS"):  # Graph patterns inside expressions are checked too.
            found["unsupported"].add("EXISTS")
            walk(node.graph, graph, True)
            return
        if name in ("Filter", "Extend"):
            _exists(node.expr, lambda inner: walk(inner, graph, nested))
        for s, p, o in (node.triples if name == "BGP" else ()):
            if not isinstance(p, URIRef):
                found["unsupported"].add("property path")
            found["triples"].append({"s": s, "p": p, "o": o, "graph": graph, "nested": nested or not isinstance(p, URIRef)})
        for key, value in node.items():
            if key not in ("triples", "expr", "_vars", "PV", "res", "term") and name != "ServiceGraphPattern":
                walk(value, graph, nested)
    algebra = translateQuery(parseQuery(query))
    walk(algebra.algebra, None, False)
    return found, algebra.algebra.get("datasetClause") or ()


def _exists(expr, visit):
    """Visit every EXISTS / NOT EXISTS node within an expression."""
    if isinstance(expr, CompValue):
        if expr.name in ("Builtin_EXISTS", "Builtin_NOTEXISTS"):
            return visit(expr)
        for value in expr.values():
            _exists(value, visit)
    elif isinstance(expr, list):
        for item in expr:
            _exists(item, visit)


def _guards(filters):
    """(variable, prefix) pairs from STRSTARTS(STR(?v), "prefix"), and every variable any filter mentions."""
    pairs, mentioned = set(), set()
    def walk(node):
        if isinstance(node, Variable):
            mentioned.add(node)
        elif isinstance(node, CompValue):
            if node.name == "Builtin_STRSTARTS" and getattr(node.arg1, "name", None) == "Builtin_STR" \
                    and isinstance(node.arg1.arg, Variable) and not isinstance(node.arg2, (Variable, CompValue)):
                pairs.add((node.arg1.arg, str(node.arg2)))
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)
    for expr in filters:
        walk(expr)
    return pairs, mentioned


def _chains(hops, triples):
    """Every way the query's conjunctive patterns realize this hop sequence, as (pattern, end node) per hop."""
    def step(i, node, used):
        if i == len(hops):
            yield []
            return
        for index, t in enumerate(triples):
            start, end = (t["s"], t["o"]) if hops[i].direction == "out" else (t["o"], t["s"])
            if index not in used and t["p"] == URIRef(hops[i].predicate) and node in (None, start):
                for rest in step(i + 1, end, used | {index}):
                    yield [(t, end)] + rest
    yield from step(0, None, frozenset())


def lint(query, store, source):
    """Diagnostics for one query proposed against ``source``'s view and authorized scope; nothing is executed."""
    view, authorized, revision = authorization(source)
    diagnostics = []
    def add(level, code, message, **detail):
        diagnostics.append({"level": level, "code": code, "message": message, **detail})
    report = {"format": FORMAT, "version": VERSION, "notice": NOTICE, "diagnostics": diagnostics,
              "source": {"source": view.source, "view": view.view, "revision": revision,
                         "authorized_scope": authorized.model_dump(mode="json")}}
    try:
        parsed, datasets = _parse(query)
    except Exception:  # pyparsing and algebra errors share no base class.
        try:
            parseUpdate(query)
            add("blocked", "update-not-admitted", "SPARQL Update is never admitted; only read-only queries are.")
        except Exception:
            add("unknown", "not-parsed", "The query could not be parsed; nothing was analysed.")
        return _finish(report, complete=False, unsupported=())
    allowed = set(authorized.graphs) if authorized.mode == "named_set" else set()
    outside = "is not within the authorized scope; whether it exists is not disclosed."
    for clause in datasets:
        iri = clause["default"] if "default" in clause else clause["named"]  # CompValue.get returns the key when absent.
        add("blocked", "graph-outside-authorized-scope" if str(iri) not in allowed else "dataset-clause-not-admitted",
            f"Dataset clause graph {iri} " + (outside if str(iri) not in allowed else
                                               "is in scope, but raw dataset clauses are not admitted; scope comes from the authorized view."))
    if parsed["service"]:
        add("blocked", "service-not-admitted", "SERVICE federation is never admitted.")
    contexts = {}
    for graph in dict.fromkeys(parsed["graphs"]):
        if isinstance(graph, Variable):
            values = parsed["values"].get(graph)
            if not values or any(not isinstance(v, URIRef) for v in values):
                add("blocked", "unrestricted-graph-variable", f"GRAPH ?{graph} is not restricted by VALUES to enumerated graphs.",
                    graph="?" + graph)
                continue
            members = {str(v) for v in values}
        else:
            members = {str(graph)}
        for iri in sorted(members - allowed):
            add("blocked", "graph-outside-authorized-scope", f"Graph {iri} {outside}", graph=iri)
        contexts[graph] = members & allowed
    if authorized.mode == "named_set" and any(t["graph"] is None for t in parsed["triples"]):
        add("blocked", "unscoped-pattern", "Under an enumerated authorization every pattern must name its graphs "
            "(GRAPH with an IRI, or a variable restricted by VALUES).")
    if parsed["unsupported"]:
        add("unknown", "construct-not-analysed", "Constructs outside the analysed subset: " + ", ".join(sorted(parsed["unsupported"]))
            + ". Their effect is not judged, and patterns inside them are not matched against recorded routes.",
            constructs=sorted(parsed["unsupported"]))
    scoped = in_scope(store, view, authorized, identity(source))
    statuses = {}
    def status(finding, use="structural"):
        key = (finding.id, use)
        if key not in statuses:
            try:
                statuses[key] = store.finding_status(finding.id, source, use=use)
            except (KeyError, ValueError):
                statuses[key] = None
        return statuses[key]
    occurrences = [f for f in scoped.values() if f.kind == "occurrence" and status(f) and status(f).eligible]
    for t in parsed["triples"]:
        if not isinstance(t["p"], URIRef) or t["graph"] is None and authorized.mode == "named_set":
            continue  # Property paths are reported above; unscoped patterns here are blocked.
        predicate, pattern = str(t["p"]), {"subject": _term(t["s"]), "predicate": str(t["p"]), "object": _term(t["o"]),
                                           "graph": _term(t["graph"]) if t["graph"] is not None else None}
        graphs = contexts.get(t["graph"], set()) if t["graph"] is not None else None
        if graphs is not None and not graphs:
            continue  # Its graph reference is blocked.
        variants = sorted({f.predicate for f in occurrences if f.graphs and f.predicate != predicate
                           and f.predicate.casefold() == predicate.casefold()})
        complete = [f for f in occurrences if f.predicate == predicate and f.evidence == "exhaustive"
                    and graphs is not None and graphs <= set(f.scope.graphs)]
        if complete:
            finding = complete[-1]
            missing = sorted(graphs - set(finding.graphs))
            if not finding.graphs and variants:
                add("warning", "predicate-case-mismatch", f"Complete evidence shows {predicate} nowhere in its scope, "
                    f"while {', '.join(variants)} (differing only in case) is observed.", pattern=pattern,
                    evidence=[finding.id], scope=finding.scope.model_dump(mode="json"))
            elif missing and len(missing) == len(graphs):
                add("warning", "predicate-not-in-graph", f"Complete evidence shows no {predicate} in {', '.join(missing)}; "
                    f"within its scope it occurs only in: {', '.join(finding.graphs) or 'none'}.", pattern=pattern,
                    evidence=[finding.id], scope=finding.scope.model_dump(mode="json"))
            continue
        add("unknown", "no-occurrence-evidence", f"No current, complete occurrence evidence for {predicate} in these "
            "graphs; absence is not established." + (f" A predicate differing only in case is observed: {', '.join(variants)}."
                                                     if variants else ""), pattern=pattern)
    report["recognized_routes"] = _relationships(store, scoped, status, [t for t in parsed["triples"] if not t["nested"]],
                                                 parsed["filters"], add)
    return _finish(report, complete=not parsed["unsupported"], unsupported=sorted(parsed["unsupported"]))


def _relationships(store, scoped, status, triples, filters, add):
    """Warnings for recorded routes the query realizes: missing demonstrated guards, unsafe or stale routes, fan-out."""
    guards, mentioned = _guards(filters)
    latest, recognized = {}, []
    for finding in scoped.values():  # Only the latest search per requirement speaks for it.
        if finding.kind == "bridge" and not any(h.convert for h in finding.hops):  # Value-mapped routes are not matched.
            latest.setdefault((finding.from_scheme, finding.to_scheme, finding.scope), {}).setdefault(finding.run, []).append(finding)
    for runs in latest.values():
        for finding in list(runs.values())[-1]:
            for chain in _chains(finding.hops, triples):
                recognized.append(finding.id)
                where = {"route": finding.id, "patterns": [{"subject": _term(t["s"]), "predicate": str(t["p"]),
                                                             "object": _term(t["o"]), "graph": _term(t["graph"])} for t, _ in chain]}
                structural = status(finding)
                if structural is None or not structural.eligible:
                    add("warning", "relationship-evidence-ineligible", "The query follows a recorded route whose evidence "
                        "is no longer valid: " + "; ".join(structural.reasons if structural else ["unverifiable"]) + ".",
                        evidence=[finding.id], **where)
                    continue
                answer = status(finding, "answer")
                if answer is None or not answer.eligible:
                    add("warning", "relationship-not-answer-safe", "The query follows a recorded route that is structurally "
                        "valid but not safe as an answer: " + "; ".join(answer.reasons if answer else ["unverifiable"]) + ".",
                        evidence=[finding.id, *finding.alternatives], **where)
                missing = []  # Near-miss runs drop every guard together, so only the whole set is shown to matter.
                for after, prefix in finding.guards:
                    node = chain[after - 1][1]
                    held = (isinstance(node, URIRef) and str(node).startswith(prefix)) or any(
                        var == node and value.startswith(prefix) for var, value in guards)
                    if not held and isinstance(node, Variable) and node in mentioned:
                        add("unknown", "guard-unrecognized", f"{_term(node)} is filtered in a form lint does not recognize; "
                            f"whether it enforces the demonstrated prefix {prefix} is not judged.", evidence=[finding.id], **where)
                        held = None
                    if held is False:
                        missing.append(f"{_term(node)} to {prefix}")
                if missing and len(missing) == len(finding.guards):
                    add("warning", "bridge-guard-missing", f"Without restricting {', '.join(missing)}, recorded near-miss runs "
                        "reached additional targets for tested anchors.", evidence=[finding.id, *finding.near_miss], **where)
                elif missing:
                    add("unknown", "bridge-guard-partial", f"The query omits part of the route's guard set ({', '.join(missing)}). "
                        "Near-miss runs dropped all guards together, so whether these alone matter is not established.",
                        evidence=[finding.id, *finding.near_miss], **where)
                targets = [len(t) for t in store._route_targets(finding).values() if t]
                if any(n > 1 for n in targets):
                    add("warning", "fan-out-observed", f"On {sum(n > 1 for n in targets)} of {len(targets)} supporting tested "
                        f"anchors this route reached more than one target (up to {max(targets)}); expect multiple rows per input.",
                        evidence=[finding.id], **where)
                witnessed = [{g for path in witnessed_paths(store, finding) for g in path["graphs"][i]}
                             for i in range(len(finding.hops))]
                for i, (t, _) in enumerate(chain):
                    pinned = {str(t["graph"])} if isinstance(t["graph"], URIRef) else None
                    if pinned and not pinned & witnessed[i]:
                        add("unknown", "hop-graph-unwitnessed", f"No tested anchor's join was witnessed with hop {i + 1} in "
                            f"{t['graph']} (witnessed in: {', '.join(sorted(witnessed[i])) or 'none'}); absence is not established.",
                            evidence=[finding.id], **where)
    return sorted(set(recognized))


def _finish(report, *, complete, unsupported):
    report.setdefault("recognized_routes", [])
    order = {"blocked": 0, "warning": 1, "unknown": 2}
    report["diagnostics"].sort(key=lambda d: (order[d["level"]], d["code"], d["message"]))
    levels = {d["level"] for d in report["diagnostics"]}
    report["status"] = ("blocked" if "blocked" in levels else "warning" if "warning" in levels
                        else "no_evidence_based_issues" if complete else "not_fully_analysed")
    report["analysis"] = {"complete": complete, "unsupported": list(unsupported)}
    return report
