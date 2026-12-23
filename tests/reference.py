"""Test-only finite model semantics: enumerate assignments, then evaluate formulas.

This deliberately does not implement joins, compilation, grounding or authorization.
Fixture relation extensions and scoped evidence references are explicit test inputs.
"""

import itertools
import json
import operator
from pathlib import Path

from ariadne.ir import (
    All, Boolean, Compare, Entity, Exists, Project,
    Relation, SourceView, Variable, validate_intent,
)


def load_fixture(name="graph"):
    return json.loads((Path(__file__).parent / "fixtures" / f"{name}.json").read_text())


def atom(kind, value, source):
    expected = {"entity": str, "string": str, "integer": int, "boolean": bool}[kind]
    assert type(value) is expected, "Fixture contains an ill-typed value"
    return (kind, source, value) if kind == "entity" else (kind, value)


def evaluate(intent, fixture):
    """Return a bool or set of projected tuples under the explicit finite fixture."""
    validate_intent(intent)
    view = SourceView(**fixture["view"])
    if intent.view != view:
        raise ValueError("Fixture view mismatch")
    relations = fixture["relations"]
    extensions = {}
    domains = {kind: set() for kind in ("entity", "string", "integer", "boolean")}
    for name, table in relations.items():
        rows = set()
        for row in table["rows"]:
            assert len(row) == len(table["types"]) == len(table["roles"])
            values = tuple(atom(kind, value, view.source) for kind, value in zip(table["types"], row))
            rows.add(values)
            for kind, value in zip(table["types"], values):
                domains[kind].add(value)
        extensions[name] = rows
    for signature in intent.signatures:
        if signature.name not in relations:
            raise ValueError("Fixture has no interpretation for relation")
        table = relations[signature.name]
        expected = dict(zip(table["roles"], table["types"]))
        if {p.name: p.type for p in signature.parameters} != expected:
            raise ValueError("Fixture signature mismatch")

    def assignments(bindings):
        for values in itertools.product(*(domains[p.type] for p in bindings)):
            yield dict(zip((p.name for p in bindings), values))

    def value(term, environment):
        if isinstance(term, Variable):
            return environment[term.name]
        if isinstance(term, Entity):
            return atom("entity", term.key, term.source)
        kind = {str: "string", int: "integer", bool: "boolean"}[type(term.value)]
        return atom(kind, term.value, view.source)

    def holds(formula, environment):
        if isinstance(formula, Relation):
            arguments = {a.name: value(a.value, environment) for a in formula.arguments}
            row = tuple(arguments[name] for name in relations[formula.symbol]["roles"])
            return row in extensions[formula.symbol]
        if isinstance(formula, All):
            return all(holds(child, environment) for child in formula.items)
        if isinstance(formula, Exists):
            return any(holds(formula.where, environment | local) for local in assignments(formula.bindings))
        if isinstance(formula, Compare):
            operations = {"eq": operator.eq, "ne": operator.ne, "lt": operator.lt,
                          "le": operator.le, "gt": operator.gt, "ge": operator.ge}
            return operations[formula.operator](value(formula.left, environment), value(formula.right, environment))
        raise AssertionError("Unknown formula")

    if isinstance(intent.answer, Boolean):
        return holds(intent.answer.where, {})
    assert isinstance(intent.answer, Project)
    return {
        tuple(environment[field] for field in intent.answer.fields)
        for environment in assignments(intent.answer.bindings)
        if holds(intent.answer.where, environment)
    }
