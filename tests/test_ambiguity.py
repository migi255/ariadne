"""Ambiguity safety: structural validity is kept apart from answer suitability; offline."""

import json
from pathlib import Path
import tempfile
import unittest

from rdflib import BNode, Dataset, URIRef

from ariadne.evidence import BridgeFinding, EvidenceStore
from ariadne.exploration import discover_bridge
from ariadne.ir import GraphScope, IdentifierScheme, Requirement, SourceView
from ariadne.sparql import LocalDatasetSource
from test_bridges import COMPOUND, COMPOUNDS, DATA, PATHWAY, VIEW, dataset

GENE, PROTEIN = IdentifierScheme(name="gene", prefix="urn:gene:"), IdentifierScheme(name="protein", prefix="urn:protein:")
POOL = ("urn:gene:0", "urn:gene:1", "urn:gene:2")
GRAPHS = ("urn:g:a", "urn:g:b", "urn:g:c", "urn:g:d")
SCOPE = GraphScope(mode="named_set", graphs=GRAPHS)


def two_routes(second, *, blank=False):
    """gene -x-> k1 -y-> protein, and gene -z-> k2 -y-> second(i); optionally a blank-node neighbour."""
    data = Dataset()
    for i in range(4):
        gene = URIRef(f"urn:gene:{i}")
        data.graph(URIRef(GRAPHS[0])).add((gene, URIRef("urn:p:x"), URIRef(f"urn:k1:{i}")))
        data.graph(URIRef(GRAPHS[1])).add((URIRef(f"urn:k1:{i}"), URIRef("urn:p:y"), URIRef(f"urn:protein:{i}")))
        if second:
            data.graph(URIRef(GRAPHS[2])).add((gene, URIRef("urn:p:z"), URIRef(f"urn:k2:{i}")))
            data.graph(URIRef(GRAPHS[3])).add((URIRef(f"urn:k2:{i}"), URIRef("urn:p:y"), URIRef(second(i))))
        if blank:
            data.graph(URIRef(GRAPHS[2])).add((gene, URIRef("urn:p:w"), BNode()))
    return data


class AmbiguityTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = EvidenceStore(Path(self.temp.name) / "e.sqlite")
        self.addCleanup(lambda: self.store.close())

    def discover(self, data, **bounds):
        self.source = LocalDatasetSource(VIEW, data, SCOPE)
        return discover_bridge(self.source, self.store, SCOPE, POOL, GENE, PROTEIN, **bounds)

    def gate(self):
        return self.store.answer_routes(self.source, GENE, PROTEIN, SCOPE)

    def test_routes_with_different_targets_are_reported_and_withheld_from_answers(self):
        result = self.discover(two_routes(lambda i: f"urn:protein:iso{i}"))
        self.assertEqual((result["outcome"], len(result["findings"])), ("ambiguous", 2))
        self.assertEqual(result["requirement"], Requirement(kind="bridge", target="gene->protein"))
        first, second = result["findings"]
        self.assertEqual((first.alternatives, second.alternatives), ((second.id,), (first.id,)))
        for finding in result["findings"]:  # Structurally valid and reusable; unsafe as an answer.
            self.assertTrue(self.store.finding_status(finding.id, self.source).eligible)
            answer = self.store.finding_status(finding.id, self.source, use="answer")
            self.assertFalse(answer.eligible)
            self.assertTrue(any("returns different targets on tested anchors" in r for r in answer.reasons))
        self.assertEqual(self.gate()["routes"], ())
        again = discover_bridge(self.source, self.store, SCOPE, POOL, GENE, PROTEIN)
        self.assertEqual((again["outcome"], again["probes"]), ("reused", 0))  # Structural reuse survives.
        self.assertEqual(self.gate()["routes"], ())                           # The answer stays withheld.

    def test_agreement_on_tested_anchors_is_recorded_without_claiming_equivalence(self):
        # The second route agrees on the tested anchors but reaches another protein for gene 3.
        result = self.discover(two_routes(lambda i: f"urn:protein:{i}" if i < 3 else "urn:protein:other"))
        self.assertEqual((result["outcome"], len(result["findings"])), ("found", 2))
        gate = self.gate()
        self.assertEqual(len(gate["routes"]), 2)  # Usable, but the consumer must run both for its own anchor.
        self.assertTrue(gate["notes"])
        self.assertTrue(all("tested anchors only; not established as equivalent elsewhere" in n for n in gate["notes"]))
        self.assertTrue(all(f.sample == (3, 3) for f in result["findings"]))

    def test_cut_short_searches_are_never_complete_and_never_answer(self):
        cases = [
            ("budget", lambda: discover_bridge(LocalDatasetSource(VIEW, dataset(), DATA), self.store, DATA, COMPOUNDS,
                                               COMPOUND, PATHWAY, max_probes=14), "Probe budget exhausted"),
            ("frontier", lambda: discover_bridge(LocalDatasetSource(VIEW, dataset(), DATA), self.store, DATA, COMPOUNDS,
                                                 COMPOUND, PATHWAY, frontier=1), "was truncated"),
        ]
        for name, run, note in cases:
            with self.subTest(name=name):
                self.store = EvidenceStore(Path(self.temp.name) / f"{name}.sqlite")
                result = run()
                source = LocalDatasetSource(VIEW, dataset(), DATA)
                self.assertEqual((result["outcome"], result["search"]["complete"], len(result["findings"])),
                                 ("incomplete", False, 1))
                self.assertTrue(any(note in n for n in result["notes"]))
                finding = result["findings"][0]
                self.assertTrue(self.store.finding_status(finding.id, source).eligible)
                self.assertTrue(any(r.startswith("search incomplete") for r in
                                    self.store.finding_status(finding.id, source, use="answer").reasons))
                rerun = discover_bridge(source, self.store, DATA, COMPOUNDS, COMPOUND, PATHWAY)
                self.assertEqual(rerun["outcome"], "found")  # An incomplete search is searched again, not reused.
                self.store.close()
        self.store = EvidenceStore(Path(self.temp.name) / "blank.sqlite")
        result = self.discover(two_routes(None, blank=True))  # A blank-node neighbour was not followed.
        self.assertEqual((result["outcome"], result["search"]["complete"]), ("incomplete", False))
        self.assertTrue(any("Blank-node neighbours" in n for n in result["notes"]))
        self.assertEqual(self.gate()["routes"], ())

    def test_search_records_cannot_be_upgraded_and_older_bridges_stay_conservative(self):
        result = self.discover(two_routes(None))
        finding = result["findings"][0]
        self.assertEqual((result["outcome"], len(self.gate()["routes"])), ("found", 1))
        # Claiming a different search than the logged one blocks answers.
        forged = finding.model_copy(update={"search_depth": finding.search_depth + 1})
        self.store._write(finding.id, json.loads(forged.model_dump_json()), table="findings")
        self.assertIn("search record missing or inconsistent",
                      self.store.finding_status(finding.id, self.source, use="answer").reasons)
        self.assertTrue(self.store.finding_status(finding.id, self.source).eligible)  # Structure is unaffected.
        # A bridge recorded before ambiguity safety reads as an unrecorded, incomplete search.
        legacy = {k: v for k, v in json.loads(finding.model_dump_json()).items()
                  if k not in ("run", "search_complete", "search_depth", "search_notes", "alternatives")}
        legacy["id"] = "legacy-bridge"
        self.store._write("legacy-bridge", legacy, insert=True, table="findings")
        old = self.store.finding("legacy-bridge")
        self.assertIsInstance(old, BridgeFinding)
        self.assertEqual((old.search_complete, old.run), (False, None))
        self.assertFalse(self.store.finding_status(old.id, self.source, use="answer").eligible)

    def test_scope_is_enforced_before_any_probe(self):
        wider = GraphScope(mode="named_set", graphs=GRAPHS + ("urn:g:z",))
        self.source = LocalDatasetSource(VIEW, two_routes(None), SCOPE)
        with self.assertRaisesRegex(ValueError, "exceeds the authorized view"):
            discover_bridge(self.source, self.store, wider, POOL, GENE, PROTEIN)
        self.assertEqual(self.source.query_count, 0)


if __name__ == "__main__":
    unittest.main()
