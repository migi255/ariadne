"""M1b: bounded, gap-driven bridge discovery from evidence (docs/IMPLEMENTATION_PLAN.md); offline."""

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from rdflib import Dataset, URIRef

from ariadne.evidence import EvidenceStore, describe
from ariadne.exploration import discover_bridge
from ariadne.ir import GraphScope, IdentifierScheme, Requirement, SourceView
from ariadne.sparql import LocalDatasetSource, path_plan


VIEW = SourceView(source="synthetic-bridges", view="authorized")
DATA = GraphScope(mode="named_set", graphs=tuple(sorted(
    f"urn:g:{name}" for name in ("bridge", "genes", "literature", "pathways", "proteins", "reactions"))))
GENE, PROTEIN = IdentifierScheme(name="gene", prefix="urn:gene:"), IdentifierScheme(name="protein", prefix="urn:protein:")
COMPOUND, PATHWAY = IdentifierScheme(name="compound", prefix="urn:compound:"), IdentifierScheme(name="pathway", prefix="urn:pathway:")
GENES = ("urn:gene:1", "urn:gene:2", "urn:gene:3")
COMPOUNDS = ("urn:compound:1", "urn:compound:2", "urn:compound:3")
FIXTURE = Path(__file__).parent / "fixtures" / "bridges.trig"


def dataset():
    data = Dataset()
    data.parse(FIXTURE, format="trig")
    return data


class BridgeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "evidence.sqlite"
        self.source = LocalDatasetSource(VIEW, dataset(), DATA)
        self.store = EvidenceStore(self.path)
        self.addCleanup(lambda: self.store.close())

    def genes(self, source=None, store=None, **bounds):
        return discover_bridge(source or self.source, store or self.store, DATA, GENES, GENE, PROTEIN, **bounds)

    def test_key_node_bridge_is_discovered_with_a_justified_guard_and_limited_strength(self):
        result = self.genes()
        self.assertEqual(result["outcome"], "found")
        bridge = result["findings"][0]
        self.assertEqual([(h.predicate, h.direction) for h in bridge.hops],
                         [("urn:p:link", "out"), ("urn:p:link", "in"), ("urn:p:link", "in")])
        self.assertEqual(bridge.guards, ((1, "urn:key:"), (2, "urn:acc:")))
        self.assertEqual((bridge.evidence, bridge.sample, len(bridge.near_miss)), ("sampled", (2, 3), 3))
        self.assertIn("2 of 3 supplied gene anchors", describe(bridge))
        self.assertTrue(self.store.finding_status(bridge.id, self.source).eligible)
        self.assertFalse(self.store.finding_status(bridge.id, self.source, use="semantic").eligible)
        # The near-miss run without guards reached the decoy protein; the guarded runs did not.
        targets = lambda receipts: {v[0]["key"] for r in receipts for v in self.store.inspect(r)["answer"]["values"]}
        loose, strict = targets(bridge.near_miss), targets(bridge.receipts)
        self.assertEqual((strict, loose - strict), ({"urn:protein:1", "urn:protein:2"}, {"urn:protein:z"}))
        decoy = next(h for h in result["hypotheses"] if h["guards"] and h["guards"][0][1] == "urn:ext:")
        self.assertEqual((decoy["status"], decoy["support"]), ("rejected", "1 of 3 tested anchors"))

    def test_chain_bridge_beats_a_one_hop_decoy(self):
        result = discover_bridge(self.source, self.store, DATA, COMPOUNDS, COMPOUND, PATHWAY)
        bridge = result["findings"][0]
        self.assertEqual([(h.predicate, h.direction, h.graphs) for h in bridge.hops],
                         [("urn:p:participatesIn", "out", ("urn:g:reactions",)), ("urn:p:partOf", "out", ("urn:g:pathways",))])
        # The first step was polymorphic, but dropping the guard changed no result: no guard is claimed.
        self.assertEqual((bridge.guards, bridge.sample, bridge.near_miss), ((), (3, 3), ()))
        guarded_runs = [e for e in self.store.explorations(result["run"]) if e["chosen"]["action"] == "near_miss"]
        self.assertEqual(len(guarded_runs), 3)
        decoy = next(h for h in result["hypotheses"] if h["hops"] == (("urn:p:mentions", "out"),))
        self.assertEqual((decoy["status"], decoy["support"]), ("rejected", "1 of 3 tested anchors"))

    def test_missing_relationships_and_exhausted_budgets_produce_no_fabricated_findings(self):
        missing = discover_bridge(self.source, self.store, DATA, GENES, GENE, PATHWAY)
        self.assertEqual((missing["outcome"], missing["findings"], missing["requirement"]),
                         ("not_found", (), Requirement(kind="bridge", target="gene->pathway")))
        starved = EvidenceStore(Path(self.temp.name) / "starved.sqlite")
        self.addCleanup(starved.close)
        short = self.genes(store=starved, max_probes=3)
        self.assertEqual((short["outcome"], short["findings"], short["probes"]), ("budget_exhausted", (), 3))
        self.assertFalse([f for f in self.store.findings() + starved.findings() if f.kind == "bridge"])
        one = discover_bridge(self.source, starved, DATA, GENES[:1], GENE, PROTEIN)  # One anchor can never suffice.
        self.assertEqual((one["outcome"], one["findings"]), ("not_found", ()))
        self.assertTrue(all(h["status"] != "recorded" for h in one["hypotheses"]))

    def test_authorization_bounds_and_the_unauthorized_shortcut(self):
        wider = GraphScope(mode="named_set", graphs=tuple(sorted(DATA.graphs + ("urn:g:system",))))
        with self.assertRaisesRegex(ValueError, "exceeds the authorized view"):
            discover_bridge(self.source, self.store, wider, GENES, GENE, PROTEIN)
        self.assertEqual(self.source.query_count, 0)
        result = self.genes()
        self.assertLessEqual(result["probes"], 32)  # The default probe budget.
        self.assertEqual(self.source.query_count, result["probes"])
        seen = {v[0]["key"] for r in self.store._db.execute("SELECT id FROM receipts").fetchall()
                for v in (self.store.inspect(r[0])["answer"] or {}).get("values", []) if isinstance(v, list)}
        self.assertNotIn("urn:protein:9", seen)
        with self.assertRaisesRegex(ValueError, "Anchors must match"):
            discover_bridge(self.source, self.store, DATA, ("urn:compound:1",), GENE, PROTEIN)

    def test_every_decision_is_logged_for_later_policy_evaluation(self):
        result = self.genes()
        log = self.store.explorations(result["run"])
        self.assertEqual(len(log), len({e["step"] for e in log}))
        self.assertTrue(all(e["selector"] == "bridge-selector-v1" and e["propensity"] == 1.0 for e in log))
        decisions, finish = log[:-1], log[-1]
        self.assertTrue(all(e["chosen"] in [{k: c[k] for k in ("action", "pattern", "anchor")} for c in e["candidates"]]
                            for e in decisions))
        self.assertEqual(finish["chosen"]["action"], "finish")  # The search record answers can be checked against.
        self.assertEqual((finish["outcome"]["findings"], finish["outcome"]["search"]["complete"]),
                         ([f.id for f in result["findings"]], True))
        self.assertEqual(sum(e["outcome"]["probes"] for e in log), result["probes"])

    def test_reuse_invalidation_and_evidence_integrity(self):
        first = self.genes()["findings"][0]
        self.store.close()
        self.store = EvidenceStore(self.path)
        again = self.genes()
        self.assertEqual((again["outcome"], again["probes"], again["findings"][0].id), ("reused", 0, first.id))
        changed = dataset()
        changed.graph(URIRef("urn:g:bridge")).add((URIRef("urn:acc:3"), URIRef("urn:p:link"), URIRef("urn:key:3")))
        edited = LocalDatasetSource(VIEW, changed, DATA)
        self.assertIn("source changed", self.store.finding_status(first.id, edited).reasons)
        rediscovered = self.genes(source=edited)
        self.assertEqual(rediscovered["outcome"], "found")
        self.assertNotEqual(rediscovered["findings"][0].id, first.id)
        with self.assertRaisesRegex(ValueError, "not a distinct run of this path"):  # Other paths' runs cannot support it.
            self.store._derive_bridge(VIEW, GENE, PROTEIN, first.hops[:1], (), DATA, first.receipts, ())
        with self.assertRaisesRegex(ValueError, "at least two supporting anchors"):  # One supporting run never suffices.
            self.store._derive_bridge(VIEW, GENE, PROTEIN, first.hops, (), DATA,
                                      [first.near_miss[0], first.near_miss[2]], ())
        # A consistent-looking rewrite of one join-witness run no longer supports the bridge.
        receipt = first.receipts[1]
        record = self.store.inspect(receipt)
        record["answer"]["values"], record["answer"]["witnesses"] = [], []
        record["raw_result"] = json.dumps({"head": json.loads(record["raw_result"])["head"], "results": {"bindings": []}})
        self.store._write(receipt, record)
        self.assertIn("receipts missing, tampered or not supporting this claim and evidence class",
                      self.store.finding_status(first.id, self.source).reasons)

    def test_discovery_is_repeatable_and_free_of_fixture_knowledge(self):
        other = EvidenceStore(Path(self.temp.name) / "repeat.sqlite")
        self.addCleanup(other.close)
        runs = [self.genes(), self.genes(source=LocalDatasetSource(VIEW, dataset(), DATA), store=other)]
        claims = [r["findings"][0].claim() for r in runs]
        chosen = [[e["chosen"] for e in store.explorations(r["run"])] for r, store in zip(runs, (self.store, other))]
        self.assertEqual((claims[0], chosen[0]), (claims[1], chosen[1]))
        source_text = "\n".join(p.read_text() for p in (Path(__file__).parents[1] / "src" / "ariadne").glob("*.py"))
        for identifier in ("urn:p:", "urn:g:", "urn:gene", "urn:key", "urn:acc", "urn:ext", "urn:protein",
                           "urn:compound", "urn:step", "urn:pathway", "urn:other", "participatesIn", "partOf"):
            self.assertNotIn(identifier, source_text)

    def test_open_scheme_results_coexist_with_curated_keys(self):
        bridge = self.genes()["findings"][0]
        plan = path_plan(VIEW, bridge.hops, bridge.guards, "urn:gene:2", PROTEIN, DATA)
        answer = self.source.execute(self.source.prepare(plan), self.store)
        self.assertEqual([v[0].key for v in answer.values], ["urn:protein:2"])
        curated = plan.model_copy(update={"entities": plan.entities + (("p2", "urn:protein:2"),)})
        self.assertEqual([v[0].key for v in self.source.execute(self.source.prepare(curated), self.store).values], ["p2"])
        request = self.source.prepare(plan)
        forged = {"head": {"vars": list(request.variables)}, "results": {"bindings": [
            {request.variables[0]: {"type": "uri", "value": "urn:gene:9"}} |
            {g: {"type": "uri", "value": "urn:g:genes"} for g in request.variables[1:]}]}}
        with patch.object(self.source, "_read", return_value=json.dumps(forged)), \
                self.assertRaisesRegex(ValueError, "Unknown or ill-typed result entity|outside the effective query scope"):
            self.source.execute(request, self.store)


if __name__ == "__main__":
    unittest.main()
