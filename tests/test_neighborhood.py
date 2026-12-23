"""Cold/warm structural discovery without a model or supplied predicate catalogue."""

import json
from pathlib import Path
import tempfile
import unittest

from rdflib import Dataset, Graph, Literal, URIRef, XSD

from ariadne.evidence import EvidenceStore
from ariadne.exploration import inspect_neighborhood
from ariadne.http_source import HttpSource
from ariadne.ir import NeighborhoodIntent, SourceView, parse_intent
from ariadne.sparql import GroundedPlan, LocalSource, _answer, _json
from test_interpretations import RIGHT


VIEW = SourceView(source="synthetic-opaque", view="authorized-17")
ANCHOR = "urn:r:41"


def fixture():
    dataset = Dataset()
    dataset.parse(Path(__file__).parent / "fixtures" / "neighborhood.trig", format="trig")
    return dataset


class NeighborhoodTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "evidence.sqlite"
        self.dataset = fixture()
        self.graph = self.dataset.graph(URIRef("urn:g:17"))
        self.source = LocalSource(VIEW, self.graph, allow_inspection=True)
        self.store = EvidenceStore(self.path)
        self.addCleanup(self.store.close)

    def intent(self, direction="outgoing", **changes):
        return NeighborhoodIntent(**({"view": VIEW, "anchor": ANCHOR, "direction": direction} | changes))

    def inspect(self, direction="outgoing", **bounds):
        return inspect_neighborhood(self.source, self.store, self.intent(direction), **bounds)

    def request(self, direction="outgoing", **bounds):
        plan = GroundedPlan(intent=self.intent(direction), relations=(), entities=(), basis="Local test")
        return self.source.prepare(plan, **({"max_rows": 32, "max_bytes": 16384} | bounds))

    def test_cold_warm_reopen_revoke_probe_counts(self):
        cold = [self.inspect(direction) for direction in ("outgoing", "incoming")]
        self.assertEqual([result["probes"] for result in cold], [1, 1])
        self.assertEqual(self.source.query_count, 2)
        self.assertEqual([len(result["answer"].edges) for result in cold], [7, 2])
        self.assertTrue(all(not result["answer"].incomplete for result in cold))
        with_store = EvidenceStore(self.path)
        try:
            warm = [inspect_neighborhood(self.source, with_store, self.intent(direction))
                    for direction in ("outgoing", "incoming")]
        finally:
            with_store.close()
        self.assertEqual([result["probes"] for result in warm], [0, 0])
        self.assertEqual([result["answer"] for result in cold], [result["answer"] for result in warm])
        self.assertEqual(self.source.query_count, 2)
        self.store.revoke(cold[0]["observation"].id, observation=True)
        self.assertEqual(self.inspect()["probes"], 1)
        self.assertEqual(self.inspect("incoming")["probes"], 0)
        self.assertEqual(self.source.query_count, 3)
        self.assertEqual(self.store.interpretations(), ())  # No scientific mappings activated.
        with self.assertRaisesRegex(ValueError, "seed must name|not a distinct local witness run"):  # Not a path witness.
            self.store._record_path(VIEW, RIGHT, [cold[0]["answer"].evidence.key])
        with self.assertRaises(KeyError):  # Meaning attaches only to a path Finding, never to a sample.
            self.store._record_interpretation(cold[1]["observation"].id, RIGHT.signature, "Invented scientific meaning",
                                              basis="configured", profile_sha256="0" * 64)

    def test_unknown_predicates_terms_direction_and_scope(self):
        result = self.inspect()
        answer = result["answer"]
        self.assertEqual({edge.predicate for edge in answer.edges},
                         {"urn:p:81", "urn:p:82", "urn:p:83", "urn:p:84", "urn:p:85"})
        terms = [edge.neighbor for edge in answer.edges]
        self.assertEqual({term.language for term in terms if term.language}, {"en", "fr"})
        self.assertEqual({term.datatype for term in terms if term.value == "1"}, {str(XSD.integer), str(XSD.string)})
        blank = next(term for term in terms if term.type == "bnode")
        self.assertEqual(blank.acquisition, answer.evidence.key)
        incoming = self.inspect("incoming")["answer"]
        self.assertEqual({edge.predicate for edge in incoming.edges}, {"urn:p:86", "urn:p:87"})
        self.assertEqual({edge.neighbor.type for edge in incoming.edges}, {"uri", "bnode"})
        receipt = self.store.inspect(answer.evidence.key)
        self.assertNotIn("urn:p:999", _json(receipt))
        self.assertNotIn("urn:p:998", _json(receipt))
        self.assertEqual(answer.evidence.view, VIEW)
        self.assertEqual(result["observation"].receipt_id, answer.evidence.key)
        self.assertEqual(result["observation"].source_sha256, self.source.revision)

    def test_sample_reuse_never_claims_completeness(self):
        sample = self.inspect(max_rows=2)
        self.assertTrue(sample["answer"].incomplete)
        self.assertEqual(len(sample["answer"].edges), 2)
        warm = self.inspect(max_rows=2)
        self.assertEqual(warm["probes"], 0)
        self.assertTrue(warm["answer"].incomplete)
        complete = self.inspect(max_rows=7)
        self.assertFalse(complete["answer"].incomplete)
        self.assertEqual(self.source.query_count, 2)

    def test_empty_direction_is_scoped_observation(self):
        result = inspect_neighborhood(self.source, self.store, self.intent(anchor="urn:r:43", direction="incoming"))
        self.assertEqual(result["answer"].edges, ())
        self.assertFalse(result["answer"].incomplete)
        self.assertEqual(self.store.interpretations(), ())

    def test_changed_snapshot_view_and_source_do_not_reuse(self):
        self.inspect()
        changed = Graph()
        for triple in self.graph:
            changed.add(triple)
        changed.add((URIRef(ANCHOR), URIRef("urn:p:100"), URIRef("urn:r:101")))
        sources = [LocalSource(VIEW, changed, allow_inspection=True),
                   LocalSource(SourceView(source=VIEW.source, view="other"), self.graph, allow_inspection=True),
                   LocalSource(SourceView(source="other", view=VIEW.view), self.graph, allow_inspection=True)]
        for source in sources:
            result = inspect_neighborhood(source, self.store, self.intent(view=source.view))
            self.assertFalse(result["reused"])
            self.assertEqual(source.query_count, 1)

    def test_corrupt_support_is_not_reused(self):
        first = self.inspect()
        receipt_id = first["answer"].evidence.key
        self.store._db.execute("UPDATE receipts SET sha256='bad' WHERE id=?", (receipt_id,))
        self.store._db.commit()
        self.assertFalse(self.inspect()["reused"])
        self.assertEqual(self.source.query_count, 2)

    def test_recomputed_but_mismatched_answer_is_not_reused(self):
        first = self.inspect()
        key = first["answer"].evidence.key
        receipt = self.store.inspect(key)
        receipt["answer"]["edges"] = []
        self.store._write(key, receipt)
        self.assertEqual(self.inspect()["probes"], 1)

    def test_admission_tampering_replay_and_source_mutation(self):
        request = self.request()
        with self.assertRaises(ValueError):
            self.source.execute(request.model_copy(update={"sparql": "SELECT * WHERE {?s ?p ?o}"}), self.store)
        self.assertEqual(self.source.query_count, 0)
        self.source.execute(request, self.store)
        with self.assertRaises(ValueError):
            self.source.execute(request, self.store)
        second = self.request()
        self.source._graph.add((URIRef(ANCHOR), URIRef("urn:p:123"), URIRef("urn:r:456")))
        with self.assertRaisesRegex(ValueError, "Source changed"):
            self.source.execute(second, self.store)
        self.assertEqual(self.source.query_count, 1)

    def test_invalid_scope_anchor_and_injection_never_execute(self):
        for intent in [self.intent(view=SourceView(source=VIEW.source, view="private")),
                       self.intent(anchor="urn:r:900"), self.intent(anchor="not-an-iri"),
                       self.intent(anchor="urn:x> } UNION { ?s ?p ?o")]:
            with self.subTest(intent=intent), self.assertRaises(ValueError):
                inspect_neighborhood(self.source, self.store, intent)
        self.assertEqual(self.source.query_count, 0)

    def test_remote_and_unenabled_sources_reject_before_acquisition(self):
        graph = Graph()
        graph.add((URIRef(ANCHOR), URIRef("urn:p:1"), URIRef("urn:r:2")))
        sources = [LocalSource(VIEW, graph), HttpSource(VIEW, "http://127.0.0.1:1/sparql")]
        for source in sources:
            with self.assertRaisesRegex(ValueError, "only for qualified local"):
                inspect_neighborhood(source, self.store, self.intent())
            with self.assertRaisesRegex(ValueError, "only for qualified local"):
                source.prepare(GroundedPlan(intent=self.intent(), relations=(), entities=(), basis="test"),
                               max_rows=32, max_bytes=16384)
            self.assertEqual(source.query_count, 0)

    def test_bounds_and_byte_failure(self):
        for bounds in ({"max_rows": 0}, {"max_rows": 65}, {"max_rows": True}, {"max_bytes": 16385}):
            with self.subTest(bounds=bounds), self.assertRaises(ValueError):
                self.inspect(**bounds)
        with self.assertRaisesRegex(ValueError, "byte bound"):
            self.inspect(max_bytes=20)
        self.assertEqual(self.store._db.execute("SELECT count(*) FROM observations").fetchone()[0], 0)
        receipt_id = self.store._db.execute("SELECT id FROM receipts").fetchone()[0]
        self.assertIsNone(self.store.inspect(receipt_id)["raw_result"])
        graph = Graph()
        for index in range(257):
            graph.add((URIRef(ANCHOR), URIRef("urn:p:1"), URIRef(f"urn:r:{index}")))
        with self.assertRaisesRegex(ValueError, "256"):
            LocalSource(VIEW, graph, allow_inspection=True)
        oversized = Graph()
        oversized.add((URIRef(ANCHOR), URIRef("urn:p:1"), Literal("x" * 65536)))
        with self.assertRaisesRegex(ValueError, "65536"):
            LocalSource(VIEW, oversized, allow_inspection=True)

    def test_strict_contract_and_ask_remains_separate(self):
        payload = self.intent().model_dump(mode="json")
        for field in ("sparql", "endpoint", "graph", "predicates"):
            with self.assertRaises(ValueError):
                NeighborhoodIntent.model_validate_json(json.dumps(payload | {field: "invented"}))
        with self.assertRaises(ValueError):
            parse_intent(json.dumps(payload))
        with self.assertRaises(ValueError):
            self.intent(direction="both")

    def test_malformed_results_fail_without_observation(self):
        request = self.request("incoming")
        base = {"head": {"vars": ["predicate", "neighbor"]}, "results": {"bindings": []}}
        cells = [({"type": "literal", "value": "predicate"}, {"type": "uri", "value": ANCHOR}),
                 ({"type": "uri", "value": "urn:p:1"}, {"type": "literal", "value": "subject"}),
                 ({"type": "uri", "value": "urn:p:1"}, {"type": "uri", "value": "relative"})]
        for predicate, neighbor in cells:
            raw = dict(base, results={"bindings": [{"predicate": predicate, "neighbor": neighbor}]})
            with self.assertRaises(ValueError):
                _answer(request, json.dumps(raw), request.max_rows)

    def test_literal_lexical_form_is_not_coerced(self):
        graph = Graph()
        graph.add((URIRef(ANCHOR), URIRef("urn:p:1"), Literal("01", datatype=XSD.integer, normalize=False)))
        graph.add((URIRef(ANCHOR), URIRef("urn:p:2"), Literal("opaque", datatype=URIRef("urn:datatype:7"))))
        source = LocalSource(VIEW, graph, allow_inspection=True)
        result = inspect_neighborhood(source, self.store, self.intent())
        self.assertEqual({(edge.neighbor.value, edge.neighbor.datatype) for edge in result["answer"].edges},
                         {("01", str(XSD.integer)), ("opaque", "urn:datatype:7")})


if __name__ == "__main__":
    unittest.main()
