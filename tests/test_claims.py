"""D1 first slice: standards metadata as attributed supplied claims, checked by bounded probes; offline."""

import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

from ariadne.claims import NOT_CONFORMANCE, audit, claim_status, claims, read_claims, verify
from ariadne.evidence import EvidenceStore
from ariadne.package import knowledge_package
from ariadne.sparql import LocalDatasetSource

_spec = importlib.util.spec_from_file_location(
    "standards_fixture", Path(__file__).parents[1] / "evaluations" / "standards" / "fixture.py")
fx = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fx)


class ClaimTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)

    def fresh(self, name, data=None):
        store = EvidenceStore(Path(self.temp.name) / f"{name}.sqlite")
        self.addCleanup(store.close)
        return store, LocalDatasetSource(fx.VIEW, data or fx.dataset(), fx.AUTHORIZED)

    def test_every_claim_gets_its_constructed_verdict_with_attribution_and_probes(self):
        store, source = self.fresh("rich")
        result = audit(source, store, fx.RICH, attribution=fx.ATTRIBUTION)
        self.assertEqual({fx.key(c): c.verdict for c in result["claims"]}, fx.EXPECTED)
        self.assertEqual(result["probes"], source.query_count)
        for c in result["claims"]:
            self.assertEqual((c.attribution, len(c.document_sha256)), (fx.ATTRIBUTION, 64))
            self.assertTrue(c.statement and c.reading and c.reason)
            if c.verdict in ("supported", "contradicted", "divergent"):
                self.assertTrue(c.probes and c.evidence != "none")  # Every verdict names the probes behind it.
            if c.verdict == "not_checkable":
                self.assertEqual((c.probes, c.evidence), ((), "none"))
            if c.evidence == "sampled":
                self.assertNotIn(c.verdict, ("supported", "contradicted", "divergent"))  # A sample never settles a count or universal.

    def test_probes_stay_in_the_authorized_scope_and_undeclared_graphs_are_never_read(self):
        store, source = self.fresh("scope")
        result = audit(source, store, fx.RICH, attribution=fx.ATTRIBUTION)
        receipts = {r for c in result["claims"] for r in c.probes}
        receipts |= {r for f in store.findings() for r in f.receipts}
        for receipt in receipts:
            scope = store.inspect(receipt)["scope"]["query"]
            self.assertTrue(set(scope["graphs"]) <= set(fx.AUTHORIZED.graphs))
        private = next(c for c in result["claims"] if c.graphs == (fx.G["private"],))
        self.assertEqual((private.verdict, private.probes), ("not_checkable", ()))
        self.assertNotIn("urn:secret", json.dumps([store.inspect(r) for r in receipts]))

    def test_planted_discrepancies_are_explained_from_exhaustive_evidence_or_a_witness(self):
        store, source = self.fresh("planted")
        found = {fx.key(c): c for c in audit(source, store, fx.RICH, attribution=fx.ATTRIBUTION)["claims"]}
        stale_count = found[("void", "triple_count", fx.G["orgs"], None, "20")]
        self.assertEqual((stale_count.evidence, stale_count.reason), ("exhaustive", "claimed 20, observed 18 (whole graph read)"))
        rng = found[("rdfs-owl", "object_form", None, "urn:ex:size", "datatype http://www.w3.org/2001/XMLSchema#integer")]
        self.assertEqual((rng.verdict, rng.evidence, rng.reason[:3]), ("divergent", "witness", "1 o"))
        self.assertIn("not a violation", rng.reason)  # A range is not an integrity constraint.
        archive = found[("sd", "graph_present", fx.G["archive"], None, None)]
        self.assertEqual((archive.verdict, archive.evidence), ("unestablished", "exhaustive"))  # An empty named graph is valid.
        reviewer = found[("rdfs-owl", "class_present", None, "urn:ex:Reviewer", None)]
        self.assertEqual((reviewer.verdict, reviewer.evidence), ("unestablished", "exhaustive"))  # Declared, not asserted.

    def test_shacl_checks_are_never_presented_as_conformance(self):
        store, source = self.fresh("shacl")
        shapes = [c for c in audit(source, store, fx.RICH, attribution=fx.ATTRIBUTION)["claims"] if c.vocabulary == "shacl"]
        self.assertNotIn("contradicted", {c.verdict for c in shapes})
        for c in shapes:
            if c.claim == "object_form" and c.verdict == "supported":
                self.assertIn(NOT_CONFORMANCE, c.reason)
        self.assertTrue(all("conform" not in c.reason or NOT_CONFORMANCE in c.reason for c in shapes))
        self.assertIn("SHACL engine", next(c for c in shapes if c.claim == "deferred").reading)

    def test_without_metadata_discovery_is_unchanged_and_everything_observed_is_undocumented(self):
        rich_store, rich_source = self.fresh("with")
        audit(rich_source, rich_store, fx.RICH, attribution=fx.ATTRIBUTION)
        bare_store, bare_source = self.fresh("without")
        bare = audit(bare_source, bare_store)
        self.assertEqual((bare["claims"], bare["document_sha256"]), ((), None))
        profiles = lambda store: sorted(json.dumps(f.claim(), sort_keys=True, default=str)
                                        for f in store.findings() if f.kind == "profile")
        self.assertEqual(profiles(bare_store), profiles(rich_store))  # Metadata changes nothing Ariadne observes.
        gaps = {g["graph"]: g for g in bare["gaps"]}
        self.assertIn("urn:ex:name", gaps[fx.G["people"]]["predicates"])
        self.assertIn("urn:ex:Person", gaps[fx.G["people"]]["classes"])
        partial_store, partial_source = self.fresh("partial")
        partial = audit(partial_source, partial_store, fx.PARTIAL, attribution=fx.ATTRIBUTION)
        self.assertEqual({c.claim for c in partial["claims"]}, {"graph_present"})
        self.assertIn("urn:ex:name", {p for g in partial["gaps"] for p in g["predicates"]})
        rich_gaps = {g["graph"]: g["predicates"] for g in audit(rich_source, rich_store)["gaps"]}
        self.assertEqual((rich_gaps[fx.G["people"]], rich_gaps[fx.G["events"]]), (["urn:ex:internalNote"], ["urn:ex:organizer"]))

    def test_supplied_claims_never_become_observations(self):
        store, source = self.fresh("observations")
        audit(source, store, fx.RICH, attribution=fx.ATTRIBUTION)
        self.assertEqual({f.kind for f in store.findings()}, {"profile", "occurrence"})
        former = [f for f in store.findings() if f.kind == "occurrence" and f.predicate == "urn:ex:formerCode"]
        self.assertEqual([f.graphs for f in former], [()])  # The partition claim did not create an occurrence.

    def test_a_changed_source_makes_dependent_verdicts_stale_and_others_stand(self):
        store, source = self.fresh("stale")
        verify(source, store, fx.RICH, attribution=fx.ATTRIBUTION)
        changed = LocalDatasetSource(fx.VIEW, fx.dataset(orgs_size_fixed=True), fx.AUTHORIZED)
        now = {fx.key(c): claim_status(store, c, changed) for c in claims(store, fx.VIEW)}
        size = now[("rdfs-owl", "object_form", None, "urn:ex:size", "datatype http://www.w3.org/2001/XMLSchema#integer")]
        self.assertEqual(size["verdict"], "stale")
        self.assertIn("source changed since the check", size["reasons"])
        self.assertEqual(now[("void", "triple_count", fx.G["people"], None, "123")]["verdict"], "supported")
        self.assertEqual(now[("sd", "graph_present", fx.G["private"], None, None)]["verdict"], "not_checkable")

    def test_a_small_budget_leaves_claims_unestablished_rather_than_guessed(self):
        store, source = self.fresh("budget")
        result = verify(source, store, fx.RICH, attribution=fx.ATTRIBUTION, max_probes=3)
        self.assertEqual((result["probes"], source.query_count), (3, 3))  # The budget is never exceeded.
        starved = [c for c in result["claims"] if "budget exhausted" in c.reason]
        self.assertTrue(starved)
        self.assertEqual({c.verdict for c in starved}, {"unestablished"})

    def test_package_lists_checked_claims_and_gaps_but_never_out_of_scope_graph_names(self):
        store, source = self.fresh("package")
        audit(source, store, fx.RICH, attribution=fx.ATTRIBUTION)
        package = knowledge_package(store, source)
        self.assertEqual(package["version"], "1.6")
        audit_section = package["audit"]
        self.assertEqual((len(audit_section["claims"]), audit_section["omitted"]), (len(fx.EXPECTED) - 1, 1))
        self.assertNotIn(fx.G["private"], json.dumps(package))
        entry = next(e for e in audit_section["claims"] if e["claim"] == "triple_count" and e["value"] == "20")
        self.assertEqual((entry["verdict"], entry["attribution"]["by"]), ("contradicted", fx.ATTRIBUTION))
        self.assertTrue(entry["check"]["probes"] and all(len(r["sha256"]) == 64 for r in entry["check"]["probes"]))
        store._db.execute("UPDATE claims SET document = replace(document, 'claimed 20', 'claimed 18')")
        store._db.commit()  # A tampered claim is dropped, never exported.
        self.assertEqual(len(knowledge_package(store, source)["audit"]["claims"]), len(fx.EXPECTED) - 2)

    def test_reading_ignores_unrelated_content(self):
        self.assertEqual(read_claims(fx.PREFIXES + "ex:a ex:b ex:c ."), [])


if __name__ == "__main__":
    unittest.main()
