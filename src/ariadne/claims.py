"""Supplied structural claims (D1, first slice): standards metadata read as attributed claims and checked by probes.

An operator supplies a metadata document. VoID, SPARQL Service Description, and a bounded subset of SHACL and
OWL/RDFS are read from it as claims. Each claim keeps the triples it was read from, the document digest and
attribution, its structural reading, the probes and Findings that checked it, the evidence class and an explicit
verdict. Probes stay inside the authorized scope; a claim about any other graph is recorded, never probed.

This is not SHACL validation or OWL reasoning. A checked claim says only what bounded probes observed within the
authorized scope; full conformance checking is delegated to established engines. Without a document, ``audit``
profiles the authorized graphs exactly as before and reports everything it observed as undocumented.
"""

import hashlib
from typing import Literal
from uuid import uuid4

from pydantic import Field
from rdflib import BNode, Graph, Namespace, URIRef
from rdflib.namespace import OWL, RDF, RDFS, SH, VOID

from .exploration import RDF_TYPE, observe_graph_occurrence, profile_graph
from .ir import GraphScope, SampleIntent, SourceView, _Record
from .sparql import GroundedPlan, _json

SD = Namespace("http://www.w3.org/ns/sparql-service-description#")
KINDS = {SH.IRI: {"iri"}, SH.Literal: {"literal"}, SH.BlankNode: {"bnode"}, SH.BlankNodeOrIRI: {"bnode", "iri"},
         SH.IRIOrLiteral: {"iri", "literal"}, SH.BlankNodeOrLiteral: {"bnode", "literal"}}
DEFERRED = {  # Read and kept, but not checked by this slice.
    VOID.uriSpace: "IRI-space claims are not checked in this slice",
    RDFS.domain: "domain declarations are not checked in this slice",
    SH["class"]: "value-class constraints need a join and are not checked in this slice",
    SH.minCount: "cardinality is left to a SHACL engine; bounded probes cannot establish it",
    SH.maxCount: "cardinality is left to a SHACL engine; bounded probes cannot establish it"}
NOT_CONFORMANCE = "This is an observation over bounded probes, not a SHACL conformance result."


class Claim(_Record):
    """One supplied structural claim and its verification; never an observation of the source."""

    kind: Literal["supplied_claim"] = "supplied_claim"
    validator: Literal["standards-claim-v1"] = "standards-claim-v1"
    id: str
    view: SourceView
    document_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    attribution: str = Field(min_length=1, max_length=500)
    vocabulary: Literal["void", "sd", "shacl", "rdfs-owl"]
    stance: Literal["asserted", "declared"]  # Asserted claims say the data has it; declarations only describe terms.
    claim: Literal["graph_present", "class_present", "predicate_present", "triple_count", "class_count",
                   "predicate_count", "object_form", "deferred"]
    graphs: tuple[str, ...]  # The graphs the claim is about; empty means the whole authorized scope.
    term: str | None = None
    value: str | None = None
    reading: str
    statement: tuple[str, ...]  # The supplied triples, in N-Triples term syntax.
    probes: tuple[str, ...] = ()  # Receipts of the probes run for this claim (reused evidence included).
    findings: tuple[str, ...] = ()
    evidence: Literal["none", "witness", "sampled", "exhaustive"]
    # divergent: the data departs from a documented reading that is not an integrity constraint (an RDFS/OWL range).
    verdict: Literal["supported", "contradicted", "divergent", "unestablished", "not_checkable"]
    reason: str
    checked_at: str
    status: Literal["valid", "revoked"] = "valid"


def _text(*triples):
    return tuple(" ".join(t.n3() if not isinstance(t, BNode) else "_:b" for t in triple) + " ." for triple in triples)


def read_claims(document, fmt="turtle"):
    """Claims a metadata document makes, with the triples each was read from. Unrecognized content is ignored."""
    g = Graph()
    g.parse(data=document, format=fmt)
    out = []

    def add(vocabulary, stance, claim, graphs, term, value, reading, *triples):
        out.append({"vocabulary": vocabulary, "stance": stance, "claim": claim, "graphs": tuple(sorted(graphs)),
                    "term": None if term is None else str(term), "value": None if value is None else str(value),
                    "reading": reading, "statement": _text(*triples)})

    named = {}  # VoID dataset node -> the named graph it describes
    for ng, name in sorted(g.subject_objects(SD.name)):
        add("sd", "declared", "graph_present", (str(name),), None, None,
            f"the endpoint's dataset includes a named graph {name}", (ng, SD.name, name))
        for described in g.objects(ng, SD.graph):
            named[described] = str(name)
    for d in sorted(set(g.subjects(RDF.type, VOID.Dataset)) | set(named)):
        graphs = (named[d],) if d in named else ()
        where = f"graph {graphs[0]}" if graphs else "the authorized scope (the dataset names no graph)"
        for n in g.objects(d, VOID.triples):
            add("void", "asserted", "triple_count", graphs, None, n, f"{where} holds {n} triples", (d, VOID.triples, n))
        for part in g.objects(d, VOID.classPartition):
            for cls in g.objects(part, VOID["class"]):
                add("void", "asserted", "class_present", graphs, cls, None, f"{where} has instances of {cls}",
                    (d, VOID.classPartition, part), (part, VOID["class"], cls))
                for n in g.objects(part, VOID.entities):
                    add("void", "asserted", "class_count", graphs, cls, n, f"{where} has {n} instances of {cls}",
                        (part, VOID["class"], cls), (part, VOID.entities, n))
        for part in g.objects(d, VOID.propertyPartition):
            for p in g.objects(part, VOID.property):
                add("void", "asserted", "predicate_present", graphs, p, None, f"{where} uses {p}",
                    (d, VOID.propertyPartition, part), (part, VOID.property, p))
                for n in g.objects(part, VOID.triples):
                    add("void", "asserted", "predicate_count", graphs, p, n, f"{where} has {n} triples with {p}",
                        (part, VOID.property, p), (part, VOID.triples, n))
        for space in g.objects(d, VOID.uriSpace):
            add("void", "asserted", "deferred", graphs, None, space, DEFERRED[VOID.uriSpace], (d, VOID.uriSpace, space))
    for link in sorted(g.subjects(RDF.type, VOID.Linkset)):
        for p in g.objects(link, VOID.linkPredicate):
            add("void", "asserted", "deferred", (), p, None, "cross-dataset link claims are not checked in this slice",
                (link, RDF.type, VOID.Linkset), (link, VOID.linkPredicate, p))
    for shape in sorted(g.subjects(RDF.type, SH.NodeShape)):
        for cls in g.objects(shape, SH.targetClass):
            add("shacl", "declared", "class_present", (), cls, None,
                f"documentation reading: a shape targets {cls}, suggesting the data has instances of it "
                "(SHACL itself asserts no instances)", (shape, SH.targetClass, cls))
        for prop in g.objects(shape, SH.property):
            path = g.value(prop, SH.path)
            if not isinstance(path, URIRef):
                continue  # Only simple IRI paths are read in this slice.
            add("shacl", "declared", "predicate_present", (), path, None,
                f"documentation reading: the shape constrains {path}, suggesting it is used", (prop, SH.path, path))
            for dt in g.objects(prop, SH.datatype):
                add("shacl", "declared", "object_form", (), path, f"datatype {dt}",
                    f"values of {path} on the shape's focus nodes have datatype {dt}", (prop, SH.path, path), (prop, SH.datatype, dt))
            for kind in g.objects(prop, SH.nodeKind):
                if kind in KINDS:
                    add("shacl", "declared", "object_form", (), path, "kind " + ",".join(sorted(KINDS[kind])),
                        f"values of {path} on the shape's focus nodes are {kind.split('#')[-1]}",
                        (prop, SH.path, path), (prop, SH.nodeKind, kind))
            for key in (SH["class"], SH.minCount, SH.maxCount):
                for value in g.objects(prop, key):
                    add("shacl", "declared", "deferred", (), path, value, DEFERRED[key], (prop, SH.path, path), (prop, key, value))
    for cls in sorted(set(g.subjects(RDF.type, OWL.Class)) | set(g.subjects(RDF.type, RDFS.Class))):
        if isinstance(cls, URIRef):
            add("rdfs-owl", "declared", "class_present", (), cls, None, f"the ontology declares class {cls}",
                (cls, RDF.type, g.value(cls, RDF.type)))
    properties = {p for t in (OWL.ObjectProperty, OWL.DatatypeProperty, RDF.Property) for p in g.subjects(RDF.type, t)}
    for p in sorted(properties | set(g.subjects(RDFS.range, None))):
        if not isinstance(p, URIRef):
            continue
        if p in properties:
            add("rdfs-owl", "declared", "predicate_present", (), p, None, f"the ontology declares property {p}",
                (p, RDF.type, g.value(p, RDF.type)))
        for rng in g.objects(p, RDFS.range):
            if str(rng).startswith(str(RDFS.Literal)) or str(rng).startswith("http://www.w3.org/2001/XMLSchema#"):
                add("rdfs-owl", "declared", "object_form", (), p, f"datatype {rng}",
                    f"every value of {p} has datatype {rng} (documented range)", (p, RDFS.range, rng))
        for dom in g.objects(p, RDFS.domain):
            add("rdfs-owl", "declared", "deferred", (), p, dom, DEFERRED[RDFS.domain], (p, RDFS.domain, dom))
    return out


def _matches(form, value):
    """Whether an observed term form (evidence.term_form) satisfies a claimed datatype or node kind."""
    what, _, spec = value.partition(" ")
    if what == "kind":
        return form.split(" ")[0] in spec.split(",")
    return form.startswith(f"literal {spec} ") or form.startswith(f"literal {spec}@")


class _Checker:
    def __init__(self, source, store, max_probes, profile_options):
        self.source, self.store, self.left, self.options = source, store, max_probes, profile_options
        self.probes, self.profiles, self.samples = 0, {}, {}

    def _spend(self, n):
        self.probes, self.left = self.probes + n, self.left - n

    def profile(self, graph):
        if graph not in self.profiles:
            if self.left < 1:
                return None
            result = profile_graph(self.source, self.store, graph, **dict(self.options, max_probes=min(
                self.options.get("max_probes", 17), self.left)))
            self._spend(result["probes"])
            self.profiles[graph] = result["finding"]
        return self.profiles[graph]

    def instance(self, graph, cls):
        """One bounded rdf:type sample, reused within this run: (receipt, witnessed, complete)."""
        if (graph, cls) in self.samples:
            return self.samples[graph, cls]
        plan = GroundedPlan(intent=SampleIntent(view=self.source.view, predicate=RDF_TYPE, object=cls), relations=(),
                            entities=(), basis="Supplied-claim check", graph_scope=GraphScope(mode="named_set", graphs=(graph,)))
        request = self.source.prepare(plan, max_rows=1)
        answer = self.source.execute(request, self.store)
        self._spend(1)
        self.samples[graph, cls] = request.id, bool(answer.triples), not answer.incomplete
        return self.samples[graph, cls]

    def check(self, c, scope):
        """(evidence, verdict, reason, receipts, findings) for one claim whose graphs are all authorized."""
        absent = "contradicted" if c["stance"] == "asserted" else "unestablished"
        if c["claim"] in ("graph_present", "triple_count", "class_count", "predicate_count"):
            if len(scope) != 1:
                return "none", "not_checkable", "a count or graph claim needs one named graph", (), ()
            p = self.profile(scope[0])
            if p is None:
                return "none", "unestablished", "probe budget exhausted before this claim", (), ()
            if c["claim"] == "graph_present":
                if p.triples:
                    return "witness", "supported", f"triples observed in {scope[0]}", p.receipts, (p.id,)
                if p.evidence == "exhaustive":
                    return ("exhaustive", absent, f"{scope[0]} holds no triples (whole graph read). An empty named graph is a "
                            "valid declaration, and SPARQL cannot tell it from an absent one", p.receipts, (p.id,))
                return "sampled", "unestablished", "no triples observed", p.receipts, (p.id,)
            inventory = p.inventory("classes" if c["claim"] == "class_count" else "predicates")
            if p.evidence != "exhaustive" and inventory is None:
                return ("sampled", "unestablished", "no exhaustive count: the graph exceeds the profile's row bound and no "
                        "complete inventory was taken", p.receipts, (p.id,))
            if p.evidence == "exhaustive":
                observed = (p.triples if c["claim"] == "triple_count"
                            else dict(p.classes).get(c["term"], 0) if c["claim"] == "class_count"
                            else next((n for q, n, _ in p.predicates if q == c["term"]), 0))
                basis = "whole graph read"
            else:  # A complete inventory counts every triple; a class count is its rdf:type triples.
                observed = (sum(n for _, n in inventory) if c["claim"] == "triple_count" else dict(inventory).get(c["term"], 0))
                basis = f"{dict(p.inventory_status)['classes' if c['claim'] == 'class_count' else 'predicates']} inventory"
            verdict = "supported" if str(observed) == c["value"] else "contradicted"
            return "exhaustive", verdict, f"claimed {c['value']}, observed {observed} ({basis})", p.receipts, (p.id,)
        if c["claim"] == "predicate_present" or c["claim"] == "object_form":
            if self.left < 1:
                return "none", "unestablished", "probe budget exhausted before this claim", (), ()
            result = observe_graph_occurrence(self.source, self.store, c["term"], GraphScope(mode="named_set", graphs=scope))
            self._spend(result["probes"])
            occurrence = result["finding"]
            where = ", ".join(occurrence.graphs)
            if c["claim"] == "predicate_present":
                if occurrence.graphs:
                    return "exhaustive", "supported", f"occurs in {where}", occurrence.receipts, (occurrence.id,)
                return ("exhaustive", absent, f"no triple with {c['term']} in the {len(scope)} examined graphs",
                        occurrence.receipts, (occurrence.id,))
            return self.forms(c, occurrence)
        if c["claim"] == "class_present":
            receipts, complete = [], True
            for graph in scope:
                if self.left < 1 and (graph, c["term"]) not in self.samples:
                    return "none", "unestablished", "probe budget exhausted before this claim", tuple(receipts), ()
                receipt, seen, whole = self.instance(graph, c["term"])
                receipts.append(receipt)
                if seen:
                    return "witness", "supported", f"an instance observed in {graph}", tuple(receipts), ()
                complete = complete and whole
            reason = (f"no asserted rdf:type {c['term']} in the {len(scope)} examined graphs"
                      + ("; instances that only RDFS/OWL entailment would give are not considered" if c["stance"] == "declared" else ""))
            return ("exhaustive", absent, reason, tuple(receipts), ()) if complete else (
                "sampled", "unestablished", reason, tuple(receipts), ())
        return "none", "not_checkable", c["reading"], (), ()

    def forms(self, c, occurrence):
        """Compare the observed value forms of a predicate with a claimed datatype or node kind."""
        if not occurrence.graphs:
            return "exhaustive", "unestablished", f"no values of {c['term']} observed", occurrence.receipts, (occurrence.id,)
        receipts, findings, agree, disagree, whole = list(occurrence.receipts), [occurrence.id], 0, 0, True
        for graph in occurrence.graphs:
            p = self.profile(graph)
            if p is None:
                return "none", "unestablished", "probe budget exhausted before this claim", tuple(receipts), tuple(findings)
            receipts += p.receipts
            findings.append(p.id)
            entry = next(((n, forms) for q, n, forms in p.predicates if q == c["term"]), None)
            if entry is None:
                whole = False
                continue
            n, forms = entry
            agree += sum(k for f, k in forms if _matches(f, c["value"]))
            disagree += sum(k for f, k in forms if not _matches(f, c["value"]))
            whole = whole and p.evidence == "exhaustive" and sum(k for _, k in forms) == n
        shape = c["vocabulary"] == "shacl"
        if disagree:
            if shape:  # Values elsewhere than the shape's focus nodes may legitimately differ.
                return ("witness", "unestablished", f"{disagree} observed values of {c['term']} have another form, but "
                        f"they were not checked against the shape's focus nodes. {NOT_CONFORMANCE}", tuple(receipts), tuple(findings))
            return ("witness", "divergent", f"{disagree} of {agree + disagree} observed values of {c['term']} have another "
                    "form. An RDFS/OWL range licenses inferences rather than constraining data, so this diverges from the "
                    "documented reading; it is not a violation", tuple(receipts), tuple(findings))
        if whole:
            note = f" {NOT_CONFORMANCE}" if shape else ""
            return ("exhaustive", "supported", f"all {agree} values of {c['term']} in the examined graphs match "
                    f"(whole graphs read).{note}", tuple(receipts), tuple(findings))
        return ("sampled", "unestablished", f"{agree} observed values agree; sampled evidence cannot establish a claim about "
                "every value", tuple(receipts), tuple(findings))


def verify(source, store, document, *, attribution, fmt="turtle", max_probes=64, profile_options=None):
    """Read a supplied metadata document and check each claim within ``source``'s authorized scope.

    Claims naming a graph outside that scope are recorded as not checkable and never probed. Probes and
    profiles are reused through the store's own eligibility checks, so repeated claims cost nothing extra.
    """
    authorized = source.authorized_scope
    if authorized.mode != "named_set":
        raise ValueError("Claim checks need an enumerated authorized scope")
    digest = hashlib.sha256(document.encode()).hexdigest()
    checker = _Checker(source, store, max_probes, profile_options or {})
    records = []
    for c in read_claims(document, fmt):
        outside = [g for g in c["graphs"] if g not in authorized.graphs]
        if outside:
            result = ("none", "not_checkable", "names a graph outside the authorized scope; not probed", (), ())
        elif c["claim"] == "deferred":
            result = ("none", "not_checkable", c["reading"], (), ())
        else:
            result = checker.check(c, c["graphs"] or authorized.graphs)
        evidence, verdict, reason, receipts, findings = result
        records.append(Claim(id=uuid4().hex, view=source.view, document_sha256=digest, attribution=attribution,
                             probes=tuple(dict.fromkeys(receipts)), findings=tuple(findings), evidence=evidence,
                             verdict=verdict, reason=reason, checked_at=store.now().isoformat(), **c))
    with store._db:
        for record in records:
            store._write(record.id, record.model_dump(mode="json"), insert=True, table="claims", commit=False)
    return {"claims": tuple(records), "probes": checker.probes, "document_sha256": digest}


def claims(store, view):
    """Readable claims of this view; a tampered record is skipped, never trusted."""
    if not store._db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='claims'").fetchone():
        return ()
    found = []
    for (identifier,) in store._db.execute("SELECT id FROM claims ORDER BY rowid").fetchall():
        try:
            claim = Claim.model_validate_json(_json(store._read("claims", identifier)))
        except (KeyError, ValueError):
            continue
        if claim.view == view:
            found.append(claim)
    return tuple(found)


def claim_status(store, claim, source):
    """The verdict now: a recorded verdict stands only while its evidence is intact and current."""
    reasons = ["revoked"] if claim.status != "valid" else []
    current = source.graph_fingerprints
    for receipt in claim.probes:
        try:
            block = store.inspect(receipt).get("scope") or {}
        except (KeyError, ValueError):
            reasons.append(f"receipt {receipt} missing or tampered")
            continue
        if any(current.get(g) != v for g, v in (block.get("fingerprints") or {}).items()):
            reasons.append("source changed since the check")
    for finding in claim.findings:
        status = store.finding_status(finding, source)
        reasons += [f"finding {finding}: {r}" for r in status.reasons]
    reasons = list(dict.fromkeys(reasons))
    return {"verdict": "stale" if reasons else claim.verdict, "reasons": reasons}


def gaps(store, source, view_claims):
    """Per authorized graph, what eligible profiles observed that no supplied claim names."""
    named = {c.term for c in view_claims if c.term} | {c.value for c in view_claims if c.claim == "deferred" and c.value}
    profiles = []
    if store._db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='findings'").fetchone():
        for (identifier,) in store._db.execute("SELECT id FROM findings ORDER BY rowid DESC").fetchall():
            try:  # A tampered or unreadable Finding is skipped, never trusted.
                finding = store.finding(identifier)
            except (KeyError, ValueError):
                continue
            if finding.kind == "profile" and finding.view == source.view:
                profiles.append(finding)
    out = []
    for graph in source.authorized_scope.graphs:
        profile = next((f for f in profiles if f.graph == graph and store.finding_status(f.id, source).eligible), None)
        if profile is None:
            out.append({"graph": graph, "profile": None, "evidence": "unknown", "predicates": [], "classes": []})
            continue
        predicates, classes = profile.inventory("predicates"), profile.inventory("classes")
        out.append({"graph": graph, "profile": profile.id, "evidence": profile.evidence,
                    "predicates_basis": "complete inventory" if predicates is not None else profile.evidence,
                    "classes_basis": "complete inventory" if classes is not None else profile.evidence,
                    "predicates": [p for p, _ in predicates or [(q, n) for q, n, _ in profile.predicates] if p not in named and p != RDF_TYPE],
                    "classes": [c for c, _ in classes or profile.classes if c not in named]})
    return out


def audit(source, store, document=None, *, attribution=None, fmt="turtle", max_probes=64, profile_options=None):
    """Check supplied metadata when there is any, then profile every authorized graph and report what is undocumented.

    Without a document this is plain profiling: Ariadne's discovery does not depend on supplied metadata.
    """
    checked = (verify(source, store, document, attribution=attribution, fmt=fmt, max_probes=max_probes,
                      profile_options=profile_options) if document else {"claims": (), "probes": 0, "document_sha256": None})
    probes = checked["probes"]
    for graph in source.authorized_scope.graphs:
        result = profile_graph(source, store, graph, **(profile_options or {}))
        probes += result["probes"]
    return {"claims": checked["claims"], "document_sha256": checked["document_sha256"], "probes": probes,
            "gaps": gaps(store, source, claims(store, source.view))}


__all__ = ["Claim", "read_claims", "verify", "claims", "claim_status", "gaps", "audit"]
