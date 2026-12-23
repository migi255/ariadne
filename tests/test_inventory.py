"""Optional exhaustive per-graph inventories inside graph profiles: completeness, reconciliation, failure; offline."""

import collections
import json
from pathlib import Path
import tempfile
import unittest
from urllib.error import URLError

from ariadne.claims import verify
from ariadne.evidence import EvidenceStore, describe
from ariadne.exploration import profile_graph
from ariadne.package import knowledge_package
from ariadne.sparql import LocalDatasetSource
from rdflib import RDF
from test_deployment import Response
from test_profiles import CATALOG, NOTES, SCOPE, VIEW, catalog
from test_remote_findings import Endpoint, remote


def truth(data, graph):
    g = data.graph(graph)
    predicates = collections.Counter(str(p) for _, p, _ in g)
    classes = collections.Counter(str(o) for _, _, o in g.triples((None, RDF.type, None)))
    return tuple(sorted(predicates.items())), tuple(sorted(classes.items())), len(g)


class Failing(Endpoint):
    """An endpoint that refuses every grouped aggregate, as an engine without aggregation or a gateway might."""

    def open(self, request, timeout):
        from urllib.parse import parse_qs
        if "GROUP BY" in parse_qs(request.data.decode())["query"][0]:
            raise URLError("refused")
        return super().open(request, timeout)


class Skewed(Endpoint):
    """An endpoint whose triple COUNT disagrees with its own grouped counts."""

    def open(self, request, timeout):
        response = super().open(request, timeout)
        if self.queries[-1].startswith("SELECT (COUNT(*) AS ?n)"):
            body = json.loads(response.read(10 ** 7))
            cell = body["results"]["bindings"][0]["n"]
            cell["value"] = str(int(cell["value"]) + 1)
            return Response(json.dumps(body).encode(), mime="application/sparql-results+json")
        return response


class Relative(Endpoint):
    """An endpoint whose instances of one class are relative IRIs, as GlyGen's Xref_Identifier nodes are (2026-10-16)."""

    def open(self, request, timeout):
        response = super().open(request, timeout)
        if "VALUES ?o { <urn:ex:Site> }" in self.queries[-1]:
            body = json.loads(response.read(10 ** 7))
            for row in body["results"]["bindings"]:
                row["s"]["value"] = "R-ALL-1_xref"
            return Response(json.dumps(body).encode(), mime="application/sparql-results+json")
        return response


class InventoryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = EvidenceStore(Path(self.temp.name) / "evidence.sqlite")
        self.addCleanup(self.store.close)
        self.data = catalog()

    def test_off_by_default_and_a_sampled_graph_gets_an_exact_reconciled_inventory(self):
        source = LocalDatasetSource(VIEW, self.data, SCOPE)
        plain = profile_graph(source, self.store, CATALOG, sample_rows=20, classes=1, instances=2)["finding"]
        self.assertEqual((plain.inventory_status, plain.inventory_predicates), ((), None))
        self.assertNotIn("inventory", json.dumps(plain.model_dump(mode="json")))  # Earlier serialized form unchanged.
        self.assertNotIn("probe_failures", json.dumps(plain.model_dump(mode="json")))
        result = profile_graph(source, self.store, CATALOG, sample_rows=20, classes=1, instances=2,
                               inventory=("predicates", "classes"))
        profile = result["finding"]
        predicates, classes, total = truth(self.data, CATALOG)
        self.assertFalse(result["reused"])  # The earlier profile lacked the requested inventory.
        self.assertEqual(profile.evidence, "sampled")  # The triple sample stays sampled; the inventory is separate.
        self.assertEqual((profile.inventory_predicates, profile.inventory_classes), (predicates, classes))
        self.assertEqual(dict(profile.inventory_status), {"predicates": "reconciled", "classes": "complete"})
        self.assertEqual(sum(n for _, n in profile.inventory("predicates")), total)
        self.assertTrue(self.store.finding_status(profile.id, source).eligible)
        self.assertIn("predicates inventory is reconciled", describe(profile))
        again = profile_graph(source, self.store, CATALOG, inventory=("predicates",))
        self.assertEqual((again["reused"], again["finding"].id), (True, profile.id))
        package = knowledge_package(self.store, source)
        coverage = {c["graph"]: c for c in package["coverage"]}
        self.assertEqual(coverage[CATALOG]["inventory"], {"classes": "complete", "predicates": "reconciled"})
        entry = next(e for e in package["findings"] if e["id"] == profile.id)
        self.assertEqual(len(entry["structure"]["inventory"]["predicates"]), len(predicates))

    def test_a_row_bound_makes_the_inventory_incomplete_never_complete(self):
        source = LocalDatasetSource(VIEW, self.data, SCOPE)
        profile = profile_graph(source, self.store, CATALOG, inventory=("predicates",), inventory_rows=3)["finding"]
        self.assertEqual(dict(profile.inventory_status), {"predicates": "incomplete"})
        self.assertIsNone(profile.inventory("predicates"))
        self.assertIn("row bound of 3", profile.inventory_notes[0])

    def test_a_truncated_class_inventory_keeps_and_seeds_the_most_populated_classes(self):
        source = LocalDatasetSource(VIEW, self.data, SCOPE)
        profile = profile_graph(source, self.store, CATALOG, sample_rows=2, classes=1, instances=2,
                                inventory=("classes",), inventory_rows=1)["finding"]
        _, classes, _ = truth(self.data, CATALOG)
        top = max(classes, key=lambda item: (item[1], item[0]))
        self.assertEqual((profile.inventory_classes, dict(profile.inventory_status)), ((top,), {"classes": "incomplete"}))
        self.assertIsNone(profile.inventory("classes"))  # Still never presented as exhaustive.
        sampled = [line for line in profile.limits if line.startswith("only 2 instances of")]
        self.assertEqual(sampled, [f"only 2 instances of {top[0]} sampled; more exist"])  # Seeded from the inventory.

    def test_a_failed_class_sample_is_a_recorded_limit_and_profiling_continues(self):
        source = remote(Relative(self.data), SCOPE.graphs)
        result = profile_graph(source, self.store, CATALOG, sample_rows=2, classes=3, instances=2, inventory=("classes",))
        profile = result["finding"]
        [failed] = profile.probe_failures
        self.assertIn("Site", self.store.inspect(failed)["request"]["sparql"])
        sampled = sorted(line for line in profile.limits if line.startswith("only 2 instances of"))
        self.assertEqual(sampled, [f"only 2 instances of urn:ex:{c} sampled; more exist" for c in ("Glycan", "Protein")])
        [limit] = [line for line in profile.limits if "could not be read" in line]
        self.assertIn("instances of urn:ex:Site could not be read (Expected an absolute", limit)
        self.assertEqual(result["probes"], len(profile.receipts) + 1)
        self.assertTrue(self.store.finding_status(profile.id, source).eligible)
        hidden = profile.model_copy(update={"probe_failures": (), "id": "hidden"})  # Dropping the failure is detected.
        self.assertFalse(self.store._supported(hidden))

    def test_tampering_with_an_inventory_receipt_makes_the_profile_ineligible(self):
        source = LocalDatasetSource(VIEW, self.data, SCOPE)
        profile = profile_graph(source, self.store, NOTES, inventory=("predicates",))["finding"]
        inventory_receipt = next(r for r in profile.receipts if "GROUP BY" in self.store.inspect(r)["request"]["sparql"])
        record = self.store.inspect(inventory_receipt)
        record["raw_result"] = record["raw_result"].replace('"3"', '"4"')
        self.store._write(inventory_receipt, record)
        self.assertFalse(self.store.finding_status(profile.id, source).eligible)

    def test_over_http_counts_reconcile_and_a_disagreeing_total_is_inconsistent(self):
        source = remote(Endpoint(self.data), SCOPE.graphs)
        profile = profile_graph(source, self.store, CATALOG, sample_rows=20, classes=0, inventory=("predicates",))["finding"]
        self.assertEqual(dict(profile.inventory_status), {"predicates": "reconciled"})
        skewed = remote(Skewed(self.data), SCOPE.graphs, view=VIEW.model_copy(update={"view": "skewed"}))
        other = profile_graph(skewed, self.store, CATALOG, sample_rows=20, classes=0, inventory=("predicates",))["finding"]
        self.assertEqual(dict(other.inventory_status), {"predicates": "inconsistent"})
        self.assertIsNone(other.inventory("predicates"))
        self.assertIn("measured total", other.inventory_notes[0])

    def test_a_refused_inventory_is_recorded_as_a_failure_and_the_profile_still_stands(self):
        source = remote(Failing(self.data), SCOPE.graphs)
        result = profile_graph(source, self.store, CATALOG, sample_rows=20, classes=0, inventory=("predicates", "classes"))
        profile = result["finding"]
        self.assertEqual(dict(profile.inventory_status), {"classes": "incomplete", "predicates": "incomplete"})
        self.assertEqual(len(profile.inventory_failures), 2)
        self.assertTrue(all("failed" in note for note in profile.inventory_notes))
        self.assertEqual(result["probes"], 3)  # Two failed inventories, one sample; nothing retried.
        self.assertTrue(self.store.finding_status(profile.id, source).eligible)

    def test_counts_on_a_large_graph_become_checkable_and_gaps_use_the_complete_list(self):
        source = LocalDatasetSource(VIEW, self.data, SCOPE)
        predicates, classes, total = truth(self.data, CATALOG)
        protein = next(n for c, n in classes if c.endswith("Protein"))
        document = f"""@prefix sd: <http://www.w3.org/ns/sparql-service-description#> . @prefix void: <http://rdfs.org/ns/void#> .
            [] sd:name <{CATALOG}> ; sd:graph <urn:d> . <urn:d> a void:Dataset ; void:triples {total} ;
            void:classPartition [ void:class <urn:ex:Protein> ; void:entities {protein + 1} ] ."""
        sampled = verify(source, self.store, document, attribution="test", profile_options={"sample_rows": 20, "classes": 1})
        self.assertEqual({c.claim: c.verdict for c in sampled["claims"] if c.claim.endswith("count")},
                         {"triple_count": "unestablished", "class_count": "unestablished"})
        store = EvidenceStore(Path(self.temp.name) / "with-inventory.sqlite")
        self.addCleanup(store.close)
        checked = verify(source, store, document, attribution="test",
                         profile_options={"sample_rows": 20, "classes": 1, "inventory": ("predicates", "classes")})
        verdicts = {c.claim: (c.verdict, c.evidence) for c in checked["claims"] if c.claim.endswith("count")}
        self.assertEqual(verdicts, {"triple_count": ("supported", "exhaustive"), "class_count": ("contradicted", "exhaustive")})
        from ariadne.claims import claims, gaps
        gap = next(g for g in gaps(store, source, claims(store, VIEW)) if g["graph"] == CATALOG)
        self.assertEqual(gap["predicates_basis"], "complete inventory")
        self.assertEqual(set(gap["predicates"]), {p for p, _ in predicates} - {str(RDF.type)})


if __name__ == "__main__":
    unittest.main()
