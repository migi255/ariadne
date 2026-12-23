"""Deterministic compilation and single-use admission, with a copied local fixture source.

Semantic answers admit canonical scalars and named nodes. Opt-in local structural
inspection preserves general RDF terms. HTTP inspection remains unqualified.
"""

from functools import lru_cache
import hashlib
import json
from pathlib import Path
import re
import time
from typing import Literal as Choice
from uuid import uuid4

import rdflib
from pydantic import Field, model_serializer
from rdflib import Dataset, Graph, URIRef, XSD
from rdflib.plugins.sparql.parser import parseQuery

from .ir import (
    All, Argument, Boolean, Compare, Entity, EvidenceRef, Exists, ExpansionIntent, GraphOccurrenceIntent, GraphScope,
    Hop, IdentifierScheme, Intent, IRI_PATTERN, InventoryIntent, CoverageIntent, Literal, Origin, Parameter, Project, NeighborhoodIntent, Relation, SampleIntent,
    Signature, SourceView, TripleExists, Variable, _Record, validate_intent,
)

__all__ = ["RelationBinding", "GroundedPlan", "CompiledRequest", "Answer", "LocalSource", "LocalDatasetSource",
           "RDFTerm", "NeighborhoodEdge", "NeighborhoodAnswer", "GraphOccurrenceAnswer", "ExpansionEdge",
           "ExpansionAnswer", "SampleAnswer", "InventoryAnswer", "CoverageAnswer", "path_plan", "witness_plan"]


class RowBoundExceeded(ValueError):
    """A result had more rows than its request admitted; nothing from it is evidence."""


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _hash(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _iri(text):
    if not re.fullmatch(IRI_PATTERN, text):
        raise ValueError("Expected an absolute, safely serializable IRI")
    return "<" + text + ">"


def _literal_value(value, datatype):
    if datatype == str(XSD.string):
        return value
    if datatype == str(XSD.integer) and re.fullmatch(r'0|-?[1-9][0-9]*', value):
        return int(value)
    if datatype == str(XSD.boolean) and value in ("true", "false"):
        return value == "true"
    raise ValueError("Unsupported datatype or noncanonical lexical form")


def _cell(term):
    if isinstance(term, URIRef):
        _iri(str(term))
        return {"type": "uri", "value": str(term)}
    if not isinstance(term, rdflib.Literal) or term.language:
        raise ValueError("Only named nodes and supported scalar literals are admitted")
    datatype = str(term.datatype) if term.datatype else None
    value = str(term)
    _literal_value(value, datatype)
    result = {"type": "literal", "value": value}
    if datatype:
        result["datatype"] = datatype
    return result


def _rdf_cell(term):
    if isinstance(term, rdflib.BNode):
        return {"type": "bnode", "value": str(term)}
    if isinstance(term, rdflib.Literal):
        cell = {"type": "literal", "value": str(term)}
        if term.language:
            cell["xml:lang"] = term.language
        elif term.datatype:
            _iri(str(term.datatype))
            cell["datatype"] = str(term.datatype)
        return cell
    return _cell(term)


def _snapshot(graph, *, structural=False):
    triples = []
    for s, p, o in graph:
        if not isinstance(s, (URIRef, rdflib.BNode) if structural else URIRef) or not isinstance(p, URIRef):
            raise ValueError("Invalid RDF subject or predicate for this source mode")
        cell = _rdf_cell if structural else _cell
        triples.append([cell(s), cell(p), cell(o)])
    return sorted(triples, key=_json)


def _without_unset(data, names):
    """Omit absent graph-scope fields so records predating graph scope serialize unchanged."""
    for name in names:
        if data.get(name) is None:
            data.pop(name, None)
    return data


class RelationBinding(_Record):
    signature: Signature
    # ?role names refer to semantic arguments; other ?names are local witnesses.
    triples: tuple[tuple[str, str, str], ...] = Field(min_length=1)
    # Per-pattern graph sets, aligned with triples; required exactly for named_set plans.
    graphs: tuple[tuple[str, ...], ...] | None = None
    # Applicability conditions: (template variable, required IRI namespace prefix).
    guards: tuple[tuple[str, str], ...] | None = None
    # Value maps: (new template variable, source token, "iri" | "literal", scheme prefix), each bound just
    # before the first pattern using the new variable, so only a real triple can confirm the converted value.
    conversions: tuple[tuple[str, str, Choice["iri", "literal"], str], ...] | None = None

    @model_serializer(mode="wrap")
    def _compatible(self, handler):
        return _without_unset(handler(self), ("graphs", "guards", "conversions"))


class GroundedPlan(_Record):
    """Trusted manual assertion of this exact intent and mapping, retained verbatim."""

    intent: Intent | NeighborhoodIntent | GraphOccurrenceIntent | ExpansionIntent | SampleIntent | InventoryIntent | CoverageIntent
    relations: tuple[RelationBinding, ...]
    entities: tuple[tuple[str, str], ...]  # semantic key -> RDF IRI, injective
    basis: str = Field(min_length=1)
    graph_scope: GraphScope | None = None  # Effective query scope; None is the legacy plain-graph plan.
    # Answer entity fields that may return IRIs outside `entities`, validated by identifier scheme.
    schemes: tuple[tuple[str, IdentifierScheme], ...] | None = None

    @model_serializer(mode="wrap")
    def _compatible(self, handler):
        return _without_unset(handler(self), ("graph_scope", "schemes"))


class CompiledRequest(_Record):
    id: str
    plan: GroundedPlan
    source_sha256: str
    sparql: str
    variables: tuple[str, ...]
    max_rows: int = Field(default=200, ge=1)
    max_bytes: int = Field(default=1048576, ge=1)


class Answer(_Record):
    evidence: EvidenceRef
    columns: tuple[str, ...]
    values: bool | tuple[tuple[Entity | Literal, ...], ...]
    # named_set projections only: pattern labels and, per value row, witness graphs per pattern.
    patterns: tuple[str, ...] | None = None
    witnesses: tuple[tuple[tuple[str, ...], ...], ...] | None = None

    @model_serializer(mode="wrap")
    def _compatible(self, handler):
        return _without_unset(handler(self), ("patterns", "witnesses"))


class GraphOccurrenceAnswer(_Record):
    """Graphs of an enumerated scope with at least one triple using the predicate.

    Complete for that scope in that snapshot: the row bound covers every scope graph.
    Says nothing about graphs outside the scope or about meaning.
    """

    evidence: EvidenceRef
    predicate: str
    scope: GraphScope
    graphs: tuple[str, ...]


class RDFTerm(_Record):
    """RDF identity retained without coercing literals into Python scalars."""

    type: Choice["uri", "bnode", "literal"]
    value: str
    datatype: str | None = None
    language: str | None = None
    acquisition: str | None = None


class NeighborhoodEdge(_Record):
    predicate: str
    neighbor: RDFTerm


class NeighborhoodAnswer(_Record):
    evidence: EvidenceRef
    anchor: str
    direction: Choice["outgoing", "incoming"]
    edges: tuple[NeighborhoodEdge, ...]
    incomplete: bool


class ExpansionEdge(_Record):
    node: str
    graph: str
    predicate: str
    direction: Choice["out", "in"]
    neighbor: RDFTerm
    node_kind: Choice["literal"] | None = None  # Set when ``node`` is the lexical form of an expanded plain literal.

    @model_serializer(mode="wrap")
    def _compatible(self, handler):
        return _without_unset(handler(self), ("node_kind",))


class ExpansionAnswer(_Record):
    """Edges of the requested nodes within an enumerated scope; incomplete when the row bound was hit."""

    evidence: EvidenceRef
    nodes: tuple[str, ...]
    edges: tuple[ExpansionEdge, ...]
    incomplete: bool


class SampleAnswer(_Record):
    """Triples of one graph as the engine streamed them; incomplete when the row bound was reached."""

    evidence: EvidenceRef
    graph: str
    triples: tuple[tuple[RDFTerm, RDFTerm, RDFTerm], ...]
    incomplete: bool


class InventoryAnswer(_Record):
    """Distinct predicates (or classes) of one graph with triple counts; incomplete when the row bound was hit."""

    evidence: EvidenceRef
    graph: str
    of: Choice["predicates", "classes"]
    items: tuple[tuple[str, int], ...]
    incomplete: bool


class CoverageAnswer(_Record):
    """Pair counts over the whole population (``counts``), or up to the bound of one-path-only pairs (``unmatched``)."""

    evidence: EvidenceRef
    mode: Choice["counts", "unmatched", "presence"]
    both: int = 0
    only_a: int = 0
    only_b: int = 0
    neither: int = 0  # presence only: population start nodes that neither path serves
    unmatched: tuple[tuple[str, str, Choice["a", "b"]], ...] = ()
    incomplete: bool = False


def _rdf_term(cell, acquisition):
    if type(cell) is not dict or type(cell.get("value")) is not str:
        raise ValueError("Malformed RDF term")
    kind, value = cell.get("type"), cell["value"]
    if kind in ("uri", "bnode") and set(cell) == {"type", "value"}:
        if kind == "uri":
            _iri(value)
        elif not value:
            raise ValueError("Empty blank-node label")
        return RDFTerm(type=kind, value=value, acquisition=acquisition if kind == "bnode" else None)
    if kind == "typed-literal" and "datatype" in cell and "xml:lang" not in cell:
        kind = "literal"  # Legacy SPARQL JSON form, still emitted by Virtuoso; the same term as a datatyped literal.
    if kind != "literal" or set(cell) - {"type", "value", "datatype", "xml:lang"}:
        raise ValueError("Malformed RDF literal")
    language, datatype = cell.get("xml:lang"), cell.get("datatype")
    if "xml:lang" in cell:
        if type(language) is not str or not re.fullmatch(r"[A-Za-z]+(?:-[A-Za-z0-9]+)*", language):
            raise ValueError("Invalid literal language")
        if "datatype" in cell and datatype != str(rdflib.RDF.langString):
            raise ValueError("Language/datatype mismatch")
        datatype = str(rdflib.RDF.langString)
    elif "datatype" in cell:
        if type(datatype) is not str:
            raise ValueError("Invalid literal datatype")
        _iri(datatype)
        if datatype == str(rdflib.RDF.langString):
            raise ValueError("Language required for langString")
    else:
        datatype = str(XSD.string)
    return RDFTerm(type="literal", value=value, datatype=datatype, language=language)


def _neighborhood_answer(request, data):
    if (set(data) != {"head", "results"} or data["head"] != {"vars": ["predicate", "neighbor"]}
            or type(data["results"]) is not dict or set(data["results"]) != {"bindings"}):
        raise ValueError("Unexpected inspection result shape")
    rows = data["results"]["bindings"]
    if type(rows) is not list or len(rows) > request.max_rows + 1:
        raise ValueError("Inspection row bound exceeded")
    edges = []
    for row in rows:
        if type(row) is not dict or set(row) != {"predicate", "neighbor"}:
            raise ValueError("Malformed inspection binding")
        predicate = _rdf_term(row["predicate"], request.id)
        neighbor = _rdf_term(row["neighbor"], request.id)
        if predicate.type != "uri" or (request.plan.intent.direction == "incoming" and neighbor.type == "literal"):
            raise ValueError("Invalid predicate or subject RDF type")
        edges.append(NeighborhoodEdge(predicate=predicate.value, neighbor=neighbor))
    if len(set(edges)) != len(edges):
        raise ValueError("Duplicate inspection edge")
    intent = request.plan.intent
    return NeighborhoodAnswer(evidence=EvidenceRef(view=intent.view, key=request.id), anchor=intent.anchor,
                              direction=intent.direction, edges=tuple(edges[:request.max_rows]),
                              incomplete=len(edges) > request.max_rows)


def seen_tokens(binding):
    return {token for triple in binding.triples for token in (triple[0], triple[2]) if token.startswith("?")}


def _values(variable, graphs):
    return f"VALUES ?{variable} {{ {' '.join(_iri(graph) for graph in graphs)} }}"


def path_plan(view, hops, guards, anchor, target_scheme, scope):
    """Plan asking which target-scheme entities an anchor reaches over these hops (a join witness).

    Each hop keeps its own graph set; guards constrain intermediate nodes by IRI namespace,
    and the target is constrained to the scheme's prefix in the query itself.
    """
    nodes = ["?from"] + [f"?k{i}" for i in range(1, len(hops))] + ["?to"]
    starts = [f"?c{i}" if h.convert else nodes[i] for i, h in enumerate(hops)]  # A value-mapped hop starts at ?c<i>.
    triples = tuple((starts[i], h.predicate, nodes[i + 1]) if h.direction == "out" else (nodes[i + 1], h.predicate, starts[i])
                    for i, h in enumerate(hops))
    conversions = tuple((starts[i], nodes[i], h.convert.to, h.convert.scheme.prefix) for i, h in enumerate(hops) if h.convert)
    signature = Signature(name="path", parameters=(Parameter(name="from", type="entity"), Parameter(name="to", type="entity")))
    binding = RelationBinding(signature=signature, triples=triples, graphs=tuple(h.graphs for h in hops),
                              guards=tuple((f"?k{i}", prefix) for i, prefix in guards) + (("?to", target_scheme.prefix),),
                              conversions=conversions or None)
    question = "Which target entities does the anchor reach over this path?"
    origin = Origin(basis="stated", span=(0, len(question)))
    intent = Intent(version="0.1", question=question, view=view, signatures=(signature,), answer=Project(
        origin=origin, bindings=(Parameter(name="to", type="entity"),), fields=("to",),
        where=Relation(origin=origin, symbol="path", arguments=(
            Argument(name="from", value=Entity(source=view.source, key="anchor")), Argument(name="to", value=Variable(name="to"))))))
    return GroundedPlan(intent=intent, relations=(binding,), entities=(("anchor", anchor),), graph_scope=scope,
                        schemes=(("to", target_scheme),), basis="Runtime join-witness probe of a candidate path")


def witness_plan(view, binding, seed):
    """ASK whether a configured, role-typed candidate path holds for one seed, in the local graph.

    The explicit ``local`` scope marks the evidence as coming from one configured plain graph,
    never from enumerated named graphs or an engine-defined union.
    """
    question = "Test a configured seed path witness."
    origin = Origin(basis="stated", span=(0, len(question)))
    roles = {p.name for p in binding.signature.parameters}
    if set(dict(seed)) != roles or any(p.type != "entity" for p in binding.signature.parameters):
        raise ValueError("A seed must name one entity for every role")
    relation = Relation(origin=origin, symbol=binding.signature.name, arguments=tuple(
        Argument(name=role, value=Entity(source=view.source, key=role)) for role in sorted(roles)))
    intent = Intent(version="0.1", question=question, view=view, signatures=(binding.signature,),
                    answer=Boolean(origin=origin, where=relation))
    return GroundedPlan(intent=intent, relations=(binding,), entities=tuple(sorted(dict(seed).items())), graph_scope=GraphScope(mode="local"),
                        basis="Runtime witness probe of an operator-configured candidate path")


def _compile(plan, max_rows, slots=None):
    """Lower a plan; ``slots`` receives (graph variable, pattern label, allowed graphs) for named_set plans.

    Lowering is pure and deterministic, so each distinct plan is validated and parsed once;
    receipt re-validation then avoids repeating the expensive SPARQL parse.
    """
    query, variables, found = _lower(plan.model_dump_json(), max_rows)
    if slots is not None:
        slots.extend(found)
    return query, variables


@lru_cache(maxsize=1024)
def _lower(plan_json, max_rows):
    found = []
    query, variables = _lower_plan(GroundedPlan.model_validate_json(plan_json), max_rows, found)
    return query, variables, tuple(found)


def _hops(hops, start, end, tag):
    """A path's triple patterns from ``start`` to ``end``, each pinned to its hop's graphs (a UNION if several)."""
    nodes = [start] + [f"?{tag}{i}" for i in range(1, len(hops))] + [end]
    steps = []
    for i, hop in enumerate(hops):
        s, o = (nodes[i], nodes[i + 1]) if hop.direction == "out" else (nodes[i + 1], nodes[i])
        steps.append(" UNION ".join(f"{{ GRAPH {_iri(g)} {{ {s} {_iri(hop.predicate)} {o} }} }}" for g in hop.graphs))
    return " ".join(steps)


def _lower_plan(plan, max_rows, slots):
    scope = plan.graph_scope
    named = scope is not None and scope.mode == "named_set"
    if isinstance(plan.intent, SampleIntent):
        if not named or len(scope.graphs) != 1 or plan.relations or plan.entities or plan.schemes or not plan.basis.strip():
            raise ValueError("A sample reads exactly one enumerated graph, with no mappings and an explicit basis")
        fixed = "".join(f"VALUES ?{name} {{ {_iri(value)} }}\n" for name, value in
                        (("p", plan.intent.predicate), ("o", plan.intent.object)) if value)
        query = f"SELECT ?s ?p ?o WHERE {{\n{fixed}GRAPH {_iri(scope.graphs[0])} {{ ?s ?p ?o }}\n}} LIMIT {max_rows + 1}"
        parseQuery(query)
        return query, ("s", "p", "o")
    if isinstance(plan.intent, InventoryIntent):
        if not named or len(scope.graphs) != 1 or plan.relations or plan.entities or plan.schemes or not plan.basis.strip():
            raise ValueError("An inventory reads exactly one enumerated graph, with no mappings and an explicit basis")
        pattern = "?s ?k ?o" if plan.intent.of == "predicates" else "?s a ?k"
        query = (f"SELECT ?k (COUNT(*) AS ?n) WHERE {{\nGRAPH {_iri(scope.graphs[0])} {{ {pattern} }}\n}} "
                 f"GROUP BY ?k ORDER BY DESC(?n) ?k LIMIT {max_rows + 1}")  # Truncated: the most populated kept.
        parseQuery(query)
        return query, ("k", "n")
    if isinstance(plan.intent, CoverageIntent):
        intent = plan.intent
        graphs = {g for hop in intent.path_a + intent.path_b for g in hop.graphs} | ({intent.population[0]} if intent.population else set())
        if (not named or plan.relations or plan.entities or plan.schemes or not plan.basis.strip() or graphs != set(scope.graphs)):
            raise ValueError("Coverage reads exactly the graphs of its hops, with no mappings and an explicit basis")
        guard = lambda prefix, end: f" FILTER(STRSTARTS(STR({end}), {rdflib.Literal(prefix).n3()}))" if prefix else ""
        if intent.population:  # Start nodes of the population, each flagged by whether each path reaches anything.
            graph, kind, iri = intent.population
            member = f"?s a {_iri(iri)}" if kind == "class" else f"?s {_iri(iri)} ?member"
            anchors = f"VALUES ?s {{ {' '.join(_iri(n) for n in intent.anchors)} }}\n" if intent.anchors else ""
            starts = (f"{{ SELECT DISTINCT ?s WHERE {{\n{anchors}GRAPH {_iri(graph)} {{ {member} }}\n}} }}\n"
                      f"BIND(EXISTS {{ {_hops(intent.path_a, '?s', '?e', 'c')}{guard(intent.prefix_a, '?e')} }} AS ?ina)\n"
                      f"BIND(EXISTS {{ {_hops(intent.path_b, '?s', '?f', 'd')}{guard(intent.prefix_b, '?f')} }} AS ?inb)\n")
            if intent.mode == "presence":
                query = f"SELECT ?ina ?inb (COUNT(*) AS ?n) WHERE {{\n{starts}}} GROUP BY ?ina ?inb LIMIT 5"
                parseQuery(query)
                return query, ("ina", "inb", "n")
            query = f"SELECT ?s (?s AS ?e) ?ina WHERE {{\n{starts}FILTER(?ina != ?inb)\n}} LIMIT {max_rows + 1}"
            parseQuery(query)
            return query, ("s", "e", "ina")
        a = _hops(intent.path_a, "?s", "?e", "a") + guard(intent.prefix_a, "?e")
        b = _hops(intent.path_b, "?s", "?e", "b") + guard(intent.prefix_b, "?e")
        anchors = f"VALUES ?s {{ {' '.join(_iri(n) for n in intent.anchors)} }}\n" if intent.anchors else ""
        pairs = (f"{{ SELECT DISTINCT ?s ?e WHERE {{\n{anchors}{{ {a} }} UNION {{ {b} }}\n}} }}\n"
                 f"BIND(EXISTS {{ {_hops(intent.path_a, '?s', '?e', 'c')}{guard(intent.prefix_a, '?e')} }} AS ?ina)\n"
                 f"BIND(EXISTS {{ {_hops(intent.path_b, '?s', '?e', 'd')}{guard(intent.prefix_b, '?e')} }} AS ?inb)\n")
        if intent.mode == "counts":
            query = f"SELECT ?ina ?inb (COUNT(*) AS ?n) WHERE {{\n{pairs}}} GROUP BY ?ina ?inb LIMIT 5"
            parseQuery(query)
            return query, ("ina", "inb", "n")
        query = f"SELECT ?s ?e ?ina WHERE {{\n{pairs}FILTER(?ina != ?inb)\n}} LIMIT {max_rows + 1}"
        parseQuery(query)
        return query, ("s", "e", "ina")
    if isinstance(plan.intent, ExpansionIntent):
        if not named or plan.relations or plan.entities or plan.schemes or not plan.basis.strip():
            raise ValueError("Expansion requires an enumerated scope, no mappings and an explicit basis")
        # Plain literals join the same VALUES block: as subjects they match nothing, so only their incoming
        # edges return. One flat block keeps the endpoint's VALUES pushdown (a nested UNION timed out on Virtuoso).
        nodes = [_iri(node) for node in plan.intent.nodes] + [rdflib.Literal(v).n3() for v in plan.intent.literals or ()]
        query = (f"SELECT DISTINCT ?n ?g ?p ?d ?m WHERE {{\nVALUES ?n {{ {' '.join(nodes)} }}\n{_values('g', scope.graphs)}\n"
                 '{ GRAPH ?g { ?n ?p ?m } BIND("out" AS ?d) } UNION { GRAPH ?g { ?m ?p ?n } BIND("in" AS ?d) }\n'
                 f"}} ORDER BY ?n ?g ?p ?d ?m LIMIT {max_rows + 1}")
        parseQuery(query)
        return query, ("n", "g", "p", "d", "m")
    if isinstance(plan.intent, GraphOccurrenceIntent):
        if not named or plan.relations or plan.entities or not plan.basis.strip():
            raise ValueError("Graph occurrence requires an enumerated scope, no mappings and an explicit basis")
        if len(scope.graphs) > max_rows:
            raise ValueError("Graph occurrence scope exceeds the row bound")
        query = (f"SELECT DISTINCT ?g WHERE {{\n{_values('g', scope.graphs)}\n"
                 f"GRAPH ?g {{ ?s {_iri(plan.intent.predicate)} ?o . }}\n}} LIMIT {max_rows + 1}")
        parseQuery(query)
        return query, ("g",)
    if isinstance(plan.intent, NeighborhoodIntent):
        if scope is not None:
            raise ValueError("Neighborhood inspection is defined only for one plain local graph")
        if plan.relations or plan.entities or not plan.basis.strip():
            raise ValueError("Inspection requires no semantic mappings and an explicit basis")
        anchor = _iri(plan.intent.anchor)
        pattern = (f"{anchor} ?predicate ?neighbor" if plan.intent.direction == "outgoing"
                   else f"?neighbor ?predicate {anchor}")
        query = f"SELECT ?predicate ?neighbor WHERE {{ {pattern} . }} LIMIT {max_rows + 1}"
        parseQuery(query)
        return query, ("predicate", "neighbor")
    validate_intent(plan.intent)
    if not plan.basis.strip():
        raise ValueError("Manual grounding basis required")
    mappings = {b.signature.name: b for b in plan.relations}
    if len(mappings) != len(plan.relations) or set(mappings) != {s.name for s in plan.intent.signatures}:
        raise ValueError("Exactly one binding per declared relation required")
    entities = dict(plan.entities)
    if len(entities) != len(plan.entities) or len(set(entities.values())) != len(entities):
        raise ValueError("Entity mapping must be injective with unique keys")
    for key, iri in plan.entities:
        if not key:
            raise ValueError("Empty entity key")
        _iri(iri)
    for signature in plan.intent.signatures:
        binding = mappings[signature.name]
        expected = {p.name: p.type for p in signature.parameters}
        actual = {p.name: p.type for p in binding.signature.parameters}
        if actual != expected or len(actual) != len(binding.signature.parameters):
            raise ValueError("Grounded signature differs from intent")
        seen = set()
        for s, p, o in binding.triples:
            _iri(p)  # predicates are constants, never arbitrary SPARQL expressions
            if s.startswith("?") and s[1:] in expected and expected[s[1:]] != "entity":
                raise ValueError("A scalar argument cannot occupy an RDF subject position")
            for token in (s, o):
                if token.startswith("?"):
                    if not re.fullmatch(r'\?[A-Za-z_][A-Za-z0-9_]*', token):
                        raise ValueError("Invalid template variable")
                    seen.add(token[1:])
                else:
                    _iri(token)
        sources = {origin[1:] for _, origin, _, _ in binding.conversions or () if origin.startswith("?")}
        if not set(expected) <= seen | sources:
            raise ValueError("Every argument role must occur in the mapping")
        for variable, prefix in binding.guards or ():
            if not re.fullmatch(r'\?[A-Za-z_][A-Za-z0-9_]*', variable) or variable not in seen_tokens(binding):
                raise ValueError("A guard must constrain a variable of the mapping")
            _iri(prefix)
        targets = [target for target, _, _, _ in binding.conversions or ()]
        for target, origin, _, prefix in binding.conversions or ():
            first = next((i for i, t in enumerate(binding.triples) if target in (t[0], t[2])), None)
            # A role used by no triple is bound only by its argument (the anchor constant of a path plan).
            earlier = ({token for t in binding.triples[:first] for token in (t[0], t[2])}
                       | {"?" + n for n in expected} - seen_tokens(binding))
            if (first is None or target[1:] in expected or targets.count(target) != 1 or origin in targets
                    or origin not in earlier):
                raise ValueError("A value map binds a fresh variable from a node bound before its first use")
            _iri(prefix)
        if not named:
            if binding.graphs is not None:
                raise ValueError("Pattern graph sets require an enumerated query scope")
        elif binding.graphs is None or len(binding.graphs) != len(binding.triples):
            raise ValueError("Every pattern of a named_set plan needs an explicit graph set")
        else:
            for graphs in binding.graphs:
                # Section 0 invariant 1: each pattern stays inside the plan's query scope.
                if not graphs or list(graphs) != sorted(set(graphs)) or not set(graphs) <= set(scope.graphs):
                    raise ValueError("Pattern graph set must be a non-empty, sorted subset of the query scope")
    serial = 0
    instances = 0
    witness_slots = []

    def graph_pattern(pattern, label, graphs):
        name = f"g{len(witness_slots)}"
        witness_slots.append((name, label, tuple(graphs)))
        return _values(name, graphs) + f"\nGRAPH ?{name} {{ {pattern} }}"

    def fresh():
        nonlocal serial
        name = f"v{serial}"
        serial += 1
        return name

    def term(value, scope):
        if isinstance(value, Variable):
            return "?" + scope[value.name]
        if isinstance(value, Entity):
            if value.key not in entities:
                raise ValueError("Ungrounded entity constant")
            return _iri(entities[value.key])
        datatype = {str: XSD.string, int: XSD.integer, bool: XSD.boolean}[type(value.value)]
        return rdflib.Literal(value.value, datatype=datatype, normalize=False).n3()

    patterns, filters = [], []

    def walk(node, scope):
        nonlocal instances
        if isinstance(node, All):
            for child in node.items:
                walk(child, scope)
        elif isinstance(node, Exists):
            # Positive existential conjunction can be flattened after fresh renaming.
            walk(node.where, scope | {b.name: fresh() for b in node.bindings})
        elif isinstance(node, Compare):
            left, right = term(node.left, scope), term(node.right, scope)
            if node.operator in ("eq", "ne"):
                expr = f"sameTerm({left}, {right})"
                filters.append(("!" if node.operator == "ne" else "") + expr)
            else:
                op = {"lt": "<", "le": "<=", "gt": ">", "ge": ">="}[node.operator]
                filters.append(f"{left} {op} {right}")
        else:
            binding = mappings[node.symbol]
            substitutions = {a.name: term(a.value, scope) for a in node.arguments}
            for parameter in binding.signature.parameters:
                value = substitutions[parameter.name]
                if parameter.type == "entity":
                    filters.append(f"isIRI({value})")
                else:
                    datatype = {"string": XSD.string, "integer": XSD.integer, "boolean": XSD.boolean}[parameter.type]
                    filters.append(f"isLiteral({value}) && datatype({value}) = {_iri(str(datatype))}")

            def substitute(token):
                if not token.startswith("?"):
                    return _iri(token)
                name = token[1:]
                if name not in substitutions:
                    substitutions[name] = "?" + fresh()
                return substitutions[name]

            instance, instances = instances, instances + 1
            pending = list(binding.conversions or ())
            for index, triple in enumerate(binding.triples):
                for conversion in [c for c in pending if c[0] in (triple[0], triple[2])]:
                    pending.remove(conversion)
                    target, origin, kind, prefix = conversion
                    source, prefix = substitute(origin), rdflib.Literal(prefix).n3()
                    if kind == "iri":
                        filters.append(f"isLiteral({source})")
                        patterns.append(f"BIND(IRI(CONCAT({prefix}, STR({source}))) AS {substitute(target)})")
                    else:
                        filters.append(f"isIRI({source}) && STRSTARTS(STR({source}), {prefix})")
                        patterns.append(f"BIND(STRAFTER(STR({source}), {prefix}) AS {substitute(target)})")
                pattern = " ".join(substitute(t) for t in triple) + " ."
                if named:
                    pattern = graph_pattern(pattern, f"{node.symbol}/{instance}/{index}", binding.graphs[index])
                patterns.append(pattern)
            for variable, prefix in binding.guards or ():
                filters.append(f"STRSTARTS(STR({substitutions[variable[1:]]}), {rdflib.Literal(prefix).n3()})")

    answer = plan.intent.answer
    schemes = dict(plan.schemes or ())
    if len(schemes) != len(plan.schemes or ()) or not isinstance(answer, Project) and schemes or any(
            field not in answer.fields or next(b.type for b in answer.bindings if b.name == field) != "entity" for field in schemes):
        raise ValueError("Schemes apply only to projected entity fields")
    bound = {b.name: fresh() for b in answer.bindings} if isinstance(answer, Project) else {}
    if isinstance(answer, TripleExists):
        pattern = " ".join("?" + fresh() for _ in range(3)) + " ."
        patterns.append(graph_pattern(pattern, "triple_exists/0/0", scope.graphs) if named else pattern)
    else:
        walk(answer.where, bound)
    body = "\n".join(patterns + [f"FILTER({expr})" for expr in filters])
    variables = tuple(bound[field] for field in answer.fields) if isinstance(answer, Project) else ()
    if isinstance(answer, (Boolean, TripleExists)):
        query = "ASK WHERE {\n" + body + "\n}"
    else:
        # Witness graphs are projected beside the semantic fields and regrouped on validation.
        variables += tuple(slot[0] for slot in witness_slots)
        query = "SELECT DISTINCT " + " ".join("?" + v for v in variables)
        query += " WHERE {\n" + body + f"\n}} LIMIT {max_rows + 1}"
    parseQuery(query)
    slots.extend(witness_slots)
    return query, variables


def _witness_graph(cell, allowed):
    # Section 0 invariant 2: a witness outside the pattern's admitted graphs is not evidence.
    if type(cell) is not dict or set(cell) != {"type", "value"} or cell["type"] != "uri" or cell["value"] not in allowed:
        raise ValueError("Witness graph outside the effective query scope")
    return cell["value"]


def _occurrence_answer(request, data):
    scope = request.plan.graph_scope
    if (set(data) != {"head", "results"} or data["head"] != {"vars": ["g"]}
            or type(data["results"]) is not dict or set(data["results"]) != {"bindings"}):
        raise ValueError("Unexpected graph occurrence result shape")
    rows = data["results"]["bindings"]
    if type(rows) is not list or len(rows) > len(scope.graphs):
        raise ValueError("Graph occurrence row bound exceeded")
    graphs = []
    for row in rows:
        if type(row) is not dict or set(row) != {"g"}:
            raise ValueError("Malformed graph occurrence binding")
        graphs.append(_witness_graph(row["g"], scope.graphs))
    if len(set(graphs)) != len(graphs):
        raise ValueError("Duplicate graph occurrence row")
    intent = request.plan.intent
    return GraphOccurrenceAnswer(evidence=EvidenceRef(view=intent.view, key=request.id), predicate=intent.predicate,
                                 scope=scope, graphs=tuple(sorted(graphs)))


def _expansion_answer(request, data):
    nodes, graphs = set(request.plan.intent.nodes), request.plan.graph_scope.graphs
    literals = set(request.plan.intent.literals or ())
    if (set(data) != {"head", "results"} or data["head"] != {"vars": ["n", "g", "p", "d", "m"]}
            or type(data["results"]) is not dict or set(data["results"]) != {"bindings"}):
        raise ValueError("Unexpected expansion result shape")
    rows = data["results"]["bindings"]
    if type(rows) is not list or len(rows) > request.max_rows + 1:
        raise ValueError("Expansion row bound exceeded")
    edges = []
    for row in rows[:request.max_rows]:
        if type(row) is not dict or set(row) != {"n", "g", "p", "d", "m"}:
            raise ValueError("Malformed expansion binding")
        node, predicate = _rdf_term(row["n"], request.id), _rdf_term(row["p"], request.id)
        direction = _rdf_term(row["d"], request.id)
        neighbor = _rdf_term(row["m"], request.id)
        literal = (node.type == "literal" and node.value in literals and node.datatype == str(XSD.string)
                   and node.language is None and direction.value == "in")
        if (not (node.type == "uri" and node.value in nodes or literal) or predicate.type != "uri"
                or direction.type != "literal" or direction.value not in ("out", "in")
                or (direction.value == "in" and neighbor.type == "literal")):
            raise ValueError("Invalid expansion edge")
        edges.append(ExpansionEdge(node=node.value, graph=_witness_graph(row["g"], graphs), predicate=predicate.value,
                                   direction=direction.value, neighbor=neighbor, node_kind="literal" if literal else None))
    if len(set(edges)) != len(edges):
        raise ValueError("Duplicate expansion edge")
    intent = request.plan.intent
    return ExpansionAnswer(evidence=EvidenceRef(view=intent.view, key=request.id), nodes=intent.nodes,
                           edges=tuple(edges), incomplete=len(rows) > request.max_rows)


def _standard(data):
    """Drop result metadata that carries no bindings: SPARQL 1.1 ``head.link`` and the SPARQL JSON note's
    ``results.distinct``/``ordered`` (emitted by Virtuoso). Malformed metadata is still rejected; the raw
    response is retained unchanged by the caller."""
    if not isinstance(data, dict):
        raise ValueError("Expected a SPARQL JSON object")
    data = dict(data)
    head, results = data.get("head"), data.get("results")
    if type(head) is dict and "link" in head:
        if type(head["link"]) is not list or any(type(v) is not str for v in head["link"]):
            raise ValueError("Malformed SPARQL result metadata")
        data["head"] = {k: v for k, v in head.items() if k != "link"}
    if type(results) is dict and set(results) & {"distinct", "ordered"}:
        if any(type(results[k]) is not bool for k in set(results) & {"distinct", "ordered"}):
            raise ValueError("Malformed SPARQL result metadata")
        data["results"] = {k: v for k, v in results.items() if k not in ("distinct", "ordered")}
    return data


def _sample_answer(request, data):
    intent, graph = request.plan.intent, request.plan.graph_scope.graphs[0]
    if (set(data) != {"head", "results"} or data["head"] != {"vars": ["s", "p", "o"]}
            or type(data["results"]) is not dict or set(data["results"]) != {"bindings"}):
        raise ValueError("Unexpected sample result shape")
    rows = data["results"]["bindings"]
    if type(rows) is not list or len(rows) > request.max_rows + 1:
        raise ValueError("Sample row bound exceeded")
    triples = []
    for row in rows[:request.max_rows]:
        if type(row) is not dict or set(row) != {"s", "p", "o"}:
            raise ValueError("Malformed sample binding")
        s, p, o = (_rdf_term(row[k], request.id) for k in ("s", "p", "o"))
        if (s.type == "literal" or p.type != "uri" or intent.predicate not in (None, p.value)
                or intent.object not in (None, o.value if o.type == "uri" else None)):
            raise ValueError("Invalid sample triple")
        triples.append((s, p, o))
    return SampleAnswer(evidence=EvidenceRef(view=intent.view, key=request.id), graph=graph, triples=tuple(triples),
                        incomplete=len(rows) > request.max_rows)


def _inventory_answer(request, data):
    intent, graph = request.plan.intent, request.plan.graph_scope.graphs[0]
    if (set(data) != {"head", "results"} or data["head"] != {"vars": ["k", "n"]}
            or type(data["results"]) is not dict or set(data["results"]) != {"bindings"}):
        raise ValueError("Unexpected inventory result shape")
    rows = data["results"]["bindings"]
    if type(rows) is not list or len(rows) > request.max_rows + 1:
        raise ValueError("Inventory row bound exceeded")
    items = []
    for row in rows[:request.max_rows]:
        if type(row) is not dict or set(row) != {"k", "n"}:
            raise ValueError("Malformed inventory binding")
        key, count = _rdf_term(row["k"], request.id), _rdf_term(row["n"], request.id)
        if (key.type != "uri" or count.type != "literal" or not count.value.isdigit()
                or count.datatype not in (None, "http://www.w3.org/2001/XMLSchema#integer")):
            raise ValueError("Invalid inventory binding")
        items.append((key.value, int(count.value)))
    if len({k for k, _ in items}) != len(items):
        raise ValueError("Duplicate inventory key")
    return InventoryAnswer(evidence=EvidenceRef(view=intent.view, key=request.id), graph=graph, of=intent.of,
                           items=tuple(items), incomplete=len(rows) > request.max_rows)


def _coverage_answer(request, data):
    intent, evidence = request.plan.intent, EvidenceRef(view=request.plan.intent.view, key=request.id)
    names = ["s", "e", "ina"] if intent.mode == "unmatched" else ["ina", "inb", "n"]
    if (set(data) != {"head", "results"} or data["head"] != {"vars": names}
            or type(data["results"]) is not dict or set(data["results"]) != {"bindings"}):
        raise ValueError("Unexpected coverage result shape")
    rows = data["results"]["bindings"]
    bound = 4 if intent.mode != "unmatched" else request.max_rows + 1
    if type(rows) is not list or len(rows) > bound or any(type(r) is not dict or set(r) != set(names) for r in rows):
        raise ValueError("Malformed coverage bindings")

    def flag(cell):  # Engines give EXISTS as a boolean or as 1/0.
        term = _rdf_term(cell, request.id)
        if term.type != "literal" or term.value not in ("true", "false", "1", "0") or term.datatype not in (
                None, "http://www.w3.org/2001/XMLSchema#boolean", "http://www.w3.org/2001/XMLSchema#integer"):
            raise ValueError("Invalid coverage flag")
        return term.value in ("true", "1")
    if intent.mode != "unmatched":
        counts = {}
        for row in rows:
            n = _rdf_term(row["n"], request.id)
            key = (flag(row["ina"]), flag(row["inb"]))
            if n.type != "literal" or not n.value.isdigit() or key in counts or key == (False, False) and intent.mode != "presence":
                raise ValueError("Invalid coverage count")
            counts[key] = int(n.value)
        return CoverageAnswer(evidence=evidence, mode=intent.mode, both=counts.get((True, True), 0),
                              only_a=counts.get((True, False), 0), only_b=counts.get((False, True), 0),
                              neither=counts.get((False, False), 0))
    pairs = []
    for row in rows[:request.max_rows]:
        s, e = _rdf_term(row["s"], request.id), _rdf_term(row["e"], request.id)
        if s.type != "uri" or e.type != "uri":
            raise ValueError("Coverage pairs are IRI pairs")
        pairs.append((s.value, e.value, "a" if flag(row["ina"]) else "b"))
    if len(set(pairs)) != len(pairs):
        raise ValueError("Duplicate coverage pair")
    return CoverageAnswer(evidence=evidence, mode="unmatched", unmatched=tuple(pairs), incomplete=len(rows) > request.max_rows)


def _answer(request, raw, max_rows):
    data = _standard(json.loads(raw))
    if isinstance(request.plan.intent, CoverageIntent):
        return _coverage_answer(request, data)
    if isinstance(request.plan.intent, SampleIntent):
        return _sample_answer(request, data)
    if isinstance(request.plan.intent, InventoryIntent):
        return _inventory_answer(request, data)
    if isinstance(request.plan.intent, ExpansionIntent):
        return _expansion_answer(request, data)
    if isinstance(request.plan.intent, NeighborhoodIntent):
        return _neighborhood_answer(request, data)
    if isinstance(request.plan.intent, GraphOccurrenceIntent):
        return _occurrence_answer(request, data)
    intent = request.plan.intent
    evidence = EvidenceRef(view=intent.view, key=request.id)
    head = data.get("head")
    if (type(head) is not dict or set(head) - {"vars", "link"}
            or ("link" in head and (type(head["link"]) is not list or any(type(v) is not str for v in head["link"])))):
        raise ValueError("Malformed SPARQL result metadata")
    projection = {k: v for k, v in head.items() if k != "link"}
    if isinstance(intent.answer, (Boolean, TripleExists)):
        if set(data) != {"head", "boolean"} or projection not in ({}, {"vars": []}) or type(data["boolean"]) is not bool:
            raise ValueError("Malformed ASK response")
        return Answer(evidence=evidence, columns=(), values=data["boolean"])
    if set(data) != {"head", "results"} or projection != {"vars": list(request.variables)}:
        raise ValueError("Unexpected result projection")
    if not isinstance(data["results"], dict) or set(data["results"]) != {"bindings"}:
        raise ValueError("Malformed SELECT response")
    rows = data["results"]["bindings"]
    if not isinstance(rows, list):
        raise ValueError("Result incomplete or row bound exceeded")
    if len(rows) > max_rows:
        raise RowBoundExceeded("Result incomplete or row bound exceeded")
    inverse = {iri: key for key, iri in request.plan.entities}
    schemes = dict(request.plan.schemes or ())
    kinds = {p.name: p.type for p in intent.answer.bindings}
    slots = []
    if request.plan.graph_scope is not None and request.plan.graph_scope.mode == "named_set":
        _compile(request.plan, request.max_rows, slots)
    if tuple(slot[0] for slot in slots) != request.variables[len(intent.answer.fields):]:
        raise ValueError("Witness graph variables differ from the compiled request")
    normalized, witnessed = [], []
    for row in rows:
        if not isinstance(row, dict) or set(row) != set(request.variables):
            raise ValueError("Missing or unexpected result binding")
        witnessed.append(tuple(_witness_graph(row[name], allowed) for name, _, allowed in slots))
        values = []
        for variable, field in zip(request.variables, intent.answer.fields):
            cell = row[variable]
            if not isinstance(cell, dict) or type(cell.get("value")) is not str:
                raise ValueError("Malformed result cell")
            if kinds[field] == "entity":
                if set(cell) != {"type", "value"} or cell["type"] != "uri":
                    raise ValueError("Unknown or ill-typed result entity")
                if cell["value"] in inverse:
                    values.append(Entity(source=intent.view.source, key=inverse[cell["value"]]))
                elif field in schemes and schemes[field].matches(cell["value"]):
                    _iri(cell["value"])  # Open result: its identity is the scheme-validated IRI itself.
                    values.append(Entity(source=intent.view.source, key=cell["value"]))
                else:
                    raise ValueError("Unknown or ill-typed result entity")
            else:
                expected = {"string": str(XSD.string), "integer": str(XSD.integer), "boolean": str(XSD.boolean)}[kinds[field]]
                if cell.get("type") != "literal" or set(cell) - {"type", "value", "datatype"}:
                    raise ValueError("Ill-typed result literal")
                datatype = cell.get("datatype")
                if datatype != expected:
                    raise ValueError("Result datatype mismatch")
                values.append(Literal(value=_literal_value(cell["value"], datatype)))
        normalized.append(tuple(values))
    if not slots:
        if len(set(normalized)) != len(normalized):
            raise ValueError("DISTINCT result contains duplicate semantic rows")
        normalized.sort(key=lambda row: _json([v.model_dump() for v in row]))
        return Answer(evidence=evidence, columns=intent.answer.fields, values=tuple(normalized))
    if len(set(zip(normalized, witnessed))) != len(normalized):
        raise ValueError("DISTINCT result contains duplicate rows")
    # Graph combinations multiply rows; semantic rows stay distinct and keep every witness graph.
    grouped = {}
    for values, graphs in zip(normalized, witnessed):
        for found, graph in zip(grouped.setdefault(values, [set() for _ in slots]), graphs):
            found.add(graph)
    order = sorted(grouped, key=lambda row: _json([v.model_dump() for v in row]))
    return Answer(evidence=evidence, columns=intent.answer.fields, values=tuple(order),
                  patterns=tuple(slot[1] for slot in slots),
                  witnesses=tuple(tuple(tuple(sorted(found)) for found in grouped[row]) for row in order))


class LocalSource:
    """A single trusted local view, copied at construction; issued requests are single-use."""

    def __init__(self, view: SourceView, graph: Graph, *, max_rows=200, max_bytes=1048576, allow_inspection=False):
        if (type(graph) is not Graph or type(max_rows) is not int or max_rows < 1
                or type(max_bytes) is not int or max_bytes < 1):
            raise ValueError("One plain Graph and a positive row bound required")
        if type(allow_inspection) is not bool or (allow_inspection and len(graph) > 256):
            raise ValueError("Local inspection requires a graph of at most 256 triples")
        self.allow_inspection = allow_inspection
        self.view = SourceView.model_validate_json(view.model_dump_json())
        self._graph = Graph()
        for triple in graph:
            self._graph.add(triple)
        self._snapshot = _snapshot(self._graph, structural=allow_inspection)
        if allow_inspection and len(_json(self._snapshot).encode("utf-8")) > 65536:
            raise ValueError("Local inspection snapshot exceeds 65536 bytes")
        self._source_hash = _hash(_json(self._snapshot))
        self._issued = {}
        self.max_rows = max_rows
        self.max_bytes = max_bytes
        self.query_count = 0

    @property
    def revision(self):
        if _hash(_json(_snapshot(self._graph, structural=self.allow_inspection))) != self._source_hash:
            raise ValueError("Source changed after construction")
        return self._source_hash

    @property
    def triple_count(self):
        return len(self._snapshot)

    @property
    def authorized_scope(self):
        return GraphScope(mode="local")

    @property
    def graph_fingerprints(self):
        return {}

    def _admit_scope(self, plan):
        # Section 0 invariant 1. Subclasses (including HTTP) must qualify graph scoping explicitly.
        if plan.graph_scope is not None and (type(self) is not LocalSource
                                             or not plan.graph_scope.within(self.authorized_scope)):
            raise ValueError("Query scope exceeds the authorized view")

    def _receipt_scope(self, request):
        scope = request.plan.graph_scope
        if scope is None:
            return {}
        return {"scope": {"authorized": self.authorized_scope.model_dump(mode="json"),
                          "query": scope.model_dump(mode="json"),
                          "fingerprints": {graph: self.graph_fingerprints[graph] for graph in scope.graphs}}}

    def prepare(self, plan: GroundedPlan, *, max_rows=None, max_bytes=None) -> CompiledRequest:
        plan = GroundedPlan.model_validate_json(plan.model_dump_json())
        if plan.intent.view != self.view:
            raise ValueError("Unavailable source/view")
        self._admit_scope(plan)
        rows = self.max_rows if max_rows is None else max_rows
        size = self.max_bytes if max_bytes is None else max_bytes
        if (type(rows) is not int or not 1 <= rows <= self.max_rows
                or type(size) is not int or not 1 <= size <= self.max_bytes):
            raise ValueError("Request bounds must tighten source bounds")
        if isinstance(plan.intent, NeighborhoodIntent):
            self._admit_inspection(plan.intent, rows, size)
        query, variables = _compile(plan, rows)
        request = CompiledRequest(id=uuid4().hex, plan=plan, source_sha256=self.revision,
                                  sparql=query, variables=variables, max_rows=rows, max_bytes=size)
        self._issued[request.id] = (request.model_dump_json(), self.max_rows, self.max_bytes)
        return request

    def _admit_inspection(self, intent, rows, size):
        if type(self) is not LocalSource or not self.allow_inspection:
            raise ValueError("Neighborhood inspection is enabled only for qualified local graphs")
        if intent.view != self.view or self.triple_count > 256 or not 1 <= rows <= 64 or not 1 <= size <= 16384:
            raise ValueError("Inspection source/view or resource bound exceeded")
        _iri(intent.anchor)
        anchor = URIRef(intent.anchor)
        if not any(self._graph.triples((anchor, None, None))) and not any(self._graph.triples((None, None, anchor))):
            raise ValueError("Inspection anchor is not known in the authorized view")
        self.revision

    def execute(self, request: CompiledRequest, store) -> Answer | NeighborhoodAnswer:
        if isinstance(request.plan.intent, NeighborhoodIntent):
            self._admit_inspection(request.plan.intent, request.max_rows, request.max_bytes)
        issued = self._issued.get(request.id)
        if issued != (request.model_dump_json(), self.max_rows, self.max_bytes) or request.plan.intent.view != self.view:
            raise ValueError("Unknown, consumed or tampered compiled request")
        self._admit_scope(request.plan)
        if self.revision != request.source_sha256:
            raise ValueError("Source changed after preparation")
        store._begin(request, self._snapshot, **self._receipt_scope(request))
        del self._issued[request.id]
        raw, started = None, time.perf_counter()
        try:
            self.query_count += 1
            raw = self._read(request)
            store._timing(request.id, round((time.perf_counter() - started) * 1000), len(raw.encode("utf-8")))
            if len(raw.encode("utf-8")) > request.max_bytes:
                raw = None
                raise ValueError("Result byte bound exceeded; payload not retained")
            answer = _answer(request, raw, request.max_rows)
            store._finish(request.id, raw, answer)
        except Exception as error:
            store._fail(request.id, raw, str(error))
            raise
        return answer

    def _read(self, request):
        return self._graph.query(request.sparql).serialize(format="json").decode("utf-8")


def parse_local(target, path, fmt):
    """Parse one operator-supplied local RDF file into ``target``; never a URL, and no format that fetches.

    The bytes are read here and handed to rdflib as data, so rdflib never resolves the location itself. The
    file's own URI stays the base for relative IRIs, as when rdflib opens the file. JSON-LD is refused because
    parsing it retrieves remote ``@context`` documents.
    """
    if re.match(r"[A-Za-z][A-Za-z0-9+.-]+:", str(path)):
        raise ValueError("A local RDF file path is required, not a URL")
    if fmt == "json-ld":
        raise ValueError("JSON-LD input is not accepted: parsing it can retrieve remote contexts")
    path = Path(path)
    if not path.is_file():
        raise ValueError("Local RDF file not found")
    return target.parse(data=path.read_bytes(), format=fmt, publicID=path.resolve().as_uri())


def _dataset_snapshot(dataset, graphs):
    # Structural encoding keeps every RDF term exactly (plain and language literals, blank nodes).
    # Blank-node labels are parse-specific, so re-parsed data conservatively reads as changed.
    contexts = {str(graph.identifier): graph for graph in dataset.graphs()}
    return sorted(([iri, _snapshot(contexts[iri], structural=True) if iri in contexts else []] for iri in graphs), key=_json)


class LocalDatasetSource(LocalSource):
    """Trusted local RDF dataset; only the operator-authorized graphs are copied.

    ``named_set`` authorizes exactly its enumerated graphs and every plan must carry an
    enumerated query scope within it. ``endpoint_union`` copies every graph and lets
    unscoped patterns read their union, standing in for an engine-defined default
    dataset: it yields no witness graphs and is never treated as an enumerated set.
    """

    def __init__(self, view: SourceView, dataset: Dataset, authorized: GraphScope, *, max_rows=200, max_bytes=1048576):
        if (type(dataset) is not Dataset or type(authorized) is not GraphScope or authorized.mode == "local"
                or type(max_rows) is not int or max_rows < 1 or type(max_bytes) is not int or max_bytes < 1):
            raise ValueError("One rdflib Dataset, a named_set/endpoint_union authorization and positive bounds required")
        self.allow_inspection = False
        self.view = SourceView.model_validate_json(view.model_dump_json())
        self._authorized = GraphScope.model_validate_json(authorized.model_dump_json())
        union = authorized.mode == "endpoint_union"
        graphs = sorted(str(graph.identifier) for graph in dataset.graphs()) if union else authorized.graphs
        self._dataset = Dataset(default_union=union)
        contexts = {str(graph.identifier): graph for graph in dataset.graphs()}
        for iri in graphs:  # Unauthorized graphs are never copied, so they cannot be read or retained.
            target = self._dataset.graph(URIRef(iri))
            for triple in contexts.get(iri, ()):
                target.add(triple)
        self._graphs = tuple(graphs)
        self._snapshot = _dataset_snapshot(self._dataset, self._graphs)
        self._source_hash = _hash(_json(self._snapshot))
        self._issued = {}
        self.max_rows = max_rows
        self.max_bytes = max_bytes
        self.query_count = 0

    @property
    def revision(self):
        if _hash(_json(_dataset_snapshot(self._dataset, self._graphs))) != self._source_hash:
            raise ValueError("Source changed after construction")
        return self._source_hash

    @property
    def triple_count(self):
        return sum(len(triples) for _, triples in self._snapshot)

    @property
    def authorized_scope(self):
        return self._authorized

    @property
    def graph_fingerprints(self):
        """Per-graph content digests: a change invalidates knowledge whose scope includes that graph."""
        self.revision
        return {} if self._authorized.mode != "named_set" else {
            iri: _hash(_json(triples)) for iri, triples in self._snapshot}

    def _admit_scope(self, plan):
        # Section 0 invariants 1 and 5: an explicit scope is required and must lie in the authorized view.
        if plan.graph_scope is None or not plan.graph_scope.within(self._authorized):
            raise ValueError("Query scope exceeds the authorized view")

    def _read(self, request):
        return self._dataset.query(request.sparql).serialize(format="json").decode("utf-8")
