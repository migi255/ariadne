"""Graph scope as a runtime boundary (docs/GRAPH_SCOPE_PROPOSAL.md sections 0 and 12); offline."""

import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from rdflib import Dataset, URIRef

from ariadne.evidence import SCHEMA_VERSION, EvidenceStore
from ariadne.exploration import observe_graph_occurrence, scope_binding
from ariadne.http_source import HttpSource
from ariadne.ir import (Argument, GraphOccurrenceIntent, GraphScope, Intent, Origin, Parameter, Project, Relation, Requirement,
                        Signature, SourceView, Variable)
from ariadne.sparql import GroundedPlan, LocalDatasetSource, LocalSource, RelationBinding


VIEW = SourceView(source="synthetic-multigraph", view="authorized-data")
QUESTION = "Which glycans have both a recorded sequence and a resource entry?"
ORIGIN = Origin(basis="stated", span=(0, len(QUESTION)))
SEQUENCE, ENTRY, AUDIT = "urn:p:sequence", "urn:p:entry", "urn:p:audit"
DATA = GraphScope(mode="named_set", graphs=("urn:g:entries", "urn:g:partner", "urn:g:sequences", "urn:g:structure"))
NARROW = GraphScope(mode="named_set", graphs=("urn:g:entries", "urn:g:sequences", "urn:g:structure"))
UNION = GraphScope(mode="endpoint_union")
SIGNATURE = Signature(name="sequenced_entry", parameters=(Parameter(name="glycan", type="entity"),))
BINDING = RelationBinding(signature=SIGNATURE, triples=(("?glycan", SEQUENCE, "?seq"), ("?glycan", ENTRY, "?entry")))
INTENT = Intent(version="0.1", question=QUESTION, view=VIEW, signatures=(SIGNATURE,), answer=Project(
    origin=ORIGIN, bindings=(Parameter(name="g", type="entity"),), fields=("g",),
    where=Relation(origin=ORIGIN, symbol="sequenced_entry", arguments=(Argument(name="glycan", value=Variable(name="g")),))))
ENTITIES = tuple((f"glycan{n}", f"urn:e:glycan{n}") for n in (1, 2, 3, 9))


def fixture():
    dataset = Dataset()
    dataset.parse(Path(__file__).parent / "fixtures" / "graph_scope.trig", format="trig")
    return dataset


def plan(binding, scope):
    return GroundedPlan(intent=INTENT, relations=(binding,), entities=ENTITIES, basis="Graph-scope test", graph_scope=scope)


def keys(answer):
    return [row[0].key for row in answer.values]


def uri(value):
    return {"type": "uri", "value": value}


class GraphScopeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "evidence.sqlite"
        self.dataset = fixture()
        self.source = LocalDatasetSource(VIEW, self.dataset, DATA)
        self.store = EvidenceStore(self.path)
        self.addCleanup(self.store.close)

    def run_plan(self, grounded, source=None):
        source = source or self.source
        return source.execute(source.prepare(grounded), self.store)

    def grounded(self, source=None):
        source = source or self.source
        for predicate in (SEQUENCE, ENTRY):
            observe_graph_occurrence(source, self.store, predicate, DATA)
        return scope_binding(BINDING, source, self.store, DATA)["binding"]

    def receipts(self):
        return self.store._db.execute("SELECT COUNT(*) FROM receipts").fetchone()[0]

    def test_fixture_reproduces_observed_traits_and_only_authorized_graphs_are_copied(self):
        graphs = {str(g.identifier): g for g in self.dataset.graphs()}
        glycan1 = URIRef("urn:e:glycan1")
        self.assertEqual(sum(any(graphs[g].triples((glycan1, None, None))) for g in DATA.graphs), 4)
        self.assertEqual(sorted(g for g in DATA.graphs if any(graphs[g].triples((None, URIRef(SEQUENCE), None)))),
                         ["urn:g:sequences", "urn:g:structure"])
        declared = next(graphs["urn:g:void"].objects(URIRef("urn:g:structure"), URIRef("urn:void:triples")))
        self.assertEqual((declared.toPython(), len(graphs["urn:g:structure"])), (999, 4))
        self.assertEqual([iri for iri, _ in self.source._snapshot], list(DATA.graphs))
        self.assertEqual(self.source.triple_count, sum(len(graphs[g]) for g in DATA.graphs))
        self.assertNotIn("glycan9", json.dumps(self.source._snapshot))

    def test_scope_records_and_subset_rules(self):
        for bad in ({"mode": "named_set"}, {"mode": "named_set", "graphs": ("urn:g:b", "urn:g:a")},
                    {"mode": "named_set", "graphs": ("urn:g:a", "urn:g:a")}, {"mode": "named_set", "graphs": ("not an iri",)},
                    {"mode": "endpoint_union", "graphs": ("urn:g:a",)}, {"mode": "local", "graphs": ("urn:g:a",)}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                GraphScope(**bad)
        self.assertTrue(NARROW.within(DATA))
        self.assertFalse(DATA.within(NARROW))
        # Invariant 5: no enumerated set is assumed equal to, or contained in, the opaque union.
        self.assertFalse(DATA.within(UNION))
        self.assertFalse(UNION.within(DATA))
        self.assertTrue(UNION.within(UNION))
        self.assertFalse(GraphScope(mode="local").within(UNION))
        restored = GroundedPlan.model_validate_json(plan(BINDING.model_copy(), DATA).model_dump_json())
        self.assertEqual(restored.graph_scope, DATA)

    def test_query_scope_cannot_exceed_authorized_scope(self):
        widened = GraphScope(mode="named_set", graphs=tuple(sorted(DATA.graphs + ("urn:g:system",))))
        everywhere = RelationBinding(signature=SIGNATURE, triples=BINDING.triples,
                                     graphs=(widened.graphs, widened.graphs))
        with self.assertRaisesRegex(ValueError, "exceeds the authorized view"):
            self.source.prepare(plan(everywhere, widened))
        outside_plan = RelationBinding(signature=SIGNATURE, triples=BINDING.triples,
                                       graphs=(("urn:g:structure",), ("urn:g:partner",)))
        with self.assertRaisesRegex(ValueError, "subset of the query scope"):
            self.source.prepare(plan(outside_plan, NARROW))
        with self.assertRaisesRegex(ValueError, "exceeds the authorized view"):
            self.source.prepare(plan(BINDING, UNION))
        with self.assertRaisesRegex(ValueError, "exceeds the authorized view"):
            self.source.prepare(plan(BINDING, None))
        union_source = LocalDatasetSource(VIEW, self.dataset, UNION)
        scoped = RelationBinding(signature=SIGNATURE, triples=BINDING.triples, graphs=(DATA.graphs, DATA.graphs))
        with self.assertRaisesRegex(ValueError, "exceeds the authorized view"):
            union_source.prepare(plan(scoped, DATA))
        plain = LocalSource(VIEW, self.dataset.graph(URIRef("urn:g:structure")))
        http = HttpSource(VIEW, "http://sparql.invalid/sparql")
        for source in (plain, http):
            with self.subTest(source=type(source).__name__), self.assertRaisesRegex(ValueError, "exceeds the authorized view"):
                source.prepare(plan(scoped, DATA))
        self.assertEqual((self.source.query_count, union_source.query_count, http.query_count, self.receipts()), (0, 0, 0, 0))
        # The retained receipt re-establishes the boundary without trusting the live source.
        answer = self.run_plan(plan(self.grounded(), DATA))
        record = self.store.inspect(answer.evidence.key)
        record["scope"]["authorized"] = NARROW.model_dump(mode="json")
        self.store._write(answer.evidence.key, record)
        with self.assertRaisesRegex(ValueError, "exceeds its authorized view"):
            self.store.inspect(answer.evidence.key)

    def test_unknown_graph_occurrence_becomes_requirement_not_wider_scope(self):
        result = scope_binding(BINDING, self.source, self.store, DATA)
        self.assertIsNone(result["binding"])
        self.assertEqual(result["requirements"], (Requirement(kind="graph_occurrence", target=SEQUENCE),
                                                  Requirement(kind="graph_occurrence", target=ENTRY)))
        self.assertEqual((self.source.query_count, self.receipts()), (0, 0))
        observe_graph_occurrence(self.source, self.store, SEQUENCE, DATA)
        result = scope_binding(BINDING, self.source, self.store, DATA)
        self.assertEqual((result["binding"], result["requirements"]), (None, (Requirement(kind="graph_occurrence", target=ENTRY),)))
        self.assertEqual(self.source.query_count, 1)
        # Present only in the unauthorized system graph: observed empty in scope, never retried more broadly.
        audit = observe_graph_occurrence(self.source, self.store, AUDIT, DATA)
        self.assertEqual(audit["answer"].graphs, ())
        audited = RelationBinding(signature=SIGNATURE, triples=(("?glycan", AUDIT, "?log"),))
        result = scope_binding(audited, self.source, self.store, DATA)
        self.assertEqual((result["binding"], result["requirements"], result["unrealizable"]), (None, (), (AUDIT,)))
        self.assertEqual(self.source.query_count, 2)

    def test_occurrence_probe_is_receipt_backed_reusable_and_revocable(self):
        cold = observe_graph_occurrence(self.source, self.store, SEQUENCE, DATA)
        self.assertEqual((cold["probes"], cold["answer"].graphs), (1, ("urn:g:sequences", "urn:g:structure")))
        block = self.store.inspect(cold["answer"].evidence.key)["scope"]
        self.assertEqual((block["query"], block["authorized"]), (DATA.model_dump(mode="json"),) * 2)
        self.assertEqual(sorted(block["fingerprints"]), list(DATA.graphs))
        reopened = EvidenceStore(self.path)
        try:
            warm = observe_graph_occurrence(self.source, reopened, SEQUENCE, DATA)
        finally:
            reopened.close()
        self.assertEqual((warm["probes"], warm["answer"], self.source.query_count), (0, cold["answer"], 1))
        self.store.revoke(cold["observation"].id, observation=True)
        self.assertEqual(observe_graph_occurrence(self.source, self.store, SEQUENCE, DATA)["probes"], 1)
        self.assertEqual(self.store.interpretations(), ())  # Structure only; no semantic mapping activated.

    def test_single_graph_scope_breaks_the_cross_graph_join(self):
        structure = GraphScope(mode="named_set", graphs=("urn:g:structure",))
        single = RelationBinding(signature=SIGNATURE, triples=BINDING.triples, graphs=(structure.graphs, structure.graphs))
        self.assertEqual(self.run_plan(plan(single, structure)).values, ())
        legacy = LocalSource(VIEW, self.dataset.graph(URIRef("urn:g:structure")))
        self.assertEqual(self.run_plan(plan(BINDING, None), legacy).values, ())  # A single default graph.
        self.assertEqual(keys(self.run_plan(plan(self.grounded(), DATA))), ["glycan1", "glycan2"])

    def test_graph_aware_plan_succeeds_and_preserves_provenance(self):
        binding = self.grounded()
        self.assertEqual(binding.graphs, (("urn:g:sequences", "urn:g:structure"), ("urn:g:entries", "urn:g:partner")))
        answer = self.run_plan(plan(binding, DATA))
        self.assertEqual(keys(answer), ["glycan1", "glycan2"])  # glycan3 has no entry; glycan9 is unauthorized.
        self.assertEqual(answer.patterns, ("sequenced_entry/0/0", "sequenced_entry/0/1"))
        self.assertEqual(answer.witnesses, (
            (("urn:g:sequences", "urn:g:structure"), ("urn:g:entries", "urn:g:partner")),
            (("urn:g:structure",), ("urn:g:entries",))))
        request, replayed = self.store._validated_receipt(answer.evidence.key)
        self.assertEqual((replayed, request.plan.graph_scope), (answer, DATA))

    def test_witness_graphs_must_come_from_effective_query_scope(self):
        grounded = plan(self.grounded(), DATA)
        for forged in ("urn:g:system", "urn:g:entries"):  # Unauthorized, then authorized but outside the pattern's set.
            request = self.source.prepare(grounded)
            self.assertEqual(request.variables[1:], ("g0", "g1"))
            row = {request.variables[0]: uri("urn:e:glycan1"), "g0": uri(forged), "g1": uri("urn:g:entries")}
            raw = json.dumps({"head": {"vars": list(request.variables)}, "results": {"bindings": [row]}})
            with self.subTest(forged=forged), patch.object(self.source, "_read", return_value=raw):
                with self.assertRaisesRegex(ValueError, "outside the effective query scope"):
                    self.source.execute(request, self.store)
            self.assertIn("outside the effective query scope", self.store.inspect(request.id)["error"])
        probe = GroundedPlan(intent=GraphOccurrenceIntent(view=VIEW, predicate=SEQUENCE), relations=(), entities=(),
                             basis="Forged occurrence", graph_scope=NARROW)
        request = self.source.prepare(probe)
        raw = json.dumps({"head": {"vars": ["g"]}, "results": {"bindings": [{"g": uri("urn:g:partner")}]}})
        with patch.object(self.source, "_read", return_value=raw), \
                self.assertRaisesRegex(ValueError, "outside the effective query scope"):
            self.source.execute(request, self.store)

    def test_duplicate_assertions_do_not_inflate_distinct_entity_answers(self):
        answer = self.run_plan(plan(self.grounded(), DATA))
        raw = json.loads(self.store.inspect(answer.evidence.key)["raw_result"])
        self.assertEqual(len(raw["results"]["bindings"]), 5)  # glycan1: 2 sequence x 2 entry graphs; glycan2: 1.
        self.assertEqual(keys(answer), ["glycan1", "glycan2"])
        self.assertEqual(len(answer.values), len(set(answer.values)))

    def test_synthetic_system_graph_is_excluded_but_visible_to_opaque_union(self):
        scoped = self.run_plan(plan(self.grounded(), DATA))
        self.assertNotIn("glycan9", keys(scoped))
        union_source = LocalDatasetSource(VIEW, self.dataset, UNION)
        opaque = self.run_plan(plan(BINDING, UNION), union_source)
        self.assertEqual(keys(opaque), ["glycan1", "glycan2", "glycan9"])
        self.assertEqual((opaque.patterns, opaque.witnesses), (None, None))  # No provenance from the union.
        self.assertEqual(self.store.inspect(opaque.evidence.key)["scope"]["fingerprints"], {})
        with self.assertRaisesRegex(ValueError, "exceeds the authorized view"):
            observe_graph_occurrence(union_source, self.store, SEQUENCE, DATA)

    def test_scope_and_fingerprint_changes_prevent_invalid_reuse(self):
        stale_binding = self.grounded()
        self.assertEqual(self.source.query_count, 2)
        self.assertEqual(observe_graph_occurrence(self.source, self.store, ENTRY, NARROW)["probes"], 1)  # Other scope.
        # A changed graph invalidates every occurrence whose scope contains it, even where the
        # predicate was absent, because the graph may now contain it. Other scopes stay reusable.
        changed = fixture()
        changed.graph(URIRef("urn:g:partner")).add((URIRef("urn:e:glycan3"), URIRef(ENTRY), URIRef("urn:e:entryD")))
        edited = LocalDatasetSource(VIEW, changed, DATA)
        result = scope_binding(BINDING, edited, self.store, DATA)
        self.assertEqual(result["requirements"], (Requirement(kind="graph_occurrence", target=SEQUENCE),
                                                  Requirement(kind="graph_occurrence", target=ENTRY)))
        self.assertEqual(observe_graph_occurrence(edited, self.store, ENTRY, NARROW)["probes"], 0)  # partner not in scope.
        self.assertEqual(edited.query_count, 0)
        self.assertEqual(keys(self.run_plan(plan(self.grounded(edited), DATA), edited)), ["glycan1", "glycan2", "glycan3"])
        self.assertEqual(edited.query_count, 3)
        narrowed = LocalDatasetSource(VIEW, self.dataset, NARROW)
        self.assertIsNone(self.store.eligible_graph_occurrence(VIEW, ENTRY, DATA, narrowed.authorized_scope,
                                                               narrowed.graph_fingerprints))
        self.assertIsNone(scope_binding(BINDING, narrowed, self.store, DATA)["binding"])
        with self.assertRaisesRegex(ValueError, "exceeds the authorized view"):
            narrowed.prepare(plan(stale_binding, DATA))

    def test_evidence_store_migration_is_explicit_and_compatible(self):
        legacy = LocalSource(VIEW, self.dataset.graph(URIRef("urn:g:structure")))
        answer = self.run_plan(plan(BINDING, None), legacy)
        document = json.loads(self.store._db.execute("SELECT document FROM receipts").fetchone()[0])
        self.assertNotIn("scope", document)
        self.assertNotIn("graph_scope", document["request"]["plan"])
        self.assertNotIn("graphs", document["request"]["plan"]["relations"][0])
        self.assertEqual(set(document["answer"]), {"evidence", "columns", "values"})
        self.store.close()
        with sqlite3.connect(self.path) as db:
            db.execute("PRAGMA user_version = 0")  # As written before graph scope existed.
        reader = EvidenceStore(self.path, read_only=True)
        try:
            self.assertEqual(reader._validated_receipt(answer.evidence.key)[1], answer)
            self.assertEqual(reader._db.execute("PRAGMA user_version").fetchone()[0], 0)  # Read-only never migrates.
        finally:
            reader.close()
        self.store = EvidenceStore(self.path)
        self.assertEqual(self.store._db.execute("PRAGMA user_version").fetchone()[0], SCHEMA_VERSION)
        self.assertEqual(self.store._validated_receipt(answer.evidence.key)[1], answer)
        self.store.close()
        with sqlite3.connect(self.path) as db:
            db.execute(f"PRAGMA user_version = {SCHEMA_VERSION + 1}")
        with self.assertRaisesRegex(ValueError, "newer than this Ariadne"):
            EvidenceStore(self.path)
        self.store = EvidenceStore(":memory:")


if __name__ == "__main__":
    unittest.main()
