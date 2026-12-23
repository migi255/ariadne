"""Authored intents for the finite synthetic contract; no language parser."""

from ariadne.ir import (
    All, Argument, Boolean, Compare, Entity, Exists, Intent, Literal, Origin,
    Parameter, Project, Relation, Signature, SourceView, Variable,
)

VIEW = SourceView(source="synthetic", view="public")
QUESTION = "Which glycans have recorded human associations?"
ORIGIN = Origin(basis="stated", span=(0, len(QUESTION)))

# Declared independently of fixture data: a bad fixture/signature must not agree by construction.
SIGNATURES = {
    "glycan": (("member", "entity"),),
    "explicit_type": (("subject", "entity"), ("class", "entity")),
    "organism": (("subject", "entity"), ("organism", "entity")),
    "recorded_in": (("subject", "entity"), ("record", "entity")),
    "record_organism": (("record", "entity"), ("organism", "entity")),
    "label": (("subject", "entity"), ("text", "string")),
    "mass": (("subject", "entity"), ("value", "integer")),
    "reviewed": (("subject", "entity"), ("value", "boolean")),
}


def variable(name):
    return Variable(name=name)


def entity(key):
    return Entity(source=VIEW.source, key=key)


def relation(symbol, **arguments):
    return Relation(origin=ORIGIN, symbol=symbol, arguments=tuple(
        Argument(name=name, value=value) for name, value in arguments.items()
    ))


def all_of(*items):
    return All(origin=ORIGIN, items=items)


def exists(name, where, kind="entity"):
    return Exists(origin=ORIGIN, bindings=(Parameter(name=name, type=kind),), where=where)


def compare(operator, left, right):
    return Compare(origin=ORIGIN, operator=operator, left=left, right=right)


def project(where, bindings=(("g", "entity"),), fields=("g",)):
    return Project(origin=ORIGIN, bindings=tuple(Parameter(name=n, type=t) for n, t in bindings),
                   where=where, fields=fields)


def intent(answer, symbols, question=QUESTION):
    return Intent(version="0.1", question=question, view=VIEW,
                  signatures=tuple(Signature(name=name, parameters=tuple(
                      Parameter(name=n, type=t) for n, t in SIGNATURES[name]
                  )) for name in symbols), answer=answer)


def direct():
    return intent(project(all_of(
        relation("glycan", member=variable("g")),
        relation("organism", subject=variable("g"), organism=entity("human")),
    )), ("glycan", "organism"))


def contextual():
    return intent(project(all_of(
        relation("glycan", member=variable("g")),
        exists("record", all_of(
            relation("recorded_in", subject=variable("g"), record=variable("record")),
            relation("record_organism", record=variable("record"), organism=entity("human")),
        )),
    )), ("glycan", "recorded_in", "record_organism"))
