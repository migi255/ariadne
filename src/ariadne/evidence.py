"""Checksummed execution receipts and small reusable witness-backed profiles."""

import collections
from datetime import datetime, timedelta, timezone
from contextlib import nullcontext
import json
import logging
import re
from typing import Literal
from uuid import uuid4

from pathlib import Path
import sqlite3

from pydantic import Field, model_serializer, model_validator

import rdflib

from .ir import (CoverageIntent, ExpansionIntent, GraphOccurrenceIntent, GraphScope, Hop, IdentifierScheme, InventoryIntent, NeighborhoodIntent,
                 SampleIntent, Signature, SourceView, _Record)
from .documents import Support, support_valid, support_text_available
from .sparql import (RDFTerm, Answer, CoverageAnswer, ExpansionAnswer, GraphOccurrenceAnswer, InventoryAnswer, NeighborhoodAnswer, SampleAnswer, CompiledRequest,
                     RelationBinding, _answer, _compile, _hash, _json, path_plan, witness_plan)

__all__ = ["EvidenceStore", "Observation", "StructuralObservation", "GraphOccurrenceObservation", "Discovery",
           "Finding", "BridgeFinding", "PathFinding", "ProfileFinding", "CoverageFinding", "Interpretation", "FindingStatus", "describe", "freshness_state"]

# Explicit, additive schema migrations. Each step only adds tables, so earlier records
# stay valid unchanged; read-only opens never migrate, and newer versions are refused.
#   1: receipts may carry a graph "scope" block; observations may be graph_occurrence records.
#   2: findings table (M1a).
#   3: explorations table: one record per exploration decision (M1b).
#   4: interpretations table: semantic meaning linked to structural Findings.
#   5: claims table: supplied structural claims and their checks (D1).
_MIGRATIONS = {1: (), 2: ("findings",), 3: ("explorations",), 4: ("interpretations",), 5: ("claims",)}
SCHEMA_VERSION = max(_MIGRATIONS)
_BASE_TABLES = ("observations", "discoveries", "investigations", "resources", "retrievals")
_TABLES = _BASE_TABLES + tuple(t for step in _MIGRATIONS.values() for t in step)
_DDL = "CREATE TABLE IF NOT EXISTS {} (id TEXT PRIMARY KEY, document TEXT NOT NULL, sha256 TEXT NOT NULL)"
# Maximum age of Findings from a graph-scoped HTTP source, whose freshness rests on change indicators.
INDICATOR_MAX_AGE = 86400


def _indicator_keys(fingerprints, scope):
    """Indicator fingerprints name the exact source identity and one indicator per scope graph."""
    return {key for key, _ in fingerprints} == {"@source", *scope.graphs}


class Observation(_Record):
    """Historical Stage 4 ASK-witness record, kept readable; new seed witnesses are path Findings."""

    id: str
    receipt_id: str
    view: SourceView
    source_sha256: str
    occurs: bool
    status: Literal["valid", "revoked"] = "valid"
    created_at: str


class StructuralObservation(_Record):
    """A receipt-backed sample, with no scientific interpretation or active mapping."""

    kind: Literal["neighborhood"] = "neighborhood"
    validator: Literal["local-neighborhood-v1"] = "local-neighborhood-v1"
    id: str
    receipt_id: str
    view: SourceView
    source_sha256: str
    status: Literal["valid", "revoked"] = "valid"
    created_at: str


class GraphOccurrenceObservation(_Record):
    """Receipt-backed occurrence of one predicate within an enumerated scope.

    Valid only for that scope and those graph fingerprints; no meaning, no claim about
    other graphs, and no authority to widen any later query scope.
    """

    kind: Literal["graph_occurrence"] = "graph_occurrence"
    validator: Literal["local-graph-occurrence-v1"] = "local-graph-occurrence-v1"
    id: str
    receipt_id: str
    view: SourceView
    source_sha256: str
    predicate: str
    scope: GraphScope
    authorized: GraphScope
    fingerprints: tuple[tuple[str, str], ...]
    graphs: tuple[str, ...]
    status: Literal["valid", "revoked"] = "valid"
    created_at: str


class Finding(_Record):
    """Typed structural claim backed by receipts in this store (architecture section 7; M1a: occurrence).

    A Finding never carries semantic meaning, confidence or usage counts. Only its
    supporting evidence, scope, freshness, dependencies, contradictions and revocation
    decide whether it may be reused (charter invariants 7-9).
    """

    kind: Literal["occurrence"] = "occurrence"
    validator: Literal["finding-occurrence-v1"] = "finding-occurrence-v1"
    id: str
    view: SourceView
    predicate: str
    graphs: tuple[str, ...]  # scope graphs with at least one witness of the predicate
    scope: GraphScope
    evidence: Literal["witness", "sampled", "exhaustive"]
    sample: tuple[int, int] | None = None  # (k, n) for sampled evidence
    method: str | None = None
    freshness: Literal["content", "indicator"] = "content"
    fingerprints: tuple[tuple[str, str], ...]
    max_age_seconds: int | None = Field(default=None, ge=1)
    receipts: tuple[str, ...] = Field(min_length=1)
    observation: str | None = None
    dependencies: tuple[str, ...] = ()
    status: Literal["valid", "revoked"] = "valid"
    observed_at: str

    @model_validator(mode="after")
    def _consistent(self):
        if (self.scope.mode != "named_set" or list(self.graphs) != sorted(set(self.graphs))
                or not set(self.graphs) <= set(self.scope.graphs)):
            raise ValueError("Occurrence graphs must be a sorted subset of an enumerated scope")
        if self.evidence == "sampled":
            if not self.method or self.sample is None or not 0 <= self.sample[0] <= self.sample[1] or self.sample[1] < 1:
                raise ValueError("Sampled evidence needs k of n (n >= 1) and a sampling method")
        elif self.sample is not None or self.method is not None:
            raise ValueError("Only sampled evidence records a sample and method")
        if (self.freshness == "indicator") != (self.max_age_seconds is not None):
            raise ValueError("Indicator freshness, and only it, needs a maximum age")
        if self.freshness == "content" and {graph for graph, _ in self.fingerprints} != set(self.scope.graphs):
            raise ValueError("Content fingerprints must cover exactly the scope graphs")
        if self.freshness == "indicator" and not _indicator_keys(self.fingerprints, self.scope):
            raise ValueError("Indicator fingerprints must name the source identity and every scope graph")
        return self

    def claim(self):
        return {"view": self.view, "predicate": self.predicate, "graphs": self.graphs, "scope": self.scope,
                "evidence": self.evidence, "freshness": self.freshness, "fingerprints": self.fingerprints}


class BridgeFinding(_Record):
    """Path between two identifier schemes, witnessed from supplied anchors (M1b).

    Evidence is anchor-scoped: k of n supplied anchors reached the target scheme, with
    k >= 2. It is never exhaustive and makes no claim about other entities. A guard on
    an intermediate node's IRI namespace is kept only when near-miss runs without it
    returned more targets for some anchor.
    """

    kind: Literal["bridge"] = "bridge"
    validator: Literal["finding-bridge-v1"] = "finding-bridge-v1"
    id: str
    view: SourceView
    from_scheme: IdentifierScheme
    to_scheme: IdentifierScheme
    hops: tuple[Hop, ...] = Field(min_length=1, max_length=4)
    guards: tuple[tuple[int, str], ...] = ()
    scope: GraphScope
    evidence: Literal["sampled"] = "sampled"
    sample: tuple[int, int]
    method: Literal["supplied anchors"] = "supplied anchors"
    # "indicator" for a graph-scoped HTTP source: its fingerprints are the source identity and change indicators.
    freshness: Literal["content", "indicator"] = "content"
    fingerprints: tuple[tuple[str, str], ...]
    max_age_seconds: int | None = Field(default=None, ge=1)
    receipts: tuple[str, ...] = Field(min_length=2)
    near_miss: tuple[str, ...] = ()
    dependencies: tuple[str, ...] = ()
    status: Literal["valid", "revoked"] = "valid"
    observed_at: str
    # How the route was found. This bears on answer suitability only, never on structural
    # validity. Records written before ambiguity safety default to an incomplete search.
    run: str | None = None
    search_complete: bool = False
    search_depth: int = 0
    search_notes: tuple[str, ...] = ()
    alternatives: tuple[str, ...] = ()  # Other qualifying routes recorded by the same search.

    @model_validator(mode="after")
    def _consistent(self):
        k, n = self.sample
        if not 2 <= k <= n == len(self.receipts) or (bool(self.guards) != bool(self.near_miss)):
            raise ValueError("A bridge needs k >= 2 supporting anchors of n tested, and near-miss runs exactly when guarded")
        if (self.freshness == "indicator") != (self.max_age_seconds is not None):
            raise ValueError("Indicator freshness, and only it, needs a maximum age")
        covered = (_indicator_keys(self.fingerprints, self.scope) if self.freshness == "indicator"
                   else {g for g, _ in self.fingerprints} == set(self.scope.graphs))
        if (self.scope.mode != "named_set" or not covered
                or any(not set(h.graphs) <= set(self.scope.graphs) for h in self.hops)
                or any(not 1 <= i < len(self.hops) for i, _ in self.guards)):
            raise ValueError("Bridge hops, guards and fingerprints must fit an enumerated scope")
        return self

    def claim(self):
        return {"view": self.view, "from_scheme": self.from_scheme, "to_scheme": self.to_scheme, "hops": self.hops,
                "guards": self.guards, "scope": self.scope, "sample": self.sample, "freshness": self.freshness,
                "fingerprints": self.fingerprints}


class PathFinding(_Record):
    """An operator-configured, role-typed candidate path witnessed for configured seeds in one local graph.

    One supporting seed gives witness-level evidence; k >= 2 of n gives sampled evidence. Neither
    claims the path holds for other entities, and neither carries meaning: meaning belongs to an
    Interpretation. Replaces Stage 4's ASK-witness ``Observation`` records (M1d).
    """

    kind: Literal["path"] = "path"
    validator: Literal["finding-path-v1"] = "finding-path-v1"
    id: str
    view: SourceView
    binding: RelationBinding
    seeds: tuple[tuple[tuple[str, str], ...], ...] = Field(min_length=1, max_length=8)
    scope: GraphScope
    evidence: Literal["witness", "sampled"]
    sample: tuple[int, int]
    freshness: Literal["content"] = "content"
    fingerprints: tuple[tuple[str, str], ...]
    receipts: tuple[str, ...] = Field(min_length=1, max_length=8)
    dependencies: tuple[str, ...] = ()
    status: Literal["valid", "revoked"] = "valid"
    observed_at: str

    @model_validator(mode="after")
    def _consistent(self):
        k, n = self.sample
        if (self.scope.mode != "local" or len(self.fingerprints) != 1 or self.fingerprints[0][0] != "local"
                or not 1 <= k <= n == len(self.receipts) == len(self.seeds)
                or self.evidence != ("witness" if k == 1 else "sampled")):
            raise ValueError("A path Finding needs a local scope, a content fingerprint and k >= 1 supporting seeds of n")
        return self

    def claim(self):
        return {"view": self.view, "binding": self.binding, "seeds": self.seeds, "scope": self.scope,
                "evidence": self.evidence, "sample": self.sample, "fingerprints": self.fingerprints}


RDF_TYPE = "http://www.w3.org/1999/02/22-rdf-syntax-ns#type"
XSD_STRING = "http://www.w3.org/2001/XMLSchema#string"


def _namespace(iri):
    return iri[:max(iri.rfind("/"), iri.rfind("#"), iri.rfind(":")) + 1]


def term_form(term):
    """An observed identifier or value form: an IRI namespace, a literal datatype with a coarse lexical shape, or a
    blank node. A form is an observation about values, never a mapping, an equivalence or a join."""
    if term.type == "uri":
        return "iri " + _namespace(term.value)
    if term.type == "bnode":
        return "bnode"
    shape = re.sub(r"[0-9]+", "9", re.sub(r"[A-Za-z]+", "A", term.value)) if len(term.value) <= 32 else "long text"
    return f"literal {term.datatype}" + (f"@{term.language}" if term.language else "") + f" {shape}"


class ProfileFinding(_Record):
    """What bounded probes observed in one authorized graph: predicates, classes and value forms (E1).

    ``exhaustive`` only when an unfiltered sample read the whole graph within its bound. Otherwise ``sampled``: an
    engine-order prefix plus instance samples of observed classes, not a random sample. Counts are observations in
    those probes, not frequencies in the graph. Anything unobserved is unknown, never absent. Forms (IRI namespaces,
    literal shapes) are observations; they establish no mapping, equivalence or join, which need their own evidence.
    """

    kind: Literal["profile"] = "profile"
    validator: Literal["finding-profile-v1"] = "finding-profile-v1"
    id: str
    view: SourceView
    graph: str
    scope: GraphScope
    evidence: Literal["exhaustive", "sampled"]
    method: str
    triples: int  # distinct triples observed
    predicates: tuple[tuple[str, int, tuple[tuple[str, int], ...]], ...]  # predicate, observations, object forms (top 5)
    classes: tuple[tuple[str, int], ...]
    subject_forms: tuple[tuple[str, int], ...]
    limits: tuple[str, ...]  # truncated probes and observed classes whose instances were not sampled
    # Optional exhaustive inventories (grouped aggregates), each with its own status: "reconciled" (complete, and the
    # predicate counts sum to the graph's measured triple total), "complete" (completed within bounds, not
    # reconciled), "inconsistent" (completed, but the counts do not sum to the measured total) or "incomplete"
    # (row bound reached, or the probe failed; failures are listed in inventory_notes with their receipts).
    inventory_predicates: tuple[tuple[str, int], ...] | None = None
    inventory_classes: tuple[tuple[str, int], ...] | None = None
    inventory_status: tuple[tuple[str, str], ...] = ()
    inventory_notes: tuple[str, ...] = ()
    inventory_failures: tuple[str, ...] = ()  # receipts of inventory probes that failed (refused, timed out, malformed)
    probe_failures: tuple[str, ...] = ()  # receipts of class samples or expansions that failed; each is a limit
    freshness: Literal["content", "indicator"] = "content"
    fingerprints: tuple[tuple[str, str], ...]
    max_age_seconds: int | None = Field(default=None, ge=1)
    receipts: tuple[str, ...] = Field(min_length=1)
    dependencies: tuple[str, ...] = ()
    status: Literal["valid", "revoked"] = "valid"
    observed_at: str

    @model_validator(mode="after")
    def _consistent(self):
        if self.scope != GraphScope(mode="named_set", graphs=(self.graph,)):
            raise ValueError("A profile covers exactly one enumerated graph")
        if (self.freshness == "indicator") != (self.max_age_seconds is not None):
            raise ValueError("Indicator freshness, and only it, needs a maximum age")
        if not (_indicator_keys(self.fingerprints, self.scope) if self.freshness == "indicator"
                else {g for g, _ in self.fingerprints} == {self.graph}):
            raise ValueError("Profile fingerprints must fit its graph")
        if self.evidence == "exhaustive" and self.limits:
            raise ValueError("An exhaustive profile has no limits")
        return self

    def claim(self):
        return {name: getattr(self, name) for name in ("view", "graph", "scope", "evidence", "method", "triples", "predicates",
                                                       "classes", "subject_forms", "limits", "inventory_predicates",
                                                       "inventory_classes", "inventory_status", "inventory_notes",
                                                       "freshness", "fingerprints")}

    def inventory(self, of="predicates"):
        """The exhaustive inventory of ``of`` when it is usable as complete evidence, else None."""
        status = dict(self.inventory_status).get(of)
        items = self.inventory_predicates if of == "predicates" else self.inventory_classes
        return items if status in ("reconciled", "complete") else None

    @model_serializer(mode="wrap")
    def _compatible(self, handler):  # Profiles recorded without an inventory keep their earlier serialized form.
        data = handler(self)
        for key in ("inventory_predicates", "inventory_classes"):
            if data.get(key) is None:
                data.pop(key, None)
        for key in ("inventory_status", "inventory_notes", "inventory_failures", "probe_failures"):
            if not data.get(key):
                data.pop(key, None)
        return data


class Interpretation(_Record):
    """Semantic meaning of a named relation, linked to the structural Finding that realizes it.

    Authority is ``configured`` (a trusted, operator-controlled curated profile, bound to its
    digest) or ``operator`` (an explicit operator decision). A model may be recorded as the
    proposer but can never approve. An Interpretation adds meaning only: it never strengthens
    its Finding's evidence, overrides failed eligibility or widens scope. Replaces the semantic
    part of Stage 4's ``Discovery`` records (M1d).
    """

    kind: Literal["interpretation"] = "interpretation"
    validator: Literal["interpretation-v1"] = "interpretation-v1"
    id: str
    view: SourceView
    relation: Signature
    finding: str
    meaning: str = Field(min_length=1, max_length=1000)
    resource_support: tuple[Support, ...] = ()
    basis: Literal["configured", "operator"]
    profile_sha256: str | None = None
    approved_by: str | None = None
    proposed_by: str | None = None
    status: Literal["valid", "revoked"] = "valid"
    created_at: str

    @model_validator(mode="after")
    def _authority(self):
        if self.basis == "configured" and (not self.profile_sha256 or self.approved_by):
            raise ValueError("Configured meaning is bound to its profile digest, not to a person")
        if self.basis == "operator" and not (self.approved_by and self.approved_by.startswith("operator:")):
            raise ValueError("Only an operator can approve an interpretation")
        return self


def _freshness(fingerprints):
    """Receipts of a graph-scoped HTTP source carry its identity, so only change indicators are available."""
    return "indicator" if any(key == "@source" for key, _ in fingerprints) else "content"


def _max_age(freshness):
    return INDICATOR_MAX_AGE if freshness == "indicator" else None


class CoverageFinding(_Record):
    """Which (start, end) pairs two operator-supplied paths connect, over a stated population.

    The counts are ``exhaustive`` for that population: one grouped aggregate the engine completed. Unmatched pairs
    are examples in engine order unless ``unmatched_complete``. Coverage is structural: it never shows that the
    paths mean the same thing, nor which one a question needs.
    """

    kind: Literal["coverage"] = "coverage"
    validator: Literal["finding-coverage-v1"] = "finding-coverage-v1"
    id: str
    view: SourceView
    scope: GraphScope
    path_a: tuple[Hop, ...]
    path_b: tuple[Hop, ...]
    anchors: tuple[str, ...] = ()  # empty: every pair either path connects within the scope
    # presence: counts are population start nodes (a class's instances or a predicate's subjects in one graph)
    population: tuple[str, Literal["class", "subject_of"], str] | None = None
    prefix_a: str | None = None  # a path's end nodes restricted to this namespace
    prefix_b: str | None = None
    evidence: Literal["exhaustive"] = "exhaustive"
    both: int
    only_a: int
    only_b: int
    neither: int = 0
    unmatched: tuple[tuple[str, str, Literal["a", "b"]], ...] = ()
    unmatched_complete: bool = False
    limits: tuple[str, ...] = ()
    freshness: Literal["content", "indicator"] = "content"
    fingerprints: tuple[tuple[str, str], ...]
    max_age_seconds: int | None = Field(default=None, ge=1)
    receipts: tuple[str, ...] = Field(min_length=1)
    failures: tuple[str, ...] = ()  # a failed unmatched-pair probe; recorded as a limit
    dependencies: tuple[str, ...] = ()
    status: Literal["valid", "revoked"] = "valid"
    observed_at: str

    def claim(self):
        return {name: getattr(self, name) for name in ("view", "scope", "path_a", "path_b", "anchors", "population", "prefix_a",
                                                       "prefix_b", "evidence", "both", "only_a", "only_b", "neither", "unmatched",
                                                       "unmatched_complete", "limits", "freshness", "fingerprints")}

    @model_serializer(mode="wrap")
    def _compatible(self, handler):  # Pair comparisons serialize as before.
        data = handler(self)
        for key in ("population", "prefix_a", "prefix_b"):
            if data.get(key) is None:
                data.pop(key, None)
        if not data.get("neither") and self.population is None:
            data.pop("neither", None)
        return data


class FindingStatus(_Record):
    eligible: bool
    freshness: str
    reasons: tuple[str, ...]
    notes: tuple[str, ...] = ()  # Scoped observations that do not block the use, such as tested-anchor agreement.


def describe(finding: Finding) -> str:
    """Claim wording limited by the evidence class; never universal."""
    if finding.kind == "profile":
        what = (f"{len(finding.predicates)} predicates and {len(finding.classes)} classes in {finding.triples} observed "
                f"triples of {finding.graph}")
        inventory = "".join(f" The {of} inventory is {status}" + (f" ({len(finding.inventory_predicates if of == 'predicates' else finding.inventory_classes or ())} distinct)" if status != "incomplete" else "") + "."
                            for of, status in finding.inventory_status)
        if finding.evidence == "exhaustive":
            return f"Complete within this graph when assessed: {what}. Forms are observations, not mappings or joins.{inventory}"
        return (f"Sampled ({finding.method}): {what}. Counts are observations in these probes, not frequencies; "
                f"anything unobserved is unknown, not absent; {len(finding.limits)} limits recorded. "
                "Forms are observations, not mappings or joins." + inventory)
    if finding.kind == "coverage" and finding.population:
        route = lambda hops, prefix: " then ".join(f"{h.predicate} ({h.direction})" for h in hops) + (f" into {prefix}" if prefix else "")
        graph, kind, iri = finding.population
        who = f"{'instances of ' + iri if kind == 'class' else 'subjects of ' + iri} in {graph}"
        total = finding.both + finding.only_a + finding.only_b + finding.neither
        return (f"Of the {total} {who}: {finding.both} have both path A ({route(finding.path_a, finding.prefix_a)}) and path B "
                f"({route(finding.path_b, finding.prefix_b)}); only A {finding.only_a}; only B {finding.only_b}; neither "
                f"{finding.neither} (exhaustive counts). Structural coverage only: an identifier in two namespaces, or two "
                "routes, are not thereby shown to mean the same thing.")
    if finding.kind == "coverage":
        route = lambda hops: " then ".join(f"{h.predicate} ({h.direction})" for h in hops)
        population = f"the {len(finding.anchors)} supplied start nodes" if finding.anchors else "the authorized scope"
        examples = ("all unmatched pairs are listed" if finding.unmatched_complete
                    else f"{len(finding.unmatched)} unmatched pairs are listed as examples")
        return (f"Over every (start, end) pair either path connects from {population}: path A ({route(finding.path_a)}) "
                f"and path B ({route(finding.path_b)}) both connect {finding.both}; only A {finding.only_a}; only B "
                f"{finding.only_b} (exhaustive counts); {examples}. Structural coverage only: it does not show that the "
                "paths mean the same thing, or which one a question needs.")
    if finding.kind == "path":
        k, n = finding.sample
        return (f"{k} of {n} configured seeds witnessed the configured path for {finding.binding.signature.name} in the "
                f"local graph ({finding.evidence} evidence). Nothing is claimed about other entities or about meaning.")
    if finding.kind == "bridge":
        k, n = finding.sample
        steps = " then ".join((f"value map {h.convert.scheme.name} to {h.convert.to} then " if h.convert else "")
                              + f"{h.predicate} ({h.direction})" for h in finding.hops)
        guards = "".join(f"; intermediate {i} must lie in {prefix}" for i, prefix in finding.guards)
        mapped = (" Each value map is an operator-configured rule, confirmed only where these joins used the converted "
                  "value; it does not establish identity elsewhere." if any(h.convert for h in finding.hops) else "")
        return (f"{k} of {n} supplied {finding.from_scheme.name} anchors reached {finding.to_scheme.name} entities via "
                f"{steps}{guards}.{mapped} Nothing is claimed about other entities or about meaning.")
    graphs = ", ".join(finding.graphs) or "none"
    if finding.evidence == "exhaustive":
        return (f"Within the {len(finding.scope.graphs)} examined graphs, {finding.predicate} has witnesses in exactly: "
                f"{graphs}. Nothing is claimed about graphs outside that scope.")
    if finding.evidence == "witness":
        return (f"{finding.predicate} has at least one witness in: {graphs}. "
                "Other graphs in the scope were not examined for it.")
    k, n = finding.sample
    return (f"{k} of {n} sampled items ({finding.method}) showed {finding.predicate} in: {graphs}. "
            "Nothing is claimed about unsampled data.")


def freshness_state(finding: Finding, current: dict, now: datetime) -> str:
    """Content fingerprints can show "unchanged"; indicators can only fail to detect change (invariant 8)."""
    if any(current.get(graph) != value for graph, value in finding.fingerprints):
        return "changed"
    if finding.freshness == "content":
        return "unchanged"
    if now - datetime.fromisoformat(finding.observed_at) > timedelta(seconds=finding.max_age_seconds):
        return "expired"
    if any(value == "unmeasured" for _, value in finding.fingerprints):
        return "unmeasured"  # No indicator was measured, so not even "no change detected" can be said.
    return "no change detected"


class Discovery(_Record):
    """Historical Stage 4 activation record, kept readable; new activations are Interpretations."""

    id: str
    binding: RelationBinding
    view: SourceView
    source_sha256: str
    observations: tuple[str, ...] = Field(min_length=1)
    profile_sha256: str
    semantic_support: str = Field(min_length=1)
    resource_support: tuple[Support, ...] = ()
    validator: Literal["curated-seed-witness-v1"] = "curated-seed-witness-v1"
    status: Literal["active", "revoked"] = "active"
    created_at: str
    validated_at: str


class EvidenceStore:
    def __init__(self, path, *, read_only=False, clock=None):
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        if read_only:
            self._db = sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)
        else:
            self._db = sqlite3.connect(path)
            self._db.execute("PRAGMA secure_delete=ON")
            self._db.execute("PRAGMA synchronous=FULL")
        version = self._db.execute("PRAGMA user_version").fetchone()[0]
        if version > SCHEMA_VERSION:
            self._db.close()
            raise ValueError("Evidence store schema is newer than this Ariadne version")
        if not read_only:
            for table in ("receipts",) + _BASE_TABLES:
                self._db.execute(_DDL.format(table))
            self._db.commit()
            if version < SCHEMA_VERSION:  # Writes only when upgrading, in one transaction.
                self._db.execute("BEGIN IMMEDIATE")
                try:
                    for step in range(version + 1, SCHEMA_VERSION + 1):
                        for table in _MIGRATIONS[step]:
                            self._db.execute(_DDL.format(table))
                    self._db.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
                    self._db.execute("COMMIT")
                except sqlite3.Error:
                    self._db.execute("ROLLBACK")
                    raise

    def close(self):
        self._db.close()

    def now(self):
        return self._clock()

    def _write(self, identifier, record, *, insert=False, table="receipts", commit=True):
        if table not in ("receipts",) + _TABLES:
            raise ValueError("Unknown evidence table")
        document = _json(record)
        with (self._db if commit else nullcontext()):
            if insert:
                self._db.execute(f"INSERT INTO {table} VALUES (?, ?, ?)", (identifier, document, _hash(document)))
            else:
                changed = self._db.execute(f"UPDATE {table} SET document=?, sha256=? WHERE id=?",
                                           (document, _hash(document), identifier))
                if changed.rowcount != 1:
                    raise ValueError("Missing admission receipt")

    def _begin(self, request, snapshot, scope=None):
        record = {
            "request": request.model_dump(mode="json"), "source": snapshot,
            "engine": ({"name": "sparql-http", "version": "1"} if isinstance(snapshot, dict)
                       else {"name": "rdflib", "version": rdflib.__version__}),
            "raw_result": None, "answer": None, "error": None,
        }
        if scope is not None:
            record["scope"] = scope
        self._write(request.id, record, insert=True)

    def _timing(self, identifier, elapsed_ms, size):
        """Measured execution cost, kept on the receipt beside the evidence; it never affects what the evidence says."""
        record = self.inspect(identifier)
        record["metrics"] = {"elapsed_ms": elapsed_ms, "bytes": size}
        self._write(identifier, record)

    def _finish(self, identifier, raw, answer):
        record = self.inspect(identifier)
        record.update(raw_result=raw, answer=answer.model_dump(mode="json"))
        self._write(identifier, record)
        if getattr(answer, "witnesses", None):
            # Best-effort structural learning: the validated answer is already retained and is never
            # altered. Recording is all-or-nothing; the outcome is kept on the receipt and logged.
            try:
                learning = {"findings": [f.id for f in self._record_findings(identifier)], "error": None}
            except (ValueError, KeyError, TypeError, sqlite3.Error) as error:
                learning = {"findings": [], "error": f"{type(error).__name__}: {error}"}
                logging.getLogger(__name__).warning("Witness Findings not recorded for receipt %s: %s", identifier, error)
            record["learning"] = learning
            self._write(identifier, record)

    def _fail(self, identifier, raw, error):
        record = self.inspect(identifier)
        record.update(raw_result=raw, answer=None, error=error)
        self._write(identifier, record)

    def inspect(self, identifier):
        row = self._db.execute("SELECT document, sha256 FROM receipts WHERE id=?", (identifier,)).fetchone()
        if row is None:
            raise KeyError(identifier)
        document, digest = row
        if _hash(document) != digest:
            raise ValueError("Evidence checksum mismatch")
        record = json.loads(document)
        request = CompiledRequest.model_validate_json(_json(record["request"]))
        if request.id != identifier or _hash(_json(record["source"])) != request.source_sha256:
            raise ValueError("Evidence source/request mismatch")
        answer = None
        if record["answer"] is not None:
            answer_type = {NeighborhoodIntent: NeighborhoodAnswer, GraphOccurrenceIntent: GraphOccurrenceAnswer,
                           ExpansionIntent: ExpansionAnswer, SampleIntent: SampleAnswer, InventoryIntent: InventoryAnswer,
                           CoverageIntent: CoverageAnswer}.get(
                type(request.plan.intent), Answer)
            answer = answer_type.model_validate_json(_json(record["answer"]))
            if answer.evidence.key != identifier or answer.evidence.view != request.plan.intent.view:
                raise ValueError("Evidence answer scope mismatch")
        if (request.plan.graph_scope is None) != ("scope" not in record):
            raise ValueError("Evidence graph scope mismatch")
        if request.plan.graph_scope is not None:
            self._check_scope(record, request, answer)
        return record

    @staticmethod
    def _check_scope(record, request, answer):
        """Re-establish section 0 invariants 1 and 2 from the retained receipt alone."""
        block = record["scope"]
        if type(block) is not dict or set(block) != {"authorized", "query", "fingerprints"}:
            raise ValueError("Malformed evidence graph scope")
        authorized = GraphScope.model_validate_json(_json(block["authorized"]))
        query = GraphScope.model_validate_json(_json(block["query"]))
        if query != request.plan.graph_scope or not query.within(authorized):
            raise ValueError("Evidence query scope exceeds its authorized view")
        expected = {}
        if isinstance(record["source"], dict):
            # A graph-scoped HTTP receipt: its descriptor's configured graph list is the authorized scope, and its
            # fingerprints are that descriptor's identity plus one change indicator per query-scope graph.
            graphs, fingerprints = record["source"].get("graphs"), block["fingerprints"]
            if (query.mode != "named_set" or type(graphs) is not list
                    or authorized.model_dump(mode="json") != {"mode": "named_set", "graphs": graphs}):
                raise ValueError("Remote evidence scope must be the source's configured graph list")
            if (type(fingerprints) is not dict or set(fingerprints) != {"@source", *query.graphs}
                    or fingerprints["@source"] != request.source_sha256
                    or any(type(fingerprints[g]) is not str
                           or not re.fullmatch(r"count:(0|[1-9][0-9]*)|digest:[0-9a-f]{16}|unmeasured", fingerprints[g])
                           for g in query.graphs)):
                raise ValueError("Evidence graph fingerprint mismatch")
            expected = fingerprints
        elif query.mode == "named_set":
            retained = {pair[0]: pair[1] for pair in record["source"]}
            if not set(query.graphs) <= set(retained):
                raise ValueError("Evidence snapshot lacks a query-scope graph")
            expected = {graph: _hash(_json(retained[graph])) for graph in query.graphs}
        if block["fingerprints"] != expected:
            raise ValueError("Evidence graph fingerprint mismatch")
        witnesses = ([answer.graph] if isinstance(answer, (SampleAnswer, InventoryAnswer))
                     else answer.graphs if isinstance(answer, GraphOccurrenceAnswer)
                     else [edge.graph for edge in answer.edges] if isinstance(answer, ExpansionAnswer)
                     else [] if isinstance(answer, CoverageAnswer)  # Its patterns are pinned to the query scope.
                     else [g for row in answer.witnesses or () for found in row for g in found] if answer else [])
        if not set(witnesses) <= set(query.graphs):
            raise ValueError("Witness graph outside the effective query scope")

    def export(self, identifier):
        """Verified, deterministic JSON suitable for inspection outside this process."""
        return _json(self.inspect(identifier)) + "\n"

    def _read(self, table, identifier):
        if table not in _TABLES:
            raise ValueError("Unknown evidence table")
        if table in ("resources", "retrievals", "findings", "explorations", "interpretations", "claims") and not self._db.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone():
            raise KeyError(identifier)  # Read-only inspection of an older database.
        row = self._db.execute(f"SELECT document, sha256 FROM {table} WHERE id=?", (identifier,)).fetchone()
        if row is None:
            raise KeyError(identifier)
        if _hash(row[0]) != row[1]:
            raise ValueError("Knowledge checksum mismatch")
        return json.loads(row[0])

    def _validated_receipt(self, identifier):
        record = self.inspect(identifier)
        # A content snapshot, or a graph-scoped HTTP descriptor whose scope block inspect() has just checked.
        qualified = isinstance(record["source"], dict) and "graphs" in record["source"] and "scope" in record
        if not isinstance(record["source"], list) and not qualified:
            raise ValueError("Reusable evidence requires a qualified source snapshot")
        request = CompiledRequest.model_validate_json(_json(record["request"]))
        query, variables = _compile(request.plan, request.max_rows)
        if query != request.sparql or variables != request.variables or record["error"] is not None:
            raise ValueError("Invalid supporting execution")
        if record["raw_result"] is None or len(record["raw_result"].encode()) > request.max_bytes:
            raise ValueError("Missing or oversized supporting result")
        answer = _answer(request, record["raw_result"], request.max_rows)
        if answer.model_dump(mode="json") != record["answer"]:
            raise ValueError("Supporting answer mismatch")
        return request, answer

    def observation(self, identifier):
        record = self._read("observations", identifier)
        kind = {"neighborhood": StructuralObservation, "graph_occurrence": GraphOccurrenceObservation}.get(
            record.get("kind"), Observation)
        return kind.model_validate_json(_json(record))

    def _observe_graph_occurrence(self, receipt_id):
        request, answer = self._validated_receipt(receipt_id)
        if not isinstance(answer, GraphOccurrenceAnswer):
            raise ValueError("Graph occurrence observation requires a graph occurrence receipt")
        block = self.inspect(receipt_id)["scope"]
        observation = GraphOccurrenceObservation(
            id=uuid4().hex, receipt_id=receipt_id, view=request.plan.intent.view, source_sha256=request.source_sha256,
            predicate=answer.predicate, scope=answer.scope,
            authorized=GraphScope.model_validate_json(_json(block["authorized"])),
            fingerprints=tuple(sorted(block["fingerprints"].items())), graphs=answer.graphs,
            created_at=self.now().isoformat())
        self._write(observation.id, observation.model_dump(mode="json"), insert=True, table="observations")
        return observation

    def eligible_graph_occurrence(self, view, predicate, scope, authorized, fingerprints, *, exclude=()):
        """Latest valid occurrence for this exact scope whose graphs are unchanged and still authorized."""
        if not scope.within(authorized):
            return None
        current = tuple(sorted((graph, fingerprints.get(graph)) for graph in scope.graphs))
        for (identifier,) in self._db.execute("SELECT id FROM observations ORDER BY rowid DESC").fetchall():
            try:
                observation = self.observation(identifier)
                if (not isinstance(observation, GraphOccurrenceObservation) or observation.status != "valid"
                        or observation.id in exclude or observation.view != view or observation.predicate != predicate
                        or observation.scope != scope or observation.fingerprints != current):
                    continue
                request, answer = self._validated_receipt(observation.receipt_id)
                if (request.plan.intent.predicate == predicate and request.plan.graph_scope == scope
                        and answer.graphs == observation.graphs):
                    return observation, answer
            except (ValueError, KeyError, TypeError):
                continue
        return None

    def _observe_neighborhood(self, receipt_id):
        request, answer = self._validated_receipt(receipt_id)
        if not isinstance(answer, NeighborhoodAnswer):
            raise ValueError("Structural observation requires a neighborhood receipt")
        observation = StructuralObservation(id=uuid4().hex, receipt_id=receipt_id, view=request.plan.intent.view,
                                           source_sha256=request.source_sha256, created_at=self.now().isoformat())
        self._write(observation.id, observation.model_dump(mode="json"), insert=True, table="observations")
        return observation

    def eligible_neighborhood(self, intent, revision, max_rows, max_bytes):
        for (identifier,) in self._db.execute("SELECT id FROM observations ORDER BY rowid DESC").fetchall():
            try:
                observation = self.observation(identifier)
                if (not isinstance(observation, StructuralObservation) or observation.status != "valid"
                        or observation.view != intent.view or observation.source_sha256 != revision):
                    continue
                request, answer = self._validated_receipt(observation.receipt_id)
                if (request.plan.intent == intent and request.source_sha256 == revision
                        and request.max_rows == max_rows and request.max_bytes == max_bytes):
                    return observation, answer
            except (ValueError, KeyError, TypeError):
                continue
        return None

    def discoveries(self):
        ids = self._db.execute("SELECT id FROM discoveries ORDER BY rowid").fetchall()
        return tuple(Discovery.model_validate_json(_json(self._read("discoveries", row[0]))) for row in ids)

    def findings(self):
        if not self._db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='findings'").fetchone():
            return ()
        ids = self._db.execute("SELECT id FROM findings ORDER BY rowid").fetchall()
        return tuple(self.finding(row[0]) for row in ids)

    def finding(self, identifier):
        record = self._read("findings", identifier)
        kind = {"bridge": BridgeFinding, "path": PathFinding, "profile": ProfileFinding,
                "coverage": CoverageFinding}.get(record.get("kind"), Finding)
        return kind.model_validate_json(_json(record))

    def _derive_path(self, view, binding, receipts):
        """Recompute a configured path claim from its seed-witness receipts in one local graph."""
        seeds, supported, fingerprints = [], 0, set()
        for identifier in receipts:
            request, answer = self._validated_receipt(identifier)  # Content snapshot only; never a remote descriptor.
            seed = request.plan.entities
            block = self.inspect(identifier).get("scope") or {}
            if (request.plan != witness_plan(view, binding, seed) or seed in seeds or block.get("query") != {"mode": "local", "graphs": []}
                    or block.get("authorized") != {"mode": "local", "graphs": []} or type(answer.values) is not bool):
                raise ValueError("Receipt is not a distinct local witness run of this configured path")
            seeds.append(seed)
            supported += answer.values
            fingerprints.add(request.source_sha256)
        if supported < 1 or len(fingerprints) != 1:
            raise ValueError("A path Finding needs at least one supporting seed in one source state")
        return {"view": view, "binding": binding, "seeds": tuple(seeds), "scope": GraphScope(mode="local"),
                "evidence": "witness" if supported == 1 else "sampled", "sample": (supported, len(seeds)),
                "fingerprints": (("local", fingerprints.pop()),)}

    def _record_path(self, view, binding, receipts):
        claim = self._derive_path(view, binding, receipts)
        finding = PathFinding(id=uuid4().hex, receipts=tuple(receipts), observed_at=self.now().isoformat(), **claim)
        self._write(finding.id, finding.model_dump(mode="json"), insert=True, table="findings")
        return finding

    def interpretations(self):
        if not self._db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='interpretations'").fetchone():
            return ()
        ids = self._db.execute("SELECT id FROM interpretations ORDER BY rowid").fetchall()
        return tuple(Interpretation.model_validate_json(_json(self._read("interpretations", row[0]))) for row in ids)

    def eligible_interpretation(self, relation, source, profile_sha256):
        """The latest Interpretation of this relation whose meaning may be used now, with its Finding."""
        for record in reversed(self.interpretations()):
            if (record.relation == relation and record.view == source.view and record.status == "valid"
                    and self.interpretation_status(record.id, source, profile_sha256).eligible):
                return record, self.finding(record.finding)
        return None

    def _record_interpretation(self, finding_id, relation, meaning, *, basis, profile_sha256=None, approved_by=None,
                               proposed_by=None, resource_support=()):
        """Trusted local callers only: the profile loader (configured) or an operator decision."""
        finding = self.finding(finding_id)
        if finding.kind != "path" or finding.binding.signature != relation:
            raise ValueError("An interpretation must name the relation its path Finding realizes")
        record = Interpretation(id=uuid4().hex, view=finding.view, relation=relation, finding=finding_id, meaning=meaning,
                                resource_support=tuple(resource_support), basis=basis, profile_sha256=profile_sha256,
                                approved_by=approved_by, proposed_by=proposed_by, created_at=self.now().isoformat())
        self._write(record.id, record.model_dump(mode="json"), insert=True, table="interpretations")
        return record

    def interpretation_status(self, identifier, source, profile_sha256):
        """Whether meaning may be used: authority current, support valid, Finding eligible, no rival."""
        try:
            record = Interpretation.model_validate_json(_json(self._read("interpretations", identifier)))
        except (KeyError, ValueError):
            return FindingStatus(eligible=False, freshness="unknown", reasons=("missing or tampered interpretation",))
        reasons = ["revoked"] if record.status != "valid" else []
        if record.basis == "configured" and record.profile_sha256 != profile_sha256:
            reasons.append("curated profile changed")
        if not support_valid(self, record.resource_support, record.view, profile_sha256):
            reasons.append("reviewed document support unavailable or changed")
        structural = self.finding_status(record.finding, source)
        reasons += [f"supporting finding: {reason}" for reason in structural.reasons]
        try:
            finding = self.finding(record.finding)
            if finding.kind != "path" or finding.binding.signature != record.relation or finding.view != record.view:
                reasons.append("relation does not match its realizing finding")
            rivals = [other for other in self.interpretations()
                      if other.id != record.id and other.status == "valid" and other.view == record.view
                      and other.relation.name == record.relation.name and other.finding != record.finding
                      and (other.basis == "operator" or other.profile_sha256 == profile_sha256)  # Current authority only.
                      and self.finding(other.finding).binding != finding.binding]
            if rivals:  # As in Stage 4, competing realizations of one relation stay unresolved.
                reasons.append("competing interpretations realize this relation differently")
        except (KeyError, ValueError):
            reasons.append("realizing finding unavailable")
        notes = (f"meaning rests on {structural.freshness} {getattr(finding, 'evidence', 'unknown')}-level evidence; "
                 "it does not extend the path to other entities",) if not reasons else ()
        return FindingStatus(eligible=not reasons, freshness=structural.freshness, reasons=tuple(reasons), notes=notes)

    def _bridge_runs(self, view, from_scheme, to_scheme, hops, applied, scope, identifiers):
        """Anchor -> (targets, fingerprints) for validated join-witness runs of exactly this path."""
        found = {}
        for identifier in identifiers:
            request, answer = self._validated_receipt(identifier)
            anchor = dict(request.plan.entities).get("anchor", "")
            if (request.plan != path_plan(view, hops, applied, anchor, to_scheme, scope)
                    or not from_scheme.matches(anchor) or anchor in found):
                raise ValueError("Receipt is not a distinct run of this path")
            found[anchor] = ({v[0].key for v in answer.values},
                             tuple(sorted(self.inspect(identifier)["scope"]["fingerprints"].items())))
        return found

    def _derive_bridge(self, view, from_scheme, to_scheme, hops, guards, scope, receipts, near_miss):
        """Recompute a bridge claim from its join-witness runs and, when guarded, its unguarded near-miss runs."""
        def runs(identifiers, applied):
            return self._bridge_runs(view, from_scheme, to_scheme, hops, applied, scope, identifiers)
        strict = runs(receipts, guards)
        fingerprints = {fp for _, fp in strict.values()}
        support = sum(bool(targets) for targets, _ in strict.values())
        if len(fingerprints) != 1 or support < 2:
            raise ValueError("A bridge needs one source state and at least two supporting anchors")
        if guards:  # Keep a guard only when dropping it changed the result for some anchor.
            loose = runs(near_miss, ())
            if ({fp for _, fp in loose.values()} != fingerprints or not set(loose) <= set(strict)
                    or not any(loose[a][0] > strict[a][0] for a in loose)):
                raise ValueError("Near-miss runs do not show the guard matters")
        elif near_miss:
            raise ValueError("Near-miss runs belong only to guarded bridges")
        fingerprints = fingerprints.pop()
        return {"view": view, "from_scheme": from_scheme, "to_scheme": to_scheme, "hops": hops, "guards": guards,
                "scope": scope, "sample": (support, len(strict)), "freshness": _freshness(fingerprints),
                "fingerprints": fingerprints}

    def _record_bridges(self, view, from_scheme, to_scheme, scope, specs, search, run):
        """Record every qualifying route of one search together, each naming the others as alternatives."""
        ids = [uuid4().hex for _ in specs]
        findings = []
        for identifier, spec in zip(ids, specs):
            claim = self._derive_bridge(view, from_scheme, to_scheme, spec["hops"], spec["guards"], scope,
                                        spec["receipts"], spec["near_miss"])
            findings.append(BridgeFinding(
                id=identifier, receipts=tuple(spec["receipts"]), near_miss=tuple(spec["near_miss"]),
                max_age_seconds=_max_age(claim["freshness"]),
                dependencies=tuple(spec["dependencies"]), observed_at=self.now().isoformat(), run=run,
                search_complete=search["complete"], search_depth=search["depth"], search_notes=tuple(search["notes"]),
                alternatives=tuple(i for i in ids if i != identifier), **claim))
        with self._db:
            for finding in findings:
                self._write(finding.id, finding.model_dump(mode="json"), insert=True, table="findings", commit=False)
        return tuple(findings)

    def _run_bridges(self, source, from_scheme, to_scheme, scope):
        """Findings of the latest search for this requirement, newest run first."""
        runs = {}
        for finding in self.findings():
            if (finding.kind == "bridge" and finding.view == source.view and finding.from_scheme == from_scheme
                    and finding.to_scheme == to_scheme and finding.scope == scope):
                runs.setdefault(finding.run, []).append(finding)
        return list(runs.values())[-1] if runs else []

    def bridge_run(self, source, from_scheme, to_scheme, scope):
        """Reusable routes: the latest search's, if it was complete and all its routes are structurally eligible."""
        latest = self._run_bridges(source, from_scheme, to_scheme, scope)
        if latest and all(f.search_complete and self.finding_status(f.id, source).eligible for f in latest):
            return tuple(latest)
        return None

    def answer_routes(self, source, from_scheme, to_scheme, scope):
        """Routes safe to use for an answer, or the reasons none are.

        Every route of the latest search must be answer-eligible. A consumer must still run
        every returned route for its own anchor and abstain if they disagree there:
        agreement on the tested anchors is not equivalence elsewhere.
        """
        latest = self._run_bridges(source, from_scheme, to_scheme, scope)
        statuses = [self.finding_status(f.id, source, use="answer") for f in latest]
        reasons = tuple(dict.fromkeys(r for status in statuses for r in status.reasons))
        if not latest:
            reasons = ("no recorded route",)
        return {"routes": () if reasons else tuple(latest), "reasons": reasons,
                "notes": tuple(dict.fromkeys(n for status in statuses for n in status.notes))}

    def _search_record(self, finding):
        rows = self._db.execute("SELECT id FROM explorations ORDER BY rowid").fetchall()
        final = [e for e in (self._read("explorations", r[0]) for r in rows)
                 if e["run"] == finding.run and e["chosen"]["action"] == "finish"]
        return final[-1]["outcome"] if len(final) == 1 else None

    def _log(self, entry):
        self._write(entry["id"], entry, insert=True, table="explorations")

    def explorations(self, run):
        rows = self._db.execute("SELECT id FROM explorations ORDER BY rowid").fetchall()
        entries = [self._read("explorations", row[0]) for row in rows]
        return tuple(e for e in entries if e["run"] == run)

    def _derive_occurrences(self, receipt_id):
        """Occurrence claims a validated receipt supports, each with the strongest honest evidence class."""
        request, answer = self._validated_receipt(receipt_id)
        scope, block = request.plan.graph_scope, self.inspect(receipt_id).get("scope")
        if scope is None or scope.mode != "named_set" or block is None:
            raise ValueError("Occurrence evidence needs an enumerated graph scope")
        fingerprints = tuple(sorted(block["fingerprints"].items()))
        base = {"view": request.plan.intent.view, "scope": scope, "freshness": _freshness(fingerprints),
                "fingerprints": fingerprints}
        if isinstance(answer, GraphOccurrenceAnswer):  # Complete within scope by construction.
            return [base | {"predicate": answer.predicate, "graphs": answer.graphs, "evidence": "exhaustive"}]
        if not isinstance(answer, Answer) or not answer.witnesses:
            raise ValueError("Receipt carries no witness graphs")
        slots, bindings, found = [], {b.signature.name: b for b in request.plan.relations}, {}
        _compile(request.plan, request.max_rows, slots)
        for position, (_, label, _) in enumerate(slots):
            symbol, _, index = label.split("/")
            if symbol in bindings:  # Rows prove presence where seen; absence elsewhere is unknown.
                predicate = bindings[symbol].triples[int(index)][1]
                found.setdefault(predicate, set()).update(g for row in answer.witnesses for g in row[position])
        return [base | {"predicate": p, "graphs": tuple(sorted(g)), "evidence": "witness"} for p, g in sorted(found.items())]

    def _graph_total(self, identifier, graph):
        """The graph's triple total as measured with this receipt: a local snapshot's size or a remote count indicator."""
        record = self.inspect(identifier)
        if isinstance(record["source"], list):
            return next((len(triples) for name, triples in record["source"] if name == graph), None)
        value = record["scope"]["fingerprints"].get(graph, "")
        return int(value[6:]) if value.startswith("count:") else None

    def _derive_inventory(self, view, graph, scope, receipts, failures):
        """Inventory fields from inventory receipts (successful) and failed inventory receipts, or none at all."""
        found, status, notes = {}, {}, []
        for identifier in receipts:
            request, answer = self._validated_receipt(identifier)
            found[answer.of] = (answer, identifier)
        for identifier in failures:
            record = self.inspect(identifier)
            request = CompiledRequest.model_validate_json(_json(record["request"]))
            intent = request.plan.intent
            if (not isinstance(intent, InventoryIntent) or intent.view != view or request.plan.graph_scope != scope
                    or record["error"] is None or intent.of in found):
                raise ValueError("Receipt is not a failed inventory probe of this graph")
            status[intent.of] = "incomplete"
            notes.append(f"{intent.of} inventory failed ({record['error'][:200]}); receipt {identifier}")
        for of, (answer, identifier) in sorted(found.items()):
            if answer.incomplete:
                status[of] = "incomplete"
                notes.append(f"{of} inventory reached its row bound of {len(answer.items)}; more exist")
            elif of == "predicates" and (total := self._graph_total(identifier, graph)) is not None:
                counted = sum(n for _, n in answer.items)
                status[of] = "reconciled" if counted == total else "inconsistent"
                if counted != total:
                    notes.append(f"predicate counts sum to {counted}, but the graph's measured total is {total}")
            else:
                status[of] = "complete"
        if not status:
            return {}
        items = lambda of: tuple(sorted(found[of][0].items)) if of in found else None  # Canonical, whatever the query order.
        return {"inventory_predicates": items("predicates"), "inventory_classes": items("classes"),
                "inventory_status": tuple(sorted(status.items())), "inventory_notes": tuple(notes)}

    def _derive_profile(self, view, graph, receipts, failures=(), probe_failures=()):
        """Recompute a graph profile from its sample, expansion and inventory receipts, all over exactly this one graph."""
        scope, seen, fingerprints, limits = GraphScope(mode="named_set", graphs=(graph,)), set(), set(), []
        whole, sampled_classes, instances, walked, expanded = False, set(), set(), set(), set()
        inventories = []
        for identifier in receipts:
            request, answer = self._validated_receipt(identifier)
            intent = request.plan.intent
            if (request.plan.graph_scope != scope or intent.view != view
                    or not isinstance(intent, (SampleIntent, ExpansionIntent, InventoryIntent))):
                raise ValueError("Receipt is not a profiling probe of this graph")
            fingerprints.add(tuple(sorted(self.inspect(identifier)["scope"]["fingerprints"].items())))
            if isinstance(answer, InventoryAnswer):
                inventories.append(identifier)
                continue
            if isinstance(answer, SampleAnswer):
                triples = [tuple((t.type, t.value, t.datatype, t.language) for t in row) for row in answer.triples]
                if intent.predicate is None:
                    whole = whole or not answer.incomplete
                    if answer.incomplete:
                        limits.append(f"triple sample truncated at {request.max_rows} rows")
                else:
                    sampled_classes.add(intent.object)
                    instances.update(t[0][1] for t in triples)
                    if answer.incomplete:
                        limits.append(f"only {request.max_rows} instances of {intent.object} sampled; more exist")
            else:
                triples = []
                for e in answer.edges:  # An expanded plain literal is an object; other nodes are IRIs.
                    node = ("literal", e.node, XSD_STRING, None) if e.node_kind else ("uri", e.node, None, None)
                    other = (e.neighbor.type, e.neighbor.value, e.neighbor.datatype, e.neighbor.language)
                    triples.append((node, ("uri", e.predicate, None, None), other) if e.direction == "out"
                                   else (other, ("uri", e.predicate, None, None), node))
                walk = not set(intent.nodes) <= instances  # Not class instances: a structural-walk step.
                (walked if walk else expanded).update(intent.nodes)
                if answer.incomplete:
                    limits.append(f"expansion of {len(intent.nodes)} {'walked nodes' if walk else 'instances'} "
                                  f"truncated at {request.max_rows} rows")
            seen.update(triples)
        for identifier in probe_failures:  # What a failed class sample or expansion could not read is a limit.
            record = self.inspect(identifier)
            request = CompiledRequest.model_validate_json(_json(record["request"]))
            intent = request.plan.intent
            if (request.plan.graph_scope != scope or intent.view != view or record["error"] is None
                    or not (isinstance(intent, SampleIntent) and intent.predicate is not None or isinstance(intent, ExpansionIntent))):
                raise ValueError("Receipt is not a failed class sample or expansion of this graph")
            what = f"instances of {intent.object}" if isinstance(intent, SampleIntent) else f"expansion of {len(intent.nodes)} nodes"
            limits.append(f"{what} could not be read ({record['error'][:200]}); receipt {identifier}")
        if len(fingerprints) != 1:
            raise ValueError("A profile needs one source state")
        term = lambda t: RDFTerm(type=t[0], value=t[1], datatype=t[2], language=t[3])
        predicates, forms, classes, subjects = collections.Counter(), {}, collections.Counter(), collections.Counter()
        for s, p, o in seen:
            predicates[p[1]] += 1
            forms.setdefault(p[1], collections.Counter())[term_form(term(o))] += 1
            subjects[term_form(term(s))] += 1
            if p[1] == RDF_TYPE and o[0] == "uri":
                classes[o[1]] += 1
        exhaustive = whole and len(receipts) - len(inventories) == 1 and not probe_failures
        if not exhaustive:
            limits += [f"instances of {c} not sampled" for c in sorted(set(classes) - sampled_classes)]
        if walked:  # Observed namespaces (class IRIs aside) that no expansion reached; they may hold more.
            reached = {_namespace(n) for n in walked | expanded}
            observed = {_namespace(t[1]) for s, _, o in seen for t in (s, o) if t[0] == "uri" and t[1] not in classes}
            if observed - reached:
                limits.append(f"{len(observed - reached)} observed namespaces not expanded by the walk")
        top = lambda counter, n=None: tuple(sorted(counter.items(), key=lambda kv: (-kv[1], kv[0]))[:n])
        fingerprints = fingerprints.pop()
        return {"view": view, "graph": graph, "scope": scope, "evidence": "exhaustive" if exhaustive else "sampled",
                "method": "whole graph read within the row bound" if exhaustive else
                          "engine-order triple prefix plus instance samples of observed classes, expanded"
                          + (", and a bounded structural walk" if walked else ""),
                "triples": len(seen), "predicates": tuple((p, n, top(forms[p], 5)) for p, n in top(predicates)),
                "classes": top(classes), "subject_forms": top(subjects), "limits": tuple(dict.fromkeys(limits)),
                "freshness": _freshness(fingerprints), "fingerprints": fingerprints,
                **self._derive_inventory(view, graph, scope, inventories, failures)}

    def _derive_coverage(self, view, receipts, failures=()):
        """Recompute a coverage claim: one counts receipt, at most one unmatched-pair receipt or failure, one state."""
        counts, examples, fingerprints, intent = None, None, set(), None
        for identifier in receipts:
            request, answer = self._validated_receipt(identifier)
            if not isinstance(answer, CoverageAnswer) or request.plan.intent.view != view:
                raise ValueError("Receipt is not a coverage probe of this view")
            same = request.plan.intent.model_copy(update={"mode": "presence" if request.plan.intent.population else "counts"})
            if (intent is not None and (same != intent or request.plan.graph_scope != scope)
                    or (examples if answer.mode == "unmatched" else counts) is not None):
                raise ValueError("Coverage receipts must probe one comparison once per mode")
            intent, scope = same, request.plan.graph_scope
            fingerprints.add(tuple(sorted(self.inspect(identifier)["scope"]["fingerprints"].items())))
            counts, examples = (counts, answer) if answer.mode == "unmatched" else (answer, examples)
        limits = []
        for identifier in failures:
            record = self.inspect(identifier)
            failed = CompiledRequest.model_validate_json(_json(record["request"])).plan.intent
            if (examples is not None or not isinstance(failed, CoverageIntent) or failed.mode != "unmatched" or record["error"] is None
                    or failed.model_copy(update={"mode": "presence" if failed.population else "counts"}) != intent):
                raise ValueError("Receipt is not a failed unmatched-pair probe of this comparison")
            limits.append(f"unmatched pairs could not be read ({record['error'][:200]}); receipt {identifier}")
        if counts is None or len(fingerprints) != 1:
            raise ValueError("A coverage Finding needs its counts receipt in one source state")
        if examples is None and not failures:
            limits.append("unmatched pairs were not listed")
        listed = examples.unmatched if examples else ()
        fingerprints = fingerprints.pop()
        return {"view": view, "scope": scope, "path_a": intent.path_a, "path_b": intent.path_b, "anchors": intent.anchors,
                "population": intent.population, "prefix_a": intent.prefix_a, "prefix_b": intent.prefix_b,
                "evidence": "exhaustive", "both": counts.both, "only_a": counts.only_a, "only_b": counts.only_b, "neither": counts.neither,
                "unmatched": listed, "unmatched_complete": examples is not None and not examples.incomplete,
                "limits": tuple(limits), "freshness": _freshness(fingerprints), "fingerprints": fingerprints}

    def _record_coverage(self, view, receipts, failures=()):
        claim = self._derive_coverage(view, receipts, failures)
        finding = CoverageFinding(id=uuid4().hex, receipts=tuple(receipts), failures=tuple(failures),
                                  observed_at=self.now().isoformat(), max_age_seconds=_max_age(claim["freshness"]), **claim)
        self._write(finding.id, finding.model_dump(mode="json"), insert=True, table="findings")
        return finding

    def _record_profile(self, view, graph, receipts, failures=(), probe_failures=()):
        claim = self._derive_profile(view, graph, receipts, failures, probe_failures)
        finding = ProfileFinding(id=uuid4().hex, receipts=tuple(receipts), inventory_failures=tuple(failures),
                                 probe_failures=tuple(probe_failures),
                                 observed_at=self.now().isoformat(), max_age_seconds=_max_age(claim["freshness"]), **claim)
        self._write(finding.id, finding.model_dump(mode="json"), insert=True, table="findings")
        return finding

    def _supported(self, finding):
        try:
            if finding.kind == "coverage":
                return finding.claim() == self._derive_coverage(finding.view, finding.receipts, finding.failures)
            if finding.kind == "profile":
                derived = {"inventory_predicates": None, "inventory_classes": None, "inventory_status": (), "inventory_notes": ()}
                derived |= self._derive_profile(finding.view, finding.graph, finding.receipts, finding.inventory_failures,
                                                finding.probe_failures)
                return finding.claim() == derived
            if finding.kind == "path":
                return finding.claim() == self._derive_path(finding.view, finding.binding, finding.receipts)
            if finding.kind == "bridge":
                return finding.claim() == self._derive_bridge(
                    finding.view, finding.from_scheme, finding.to_scheme, finding.hops, finding.guards, finding.scope,
                    finding.receipts, finding.near_miss)
            return finding.claim() in [c for r in finding.receipts for c in self._derive_occurrences(r)]
        except (ValueError, KeyError, TypeError):
            return False

    def _record_findings(self, receipt_id, *, observation=None, dependencies=()):
        """Record every claim the receipt supports in one transaction, or none of them."""
        recorded, claims = [], self._derive_occurrences(receipt_id)
        with self._db:
            for claim in claims:
                duplicate = claim["evidence"] == "witness" and next(
                    (f for f in self.findings() if f.status == "valid" and f.claim() == claim and self._supported(f)), None)
                if duplicate:  # Repetition is not stronger evidence; keep one record.
                    recorded.append(duplicate)
                    continue
                finding = Finding(id=uuid4().hex, receipts=(receipt_id,), observation=observation,
                                  dependencies=dependencies, observed_at=self.now().isoformat(),
                                  max_age_seconds=_max_age(claim["freshness"]), **claim)
                self._write(finding.id, finding.model_dump(mode="json"), insert=True, table="findings", commit=False)
                recorded.append(finding)
        return recorded

    def _contradicted(self, finding):
        if finding.kind != "occurrence":
            return False
        mine = dict(finding.fingerprints)
        for other in self.findings():
            if (other.id == finding.id or other.kind != "occurrence" or other.status != "valid" or other.view != finding.view
                    or other.predicate != finding.predicate or not self._supported(other)):
                continue
            theirs = dict(other.fingerprints)
            same = {g for g in mine.keys() & theirs.keys() if mine[g] == theirs[g]}
            for full, seen in ((finding, other), (other, finding)):
                if full.evidence == "exhaustive" and any(g in same and g not in full.graphs for g in seen.graphs):
                    return True
        return False

    def finding_status(self, identifier, source, *, use="structural", _seen=()):
        """Eligibility for reuse; every failing condition is reported, none is silently waived."""
        try:
            finding = self.finding(identifier)
        except (KeyError, ValueError):
            return FindingStatus(eligible=False, freshness="unknown", reasons=("missing or tampered finding",))
        reasons = []
        if finding.status != "valid":
            reasons.append("revoked")
        if not self._supported(finding):
            reasons.append("receipts missing, tampered or not supporting this claim and evidence class")
        if getattr(finding, "observation", None):
            try:
                observation = self.observation(finding.observation)
                if observation.status != "valid" or observation.receipt_id not in finding.receipts:
                    reasons.append("supporting observation revoked or mismatched")
            except (KeyError, ValueError):
                reasons.append("supporting observation missing or tampered")
        if finding.view != source.view or not finding.scope.within(source.authorized_scope):
            reasons.append("outside the authorized view")
        freshness = freshness_state(finding, self._current(finding, source), self.now())
        if freshness in ("changed", "expired"):
            reasons.append(f"source {freshness}")
        for dependency in finding.dependencies:
            if dependency in _seen or not self.finding_status(dependency, source, _seen=_seen + (finding.id,)).eligible:
                reasons.append(f"dependency {dependency} ineligible")
        if self._contradicted(finding):
            reasons.append("unresolved contradiction")
        if use == "semantic":
            reasons.append("structural finding only; no approved semantic interpretation")
        notes = []
        if use == "answer" and finding.kind == "bridge":  # Answer suitability, separate from structural validity.
            record = self._search_record(finding) if finding.run else None
            if (record is None or record["search"] != {"complete": finding.search_complete, "depth": finding.search_depth,
                                                       "notes": list(finding.search_notes)}
                    or set(record["findings"]) != {finding.id, *finding.alternatives}):
                reasons.append("search record missing or inconsistent")
            elif not finding.search_complete:
                reasons.append("search incomplete: " + " ".join(finding.search_notes))
            mine = self._route_targets(finding)
            for other_id in finding.alternatives:
                try:
                    other = self.finding(other_id)
                    theirs = self._route_targets(other)
                except (KeyError, ValueError):
                    reasons.append(f"alternative route {other_id} unavailable")
                    continue
                shared = sorted(mine.keys() & theirs.keys())
                if any(mine[a] != theirs[a] for a in shared):
                    reasons.append(f"competing route {other_id} returns different targets on tested anchors")
                else:
                    notes.append(f"agrees with route {other_id} on {len(shared)} tested anchors only; "
                                 "not established as equivalent elsewhere")
        return FindingStatus(eligible=not reasons, freshness=freshness, reasons=tuple(reasons), notes=tuple(notes))

    @staticmethod
    def _current(finding, source):
        """Current fingerprints comparable with the Finding's own; empty when none are trustworthy."""
        if finding.freshness != "content":
            try:  # Only a graph-scoped HTTP source has indicators; any other source reads as changed.
                return getattr(source, "freshness_indicators", {})
            except ValueError:
                return {}
        if finding.scope.mode == "local":  # A copied local snapshot only; a remote descriptor never matches.
            try:
                local = source.authorized_scope.mode == "local" and isinstance(source._snapshot, list)
                return {"local": source.revision} if local else {}
            except (AttributeError, ValueError):
                return {}
        return source.graph_fingerprints

    def _route_targets(self, finding):
        found = self._bridge_runs(finding.view, finding.from_scheme, finding.to_scheme, finding.hops, finding.guards,
                                  finding.scope, finding.receipts)
        return {anchor: targets for anchor, (targets, _) in found.items()}

    def eligible_occurrence(self, source, predicate, scope):
        """Eligible exhaustive occurrence Finding for this exact scope, or None.

        Observations recorded before Findings existed are adopted once; an observation
        already referenced by any Finding is never re-adopted, so revocation and
        contradiction cannot be bypassed.
        """
        for finding in reversed(self.findings()):
            if (finding.kind == "occurrence" and finding.evidence == "exhaustive" and finding.view == source.view
                    and finding.predicate == predicate
                    and finding.scope == scope and self.finding_status(finding.id, source).eligible):
                return finding, self._validated_receipt(finding.receipts[0])[1]
        adopted = {f.observation for f in self.findings() if getattr(f, "observation", None)}
        legacy = self.eligible_graph_occurrence(source.view, predicate, scope, source.authorized_scope,
                                                source.graph_fingerprints, exclude=adopted)
        if legacy:
            finding = self._record_findings(legacy[0].receipt_id, observation=legacy[0].id)[0]
            return finding, legacy[1]
        return None

    def revoke(self, identifier, *, observation=False, finding=False, interpretation=False):
        table = ("interpretations" if interpretation else "findings" if finding
                 else "observations" if observation else "discoveries")
        record = self._read(table, identifier)
        record["status"] = "revoked"
        self._write(identifier, record, table=table)

    def notes(self, identifier):
        run = self._read("investigations", identifier)
        lines = [f"# {run['mode']}: {run['objective']}", f"Source/view: {run['view']}; revision: {run['revision']}",
                 "", "## Observed"]
        for item in run.get("witnesses", []):
            try:
                request, _ = self._validated_receipt(item["receipt"])
                structure = f"Path {request.plan.relations[0].triples}; seeds {dict(request.plan.entities)}."
            except (ValueError, KeyError, TypeError):
                structure = "Supporting receipt is unavailable or invalid; not eligible for reuse."
            lines.append(f"- Witness {item['occurs']}; receipt {item['receipt']}. " + structure
                         + " False means no witness for this test, not general absence.")
        for key in run.get("observations", []):  # Runs recorded before Interpretations existed.
            obs = self.observation(key)
            try:
                request, _ = self._validated_receipt(obs.receipt_id)
                seeds = ", ".join(f"{arg.name}={arg.value.key}" for arg in request.plan.intent.answer.where.arguments)
                structure = f"Path {request.plan.relations[0].triples}; seeds {seeds}."
            except (ValueError, KeyError, TypeError):
                structure = "Supporting receipt is unavailable or invalid; not eligible for reuse."
            lines.append(f"- Witness {obs.occurs}; observation {key} ({obs.status}); receipt {obs.receipt_id}. "
                         + structure + " False means no witness for this test, not general absence.")
        lines += ["", "## Interpreted/validated"]
        for record in self.interpretations():
            if record.id in run.get("interpretations", []) + run["reused"]:
                lines.append(f"- {record.relation.name}: {record.meaning}; interpretation {record.id} ({record.status}, "
                             f"{record.basis} authority); path finding {record.finding}; "
                             f"reviewed resource dependencies {record.resource_support}.")
        for discovery in self.discoveries():  # Historical activations.
            if discovery.id in run.get("discoveries", []) + run["reused"]:
                lines.append(f"- {discovery.binding.signature.name}: {discovery.semantic_support}; "
                             f"discovery {discovery.id} ({discovery.status}); support {discovery.observations}; "
                             f"reviewed resource dependencies {discovery.resource_support}.")
        lines += ["", "## Configured material (claims, not graph observations)"]
        try:
            for excerpt in self._read("retrievals", identifier)["excerpts"]:
                if not support_text_available(self, excerpt):
                    lines.append(f"- Resource {excerpt['resource_id']}: document content expired or removed.")
                    continue
                lines.append(f"- {excerpt['title']} by {excerpt['contributor']} ({excerpt['review']}); "
                             f"resource {excerpt['resource_id']}; digest {excerpt['digest']}; {excerpt['locator']}: {excerpt['text']}")
        except KeyError:
            pass  # Historical Stage 4 run, before document retrieval existed.
        lines += ["", "## Unresolved", *[f"- {name}" for name in run["unresolved"]],
                  "", "## Limits / coverage", f"Stop: {run['stop']}; probes: {run['probes']}; "
                  f"rounds: {run['rounds']}; bytes: {run['bytes']}; bounds: {run['limits']}.",
                  "Only configured seed witnesses and curated conditional meanings were assessed.",
                  "Validation history is retained; current reuse also requires valid dependencies and exact source/profile identity.",
                  f"Execution receipts: {run['receipts']}."]
        return "\n".join(lines) + "\n"
