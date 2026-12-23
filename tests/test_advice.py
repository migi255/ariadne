"""Query-time advice from an exported knowledge package: relevant, eligible and fresh Findings only; offline."""

import copy
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import tempfile
import unittest

from rdflib import RDF, URIRef

from ariadne.advice import advise, evidence
from ariadne.evidence import EvidenceStore
from ariadne.exploration import compare_paths, profile_graph
from ariadne.package import knowledge_package
from ariadne.sparql import LocalDatasetSource
from test_coverage import A, B, G, SCOPE, VIEW, sites

ROUTE_A = f"SELECT ?p ?g WHERE {{ GRAPH <{G}> {{ ?r <urn:ex:seq> ?p ; <urn:ex:at> ?s . ?s <urn:ex:sacch> ?g }} }}"
ROUTE_B = f"SELECT ?p ?g WHERE {{ GRAPH <{G}> {{ ?p <urn:ex:hasSite> ?l . ?l <urn:ex:site> ?s . ?s <urn:ex:sacch> ?g }} }}"
GLYGEN = Path(__file__).parents[1] / "evaluations" / "glygen" / "evidence" / "package-coverage-2026-10-16.json"
GLYCOSMOS = Path(__file__).parents[1] / "evaluations" / "glycosmos3" / "evidence" / "package-2026-10-17.json"
MULTI = """PREFIX glycan: <http://purl.jp/bio/12/glyco/glycan#>
PREFIX up: <http://purl.uniprot.org/core/>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
SELECT ?symbol ?ec WHERE {
  GRAPH <http://rdf.glycosmos.org/glycogenes> { ?gene glycan:has_taxon <http://identifiers.org/taxonomy/9606> ; rdfs:label ?symbol ; rdfs:seeAlso ?gid }
  GRAPH <http://rdf.glycosmos.org/Rhea> { ?protein rdfs:seeAlso ?gid ; up:enzyme ?ec }
} LIMIT 10"""
DOCUMENTED = """PREFIX up: <http://purl.uniprot.org/core/>
PREFIX gco: <http://purl.jp/bio/12/glyco/conjugate#>
SELECT ?iso ?g WHERE { GRAPH <http://sparql.glygen.org> { ?gp up:sequence ?iso ; gco:glycosylated_at ?s . ?s gco:has_saccharide ?g } } LIMIT 10"""
ANNOTATED = """PREFIX gly: <https://sparql.glygen.org/ontology/>
PREFIX gco: <http://purl.jp/bio/12/glyco/conjugate#>
SELECT ?iso ?g WHERE { GRAPH <http://sparql.glygen.org> { ?iso gly:has_site ?l . ?l gco:glycosylationsite ?s . ?s gco:has_saccharide ?g } } LIMIT 10"""


class AdviceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        store = EvidenceStore(Path(cls.temp.name) / "evidence.sqlite")
        data = sites()
        data.graph(URIRef(G)).add((URIRef("urn:ex:r1"), RDF.type, URIRef("urn:ex:Record")))  # A complete class inventory.
        source = LocalDatasetSource(VIEW, data, SCOPE)
        cls.profile = profile_graph(source, store, G, inventory=("predicates", "classes"))["finding"]
        cls.coverage = compare_paths(source, store, A, B)
        cls.package = knowledge_package(store, source)
        store.close()

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def kinds(self, query, package=None, **kwargs):
        return [(a["kind"], a["finding"]) for a in advise(package or self.package, query, **kwargs)["advice"]]

    def test_a_route_with_unmatched_alternative_pairs_gets_coverage_advice_and_the_other_route_none(self):
        self.assertEqual(self.kinds(ROUTE_A), [("route_coverage", self.coverage.id)])
        result = advise(self.package, ROUTE_A)
        self.assertIn("misses 2 (start, end) pairs", result["advice"][0]["text"])
        self.assertIn("which route the question needs is not established", result["advice"][0]["text"])
        self.assertEqual(self.kinds(ROUTE_B), [("route_coverage", self.coverage.id)])  # Only A connects p3-g4.
        self.assertIn("misses 1 (start, end) pairs", advise(self.package, ROUTE_B)["advice"][0]["text"])

    def test_absent_predicates_classes_and_value_forms_cite_the_profile(self):
        query = f"SELECT ?x WHERE {{ GRAPH <{G}> {{ ?x <urn:ex:nope> ?y ; a <urn:ex:Missing> . ?s <urn:ex:sacch> \"g1\" }} }}"
        kinds = self.kinds(query)
        self.assertEqual(sorted(k for k, _ in kinds), ["absent_class", "absent_predicate", "value_form"])
        self.assertTrue(all(f == self.profile.id for _, f in kinds))
        self.assertEqual(self.kinds(f"SELECT ?x WHERE {{ GRAPH <{G}> {{ ?x <urn:ex:sacch> <urn:ex:g1> }} }}"), [])

    def test_stale_ineligible_and_out_of_scope_evidence_is_omitted_and_counted(self):
        late = datetime.now(timezone.utc) + timedelta(days=2)
        aged = copy.deepcopy(self.package)
        for entry in aged["findings"]:
            entry["freshness"]["max_age_seconds"] = 86400
        result = advise(aged, ROUTE_A, now=late)
        self.assertEqual((result["advice"], result["omitted"]["stale"]), ([], 2))
        barred = copy.deepcopy(self.package)
        for entry in barred["findings"]:
            entry["guidance"]["eligible"] = False
        self.assertEqual(advise(barred, ROUTE_A)["omitted"]["ineligible"], 2)
        outside = advise(self.package, "SELECT ?s WHERE { GRAPH <urn:g:elsewhere> { ?s ?p ?o } }")
        self.assertEqual((outside["advice"][0]["kind"], outside["omitted"]["outside_scope"]), ("scope", 1))

    def test_advice_is_bounded_advisory_and_details_are_retrievable(self):
        result = advise(self.package, ROUTE_A, limit=1)
        self.assertEqual(set(result), {"advice", "truncated", "omitted", "notice"})  # No query, plan or permission.
        self.assertIn("not a rewrite, an authorization or a scientific interpretation", result["notice"])
        entry = evidence(self.package, self.coverage.id)
        self.assertEqual([r["id"] for r in entry["provenance"]["receipts"]], list(self.coverage.receipts))
        self.assertIsNone(evidence(self.package, "unknown"))

    @unittest.skipUnless(GLYGEN.is_file(), "Historical GlyGen evidence is retained separately pending redistribution clearance")
    def test_glygen_regression_documented_route_warned_and_far_smaller_than_the_package(self):
        package = json.loads(GLYGEN.read_text())
        now = datetime(2026, 10, 16, 12, tzinfo=timezone.utc)  # Within the package's freshness window.
        result = advise(package, DOCUMENTED, now=now)
        self.assertEqual([a["kind"] for a in result["advice"]], ["route_coverage"])
        self.assertIn("misses 12930", result["advice"][0]["text"])
        self.assertEqual(advise(package, ANNOTATED, now=now)["advice"], [])
        typed = ANNOTATED.replace("?iso gly:has_site", '?iso gly:canonical "true"^^<http://www.w3.org/2001/XMLSchema#boolean> ; gly:has_site')
        self.assertEqual(advise(package, typed, now=now)["advice"], [])  # Stored as "1": typed values still match.
        self.assertLess(len(json.dumps(result)), len(json.dumps(package)) / 50)
        self.assertEqual(advise(package, DOCUMENTED, now=datetime(2026, 10, 18, tzinfo=timezone.utc))["omitted"]["stale"], 2)


@unittest.skipUnless(GLYCOSMOS.is_file(), "Historical GlyCosmos evidence is retained separately pending redistribution clearance")
class MultiGraphAdviceTests(unittest.TestCase):
    """Each pattern is judged against its own graph (GlyCosmos counterfactual, 2026-10-17: the first version
    compared every predicate with every graph the query named, so correct multi-graph queries drew false warnings)."""

    def setUp(self):
        self.package = json.loads(GLYCOSMOS.read_text())
        self.now = datetime(2026, 10, 17, 12, tzinfo=timezone.utc)

    def test_a_correctly_pinned_multi_graph_query_gets_no_absence_warning(self):
        self.assertEqual(advise(self.package, MULTI, now=self.now)["advice"], [])

    def test_a_predicate_in_the_wrong_graph_is_flagged_once_with_where_it_occurs(self):
        wrong = MULTI.replace("?protein rdfs:seeAlso ?gid ; up:enzyme ?ec", "?protein rdfs:seeAlso ?gid ; up:enzyme ?ec ; glycan:has_taxon ?t")
        [item] = advise(self.package, wrong, now=self.now)["advice"]
        self.assertEqual(item["kind"], "absent_predicate")
        self.assertIn("does not occur in http://rdf.glycosmos.org/Rhea, where this pattern reads", item["text"])
        self.assertIn("it occurs in", item["text"])

    def test_from_graphs_are_alternatives_for_unnamed_patterns(self):
        merged = ("PREFIX glycan: <http://purl.jp/bio/12/glyco/glycan#>\nSELECT ?g FROM <http://rdf.glycosmos.org/Rhea> "
                  "FROM <http://rdf.glycosmos.org/glycogenes> WHERE { ?g glycan:has_taxon ?t } LIMIT 5")
        self.assertEqual(advise(self.package, merged, now=self.now)["advice"], [])


if __name__ == "__main__":
    unittest.main()
