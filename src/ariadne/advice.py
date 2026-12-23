"""Query-time evidence advice: the few Findings of a knowledge package that bear on one draft SPARQL query.

Advisory only. It never rewrites or runs a query, authorizes nothing, and interprets nothing scientifically.
It reads an exported knowledge package (docs/KNOWLEDGE_PACKAGE.md), so a consumer needs neither the store nor the
endpoint. Only entries whose guidance is eligible and whose indicator age is within its maximum at ``now`` are
used; the rest are counted as omitted. Each item names its Finding, whose full entry, receipts included, is
available from ``evidence``.
"""

from datetime import datetime, timezone

from rdflib import Literal, URIRef, Variable

from .evidence import term_form
from .lint import _parse
from .sparql import RDFTerm

RDF_TYPE = "http://www.w3.org/1999/02/22-rdf-syntax-ns#type"
XSD_STRING = "http://www.w3.org/2001/XMLSchema#string"
LANG_STRING = "http://www.w3.org/1999/02/22-rdf-syntax-ns#langString"
NOTICE = ("Advisory structural evidence from Ariadne's knowledge package: not a rewrite, an authorization or a "
          "scientific interpretation. Ask for a Finding by id for its full evidence and receipts.")


def _usable(entry, now):
    """(usable, reason) from the entry's own guidance and indicator age at ``now``."""
    if not entry["guidance"]["eligible"]:
        return False, "ineligible"
    age = entry["freshness"].get("max_age_seconds")
    observed = datetime.fromisoformat(entry["provenance"]["observed_at"])
    if age is not None and (now - observed).total_seconds() > age:
        return False, "stale"
    return True, None


def _form(term):
    """The profile's form notation for a query constant, or None for anything else."""
    if isinstance(term, URIRef):
        return term_form(RDFTerm(type="uri", value=str(term)))
    if isinstance(term, Literal):
        datatype = str(term.datatype) if term.datatype else LANG_STRING if term.language else XSD_STRING
        return term_form(RDFTerm(type="literal", value=str(term), datatype=datatype, language=term.language))
    return None


def _comparable(form):
    """What a match depends on: an IRI's namespace; a typed literal's datatype (values compare, not lexical forms);
    a plain or language string's datatype and lexical shape, since strings compare as written."""
    if form.startswith("iri ") or form.split(" ")[1].split("@")[0] in (XSD_STRING, LANG_STRING):
        return form
    return form.rsplit(" ", 1)[0]


def advise(package, query, *, now=None, limit=8):
    """Concise advice for one draft query: {"advice": [{"finding", "kind", "text"}], "omitted": {...}, "notice"}."""
    now = now or datetime.now(timezone.utc)
    found, clauses = _parse(query)
    triples = [t for t in found["triples"] if isinstance(t["p"], URIRef)]
    predicates = {str(t["p"]) for t in triples}
    pinned = {str(g) for g in found["graphs"] if isinstance(g, URIRef)}
    pinned |= {str(c[k]) for c in clauses for k in ("default", "named") if k in c}
    usable, omitted = [], {"stale": 0, "ineligible": 0, "outside_scope": 0}
    for entry in package["findings"]:
        ok, reason = _usable(entry, now)
        if ok:
            usable.append(entry)
        else:
            omitted[reason] += 1
    advice = []
    outside = sorted(pinned - set(package["source"]["authorized_scope"]["graphs"]))
    if outside:
        omitted["outside_scope"] = len(outside)
        advice.append({"finding": None, "kind": "scope", "text": f"No evidence covers graph(s) {', '.join(outside)}."})
    profiles = {e["structure"]["graph"]: e for e in usable if e["kind"] == "profile"}
    defaults = {str(c["default"]) for c in clauses if "default" in c}

    def where(t):
        """The graphs this pattern can match in (any of them), or None when that cannot be resolved."""
        g = t["graph"]
        if isinstance(g, URIRef):
            return {str(g)}
        if isinstance(g, Variable):
            values = found["values"].get(g, ())
            return {str(v) for v in values} if values and all(isinstance(v, URIRef) for v in values) else None
        return defaults or set(profiles)  # FROM graphs merge into the default graph; unpinned reads them all.

    def held(of, key, graphs):
        """True or False when every graph's inventory of ``of`` is complete; None when absence cannot be shown."""
        found_in = []
        for g in graphs:
            inventory = profiles[g]["structure"].get("inventory", {}) if g in profiles else {}
            if inventory.get("status", {}).get(of) not in ("reconciled", "complete"):
                return None
            found_in.append(key in {k for k, _ in inventory[of]})
        return any(found_in) if graphs else None

    for t in triples:
        graphs = where(t)
        if not graphs:
            continue
        p = str(t["p"])
        of, key = ("classes", str(t["o"])) if p == RDF_TYPE and isinstance(t["o"], URIRef) else ("predicates", p)
        if p == RDF_TYPE and of == "predicates" or held(of, key, graphs) is not False:
            continue
        holders = sorted(g for g, e in profiles.items() if key in {k for k, _ in e["structure"].get("inventory", {}).get(of, ())})
        where_else = f"; it occurs in {', '.join(holders)}" if holders else "; no profiled graph has it"
        label = "Class " + key if of == "classes" else key
        advice.append({"finding": profiles[sorted(graphs)[0]]["id"], "kind": "absent_class" if of == "classes" else "absent_predicate",
                       "text": f"{label} does not occur in {', '.join(sorted(graphs))}, where this pattern reads "
                               f"(exhaustive {of[:-1] if of == 'predicates' else 'class'} inventory){where_else}."})
    for t in triples:  # Constant objects, or VALUES bound to an object variable, against observed object forms.
        graphs, p = where(t), str(t["p"])
        objects = [t["o"]] if not isinstance(t["o"], Variable) else list(found["values"].get(t["o"], ()))
        if not graphs or p == RDF_TYPE or not objects:
            continue
        seen = {f for g in graphs if g in profiles for s in profiles[g]["structure"]["predicates"] if s["predicate"] == p
                for f, _ in s["object_forms"]}
        for o in objects:
            form = _form(o)
            if form and seen and _comparable(form) not in {_comparable(f) for f in seen}:
                g = sorted(graphs)[0]
                advice.append({"finding": profiles[g]["id"] if g in profiles else None, "kind": "value_form",
                               "text": f"In sampled data of {', '.join(sorted(graphs))}, {p} has objects of form "
                                       f"{'; '.join(sorted(seen))}, not {form} as in {o.n3()}."})
    for e in usable:
        s = e["structure"]
        if e["kind"] == "coverage" and "neither" in s["pairs"]:  # Presence: which population nodes a path can serve.
            total = sum(s["pairs"].values())
            pop = s["population"]
            who = f"{'instances of ' + pop['iri'] if pop['kind'] == 'class' else 'subjects of ' + pop['iri']} in {pop['graph']}"
            for side, other in (("a", "b"), ("b", "a")):
                hops, prefix = s["path_" + side], s.get("prefix_" + side)
                used = any(str(t["p"]) == hops[0]["predicate"] and (where(t) or set()) & set(hops[0]["graphs"]) for t in triples)
                lacking = s["pairs"]["neither"] + s["pairs"]["only_" + other]
                if used and lacking and (prefix is None or prefix in query):
                    alt = s.get("prefix_" + other)
                    instead = f"; {s['pairs']['only_' + other]} of them have one into {alt} instead" if alt else ""
                    advice.append({"finding": e["id"], "kind": "xref_coverage",
                                   "text": f"Of the {total} {who}, {lacking} have no {hops[0]['predicate']}"
                                           f"{' into ' + prefix if prefix else ''}{instead} (exhaustive counts). Nodes "
                                           "without it drop out of joins through it. Whether the two namespaces or routes "
                                           "denote the same things is not established."})
            continue
        if e["kind"] == "coverage":
            a, b = ({h["predicate"] for h in s[k]} for k in ("path_a", "path_b"))
            for mine, other, extra, label in ((a, b, s["pairs"]["only_b"], "B"), (b, a, s["pairs"]["only_a"], "A")):
                if extra and (mine - other) <= predicates and not (other - mine) & predicates:
                    route = " / ".join(f"{h['predicate']} ({h['direction']})" for h in s["path_" + label.lower()])
                    advice.append({"finding": e["id"], "kind": "route_coverage",
                                   "text": f"This query follows a route that misses {extra} (start, end) pairs that the "
                                           f"alternative route {route} connects (both: {s['pairs']['both']}; exhaustive "
                                           "counts). Coverage is structural; which route the question needs is not established."})
        elif e["kind"] == "bridge" and {h["predicate"] for h in s["hops"]} & predicates:
            route = " / ".join(f"{h['predicate']} ({h['direction']})" for h in s["hops"])
            advice.append({"finding": e["id"], "kind": "known_route",
                           "text": f"A witnessed route from {s['from_scheme']['name']} to {s['to_scheme']['name']}: {route} "
                                   f"({e['evidence']['statement'].split('.')[0]})."})
    unique = list({(a["finding"], a["text"]): a for a in advice}.values())
    return {"advice": unique[:limit], "truncated": max(0, len(unique) - limit), "omitted": omitted, "notice": NOTICE}


def evidence(package, finding_id):
    """The full package entry of one Finding (structure, evidence class, freshness, receipts), or None."""
    return next((e for e in package["findings"] if e["id"] == finding_id), None)
