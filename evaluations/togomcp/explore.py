"""Run Ariadne's bounded bridge discovery against the configured mirror (evaluation tooling, not Ariadne's core).

Targets, anchors, scopes, value maps and budgets come only from a frozen JSON plan; nothing is chosen here.
Every query is compiled and admitted by Ariadne and retained as a receipt in the knowledge store. The run
stops at the first failed query.

    explore.py PROFILE.toml PLAN.json STORE.sqlite SUMMARY.json [PACKAGE.json]

With PACKAGE.json, the knowledge package is built with remote rechecks through the same source, so its
freshness indicators are the ones measured for this run and no second set of COUNTs is issued.

PLAN: {"targets": [{"name", "scope": [graph IRIs], "anchors": [IRIs], "from_scheme": {...}, "to_scheme": {...},
       "value_maps": [{...}], "max_depth", "max_probes", "max_rows"}],
       "profiles": [{"graph", "sample_rows", "classes", "instances", "max_rows", "max_probes",
                     optional "inventory": ["predicates", "classes"], "inventory_rows"}],
       "coverage": [{"name", "path_a": [hops], "path_b": [hops], optional "anchors", "examples", "population",
                     "prefix_a", "prefix_b"}],
       "xref_coverage": {"predicates": [IRIs], "namespaces": k, "sample_rows": n, "examples": m}}; schemes as
       ariadne.ir.IdentifierScheme. Every HTTP request (indicator counts included) is listed in the summary's metrics.
"""

import json
import sys
import time

from ariadne.deployment import load_config, make_source
from ariadne.evidence import EvidenceStore, describe
from ariadne.exploration import compare_paths, discover_bridge, profile_graph
from ariadne.ir import GraphScope, Hop, IdentifierScheme
from ariadne.package import dumps, knowledge_package


def xref_coverage(source, store, spec):
    """Question-independent cross-reference coverage, bounded by the plan: for every authorized graph whose exhaustive
    predicate inventory holds a listed cross-reference predicate, one engine-order sample of that predicate's triples
    names its most frequent object namespaces (at most ``namespaces``); for each, one presence comparison counts the
    predicate's subjects that have it into that namespace against those that have it at all. Nothing is chosen by hand."""
    from collections import Counter
    from ariadne.evidence import _namespace
    from ariadne.ir import SampleIntent
    from ariadne.sparql import GroundedPlan
    done = []
    for f in store.findings():
        inventory = dict(getattr(f, "inventory_predicates", None) or ())
        if f.kind != "profile" or f.graph not in source.authorized_scope.graphs or dict(f.inventory_status).get("predicates") not in ("reconciled", "complete"):
            continue
        for predicate in spec["predicates"]:
            if predicate not in inventory:
                continue
            scope = GraphScope(mode="named_set", graphs=(f.graph,))
            request = source.prepare(GroundedPlan(intent=SampleIntent(view=source.view, predicate=predicate), relations=(), entities=(),
                                                  basis="Cross-reference namespace sample", graph_scope=scope), max_rows=spec["sample_rows"])
            answer = source.execute(request, store)
            counts = Counter(_namespace(o.value) for _, _, o in answer.triples if o.type == "uri")
            hop = Hop(predicate=predicate, direction="out", graphs=(f.graph,))
            for namespace, _ in counts.most_common(spec["namespaces"]):
                finding = compare_paths(source, store, [hop], [hop], population=(f.graph, "subject_of", predicate),
                                        prefix_a=namespace, examples=spec["examples"])
                done.append({"graph": f.graph, "predicate": predicate, "namespace": namespace, "finding": finding.id,
                             "counts": [finding.both, finding.only_a, finding.only_b, finding.neither], "limits": list(finding.limits)})
    return done


def run(profile, plan, store_path, package_path=None):
    source = make_source(load_config(profile))  # One COUNT per configured graph, at construction.
    if source.authorized_scope.mode != "named_set":
        raise ValueError("the profile configures no source.graphs")
    store, summary = EvidenceStore(store_path), {"source": source.revision, "indicators": source.freshness_indicators,
                                                 "targets": []}
    try:
        for target in plan.get("profiles", ()):
            started, before = time.monotonic(), source.query_count
            entry = {"profile": target["graph"]}
            summary.setdefault("profiles", []).append(entry)
            try:
                result = profile_graph(source, store, target["graph"], sample_rows=target["sample_rows"],
                                       classes=target["classes"], instances=target["instances"],
                                       max_rows=target["max_rows"], max_probes=target["max_probes"],
                                       walk_hops=target.get("walk_hops", 0), walk_nodes=target.get("walk_nodes", 4),
                                       inventory=tuple(target.get("inventory", ())), inventory_rows=target.get("inventory_rows"))
            except Exception as error:  # Stop this graph; the failed receipt keeps the raw response.
                entry.update(error=f"{type(error).__name__}: {error}", queries=source.query_count - before,
                             seconds=round(time.monotonic() - started, 1))
                if sum(m.get("outcome") in ("sparql_partial", "sparql_unreachable") for m in source.metrics) >= 2:
                    summary["stopped"] = "repeated timeouts or partial answers: possible endpoint stress"
                    break
                continue
            f = result["finding"]
            entry.update(finding=f.id, evidence=f.evidence, statement=describe(f), probes=result["probes"],
                         queries=source.query_count - before, seconds=round(time.monotonic() - started, 1),
                         limits=list(f.limits), classes=[list(c) for c in f.classes],
                         predicates=[[p, n, [list(x) for x in forms]] for p, n, forms in f.predicates],
                         subject_forms=[list(x) for x in f.subject_forms],
                         inventory_status=dict(f.inventory_status), inventory_notes=list(f.inventory_notes),
                         inventory_predicates=[list(x) for x in f.inventory_predicates or ()],
                         inventory_classes=[list(x) for x in f.inventory_classes or ()])
            if sum(m.get("outcome") in ("sparql_partial", "sparql_unreachable") for m in source.metrics) >= 2:
                summary["stopped"] = "repeated timeouts or partial answers: possible endpoint stress"
                break
        for target in plan.get("coverage", ()):  # Operator-supplied path pairs; no path is searched for here.
            started, before = time.monotonic(), source.query_count
            entry = {"coverage": target["name"]}
            summary.setdefault("coverage", []).append(entry)
            try:
                hops = lambda path: [Hop.model_validate_json(json.dumps(h)) for h in path]  # JSON arrays as tuples.
                f = compare_paths(source, store, hops(target["path_a"]), hops(target["path_b"]),
                                  anchors=target.get("anchors", ()), examples=target.get("examples"),
                                  population=target.get("population"), prefix_a=target.get("prefix_a"),
                                  prefix_b=target.get("prefix_b"))
            except Exception as error:  # A failed counts probe keeps its failed receipt; no Finding.
                entry.update(error=f"{type(error).__name__}: {error}", queries=source.query_count - before)
                continue
            entry.update(finding=f.id, statement=describe(f), pairs={"both": f.both, "only_a": f.only_a, "only_b": f.only_b},
                         unmatched_listed=len(f.unmatched), unmatched_complete=f.unmatched_complete, limits=list(f.limits),
                         queries=source.query_count - before, seconds=round(time.monotonic() - started, 1))
        if plan.get("xref_coverage"):
            summary["xref_coverage"] = xref_coverage(source, store, plan["xref_coverage"])
        for target in plan.get("targets", ()):
            started, before = time.monotonic(), source.query_count
            entry = {"name": target["name"]}
            summary["targets"].append(entry)
            try:
                result = discover_bridge(
                    source, store, GraphScope(mode="named_set", graphs=tuple(sorted(target["scope"]))), target["anchors"],
                    IdentifierScheme(**target["from_scheme"]), IdentifierScheme(**target["to_scheme"]),
                    value_maps=tuple(IdentifierScheme(**m) for m in target.get("value_maps", ())),
                    max_depth=target["max_depth"], max_probes=target["max_probes"], max_rows=target["max_rows"])
            except Exception as error:  # Stop the whole run; the failed receipt keeps the raw response.
                entry.update(error=f"{type(error).__name__}: {error}", queries=source.query_count - before,
                             seconds=round(time.monotonic() - started, 1))
                break
            entry.update({
                "outcome": result["outcome"], "run": result["run"], "queries": source.query_count - before,
                "probes": result["probes"], "seconds": round(time.monotonic() - started, 1),
                "search": result.get("search"), "value_maps": result.get("value_maps"),
                "findings": [{"id": f.id, "statement": describe(f), "sample": f.sample,
                              "hops": [h.model_dump(mode="json") for h in f.hops], "guards": f.guards}
                             for f in result["findings"]],
                "hypotheses": [{**h, "hops": [list(x) for x in h["hops"]]} for h in result["hypotheses"]]})
        if package_path:
            # Rechecks run only if all of them fit the plan's remaining budget; otherwise none run, and remote
            # routes stay structure only. Each is one join witness per supporting anchor of an eligible route.
            needed = sum(sum(bool(t) for t in store._route_targets(f).values()) for f in store.findings()
                         if f.kind == "bridge" and f.freshness == "indicator"
                         and store.finding_status(f.id, source, use="answer").eligible)
            recheck = needed <= plan.get("recheck_budget", 0)
            before = source.query_count
            with open(package_path, "w", encoding="utf-8") as handle:
                handle.write(dumps(knowledge_package(store, source, recheck=recheck)))
            summary["package"] = {"path": str(package_path), "rechecks_needed": needed, "rechecked": recheck,
                                  "recheck_queries": source.query_count - before}
    finally:
        summary["metrics"] = source.metrics
        store.close()
    return summary


if __name__ == "__main__":
    if len(sys.argv) not in (5, 6):
        raise SystemExit(__doc__)
    with open(sys.argv[2], encoding="utf-8") as handle:
        summary = run(sys.argv[1], json.load(handle), sys.argv[3], sys.argv[5] if len(sys.argv) == 6 else None)
    with open(sys.argv[4], "w", encoding="utf-8") as handle:
        json.dump(summary, handle, indent=2, default=list)
    print(json.dumps([{k: t.get(k) for k in ("profile", "evidence", "error", "queries", "seconds")} for t in summary.get("profiles", [])]
                     + [{k: t.get(k) for k in ("coverage", "pairs", "unmatched_complete", "error", "queries")} for t in summary.get("coverage", [])]
                     + [{k: t.get(k) for k in ("name", "outcome", "error", "queries", "seconds")} for t in summary["targets"]]
                     + [summary.get("package"), {"requests": len(summary["metrics"])}]))
