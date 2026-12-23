"""E1: bounded graph-capability profiling with stated coverage; offline, structurally different fixtures."""

import json
from pathlib import Path
import re
import tempfile
import unittest

from rdflib import BNode, Dataset, Literal, RDF, URIRef, XSD

from ariadne.evidence import EvidenceStore, describe
from ariadne.exploration import profile_graph
from ariadne.ir import GraphScope, SourceView
from ariadne.package import knowledge_package
from ariadne.sparql import LocalDatasetSource
from test_bridges import DATA, VIEW as BRIDGE_VIEW, dataset as bridges
from test_mie_adapter import mie
from test_remote_findings import Endpoint, remote
from test_value_maps import GRAPHS as MAPPED, VIEW as MAPPED_VIEW, data as mapped

VIEW = SourceView(source="synthetic-catalog", view="authorized")
CATALOG, NOTES = "urn:g:catalog", "urn:g:notes"
SCOPE = GraphScope(mode="named_set", graphs=(CATALOG, NOTES))
ex = lambda name: URIRef(f"urn:ex:{name}")


def catalog():
    """Typed data: 120 proteins (hasSite, label@en), 60 sites (position xsd:integer, a blank-node note), 30 glycans
    (accession literal shaped G99999AA). One small untyped graph of free-text notes."""
    data = Dataset()
    g, notes = data.graph(URIRef(CATALOG)), data.graph(URIRef(NOTES))
    for i in range(120):
        protein = URIRef(f"urn:protein:P{i:05d}")
        g.add((protein, RDF.type, ex("Protein")))
        g.add((protein, ex("hasSite"), URIRef(f"urn:site:{i % 60}")))
        g.add((protein, ex("label"), Literal(f"protein {i}", lang="en")))
    for i in range(60):
        site = URIRef(f"urn:site:{i}")
        g.add((site, RDF.type, ex("Site")))
        g.add((site, ex("position"), Literal(i * 3, datatype=XSD.integer)))
        g.add((site, ex("note"), BNode()))
    for i in range(30):
        glycan = URIRef(f"urn:glycan:{i}")
        g.add((glycan, RDF.type, ex("Glycan")))
        g.add((glycan, ex("accession"), Literal(f"G{i:05d}AB")))
    for i in range(3):
        notes.add((URIRef(f"urn:note:{i}"), ex("text"), Literal("free text")))
    return data


class ProfileTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = EvidenceStore(Path(self.temp.name) / "evidence.sqlite")
        self.addCleanup(lambda: self.store.close())
        self.data = catalog()
        self.source = LocalDatasetSource(VIEW, self.data, SCOPE)

    def test_a_graph_read_whole_within_the_bound_is_exhaustive(self):
        result = profile_graph(self.source, self.store, NOTES)
        profile = result["finding"]
        self.assertEqual((result["probes"], profile.evidence, profile.limits, profile.triples), (1, "exhaustive", (), 3))
        self.assertEqual(profile.predicates, (("urn:ex:text", 3, (("literal http://www.w3.org/2001/XMLSchema#string A A", 3),)),))
        self.assertTrue(self.store.finding_status(profile.id, self.source).eligible)
        self.assertIn("Complete within this graph", describe(profile))
        for graph in DATA.graphs:  # The untyped bridge fixture: every small graph is read whole.
            other = profile_graph(LocalDatasetSource(BRIDGE_VIEW, bridges(), DATA), self.store, graph)["finding"]
            self.assertEqual((other.evidence, other.classes), ("exhaustive", ()))

    def test_a_large_graph_is_sampled_with_its_limits_and_never_claims_absence(self):
        result = profile_graph(self.source, self.store, CATALOG, sample_rows=20, classes=8, instances=3, max_rows=32)
        profile = result["finding"]
        self.assertEqual(profile.evidence, "sampled")
        self.assertIn("triple sample truncated at 20 rows", profile.limits)
        self.assertLessEqual(result["probes"], 17)
        sampled = {c for c, _ in profile.classes} - {re.sub(r"^instances of (\S+) not sampled$", r"\1", l) for l in profile.limits}
        specific = {"urn:ex:Protein": "urn:ex:hasSite", "urn:ex:Site": "urn:ex:position", "urn:ex:Glycan": "urn:ex:accession"}
        predicates = {p for p, _, _ in profile.predicates}
        for cls in sampled & set(specific):  # Every class that was sampled shows its own predicates.
            self.assertIn(specific[cls], predicates)
        self.assertIn("unknown, not absent", describe(profile))
        self.assertNotIn("absent", json.dumps(profile.model_dump(mode="json")))  # No field ever records an absence.
        forms = {f for _, _, fs in profile.predicates for f, _ in fs}
        if "urn:ex:position" in predicates:
            self.assertIn("literal http://www.w3.org/2001/XMLSchema#integer 9", forms)
        if "urn:ex:note" in predicates:
            self.assertIn("bnode", forms)

    def test_a_tight_budget_records_unsampled_classes_as_limits(self):
        profile = profile_graph(self.source, self.store, CATALOG, sample_rows=200, classes=8, instances=2, max_probes=3)["finding"]
        observed = {c for c, _ in profile.classes}
        self.assertGreaterEqual(len(observed), 2)
        unsampled = [l for l in profile.limits if l.endswith("not sampled")]
        self.assertEqual(len(unsampled), len(observed) - 1)  # One class fits the budget of 3 probes; the rest are named.

    def test_forms_are_observations_not_mappings_or_joins(self):
        source = LocalDatasetSource(MAPPED_VIEW, mapped(), GraphScope(mode="named_set", graphs=MAPPED))
        profile = profile_graph(source, self.store, "urn:g:accessions")["finding"]
        forms = dict((p, dict(fs)) for p, _, fs in profile.predicates)
        self.assertIn("literal http://www.w3.org/2001/XMLSchema#string A9", forms["urn:p:acc"])
        self.assertEqual({f.kind for f in self.store.findings()}, {"profile"})  # A shared form creates no bridge or mapping.
        self.assertIn("not mappings or joins", describe(profile))

    def test_reuse_invalidation_tamper_and_package_coverage(self):
        first = profile_graph(self.source, self.store, NOTES)["finding"]
        sampled = profile_graph(self.source, self.store, CATALOG, sample_rows=20)["finding"]
        self.assertEqual(profile_graph(self.source, self.store, NOTES)["probes"], 0)  # Reused, no probe.
        changed = Dataset()  # The same triples, blank-node labels included (fresh labels would read as changed).
        for graph in (CATALOG, NOTES):
            for triple in self.data.graph(URIRef(graph)):
                changed.graph(URIRef(graph)).add(triple)
        changed.graph(URIRef(NOTES)).add((URIRef("urn:note:9"), ex("text"), Literal("new")))
        moved = LocalDatasetSource(VIEW, changed, SCOPE)
        self.assertIn("source changed", self.store.finding_status(first.id, moved).reasons)
        self.assertTrue(self.store.finding_status(sampled.id, moved).eligible)  # Only the changed graph's profile.
        package = knowledge_package(self.store, self.source)
        self.assertEqual({c["graph"]: c["coverage"] for c in package["coverage"]}, {CATALOG: "sampled", NOTES: "exhaustive"})
        wider = LocalDatasetSource(VIEW, catalog(), GraphScope(mode="named_set", graphs=(CATALOG, NOTES, "urn:g:other")))
        self.assertEqual(next(c for c in knowledge_package(self.store, wider)["coverage"] if c["graph"] == "urn:g:other")["coverage"],
                         "unknown")
        entry = next(e for e in package["findings"] if e["id"] == sampled.id)
        self.assertIn("sampled: anything unobserved is unknown, not absent", entry["guidance"]["notes"])
        self.assertIn((sampled.id, "graph profile"), [(s["id"], s["reason"][:13]) for s in mie.project(package)["skipped"]])
        receipt = sampled.receipts[0]
        record = self.store.inspect(receipt)
        record["raw_result"] = record["raw_result"].replace("urn:ex:", "urn:xx:", 1)
        self.store._write(receipt, record)
        self.assertFalse(self.store.finding_status(sampled.id, self.source).eligible)

    def test_over_http_probes_stay_bounded_scoped_and_indicator_fresh(self):
        endpoint = Endpoint(catalog())
        source = remote(endpoint, (CATALOG, NOTES), view=VIEW)
        before = len(endpoint.queries)
        profile = profile_graph(source, self.store, CATALOG, sample_rows=20, instances=3)["finding"]
        sent = endpoint.queries[before:]
        self.assertEqual((profile.freshness, len(sent)), ("indicator", len(profile.receipts)))
        for query in sent:
            self.assertIn(f"<{CATALOG}>", query)
            self.assertNotIn(NOTES, query)
            self.assertNotIn("COUNT", query)
            if query.startswith("SELECT ?s ?p ?o"):  # Triple and instance samples stream with no full-graph operator.
                self.assertNotIn("DISTINCT", query)
                self.assertNotIn("ORDER BY", query)
        self.assertTrue(self.store.finding_status(profile.id, source).eligible)
        with self.assertRaisesRegex(ValueError, "exceeds the authorized view"):
            profile_graph(source, self.store, "urn:g:system")



class EndpointSafetyAndMetricsTests(unittest.TestCase):
    """Partial or capped answers never read as complete; every request's cost is recorded."""

    class Marked(Endpoint):
        def __init__(self, data, headers=None):
            super().__init__(data)
            self.extra, self.forms = headers or {}, []

        def open(self, request, timeout):
            from urllib.parse import parse_qs
            self.forms.append(parse_qs(request.data.decode()))
            response = super().open(request, timeout)
            if not self.forms[-1]["query"][0].startswith("SELECT (COUNT"):
                response.headers.update(self.extra)
            return response

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = EvidenceStore(Path(self.temp.name) / "e.sqlite")
        self.addCleanup(lambda: self.store.close())

    def test_partial_and_capped_answers_fail_closed_with_their_receipt_kept(self):
        from ariadne.http_source import SparqlError
        for header, category in (({"X-SQL-State": "S1TAT"}, "sparql_partial"), ({"X-SPARQL-MaxRows": "10000"}, "sparql_truncated")):
            with self.subTest(header=header):
                source = remote(self.Marked(catalog(), header), (CATALOG, NOTES), view=VIEW)
                with self.assertRaises(SparqlError) as caught:
                    profile_graph(source, self.store, NOTES)
                self.assertEqual(caught.exception.category, category)
                failed = [m for m in source.metrics if m["kind"] == "admitted request"][-1]
                self.assertEqual(failed["outcome"], category)
                self.assertIsNotNone(self.store.inspect(failed["request"])["error"])
                self.assertFalse(any(f.kind == "profile" for f in self.store.findings()))  # Nothing claimed exhaustive.

    def test_timeout_hint_is_opt_in_and_every_request_is_timed(self):
        from unittest.mock import patch
        from ariadne.http_source import HttpSource
        for hint in (False, True):
            endpoint = self.Marked(catalog())
            with patch("ariadne.http_source.build_opener", return_value=endpoint):
                source = HttpSource(VIEW, "http://sparql.test/sparql", graphs=(CATALOG, NOTES), timeout_hint=hint)
            profile = profile_graph(source, self.store, NOTES)["finding"] if not hint else None
            self.assertEqual({"timeout" in f for f in endpoint.forms}, {hint})
            if hint:
                self.assertEqual({f["timeout"][0] for f in endpoint.forms}, {"30000"})
                continue
            kinds = [m["kind"] for m in source.metrics]
            self.assertEqual((kinds.count("indicator count"), kinds.count("admitted request")), (2, len(profile.receipts)))
            self.assertTrue(all(isinstance(m["elapsed_ms"], int) and m["outcome"] == "ok" for m in source.metrics))
            receipt = self.store.inspect(profile.receipts[0])
            self.assertEqual(set(receipt["metrics"]), {"elapsed_ms", "bytes"})
            self.assertTrue(self.store.finding_status(profile.id, source).eligible)  # Timing never changes the evidence.

    def test_report_counts_each_model_request_once(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("report", Path(__file__).parents[1] / "evaluations" / "togomcp" / "report.py")
        report = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(report)
        usage = {"input_tokens": 10, "cache_creation_input_tokens": 100, "cache_read_input_tokens": 1000, "output_tokens": 5}
        entries = [{"type": "assistant", "message": {"id": "m1", "usage": dict(usage, output_tokens=1)}},
                   {"type": "assistant", "message": {"id": "m1", "usage": usage}},
                   {"type": "assistant", "message": {"id": "m2", "usage": usage}}, {"type": "user", "message": {}}]
        self.assertEqual(report.tokens(entries), {"model_requests": 2, "input_tokens": 20, "cache_creation_input_tokens": 200,
                                                  "cache_read_input_tokens": 2000, "output_tokens": 10})



def chained():
    """A sorted store's prefix is one run of similar subjects: 300 position nodes sort first (urn:a:...), while the
    proteins, domains, locations and genes that link to them sort after (urn:m:..., urn:z:...)."""
    data = Dataset()
    g = data.graph(URIRef(CATALOG))
    for i in range(300):
        g.add((URIRef(f"urn:a:pos:{i:04d}"), RDF.type, ex("Position")))
        g.add((URIRef(f"urn:a:pos:{i:04d}"), ex("at"), Literal(i, datatype=XSD.integer)))
    for i in range(40):
        location, domain, protein = URIRef(f"urn:m:loc:{i}"), URIRef(f"urn:m:dom:{i}"), URIRef(f"urn:z:protein:{i}")
        g.add((location, ex("begin"), URIRef(f"urn:a:pos:{i:04d}")))
        g.add((domain, ex("location"), location))
        g.add((domain, RDF.type, ex("Domain")))
        g.add((protein, ex("hasPart"), domain))
        g.add((protein, ex("geneOf"), URIRef(f"urn:z:gene:{i}")))
    return data


class Sorted(Endpoint):
    """Streams samples in subject order, as a sorted triple store's index does."""

    def __init__(self, data, fail_after=None):
        super().__init__(data)
        self.fail_after, self.expansions = fail_after, 0

    def open(self, request, timeout):
        from urllib.parse import parse_qs, urlencode
        query = parse_qs(request.data.decode())["query"][0]
        if query.startswith("SELECT ?s ?p ?o"):
            query = re.sub(r"\} LIMIT (\d+)$", r"} ORDER BY ?s ?p ?o LIMIT \1", query)
            request.data = urlencode({"query": query}).encode()
        response = super().open(request, timeout)
        if query.startswith("SELECT DISTINCT ?n"):
            self.expansions += 1
            if self.fail_after is not None and self.expansions > self.fail_after:
                response.headers["X-SQL-State"] = "S1TAT"  # A partial answer at the time limit.
        return response


class StructuralWalkTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = EvidenceStore(Path(self.temp.name) / "e.sqlite")
        self.addCleanup(lambda: self.store.close())

    def profile(self, endpoint, **bounds):
        source = remote(endpoint, (CATALOG,), view=VIEW)
        return profile_graph(source, self.store, CATALOG, sample_rows=20, classes=1, instances=3, max_rows=32, **bounds)

    def test_a_sorted_prefix_alone_sees_one_kind_of_subject(self):
        profile = self.profile(Sorted(chained()))["finding"]
        self.assertEqual({c for c, _ in profile.classes}, {"urn:ex:Position"})
        self.assertNotIn("urn:ex:hasPart", {p for p, _, _ in profile.predicates})

    def test_the_walk_reaches_connected_structures_within_strict_budgets(self):
        endpoint = Sorted(chained())
        result = self.profile(endpoint, walk_hops=4, walk_nodes=4, max_probes=7)
        profile = result["finding"]
        predicates = {p for p, _, _ in profile.predicates}
        self.assertTrue({"urn:ex:begin", "urn:ex:location", "urn:ex:hasPart", "urn:ex:geneOf"} <= predicates)
        self.assertIn("urn:ex:Domain", {c for c, _ in profile.classes})
        self.assertLessEqual(result["probes"], 7)
        self.assertIn("bounded structural walk", profile.method)
        walks = [q for q in endpoint.queries if q.startswith("SELECT DISTINCT ?n")]
        for query in walks:  # Per-hop node budget, and never a class IRI.
            nodes = re.findall(r"<([^>]+)>", query.split("VALUES ?g")[0])
            self.assertLessEqual(len(nodes), 4)
            self.assertFalse({"urn:ex:Position", "urn:ex:Domain"} & set(nodes))
        self.assertTrue(self.store.finding_status(profile.id, remote(Sorted(chained()), (CATALOG,), view=VIEW)).eligible)

    def test_a_small_budget_records_unexplored_namespaces_and_a_failed_step_stops_the_walk(self):
        tight = self.profile(Sorted(chained()), walk_hops=4, walk_nodes=1, max_probes=4)["finding"]
        self.assertTrue(any(l.endswith("observed namespaces not expanded by the walk") for l in tight.limits))
        self.store.close()
        self.store = EvidenceStore(Path(self.temp.name) / "fresh.sqlite")  # Otherwise the profile above is reused.
        failing = Sorted(chained(), fail_after=1)  # The class expansion succeeds; the first walk step is partial.
        result = self.profile(failing, walk_hops=4, walk_nodes=4, max_probes=7)
        self.assertEqual(failing.expansions, 2)  # No further step after the failure, and no retry.
        self.assertEqual(len(result["finding"].receipts), 3)  # The profile keeps what earlier probes observed.
        self.assertNotIn("bounded structural walk", result["finding"].method)



class RefinementTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = EvidenceStore(Path(self.temp.name) / "e.sqlite")
        self.addCleanup(lambda: self.store.close())

    def test_walk_prefers_local_entities_over_object_only_hubs(self):
        data = chained()
        hub = URIRef("urn:ext:taxon:1")  # An object-only namespace every location points to: a likely hub.
        for i in range(40):
            data.graph(URIRef(CATALOG)).add((URIRef(f"urn:m:loc:{i}"), ex("taxon"), hub))
        endpoint = Sorted(data)
        profile_graph(remote(endpoint, (CATALOG,), view=VIEW), self.store, CATALOG, sample_rows=20, classes=1,
                      instances=3, max_rows=32, walk_hops=2, walk_nodes=1, max_probes=5)
        walked = [re.findall(r"<([^>]+)>", q.split("VALUES ?g")[0]) for q in endpoint.queries if q.startswith("SELECT DISTINCT ?n")][1:]
        self.assertTrue(walked and all("urn:ext:taxon:1" not in nodes for nodes in walked))  # Local nodes went first.

    def test_indicator_policies_are_weak_and_honest(self):
        from unittest.mock import patch
        from datetime import datetime, timezone
        from ariadne.evidence import freshness_state
        from ariadne.http_source import HttpSource
        made = {}
        for policy in ("sample-digest", "none"):
            endpoint = Endpoint(catalog())
            with patch("ariadne.http_source.build_opener", return_value=endpoint):
                made[policy] = source = HttpSource(VIEW, "http://sparql.test/sparql", graphs=(CATALOG, NOTES), indicators=policy)
            values = {v for k, v in source.freshness_indicators.items() if k != "@source"}
            if policy == "none":
                self.assertEqual((values, endpoint.queries), ({"unmeasured"}, []))  # Nothing is measured.
            else:
                self.assertTrue(all(re.fullmatch(r"digest:[0-9a-f]{16}", v) for v in values))
                self.assertTrue(all(q.endswith("LIMIT 32") and "COUNT" not in q for q in endpoint.queries))
        profile = profile_graph(made["none"], self.store, NOTES)["finding"]
        status = self.store.finding_status(profile.id, made["none"])
        self.assertEqual((status.eligible, status.freshness), (True, "unmeasured"))  # Never "no change detected".
        self.assertIn("source changed", self.store.finding_status(profile.id, made["sample-digest"]).reasons)
        with self.assertRaises(ValueError):
            HttpSource(VIEW, "http://sparql.test/sparql", graphs=(NOTES,), indicators="guess")


if __name__ == "__main__":
    unittest.main()
