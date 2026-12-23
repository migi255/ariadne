"""Alternative-path coverage: exhaustive pair counts and unmatched pairs for two supplied paths; offline."""

import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from urllib.error import URLError

from rdflib import Dataset, URIRef

from ariadne.evidence import EvidenceStore, describe
from ariadne.exploration import compare_paths
from ariadne.ir import GraphScope, Hop, SourceView
from ariadne.package import knowledge_package
from ariadne.sparql import GroundedPlan, LocalDatasetSource, _compile
from ariadne.ir import CoverageIntent
from test_remote_findings import Endpoint, remote

G = "urn:g:sites"
VIEW = SourceView(source="synthetic-sites", view="authorized")
SCOPE = GraphScope(mode="named_set", graphs=(G,))
ex = lambda name: URIRef(f"urn:ex:{name}")
# A: record --seq--> protein (followed inward), record --at--> site, site --sacch--> glycan.
A = (Hop(predicate="urn:ex:seq", direction="in", graphs=(G,)), Hop(predicate="urn:ex:at", direction="out", graphs=(G,)),
     Hop(predicate="urn:ex:sacch", direction="out", graphs=(G,)))
# B: protein --hasSite--> location --site--> site --sacch--> glycan.
B = (Hop(predicate="urn:ex:hasSite", direction="out", graphs=(G,)), Hop(predicate="urn:ex:site", direction="out", graphs=(G,)),
     Hop(predicate="urn:ex:sacch", direction="out", graphs=(G,)))


def sites():
    """p1-g1 via both paths; p1-g2 and p2-g3 only via B; p3-g4 only via A."""
    data = Dataset()
    g = data.graph(URIRef(G))
    for record, protein, glycan in (("r1", "p1", "g1"), ("r3", "p3", "g4")):
        g.add((ex(record), ex("seq"), ex(protein)))
        g.add((ex(record), ex("at"), ex(f"sa-{record}")))
        g.add((ex(f"sa-{record}"), ex("sacch"), ex(glycan)))
    for protein, glycans in (("p1", ("g1", "g2")), ("p2", ("g3",))):
        g.add((ex(protein), ex("hasSite"), ex(f"loc-{protein}")))
        g.add((ex(f"loc-{protein}"), ex("site"), ex(f"sb-{protein}")))
        for glycan in glycans:
            g.add((ex(f"sb-{protein}"), ex("sacch"), ex(glycan)))
    return data


class Unlisted(Endpoint):
    """An endpoint that fails only the unmatched-pair probe."""

    def open(self, request, timeout):
        from urllib.parse import parse_qs
        if "FILTER(?ina != ?inb)" in parse_qs(request.data.decode())["query"][0]:
            raise URLError("refused")
        return super().open(request, timeout)


class CoverageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = EvidenceStore(Path(self.temp.name) / "evidence.sqlite")
        self.addCleanup(self.store.close)
        self.source = LocalDatasetSource(VIEW, sites(), SCOPE)

    def test_exhaustive_counts_and_every_unmatched_pair_for_the_whole_population(self):
        finding = compare_paths(self.source, self.store, A, B)
        self.assertEqual((finding.both, finding.only_a, finding.only_b), (1, 1, 2))
        self.assertEqual(sorted(finding.unmatched), [("urn:ex:p1", "urn:ex:g2", "b"), ("urn:ex:p2", "urn:ex:g3", "b"),
                                                     ("urn:ex:p3", "urn:ex:g4", "a")])
        self.assertTrue(finding.unmatched_complete)
        self.assertEqual((finding.evidence, finding.limits), ("exhaustive", ()))
        self.assertTrue(self.store.finding_status(finding.id, self.source).eligible)
        self.assertIn("does not show that the paths mean the same thing", describe(finding))
        [entry] = [e for e in knowledge_package(self.store, self.source)["findings"] if e["kind"] == "coverage"]
        self.assertEqual(entry["structure"]["pairs"], {"both": 1, "only_a": 1, "only_b": 2})
        self.assertTrue(entry["guidance"]["eligible"])
        self.assertIn("does not establish that the paths mean the same thing", " ".join(entry["guidance"]["notes"]))

    def test_anchors_restrict_the_population_and_a_bound_makes_examples_partial(self):
        anchored = compare_paths(self.source, self.store, A, B, anchors=("urn:ex:p1",))
        self.assertEqual((anchored.both, anchored.only_a, anchored.only_b, anchored.anchors), (1, 0, 1, ("urn:ex:p1",)))
        bounded = compare_paths(self.source, self.store, A, B, examples=1)
        self.assertEqual((bounded.both, bounded.only_a, bounded.only_b), (1, 1, 2))  # Counts stay exhaustive.
        self.assertEqual((len(bounded.unmatched), bounded.unmatched_complete), (1, False))
        self.assertIn("1 unmatched pairs are listed as examples", describe(bounded))

    def test_tampering_hides_nothing_and_a_failed_unmatched_probe_is_a_limit(self):
        finding = compare_paths(self.source, self.store, A, B)
        for change in ({"only_b": 0}, {"unmatched": finding.unmatched[:1]}, {"path_b": A[:2]}):
            with self.subTest(change=change):
                self.assertFalse(self.store._supported(finding.model_copy(update=change)))
        http = remote(Unlisted(sites()), (G,), view=VIEW)
        partial = compare_paths(http, self.store, A, B)
        self.assertEqual((partial.both, partial.only_b, partial.unmatched, len(partial.failures)), (1, 2, (), 1))
        self.assertIn("unmatched pairs could not be read", partial.limits[0])
        self.assertEqual(partial.freshness, "indicator")
        self.assertTrue(self.store.finding_status(partial.id, http).eligible)

    def test_the_comparison_is_bounded_validated_and_gateway_compatible(self):
        with self.assertRaises(ValueError):
            CoverageIntent(view=VIEW, path_a=A, path_b=A)
        outside = (Hop(predicate="urn:ex:sacch", direction="out", graphs=("urn:g:other",)),)
        with self.assertRaises(ValueError):
            compare_paths(self.source, self.store, A, outside)
        plan = GroundedPlan(intent=CoverageIntent(view=VIEW, path_a=A, path_b=B), relations=(), entities=(),
                            basis="test", graph_scope=SCOPE)
        query, _ = _compile(plan, 10)
        spec = importlib.util.spec_from_file_location("eval_gateway", Path(__file__).parents[1] / "evaluations" / "togomcp" / "gateway.py")
        gateway = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(gateway)
        config = {"allow_graphs": [G], "scope_mode": "strict"}
        self.assertEqual(gateway.check(query, config), ({}, None))  # Every pattern pinned to GRAPH <iri>.
        self.assertNotIn("GRAPH ?", query)
        self.assertIsNone(re_search_limit_line(query))


def re_search_limit_line(query):
    import re
    return re.search(r"(?im)^[ \t]*(LIMIT|OFFSET)\b", query)


if __name__ == "__main__":
    unittest.main()


class PresenceTests(unittest.TestCase):
    """Cross-reference presence over an explicit population: which start nodes a join's cross-reference can serve."""

    GENES = "urn:g:genes"

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = EvidenceStore(Path(self.temp.name) / "evidence.sqlite")
        self.addCleanup(self.store.close)
        data = Dataset()
        g = data.graph(URIRef(self.GENES))
        xrefs = {"g1": ("http://ns1.test/1", "http://ns2.test/1"), "g2": ("http://ns1.test/2",), "g3": ("http://ns2.test/3",), "g4": ()}
        for gene, targets in xrefs.items():
            g.add((ex(gene), URIRef("http://www.w3.org/1999/02/22-rdf-syntax-ns#type"), ex("Gene")))
            for target in targets:
                g.add((ex(gene), URIRef("http://www.w3.org/2000/01/rdf-schema#seeAlso"), URIRef(target)))
        self.source = LocalDatasetSource(VIEW, data, GraphScope(mode="named_set", graphs=(self.GENES,)))
        self.xref = (Hop(predicate="http://www.w3.org/2000/01/rdf-schema#seeAlso", direction="out", graphs=(self.GENES,)),)

    def compare(self, **kwargs):
        return compare_paths(self.source, self.store, self.xref, self.xref, population=(self.GENES, "class", "urn:ex:Gene"),
                             prefix_a="http://ns1.test/", prefix_b="http://ns2.test/", **kwargs)

    def test_population_nodes_are_counted_by_namespace_including_neither(self):
        finding = self.compare()
        self.assertEqual((finding.both, finding.only_a, finding.only_b, finding.neither), (1, 1, 1, 1))
        self.assertEqual(sorted(finding.unmatched), [("urn:ex:g2", "urn:ex:g2", "a"), ("urn:ex:g3", "urn:ex:g3", "b")])
        self.assertTrue(self.store.finding_status(finding.id, self.source).eligible)
        text = describe(finding)
        self.assertIn("Of the 4 instances of urn:ex:Gene", text)
        self.assertIn("not thereby shown to mean the same thing", text)
        self.assertFalse(self.store._supported(finding.model_copy(update={"neither": 0})))
        with self.assertRaises(ValueError):  # Presence needs a population.
            CoverageIntent(view=VIEW, path_a=self.xref, path_b=self.xref, prefix_a="http://ns1.test/", prefix_b="http://ns2.test/", mode="presence")

    def test_a_join_through_the_first_namespace_gets_counts_but_no_claimed_answers(self):
        from ariadne.advice import advise
        self.compare()
        package = knowledge_package(self.store, self.source)
        query = (f'SELECT ?g WHERE {{ GRAPH <{self.GENES}> {{ ?g <http://www.w3.org/2000/01/rdf-schema#seeAlso> ?x '
                 f'FILTER(STRSTARTS(STR(?x), "http://ns1.test/")) }} }}')
        [item] = advise(package, query)["advice"]
        self.assertEqual(item["kind"], "xref_coverage")
        self.assertIn("Of the 4 instances of urn:ex:Gene", item["text"])
        self.assertIn("2 have no http://www.w3.org/2000/01/rdf-schema#seeAlso into http://ns1.test/; 1 of them have one into http://ns2.test/ instead", item["text"])
        self.assertNotIn("urn:ex:g3", item["text"])  # Counts only, never a claimed missing answer.
        unrelated = f"SELECT ?g WHERE {{ GRAPH <{self.GENES}> {{ ?g a <urn:ex:Gene> }} }}"
        self.assertEqual(advise(package, unrelated)["advice"], [])

    def test_pair_comparisons_keep_their_earlier_serialized_form(self):
        finding = compare_paths(LocalDatasetSource(VIEW, sites(), SCOPE), self.store, A, B)
        dumped = finding.model_dump(mode="json")
        self.assertTrue({"population", "prefix_a", "prefix_b", "neither"}.isdisjoint(dumped))
