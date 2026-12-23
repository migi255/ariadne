"""Stage 1 semantic contract. Validation establishes structure, never grounding."""

import re
from typing import Annotated, Literal as Choice

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_serializer, model_validator

__all__ = [
    "SourceView", "EvidenceRef", "Origin", "Parameter", "Signature", "Variable",
    "Literal", "Entity", "Argument", "Relation", "All", "Exists", "Compare",
    "Project", "Boolean", "TripleExists", "Intent", "NeighborhoodIntent", "GraphScope", "GraphOccurrenceIntent",
    "IdentifierScheme", "ValueMap", "Hop", "ExpansionIntent", "SampleIntent", "InventoryIntent", "Requirement", "parse_intent", "validate_intent",
]

_Name = Annotated[str, StringConstraints(pattern=r"^[A-Za-z_][A-Za-z0-9_]*$")]
_Text = Annotated[str, StringConstraints(min_length=1)]
_ValueType = Choice["entity", "string", "integer", "boolean"]
IRI_PATTERN = r'[A-Za-z][A-Za-z0-9+.-]*:[^\s<>"{}|^`\\]*'


class _Record(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class SourceView(_Record):
    """Opaque source/view identity; not an authorization decision."""

    source: _Text
    view: _Text


class EvidenceRef(_Record):
    """A scoped reference, not a claim that the evidence exists or is sufficient."""

    view: SourceView
    key: _Text


class Origin(_Record):
    """Claimed interpretation origin and half-open character span in the question."""

    basis: Choice["stated", "inferred"]
    span: tuple[int, int]


class Parameter(_Record):
    name: _Name
    type: _ValueType


class Signature(_Record):
    """Proposed semantic relation signature, including unary populations."""

    name: _Name
    parameters: Annotated[tuple[Parameter, ...], Field(min_length=1)]


class Variable(_Record):
    op: Choice["var"] = "var"
    name: _Name


class Literal(_Record):
    op: Choice["literal"] = "literal"
    value: str | int | bool

    def __eq__(self, other):
        # Python's True == 1 must not collapse differently typed IR terms.
        return (isinstance(other, Literal) and type(self.value) is type(other.value)
                and self.value == other.value)

    def __hash__(self):
        return hash((type(self.value), self.value))


class Entity(_Record):
    op: Choice["entity"] = "entity"
    source: _Text
    key: _Text


_Term = Annotated[Variable | Literal | Entity, Field(discriminator="op")]


class Argument(_Record):
    name: _Name
    value: _Term


class _Attributed(_Record):
    origin: Origin


class Relation(_Attributed):
    op: Choice["rel"] = "rel"
    symbol: _Name
    arguments: Annotated[tuple[Argument, ...], Field(min_length=1)]


class All(_Attributed):
    op: Choice["all"] = "all"
    items: Annotated[tuple["_Formula", ...], Field(min_length=1)]


class Exists(_Attributed):
    op: Choice["exists"] = "exists"
    bindings: Annotated[tuple[Parameter, ...], Field(min_length=1)]
    where: "_Formula"


class Compare(_Attributed):
    op: Choice["compare"] = "compare"
    operator: Choice["eq", "ne", "lt", "le", "gt", "ge"]
    left: _Term
    right: _Term


_Formula = Annotated[Relation | All | Exists | Compare, Field(discriminator="op")]


class Project(_Attributed):
    """Distinct, unordered tuples over declared variables satisfying where."""

    op: Choice["project"] = "project"
    bindings: Annotated[tuple[Parameter, ...], Field(min_length=1)]
    where: _Formula
    fields: Annotated[tuple[_Name, ...], Field(min_length=1)]


class Boolean(_Attributed):
    op: Choice["boolean"] = "boolean"
    where: _Formula


class TripleExists(_Attributed):
    """Any RDF triple in the configured effective graph; no scope or term overrides."""

    op: Choice["triple_exists"] = "triple_exists"


class Intent(_Record):
    version: Choice["0.1"]
    question: _Text
    view: SourceView
    signatures: tuple[Signature, ...]
    answer: Annotated[Project | Boolean | TripleExists, Field(discriminator="op")]


class NeighborhoodIntent(_Record):
    """Local structural inspection, deliberately outside the Ask proposal contract."""

    version: Choice["0.1"] = "0.1"
    op: Choice["inspect_neighborhood"] = "inspect_neighborhood"
    view: SourceView
    anchor: Annotated[str, StringConstraints(min_length=1, max_length=2048)]
    direction: Choice["outgoing", "incoming"]


class GraphScope(_Record):
    """RDF dataset scope (docs/GRAPH_SCOPE_PROPOSAL.md section 0); membership is never inferred.

    ``local`` is one configured plain graph. ``named_set`` enumerates sorted, unique graph
    IRIs. ``endpoint_union`` is an engine-defined default dataset whose membership is
    opaque, so it is never treated as equal to, or as containing, an enumerated set.
    """

    mode: Choice["local", "named_set", "endpoint_union"]
    graphs: tuple[_Text, ...] = ()

    @model_validator(mode="after")
    def _enumerated(self):
        if self.mode != "named_set":
            if self.graphs:
                raise ValueError("Only named_set enumerates graphs")
        elif not self.graphs or list(self.graphs) != sorted(set(self.graphs)):
            raise ValueError("named_set requires sorted, unique graph IRIs")
        elif not all(re.fullmatch(IRI_PATTERN, graph) for graph in self.graphs):
            raise ValueError("Graph names must be absolute, safely serializable IRIs")
        return self

    def within(self, authorized: "GraphScope") -> bool:
        """Subset test. Opaque modes contain only themselves; no equivalence is assumed."""
        return self.mode == authorized.mode and set(self.graphs) <= set(authorized.graphs)


class GraphOccurrenceIntent(_Record):
    """Runtime structural probe: which graphs of an enumerated scope contain a predicate."""

    version: Choice["0.1"] = "0.1"
    op: Choice["graph_occurrence"] = "graph_occurrence"
    view: SourceView
    predicate: Annotated[str, StringConstraints(min_length=1, max_length=2048)]


class IdentifierScheme(_Record):
    """Operator-supplied IRI convention for one entity type: an absolute prefix and a local-part pattern."""

    name: _Name
    prefix: Annotated[str, StringConstraints(min_length=1, max_length=512)]
    local: str = r"[^\s<>\"{}|^`\\]+"

    @model_validator(mode="after")
    def _valid(self):
        if not re.fullmatch(IRI_PATTERN, self.prefix):
            raise ValueError("Scheme prefix must be an absolute, safely serializable IRI prefix")
        re.compile(self.local)
        return self

    def matches(self, iri: str) -> bool:
        return iri.startswith(self.prefix) and re.fullmatch(self.local, iri[len(self.prefix):]) is not None


class ValueMap(_Record):
    """Operator-configured correspondence between a literal and an IRI: lexical form L <-> scheme prefix + L.

    It is a rule to test, never evidence: a converted value counts only where a following hop joins on it.
    ``to="iri"`` turns a literal into the IRI; ``to="literal"`` turns a scheme IRI into its local part as a
    plain (xsd:string) literal, which then matches only plain literals.
    """

    scheme: IdentifierScheme
    to: Choice["iri", "literal"]


class Hop(_Record):
    """One step of a discovered path: a predicate, its direction and the graphs that may hold it.

    ``convert``, when set, applies a value map to the step's start node before the predicate is followed.
    """

    predicate: Annotated[str, StringConstraints(pattern=IRI_PATTERN)]
    direction: Choice["out", "in"]
    graphs: Annotated[tuple[_Text, ...], Field(min_length=1)]
    convert: ValueMap | None = None

    @model_validator(mode="after")
    def _convertible(self):
        if self.convert and self.convert.to == "literal" and self.direction != "in":
            raise ValueError("A literal can only be the object of a triple, so it starts only an incoming hop")
        return self

    @model_serializer(mode="wrap")
    def _compatible(self, handler):
        data = handler(self)  # Hops without a value map serialize as before.
        if data.get("convert") is None:
            data.pop("convert", None)
        return data


class ExpansionIntent(_Record):
    """Runtime structural probe: edges of the given IRIs, in both directions, within an enumerated scope.

    ``literals`` (plain literals, by lexical form) add their incoming edges: values produced by a value map.
    """

    version: Choice["0.1"] = "0.1"
    op: Choice["expand"] = "expand"
    view: SourceView
    nodes: Annotated[tuple[Annotated[str, StringConstraints(pattern=IRI_PATTERN)], ...], Field(max_length=64)]
    literals: tuple[Annotated[str, StringConstraints(min_length=1, max_length=512)], ...] | None = None

    @model_validator(mode="after")
    def _canonical(self):
        literals = self.literals or ()
        if (list(self.nodes) != sorted(set(self.nodes)) or list(literals) != sorted(set(literals))
                or self.literals == () or not 1 <= len(self.nodes) + len(literals) <= 64):
            raise ValueError("Expansion needs 1-64 sorted, unique nodes and literals")
        return self

    @model_serializer(mode="wrap")
    def _compatible(self, handler):
        data = handler(self)  # Expansions without literals serialize as before.
        if data.get("literals") is None:
            data.pop("literals", None)
        return data


class SampleIntent(_Record):
    """Runtime structural probe: up to a bound of one graph's triples, optionally with a fixed predicate and object.

    The query streams triples in engine order with no ordering, grouping or DISTINCT, so its cost stays near the
    bound. The rows are a sample, not a random one, and an incomplete sample says nothing about what it missed.
    """

    version: Choice["0.1"] = "0.1"
    op: Choice["sample"] = "sample"
    view: SourceView
    predicate: Annotated[str, StringConstraints(pattern=IRI_PATTERN)] | None = None
    object: Annotated[str, StringConstraints(pattern=IRI_PATTERN)] | None = None

    @model_validator(mode="after")
    def _fixed(self):
        if self.object is not None and self.predicate is None:
            raise ValueError("A fixed object needs a fixed predicate")
        return self


class InventoryIntent(_Record):
    """Runtime structural probe: every distinct predicate (or class) of one graph with its triple count.

    One grouped aggregate over the whole graph. It is exhaustive only if the engine completes it within the
    source's time and row bounds; its cost depends on the engine, so it runs only when explicitly requested.
    """

    version: Choice["0.1"] = "0.1"
    op: Choice["inventory"] = "inventory"
    view: SourceView
    of: Choice["predicates", "classes"] = "predicates"


class CoverageIntent(_Record):
    """Runtime structural probe: which (start, end) node pairs two operator-supplied paths connect.

    The population is every pair either path connects within the scope, or only those whose start is one of
    ``anchors``. ``counts`` is one grouped aggregate over that whole population (both, only A, only B); ``unmatched``
    lists, up to the row bound and in engine order, pairs that only one path connects. Coverage is structural only:
    it never shows that the two paths mean the same thing.

    ``presence`` instead counts the start nodes of an explicit ``population`` (the instances of a class, or the subjects
    of a predicate, in one graph) by whether path A and path B reach anything from them, neither included; there
    ``unmatched`` lists start nodes that only one path serves. ``prefix_a`` / ``prefix_b`` restrict a path's end nodes
    to a namespace, so one cross-reference predicate can be compared across two target namespaces.
    """

    version: Choice["0.1"] = "0.1"
    op: Choice["coverage"] = "coverage"
    view: SourceView
    path_a: Annotated[tuple[Hop, ...], Field(min_length=1, max_length=4)]
    path_b: Annotated[tuple[Hop, ...], Field(min_length=1, max_length=4)]
    anchors: Annotated[tuple[Annotated[str, StringConstraints(pattern=IRI_PATTERN)], ...], Field(max_length=64)] = ()
    mode: Choice["counts", "unmatched", "presence"] = "counts"
    population: tuple[Annotated[str, StringConstraints(pattern=IRI_PATTERN)], Choice["class", "subject_of"],
                      Annotated[str, StringConstraints(pattern=IRI_PATTERN)]] | None = None  # (graph, kind, IRI)
    prefix_a: Annotated[str, StringConstraints(pattern=IRI_PATTERN)] | None = None
    prefix_b: Annotated[str, StringConstraints(pattern=IRI_PATTERN)] | None = None

    @model_validator(mode="after")
    def _comparable(self):
        if ((self.path_a, self.prefix_a) == (self.path_b, self.prefix_b) or any(h.convert for h in self.path_a + self.path_b)
                or (self.mode == "presence") != (self.population is not None) and self.mode != "unmatched"):
            raise ValueError("Coverage compares two different paths of plain predicate hops; presence needs a population")
        if list(self.anchors) != sorted(set(self.anchors)):
            raise ValueError("Coverage anchors must be sorted and unique")
        return self

    @model_serializer(mode="wrap")
    def _compatible(self, handler):  # Pair comparisons without the presence options serialize as before.
        data = handler(self)
        for key in ("population", "prefix_a", "prefix_b"):
            if data.get(key) is None:
                data.pop(key, None)
        return data


class Requirement(_Record):
    """Unresolved obligation at a structural path; no lifecycle or resolution claim."""

    kind: Choice["relation_binding", "entity_identity", "interpretation", "graph_occurrence", "bridge"]
    target: str


# Resolve recursive formula annotations for direct construction as well as JSON input.
All.model_rebuild()
Exists.model_rebuild()


def validate_intent(intent: Intent) -> tuple[Requirement, ...]:
    """Check types, lexical scope and finite-range binding; return open obligations.

    All signatures and entity constants remain proposals. Success is not permission
    to execute, proof of meaning, or verification of referenced source data.
    """
    requirements: list[Requirement] = []
    used: set[str] = set()

    def reject(message: str) -> None:
        raise ValueError(message)

    def names(items):
        result = {item.name: item for item in items}
        if len(result) != len(items):
            reject("Duplicate name")
        return result

    signatures = names(intent.signatures)
    for signature in signatures.values():
        names(signature.parameters)

    def require(kind, path):
        requirements.append(Requirement(kind=kind, target=path))

    def origin(node, path):
        start, end = node.origin.span
        if not 0 <= start < end <= len(intent.question):
            reject(f"Invalid question span at {path}")
        if node.origin.basis == "inferred":
            require("interpretation", path)

    def extend(scope, bindings):
        new = names(bindings)
        if scope.keys() & new.keys():
            reject("Variable shadowing is unsupported")
        return scope | {name: item.type for name, item in new.items()}

    def term(value, scope, path):
        if isinstance(value, Variable):
            if value.name not in scope:
                reject(f"Unbound variable at {path}: {value.name}")
            return scope[value.name]
        if isinstance(value, Entity):
            if value.source != intent.view.source:
                reject(f"Entity outside source at {path}")
            require("entity_identity", path)
            return "entity"
        return {str: "string", int: "integer", bool: "boolean"}[type(value.value)]

    def formula(node, scope, path):
        origin(node, path)
        if isinstance(node, Relation):
            if node.symbol not in signatures:
                reject(f"Undeclared relation: {node.symbol}")
            used.add(node.symbol)
            expected = names(signatures[node.symbol].parameters)
            actual = names(node.arguments)
            if expected.keys() != actual.keys():
                reject(f"Wrong argument roles for {node.symbol}")
            require("relation_binding", path)
            for name, argument in actual.items():
                if term(argument.value, scope, f"{path}.arguments.{name}") != expected[name].type:
                    reject(f"Argument type mismatch: {node.symbol}.{name}")
            return {arg.value.name for arg in actual.values() if isinstance(arg.value, Variable)}
        if isinstance(node, Compare):
            left = term(node.left, scope, path + ".left")
            right = term(node.right, scope, path + ".right")
            if left != right or (node.operator not in ("eq", "ne") and left != "integer"):
                reject(f"Unsupported comparison types at {path}")
            return set()
        if isinstance(node, All):
            bound = set()
            for index, child in enumerate(node.items):
                bound |= formula(child, scope, f"{path}.items[{index}]")
            return bound
        nested = extend(scope, node.bindings)
        bound = formula(node.where, nested, path + ".where")
        check_range(node.bindings, bound)
        return bound - {binding.name for binding in node.bindings}

    def check_range(bindings, bound):
        if any(binding.name not in bound for binding in bindings):
            reject("Each binding must occur in a positive relation, not only a comparison")

    answer = intent.answer
    origin(answer, "answer")
    if isinstance(answer, TripleExists):
        if signatures:
            reject("Triple existence does not accept semantic signatures")
        return tuple(requirements)
    scope = extend({}, answer.bindings) if isinstance(answer, Project) else {}
    bound = formula(answer.where, scope, "answer.where")
    if isinstance(answer, Project):
        check_range(answer.bindings, bound)
        if len(set(answer.fields)) != len(answer.fields) or not set(answer.fields) <= scope.keys():
            reject("Projection fields must be unique variables bound at projection scope")
    if used != signatures.keys():
        reject("Unused relation signature")
    return tuple(requirements)


def parse_intent(text: str) -> Intent:
    """Parse versioned JSON and enforce the Stage 1 structural contract."""
    intent = Intent.model_validate_json(text)
    validate_intent(intent)
    return intent
