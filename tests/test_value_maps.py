"""Value-mapped hops: operator-configured literal <-> IRI rules in bridge discovery; offline."""

from pathlib import Path
import re
import tempfile
import unittest

from rdflib import Dataset, Literal, URIRef, XSD

from ariadne.evidence import EvidenceStore, describe
from ariadne.exploration import discover_bridge
from ariadne.ir import GraphScope, Hop, IdentifierScheme, SourceView, ValueMap
from ariadne.lint import lint
from ariadne.package import knowledge_package
from ariadne.sparql import LocalDatasetSource, RelationBinding, _compile, _rdf_term, path_plan
from test_mie_adapter import mie
from test_remote_findings import Endpoint, remote

VIEW = SourceView(source="synthetic-value-maps", view="authorized")
GRAPHS = ("urn:g:accessions", "urn:g:alternative", "urn:g:records", "urn:g:sites")
SCOPE = GraphScope(mode="named_set", graphs=GRAPHS)
GENE, PROTEIN = IdentifierScheme(name="gene", prefix="urn:gene:"), IdentifierScheme(name="protein", prefix="urn:protein:")
GLYCAN = IdentifierScheme(name="glycan", prefix="urn:glycan:", local=r"G[0-9]+")
ACCESSION = IdentifierScheme(name="accession", prefix="urn:acc:", local=r"A[0-9]+")
GENES = ("urn:gene:1", "urn:gene:2", "urn:gene:3")
GLYCANS = ("urn:glycan:G1", "urn:glycan:G2", "urn:glycan:G3")
p = lambda name: URIRef(f"urn:p:{name}")


def data(*, alternative=False):
    """gene -acc-> "Ai" ~ urn:acc:Ai -of-> protein; site -glycan-> "Gi" and site -on-> protein.

    Negative cases: "A3" has no record; urn:acc:A9's record sits in an unauthorized graph; "X1" does not
    match the accession pattern; "G3" is typed xsd:token, so the plain literal of urn:glycan:G3 misses it.
    """
    dataset = Dataset()
    add = lambda graph, *triple: dataset.graph(URIRef(graph)).add(triple)
    for i in (1, 2, 3):
        add("urn:g:accessions", URIRef(f"urn:gene:{i}"), p("acc"), Literal(f"A{i}"))
        site = URIRef(f"urn:site:{i}")
        add("urn:g:sites", site, p("glycan"), Literal(f"G{i}", datatype=XSD.token) if i == 3 else Literal(f"G{i}"))
        add("urn:g:sites", site, p("on"), URIRef(f"urn:protein:{i}"))
        if alternative:  # A competing two-hop route reaching other proteins.
            add("urn:g:alternative", URIRef(f"urn:gene:{i}"), p("alt"), URIRef(f"urn:k:{i}"))
            add("urn:g:alternative", URIRef(f"urn:k:{i}"), p("to"), URIRef(f"urn:protein:other{i}"))
    for i in (1, 2):
        add("urn:g:records", URIRef(f"urn:acc:A{i}"), p("of"), URIRef(f"urn:protein:{i}"))
    add("urn:g:accessions", URIRef("urn:gene:1"), p("acc"), Literal("X1"))
    add("urn:g:accessions", URIRef("urn:gene:3"), p("acc"), Literal("A9"))
    add("urn:g:system", URIRef("urn:acc:A9"), p("of"), URIRef("urn:protein:9"))
    return dataset


class ValueMapTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = EvidenceStore(Path(self.temp.name) / "evidence.sqlite")
        self.addCleanup(lambda: self.store.close())
        self.source = LocalDatasetSource(VIEW, data(), SCOPE)

    def discover(self, anchors=GENES, start=GENE, maps=(ACCESSION,), source=None):
        return discover_bridge(source or self.source, self.store, SCOPE, anchors, start, PROTEIN, value_maps=maps)

    def test_literal_to_iri_route_is_verified_by_records_with_negative_evidence(self):
        result = self.discover()
        self.assertEqual(result["outcome"], "found")
        bridge = result["findings"][0]
        self.assertEqual([(h.predicate, h.direction, h.convert) for h in bridge.hops],
                         [("urn:p:acc", "out", None), ("urn:p:of", "out", ValueMap(scheme=ACCESSION, to="iri"))])
        self.assertEqual((bridge.sample, bridge.hops[1].graphs), ((2, 3), ("urn:g:records",)))
        self.assertIn("value map accession to iri then urn:p:of (out)", describe(bridge))
        self.assertIn("operator-configured rule", describe(bridge))
        self.assertEqual(result["value_maps"]["accession"], {
            "with_records": ["urn:acc:A1", "urn:acc:A2"], "without_records": ["urn:acc:A3", "urn:acc:A9"],
            "not_expanded": []})  # A9's only record is in an unauthorized graph, so it shows none here.
        self.assertTrue(self.store.finding_status(bridge.id, self.source, use="answer").eligible)
        self.assertNotIn("urn:acc:X1", str(result))  # A literal outside the rule's pattern is never converted.

    def test_iri_to_literal_route_from_anchors_and_typed_literals_are_not_matched(self):
        result = self.discover(GLYCANS, GLYCAN, (GLYCAN,))
        self.assertEqual(result["outcome"], "found")
        bridge = result["findings"][0]
        self.assertEqual([(h.predicate, h.direction, h.convert and h.convert.to) for h in bridge.hops],
                         [("urn:p:glycan", "in", "literal"), ("urn:p:on", "out", None)])
        targets = {a: t for a, t in self.store._route_targets(bridge).items()}
        self.assertEqual(targets, {"urn:glycan:G1": {"urn:protein:1"}, "urn:glycan:G2": {"urn:protein:2"},
                                   "urn:glycan:G3": set()})
        self.assertEqual(result["value_maps"]["glycan"]["without_records"], ['"G3"'])

    def test_rules_are_never_inferred_and_format_alone_is_not_identity(self):
        self.assertEqual(self.discover(maps=())["outcome"], "not_found")  # Same data, no configured rule.
        # Every converted value lacks a record: a matching string format alone yields no Finding.
        unrecorded = self.discover(("urn:gene:3",), maps=(ACCESSION,))
        self.assertEqual((unrecorded["findings"], unrecorded["value_maps"]["accession"]["with_records"]), ((), []))
        with self.assertRaisesRegex(ValueError, "unique"):
            self.discover(maps=(ACCESSION, ACCESSION))

    def test_value_mapped_and_direct_routes_follow_the_ambiguity_rules(self):
        source = LocalDatasetSource(VIEW, data(alternative=True), SCOPE)
        result = self.discover(source=source)
        self.assertEqual(result["outcome"], "ambiguous")
        self.assertEqual(sorted(bool(f.hops[1].convert) for f in result["findings"]), [False, True])
        for finding in result["findings"]:
            self.assertFalse(self.store.finding_status(finding.id, source, use="answer").eligible)

    def test_compiler_binds_converted_values_only_from_earlier_nodes(self):
        hops = (Hop(predicate="urn:p:acc", direction="out", graphs=("urn:g:accessions",)),
                Hop(predicate="urn:p:of", direction="out", graphs=("urn:g:records",), convert=ValueMap(scheme=ACCESSION, to="iri")))
        plan = path_plan(VIEW, hops, (), GENES[0], PROTEIN, SCOPE)
        query, _ = _compile(plan, 10)
        self.assertIn('BIND(IRI(CONCAT("urn:acc:", STR(', query)
        self.assertLess(query.index("BIND("), query.index("<urn:p:of>"))
        binding = plan.relations[0]
        for conversions in ((("?c1", "?to", "iri", "urn:acc:"),), (("?from", "?k1", "iri", "urn:acc:"),),
                            (("?c1", "?nowhere", "iri", "urn:acc:"),)):
            bad = binding.model_copy(update={"conversions": conversions})
            with self.subTest(conversions=conversions), self.assertRaisesRegex(ValueError, "value map"):
                _compile(plan.model_copy(update={"relations": (bad,)}), 10)
        with self.assertRaisesRegex(ValueError, "incoming hop"):
            Hop(predicate="urn:p:x", direction="out", graphs=("urn:g:a",), convert=ValueMap(scheme=GLYCAN, to="literal"))
        plain = Hop(predicate="urn:p:x", direction="out", graphs=("urn:g:a",))
        self.assertNotIn("convert", plain.model_dump())  # Unmapped hops, plans and Findings serialize as before.
        self.assertNotIn("conversions", path_plan(VIEW, hops[:1], (), GENES[0], PROTEIN, SCOPE).relations[0].model_dump())

    def test_package_and_mie_represent_the_rule_faithfully_over_http(self):
        dataset = data()
        source = remote(Endpoint(dataset), GRAPHS, view=VIEW)
        bridge = self.discover(GLYCANS, GLYCAN, (GLYCAN,), source=source)["findings"][0]
        package = knowledge_package(self.store, source, recheck=True)
        self.assertEqual(package["version"], "1.6")
        entry = next(e for e in package["findings"] if e["id"] == bridge.id)
        self.assertTrue(entry["guidance"]["eligible"])
        self.assertEqual(entry["structure"]["hops"][0]["convert"], {"scheme": GLYCAN.model_dump(mode="json"), "to": "literal"})
        self.assertNotIn("convert", entry["structure"]["hops"][1])
        projection = mie.project(package)
        self.assertEqual(len(projection["examples"]), 1)
        example = projection["examples"][0]
        self.assertIn("configured glycan value map", example)
        sparql = re.search(r"sparql: \|\n((?:    .*\n)+)", example).group(1).replace("\n    ", "\n").strip()
        rows = {(str(r["from"]), str(r["to"])) for r in dataset.query(sparql)}
        self.assertEqual(rows, {("urn:glycan:G1", "urn:protein:1"), ("urn:glycan:G2", "urn:protein:2")})
        self.assertEqual(lint(sparql, self.store, source)["recognized_routes"], [])  # Not matched, never misjudged.

    def test_virtuoso_typed_literal_cells_read_as_datatyped_literals(self):
        integer = str(XSD.integer)
        term = _rdf_term({"type": "typed-literal", "datatype": integer, "value": "42"}, "r")
        self.assertEqual((term.type, term.datatype, term.value), ("literal", integer, "42"))
        for bad in ({"type": "typed-literal", "value": "42"},
                    {"type": "typed-literal", "datatype": integer, "xml:lang": "en", "value": "42"}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                _rdf_term(bad, "r")

    def test_evaluation_explore_runner_uses_only_its_frozen_plan(self):
        import importlib.util, json
        from unittest.mock import patch
        spec = importlib.util.spec_from_file_location("explore", Path(__file__).parents[1] / "evaluations" / "togomcp" / "explore.py")
        explore = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(explore)
        profile = Path(self.temp.name) / "mirror.toml"
        profile.write_text(f'''knowledge_dir = "k"
artifact_dir = "a"
[model]
base_url = "http://127.0.0.1:9/v1"
name = "unused"
[source]
endpoint = "http://sparql.test/sparql"
id = "{VIEW.source}"
view = "{VIEW.view}"
graphs = {json.dumps(list(GRAPHS))}
''')
        scheme = lambda s: s.model_dump(mode="json")
        plan = {"targets": [{"name": "T", "scope": ["urn:g:sites"], "anchors": list(GLYCANS), "from_scheme": scheme(GLYCAN),
                             "to_scheme": scheme(PROTEIN), "value_maps": [scheme(GLYCAN)], "max_depth": 2,
                             "max_probes": 24, "max_rows": 64}]}
        endpoint = Endpoint(data())
        with patch("ariadne.http_source.build_opener", return_value=endpoint):
            summary = explore.run(profile, plan, Path(self.temp.name) / "mirror.sqlite")
        target = summary["targets"][0]
        self.assertEqual((target["outcome"], target["findings"][0]["sample"]), ("found", (2, 3)))
        self.assertEqual(target["queries"], len(endpoint.queries) - len(GRAPHS))  # Every other query was a discovery probe.
        self.assertFalse(any("urn:g:records" in q for q in endpoint.queries[len(GRAPHS):]))  # Only the target's scope.

    def test_virtuoso_result_metadata_is_accepted_and_malformed_metadata_is_not(self):
        from ariadne.sparql import _answer
        from ariadne.ir import ExpansionIntent
        from ariadne.sparql import GroundedPlan
        plan = GroundedPlan(intent=ExpansionIntent(view=VIEW, nodes=("urn:gene:1",)), relations=(), entities=(),
                            basis="b", graph_scope=SCOPE)
        request = self.source.prepare(plan, max_rows=8)
        edge = {"n": {"type": "uri", "value": "urn:gene:1"}, "g": {"type": "uri", "value": "urn:g:accessions"},
                "p": {"type": "uri", "value": "urn:p:acc"}, "d": {"type": "literal", "value": "out"},
                "m": {"type": "typed-literal", "datatype": str(XSD.integer), "value": "7"}}
        raw = lambda head, results: __import__("json").dumps({"head": head, "results": results})
        vars_ = ["n", "g", "p", "d", "m"]
        answer = _answer(request, raw({"link": [], "vars": vars_}, {"distinct": False, "ordered": True, "bindings": [edge]}), 8)
        self.assertEqual(answer.edges[0].neighbor.datatype, str(XSD.integer))
        for head, results in (({"link": "x", "vars": vars_}, {"bindings": []}),
                              ({"vars": vars_}, {"distinct": "no", "bindings": []}),
                              ({"vars": vars_}, {"bindings": [], "extra": 1})):
            with self.subTest(head=head, results=results), self.assertRaises(ValueError):
                _answer(request, raw(head, results), 8)

    def test_cut_offs_count_only_within_the_searched_depth_and_hubs_stay_unsafe(self):
        from rdflib import BNode
        hub = GraphScope(mode="named_set", graphs=("urn:g:genes", "urn:g:proteins"))
        def genes(direct):
            dataset = Dataset()
            add = lambda graph, *triple: dataset.graph(URIRef(graph)).add(triple)
            for i in range(80):  # Eighty genes of one species, each with its own product; three are anchors.
                gene = URIRef(f"urn:gene:{i}")
                add("urn:g:genes", gene, p("taxon"), URIRef("urn:taxon:1"))
                add("urn:g:genes", gene, p("go"), BNode())  # An annotation scaffold that is never followed.
                if direct or i >= 3:
                    add("urn:g:proteins", URIRef(f"urn:protein:{i}"), p("product_of"), gene)
            return LocalDatasetSource(VIEW, dataset, hub, max_rows=64)
        source = genes(direct=True)
        result = discover_bridge(source, self.store, hub, GENES, GENE, PROTEIN, max_rows=16)
        self.assertEqual((result["outcome"], result["search"]), ("found", {"complete": True, "depth": 1, "notes": ()}))
        self.assertEqual([(h.predicate, h.direction) for h in result["findings"][0].hops], [("urn:p:product_of", "in")])
        self.assertTrue(self.store.finding_status(result["findings"][0].id, source, use="answer").eligible)
        # Without a gene's own product, only the species hub links genes to proteins: its truncated expansion
        # and the scaffolds lie within the searched depth, so nothing becomes safe as an answer.
        # The species route's join witness overflows the row bound: it is rejected as hub-like fan-out, with
        # its failed receipt kept, and the search carries on instead of aborting; no Finding is recorded.
        source = genes(direct=False)
        result = discover_bridge(source, self.store, hub, GENES, GENE, PROTEIN, max_rows=16, max_probes=24)
        self.assertEqual((result["findings"], result["search"]["complete"]), ((), False))
        self.assertTrue(any("unbounded fan-out" in h["status"] for h in result["hypotheses"]))
        self.assertTrue(any("fanned out beyond 64 rows" in n for n in result["search"]["notes"]))

    def test_literal_expansion_uses_one_flat_values_block(self):
        from ariadne.ir import ExpansionIntent
        from ariadne.sparql import GroundedPlan
        plan = GroundedPlan(intent=ExpansionIntent(view=VIEW, nodes=("urn:glycan:G1",), literals=("G1",)), relations=(),
                            entities=(), basis="b", graph_scope=SCOPE)
        query, _ = _compile(plan, 10)
        self.assertEqual(query.count("VALUES ?n"), 1)
        self.assertIn('VALUES ?n { <urn:glycan:G1> "G1" }', query)
        self.assertEqual(query.count("UNION"), 1)


if __name__ == "__main__":
    unittest.main()
