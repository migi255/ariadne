"""Ariadne Knowledge Package: a versioned, model-agnostic JSON snapshot of assessed structural knowledge.

The evidence store stays authoritative. A package lists, for one source/view and its authorized
scope, the Findings and Interpretations that pass the store's own eligibility checks, with
receipt hashes instead of results. Knowledge in scope that fails those checks is named only by
identifier, kind and reasons; knowledge outside the scope is omitted. Format: docs/KNOWLEDGE_PACKAGE.md.
"""

import json

from .claims import claim_status, claims, gaps
from .evidence import Interpretation, describe
from .ir import GraphScope
from .sparql import _compile, _json, path_plan

FORMAT, VERSION = "ariadne-knowledge-package", "1.6"  # major.minor; minor versions only add fields
RECHECK_LIMIT = 8  # Join-witness queries per bridge in one recheck.
NOTICE = ("A snapshot of knowledge assessed against the stated source revision and authorized scope, not proof "
          "that it remains valid. Findings are structural observations without meaning; only the listed "
          "Interpretations carry meaning, under their recorded authority. Evidence holds only within its stated "
          "scope and sample. Only entries whose guidance is eligible may guide query planning or answering, "
          "and only for the stated use.")
_LIMITS = {"content": "Content fingerprints matched the source when assessed; any later change needs revalidation.",
           "indicator": "Change indicators can show change but never prove the content unchanged."}


def _records(store, table, read):
    """Readable records of a table; unverifiable ones have no establishable scope, so are never exported."""
    if store._db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone():
        for (identifier,) in store._db.execute(f"SELECT id FROM {table} ORDER BY rowid").fetchall():
            try:
                yield read(identifier)
            except (KeyError, ValueError):
                continue


def authorization(source):
    """The caller's view, authorized scope and source revision; fails closed when any is unestablished."""
    try:
        view, authorized, revision = source.view, source.authorized_scope, source.revision
    except (AttributeError, ValueError):
        raise ValueError("Source authorization or state cannot be established; nothing exported") from None
    if type(authorized) is not GraphScope:
        raise ValueError("Source authorization or state cannot be established; nothing exported")
    return view, authorized, revision


def identity(source):
    """The exact source identity a graph-scoped HTTP source binds its Findings to; None for any other source."""
    try:
        return getattr(source, "freshness_indicators", {}).get("@source")
    except ValueError:
        raise ValueError("Source authorization or state cannot be established; nothing exported") from None


def in_scope(store, view, authorized, source_identity=None):
    """Readable Findings of this view within the authorized scope and from this exact source identity.

    Nothing else may be disclosed: Findings learned through one HTTP source never appear, even as
    withheld, for another source, view or graph list, and never for a local source.
    """
    return {f.id: f for f in _records(store, "findings", store.finding) if f.view == view
            and f.scope.within(authorized) and dict(f.fingerprints).get("@source") == source_identity}


def _receipts(store, identifiers):
    rows = (store._db.execute("SELECT sha256 FROM receipts WHERE id=?", (r,)).fetchone() for r in identifiers)
    return [{"id": r, "sha256": row[0]} for r, row in zip(identifiers, rows)]


def witnessed_paths(store, finding):
    """Graph combinations that witnessed a bridge's hops together, row by row, with the runs showing each.

    Combinations are never merged across rows or anchors: a path is only as witnessed as one row shows it.
    """
    combos = {}
    for receipt in finding.receipts:
        request, answer = store._validated_receipt(receipt)
        slots = []
        _compile(request.plan, request.max_rows, slots)
        for row in answer.witnesses:
            hops = [()] * len(finding.hops)
            for position, cell in enumerate(row):
                hops[int(slots[position][1].split("/")[2])] = tuple(sorted(cell))
            combos.setdefault(tuple(hops), set()).add(receipt)
    return [{"graphs": [list(cell) for cell in hops], "runs": len(runs), "receipts": sorted(runs)}
            for hops, runs in sorted(combos.items())]


def _structure(finding):
    if finding.kind == "profile":  # Observations of one graph; forms are not mappings or joins.
        return {"graph": finding.graph, "triples_observed": finding.triples, "limits": list(finding.limits),
                "predicates": [{"predicate": p, "observations": n, "object_forms": [list(f) for f in forms]}
                               for p, n, forms in finding.predicates],
                "classes": [list(c) for c in finding.classes], "subject_forms": [list(f) for f in finding.subject_forms]} | (
            {"inventory": {"status": dict(finding.inventory_status), "notes": list(finding.inventory_notes),
                           "predicates": [list(i) for i in finding.inventory_predicates or ()],
                           "classes": [list(i) for i in finding.inventory_classes or ()]}}
            if finding.inventory_status else {})
    if finding.kind == "occurrence":
        return {"predicate": finding.predicate, "graphs": list(finding.graphs)}
    if finding.kind == "coverage":  # Pairs (start, end) each path connects; no equivalence of meaning.
        return {"path_a": [hop.model_dump(mode="json") for hop in finding.path_a],
                "path_b": [hop.model_dump(mode="json") for hop in finding.path_b],
                "population": {"anchors": list(finding.anchors)} if finding.anchors else "every pair either path connects in scope",
                "pairs": {"both": finding.both, "only_a": finding.only_a, "only_b": finding.only_b}
                         | ({"neither": finding.neither} if finding.population else {}),
                "unmatched": {"complete": finding.unmatched_complete, "pairs": [list(p) for p in finding.unmatched]},
                "limits": list(finding.limits)} | ({"population": {"graph": finding.population[0], "kind": finding.population[1],
                                                                 "iri": finding.population[2]}, "counted": "population start nodes"}
                                                  if finding.population else {}) | {
            k: v for k, v in (("prefix_a", finding.prefix_a), ("prefix_b", finding.prefix_b)) if v}
    if finding.kind == "bridge":  # Each hop's end node is the next hop's start node.
        return {"from_scheme": finding.from_scheme.model_dump(mode="json"),
                "to_scheme": finding.to_scheme.model_dump(mode="json"),
                "hops": [hop.model_dump(mode="json") for hop in finding.hops],
                "guards": [{"after_hop": i, "prefix": prefix} for i, prefix in finding.guards]}
    return {"relation": finding.binding.signature.model_dump(mode="json"),
            "triples": [list(triple) for triple in finding.binding.triples]}


def recheck_route(store, source, finding):
    """Re-run a bridge's join witness once per supporting anchor; eligible only if every target set is reproduced.

    Change indicators cannot show that a relationship still holds, so a route learned over HTTP needs this
    before it may guide answers. The queries are the compiler's own plans for the recorded route, under the
    source's admission and bounds; their receipts are retained. Any failure leaves the route ineligible.
    """
    recorded = {anchor: targets for anchor, targets in store._route_targets(finding).items() if targets}
    result = {"checked_at": store.now().isoformat(), "anchors": len(recorded), "receipts": [], "reproduced": False,
              "reason": None}
    if len(recorded) > RECHECK_LIMIT:
        result["reason"] = f"recheck needs {len(recorded)} queries, over the limit of {RECHECK_LIMIT}"
        return result
    issued = []
    for anchor, targets in sorted(recorded.items()):
        plan = path_plan(finding.view, finding.hops, finding.guards, anchor, finding.to_scheme, finding.scope)
        try:
            request = source.prepare(plan)
            issued.append(request.id)
            answer = source.execute(request, store)
        except (ValueError, OSError) as error:
            result["reason"] = f"recheck query for {anchor} failed: {error}"
            break
        if {row[0].key for row in answer.values} != targets:
            result["reason"] = f"recheck returned different targets for {anchor}"
            break
    else:
        result["reproduced"] = True
    # Failed runs keep their receipts too; a request refused before admission has none.
    retained = [i for i in issued if store._db.execute("SELECT 1 FROM receipts WHERE id=?", (i,)).fetchone()]
    result["receipts"] = _receipts(store, retained)
    return result


def _guidance(store, finding, source, meanings, rechecking):
    """The one use the store can qualify for this kind, and whether it may be used for it now."""
    if finding.kind == "bridge":
        status = store.finding_status(finding.id, source, use="answer")
        guidance = {"use": "answer route between the two schemes", "eligible": status.eligible,
                    "reasons": list(status.reasons), "notes": list(status.notes)}
        if finding.freshness == "indicator":  # Learned over HTTP: structure only until rechecked in this run.
            if not rechecking:
                guidance["reasons"].append("remote route not rechecked in this packaging run")
            elif status.eligible:
                guidance["recheck"] = recheck_route(store, source, finding)
                if not guidance["recheck"]["reproduced"]:
                    guidance["reasons"].append(guidance["recheck"]["reason"])
            guidance["eligible"] = not guidance["reasons"]
        return guidance
    if finding.kind == "profile":
        return {"use": "orienting query writers to what this graph was observed to contain", "eligible": True, "reasons": [],
                "notes": ["observed forms and predicates are not mappings or joins"]
                         + ([] if finding.evidence == "exhaustive" else ["sampled: anything unobserved is unknown, not absent"])}
    if finding.kind == "coverage":
        return {"use": "choosing between alternative paths for completeness", "eligible": True, "reasons": [],
                "notes": ["coverage is structural; it does not establish that the paths mean the same thing",
                          "which path a question needs is a scientific decision, not a coverage count"]}
    if finding.kind == "occurrence":
        exhaustive = finding.evidence == "exhaustive"
        return {"use": "pinning this predicate's patterns to graphs within this exact scope", "eligible": exhaustive,
                "reasons": [] if exhaustive else ["only exhaustive occurrence evidence may pin a pattern's graphs"],
                "notes": []}
    eligible = finding.id in meanings
    return {"use": "binding a named relation, through an eligible Interpretation", "eligible": eligible,
            "reasons": [] if eligible else ["no eligible interpretation gives this path a meaning"], "notes": []}


def knowledge_package(store, source, *, profile_sha256=None, recheck=False):
    """Package for ``source``'s view and authorized scope; fails closed when either cannot be established.

    ``profile_sha256`` is the current curated profile digest, from a trusted caller; without it,
    profile-configured meaning cannot be assessed and is withheld. ``recheck`` is an explicit operator
    choice: it re-runs the join witnesses of otherwise answer-eligible routes learned over HTTP, which
    issues queries and writes receipts. Without it, those routes are exported as structure only.
    """
    view, authorized, revision = authorization(source)
    scoped = in_scope(store, view, authorized, identity(source))
    read = lambda i: Interpretation.model_validate_json(_json(store._read("interpretations", i)))
    interpretations, meanings, withheld = [], set(), []
    for record in _records(store, "interpretations", read):
        if record.view != view or record.finding not in scoped:
            continue
        status = store.interpretation_status(record.id, source, profile_sha256)
        reasons = list(status.reasons)
        if record.basis == "configured" and profile_sha256 is None:
            reasons = [r if r != "curated profile changed" else "current curated profile not supplied" for r in reasons]
        if reasons:
            withheld.append({"id": record.id, "kind": "interpretation", "reasons": reasons})
            continue
        meanings.add(record.finding)
        interpretations.append({
            "id": record.id, "relation": record.relation.model_dump(mode="json"), "meaning": record.meaning,
            "realized_by": record.finding, "notes": list(status.notes),
            "authority": {"basis": record.basis, "approved_by": record.approved_by, "proposed_by": record.proposed_by,
                          "profile_sha256": record.profile_sha256},
            "document_support": [item.model_dump(mode="json") for item in record.resource_support]})
    findings = []
    for finding in scoped.values():
        try:
            status = store.finding_status(finding.id, source)
        except (KeyError, ValueError):
            status = None
        if status is None or not status.eligible:
            withheld.append({"id": finding.id, "kind": finding.kind,
                             "reasons": list(status.reasons) if status else ["eligibility could not be assessed"]})
            continue
        entry = {
            "id": finding.id, "kind": finding.kind, "structure": _structure(finding),
            "evidence": {"class": finding.evidence, "sample": list(finding.sample) if getattr(finding, "sample", None) else None,
                         "method": getattr(finding, "method", None), "scope": finding.scope.model_dump(mode="json"),
                         "statement": describe(finding)},
            "freshness": {"basis": finding.freshness, "state": status.freshness, "limitation": _LIMITS[finding.freshness],
                          "max_age_seconds": getattr(finding, "max_age_seconds", None),
                          "fingerprints": [list(item) for item in finding.fingerprints]},
            "provenance": {"observed_at": finding.observed_at, "receipts": _receipts(store, finding.receipts),
                           "near_miss": _receipts(store, getattr(finding, "near_miss", ())),
                           "dependencies": list(finding.dependencies)},
            "guidance": _guidance(store, finding, source, meanings, recheck)}
        if finding.kind == "bridge":
            entry["witnessed_paths"] = witnessed_paths(store, finding)
            entry["search"] = {"run": finding.run, "complete": finding.search_complete, "depth": finding.search_depth,
                               "notes": list(finding.search_notes), "alternatives": list(finding.alternatives)}
        findings.append(entry)
    profiled = {}
    for entry in findings:  # Eligible profiles only; the latest per graph speaks for it.
        if entry["kind"] == "profile":
            profiled[entry["structure"]["graph"]] = entry
    coverage = [{"graph": g, "profile": profiled[g]["id"] if g in profiled else None,
                 "coverage": profiled[g]["evidence"]["class"] if g in profiled else "unknown"}
                | ({"inventory": profiled[g]["structure"]["inventory"]["status"]}
                   if g in profiled and "inventory" in profiled[g]["structure"] else {}) for g in authorized.graphs]
    return {"format": FORMAT, "version": VERSION, "notice": NOTICE, "coverage": coverage,
            "audit": _audit(store, source, authorized, identity(source)),
            "source": {"source": view.source, "view": view.view, "revision": revision,
                       "authorized_scope": authorized.model_dump(mode="json"), "profile_sha256": profile_sha256},
            "findings": sorted(findings, key=lambda e: e["id"]),
            "interpretations": sorted(interpretations, key=lambda e: e["id"]),
            "withheld": sorted(withheld, key=lambda e: (e["kind"], e["id"]))}


def _audit(store, source, authorized, source_identity):
    """Supplied claims checked against this source, with their current verdicts, and what no claim names.

    Claims naming a graph outside the authorized scope are counted, never listed. Gaps are listed only when some
    metadata was supplied; without any, every profiled observation is undocumented. Remote sources are not
    audited in this slice.
    """
    if authorized.mode != "named_set" or source_identity is not None:
        return {"claims": [], "omitted": 0, "gaps": [], "note": "audit needs a local source with an enumerated scope"}
    found = claims(store, source.view)
    listed = [c for c in found if set(c.graphs) <= set(authorized.graphs)]
    entries = []
    for c in listed:
        now = claim_status(store, c, source)
        entries.append({"id": c.id, "vocabulary": c.vocabulary, "stance": c.stance, "claim": c.claim,
                        "graphs": list(c.graphs), "term": c.term, "value": c.value, "reading": c.reading,
                        "statement": list(c.statement),
                        "attribution": {"by": c.attribution, "document_sha256": c.document_sha256},
                        "check": {"evidence": c.evidence, "verdict": c.verdict, "reason": c.reason,
                                  "checked_at": c.checked_at, "probes": _receipts(store, c.probes),
                                  "findings": list(c.findings)},
                        "verdict": now["verdict"], "stale_reasons": now["reasons"]})
    return {"claims": sorted(entries, key=lambda e: e["id"]), "omitted": len(found) - len(listed),
            "gaps": gaps(store, source, listed) if found else []}


def dumps(package):
    """Deterministic serialization: the same store state, source and scope give the same bytes."""
    return json.dumps(package, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
