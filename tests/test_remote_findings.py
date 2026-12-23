"""Graph-scoped Findings over HTTP (docs/REMOTE_FINDINGS_PROPOSAL.md); offline, mocked HTTP backed by rdflib."""

from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import URLError
from urllib.parse import parse_qs

from rdflib import URIRef

from ariadne import package as package_module
from ariadne.deployment import load_config, make_source
from ariadne.evidence import INDICATOR_MAX_AGE, EvidenceStore
from ariadne.exploration import discover_bridge, observe_graph_occurrence
from ariadne.http_source import HttpSource
from ariadne.ir import Boolean, Compare, GraphScope, Hop, Intent, Literal, Origin, SourceView
from ariadne.lint import lint
from ariadne.package import knowledge_package
from ariadne.sparql import GroundedPlan, LocalDatasetSource, path_plan
from test_ambiguity import GRAPHS, POOL, SCOPE as TWO, two_routes
from test_bridges import DATA, GENE, GENES, PROTEIN, VIEW, dataset
from test_deployment import Response
from test_mie_adapter import mie

URL = "http://sparql.test:8890/sparql"
LINK = "urn:p:link"


class Endpoint:
    """Stands in for a SPARQL endpoint: answers each POSTed query from an rdflib Dataset and records it."""

    def __init__(self, data):
        self.data, self.queries, self.failure = data, [], None

    def open(self, request, timeout):
        if self.failure:
            raise self.failure
        self.queries.append(parse_qs(request.data.decode())["query"][0])
        return Response(self.data.query(self.queries[-1]).serialize(format="json"),
                        mime="application/sparql-results+json")


def remote(endpoint, graphs=DATA.graphs, *, url=URL, view=VIEW):
    with patch("ariadne.http_source.build_opener", return_value=endpoint):
        return HttpSource(view, url, graphs=graphs)


def route_query(graphs=("urn:g:bridge", "urn:g:genes", "urn:g:proteins")):
    values = " ".join(f"<{g}>" for g in graphs)
    return (f"SELECT ?gene ?protein WHERE {{ VALUES ?g {{ {values} }} GRAPH ?g {{ ?gene <{LINK}> ?key }} "
            f"GRAPH ?g {{ ?acc <{LINK}> ?key }} GRAPH ?g {{ ?protein <{LINK}> ?acc }} }}")


class RemoteFindingTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.now = datetime(2026, 10, 14, tzinfo=timezone.utc)
        self.store = EvidenceStore(Path(self.temp.name) / "evidence.sqlite", clock=lambda: self.now)
        self.addCleanup(lambda: self.store.close())
        self.endpoint = Endpoint(dataset())
        self.source = remote(self.endpoint)

    def genes(self, source=None):
        return discover_bridge(source or self.source, self.store, DATA, GENES, GENE, PROTEIN)

    def plan(self, scope):
        hop = Hop(predicate=LINK, direction="out", graphs=scope.graphs)
        return path_plan(VIEW, (hop,), (), GENES[0], PROTEIN, scope)

    def test_1_without_graphs_http_behaviour_is_unchanged(self):
        endpoint = Endpoint(dataset())
        source = remote(endpoint, None)
        self.assertEqual((endpoint.queries, source.authorized_scope, source.freshness_indicators),
                         ([], GraphScope(mode="local"), {}))
        self.assertNotIn("graphs", source._snapshot)  # The unqualified source identity is unchanged.
        with self.assertRaisesRegex(ValueError, "exceeds the authorized view"):
            source.prepare(self.plan(DATA))
        with self.assertRaisesRegex(ValueError, "Remote Explore is unqualified"):
            source.triple_count

    def test_2_only_plans_within_the_configured_graphs_are_admitted(self):
        self.assertEqual(len(self.endpoint.queries), len(DATA.graphs))  # One COUNT per graph, at construction.
        self.assertTrue(all(q.startswith("SELECT (COUNT(*) AS ?n) WHERE { GRAPH <") for q in self.endpoint.queries))
        self.assertEqual(self.source.authorized_scope, DATA)
        narrow = GraphScope(mode="named_set", graphs=("urn:g:genes",))
        self.source.execute(self.source.prepare(self.plan(narrow)), self.store)
        before = len(self.endpoint.queries)
        wider = GraphScope(mode="named_set", graphs=tuple(sorted(DATA.graphs + ("urn:g:system",))))
        for scope in (wider, GraphScope(mode="named_set", graphs=("urn:g:system",)),
                      GraphScope(mode="endpoint_union"), GraphScope(mode="local"), None):
            with self.subTest(scope=scope), self.assertRaisesRegex(ValueError, "exceeds the authorized view"):
                plan = self.plan(narrow).model_copy(update={"graph_scope": scope})
                self.source.prepare(plan)
        self.assertEqual(len(self.endpoint.queries), before)  # Rejected before any request.

    def test_3_graphs_come_only_from_configuration_and_are_the_source_identity(self):
        other = remote(Endpoint(dataset()), DATA.graphs[1:])
        self.assertNotEqual(other.revision, self.source.revision)
        self.assertEqual(self.source._snapshot["graphs"], list(DATA.graphs))
        profile = Path(self.temp.name) / "remote.toml"
        profile.write_text(f'''knowledge_dir = "k"
artifact_dir = "a"
[model]
base_url = "http://model.test:8080/v1"
name = "m"
[source]
endpoint = "{URL}"
id = "{VIEW.source}"
view = "{VIEW.view}"
graphs = {json.dumps(list(reversed(DATA.graphs)))}
''')
        with patch.dict(os.environ, {"ARIADNE_GRAPHS": "urn:g:system"}):  # No environment override exists.
            config = load_config(profile)
        with patch("ariadne.http_source.build_opener", return_value=Endpoint(dataset())):
            configured = make_source(config)
        self.assertEqual((configured.authorized_scope, configured.revision), (DATA, self.source.revision))
        endpoint = Endpoint(dataset())
        endpoint.failure = URLError("down")
        with patch("ariadne.http_source.build_opener", return_value=endpoint), \
                self.assertRaisesRegex(ValueError, "freshness indicators unavailable"):
            make_source(config)

    def test_4_qualified_receipts_rederive_and_tampering_makes_them_ineligible(self):
        unqualified = remote(Endpoint(dataset()), None)
        origin = Origin(basis="stated", span=(0, 1))
        intent = Intent(version="0.1", question="q", view=VIEW, signatures=(), answer=Boolean(
            origin=origin, where=Compare(origin=origin, operator="eq", left=Literal(value=True), right=Literal(value=True))))
        request = unqualified.prepare(GroundedPlan(intent=intent, relations=(), entities=(), basis="b"))
        unqualified.execute(request, self.store)
        with self.assertRaisesRegex(ValueError, "qualified source snapshot"):
            self.store._validated_receipt(request.id)

        result = self.genes()
        bridge = result["findings"][0]
        self.assertTrue(self.store.finding_status(bridge.id, self.source).eligible)
        receipt = bridge.receipts[0]
        original = self.store.inspect(receipt)
        tampered = {
            "request": lambda r: r["request"].update(sparql=r["request"]["sparql"] + " "),
            "answer": lambda r: r["answer"]["values"].clear(),
            "raw result": lambda r: r.update(raw_result=r["raw_result"].replace("protein:", "protein:x")),
            "descriptor": lambda r: r["source"].update(graphs=r["source"]["graphs"][:-1]),
            "scope authorization": lambda r: r["scope"]["authorized"].update(graphs=r["scope"]["query"]["graphs"][:-1]),
            "source identity": lambda r: r["scope"]["fingerprints"].update({"@source": "0" * 64}),
            "indicator": lambda r: r["scope"]["fingerprints"].update({DATA.graphs[0]: "triples"}),
        }
        for name, change in tampered.items():
            with self.subTest(tampered=name):
                record = json.loads(json.dumps(original))
                change(record)
                self.store._write(receipt, record)  # Checksum recomputed, so only re-derivation can catch it.
                self.assertFalse(self.store.finding_status(bridge.id, self.source).eligible)
        self.store._write(receipt, original)
        self.assertTrue(self.store.finding_status(bridge.id, self.source).eligible)

    def test_5_findings_never_transfer_to_another_source_view_or_scope(self):
        bridge = self.genes()["findings"][0]
        self.assertEqual(bridge.freshness, "indicator")
        self.assertEqual(dict(bridge.fingerprints)["@source"], self.source.revision)
        superset = tuple(sorted(DATA.graphs + ("urn:g:system",)))
        others = {
            "endpoint": remote(Endpoint(dataset()), url="http://mirror.test/sparql"),
            "graph list": remote(Endpoint(dataset()), superset),
            "view": remote(Endpoint(dataset()), view=SourceView(source=VIEW.source, view="other")),
            "local copy": LocalDatasetSource(VIEW, dataset(), DATA),
            "narrower": remote(Endpoint(dataset()), DATA.graphs[1:]),
        }
        for name, other in others.items():
            with self.subTest(source=name):
                self.assertFalse(self.store.finding_status(bridge.id, other).eligible)
                shown = knowledge_package(self.store, other)
                self.assertEqual((shown["findings"], shown["withheld"]), ([], []))
                if name != "view":
                    self.assertEqual(lint(route_query(), self.store, other)["recognized_routes"], [])
        reasons = self.store.finding_status(bridge.id, others["endpoint"]).reasons
        self.assertIn("source changed", reasons)
        self.assertIn(bridge.id, lint(route_query(), self.store, self.source)["recognized_routes"])

    def test_6_indicators_only_detect_change_and_expire(self):
        bridge = self.genes()["findings"][0]
        status = self.store.finding_status(bridge.id, self.source)
        self.assertEqual((status.eligible, status.freshness), (True, "no change detected"))
        self.assertEqual(bridge.max_age_seconds, INDICATOR_MAX_AGE)
        again = remote(Endpoint(dataset()))  # Same counts, measured anew.
        self.assertEqual(self.store.finding_status(bridge.id, again).freshness, "no change detected")
        changed = dataset()
        changed.graph(URIRef("urn:g:genes")).add((URIRef("urn:gene:9"), URIRef(LINK), URIRef("urn:key:9")))
        status = self.store.finding_status(bridge.id, remote(Endpoint(changed)))
        self.assertEqual((status.eligible, status.freshness, "source changed" in status.reasons), (False, "changed", True))
        self.now += timedelta(seconds=INDICATOR_MAX_AGE + 1)
        status = self.store.finding_status(bridge.id, again)
        self.assertEqual((status.eligible, status.freshness), (False, "expired"))
        occurrence = observe_graph_occurrence(again, self.store, LINK, DATA)["finding"]
        self.assertEqual((occurrence.freshness, occurrence.evidence), ("indicator", "exhaustive"))
        self.assertNotEqual(self.store.finding_status(occurrence.id, again).freshness, "unchanged")

    def test_7_bridges_over_http_are_sampled_with_witnessed_paths_and_ambiguity_rules(self):
        result = self.genes()
        self.assertEqual(result["outcome"], "found")
        bridge = result["findings"][0]
        self.assertEqual((bridge.evidence, bridge.sample, bridge.guards), ("sampled", (2, 3), ((1, "urn:key:"), (2, "urn:acc:"))))
        entry = next(e for e in knowledge_package(self.store, self.source)["findings"] if e["id"] == bridge.id)
        self.assertEqual(entry["freshness"]["basis"], "indicator")
        self.assertEqual(entry["witnessed_paths"][0]["graphs"], [["urn:g:genes"], ["urn:g:bridge"], ["urn:g:proteins"]])
        self.assertFalse(any("urn:g:system" in q for q in self.endpoint.queries))  # Never read outside the list.
        ambiguous = remote(Endpoint(two_routes(lambda i: f"urn:protein:other{i}")), GRAPHS)
        result = discover_bridge(ambiguous, self.store, TWO, POOL, GENE, PROTEIN)
        self.assertEqual(result["outcome"], "ambiguous")
        self.assertTrue(all(not self.store.finding_status(f.id, ambiguous, use="answer").eligible for f in result["findings"]))

    def test_8_remote_routes_need_a_recheck_before_projection(self):
        bridge = self.genes()["findings"][0]
        plain = knowledge_package(self.store, self.source)
        guidance = next(e for e in plain["findings"] if e["id"] == bridge.id)["guidance"]
        self.assertEqual((guidance["eligible"], guidance["reasons"]), (False, ["remote route not rechecked in this packaging run"]))
        self.assertEqual(mie.project(plain)["examples"], [])

        before = len(self.endpoint.queries)
        rechecked = knowledge_package(self.store, self.source, recheck=True)
        guidance = next(e for e in rechecked["findings"] if e["id"] == bridge.id)["guidance"]
        self.assertTrue(guidance["eligible"])
        self.assertEqual((guidance["recheck"]["reproduced"], guidance["recheck"]["anchors"],
                          guidance["recheck"]["checked_at"]), (True, 2, self.now.isoformat()))
        self.assertEqual(len(self.endpoint.queries) - before, 2)  # One join witness per supporting anchor.
        for item in guidance["recheck"]["receipts"]:
            self.assertIsNone(self.store.inspect(item["id"])["error"])
        self.assertEqual(len(mie.project(rechecked)["examples"]), 1)

        swapped = dataset()  # Same triple counts, so the indicators detect nothing; only the recheck can.
        proteins = swapped.graph(URIRef("urn:g:proteins"))
        proteins.remove((URIRef("urn:protein:2"), URIRef(LINK), URIRef("urn:acc:2")))
        proteins.add((URIRef("urn:protein:3"), URIRef(LINK), URIRef("urn:acc:2")))
        moved = remote(Endpoint(swapped))
        self.assertTrue(self.store.finding_status(bridge.id, moved).eligible)
        package = knowledge_package(self.store, moved, recheck=True)
        guidance = next(e for e in package["findings"] if e["id"] == bridge.id)["guidance"]
        self.assertFalse(guidance["eligible"])
        self.assertIn("recheck returned different targets for urn:gene:2", guidance["reasons"])
        self.assertEqual(mie.project(package)["examples"], [])

        failing = remote(Endpoint(dataset()))
        failing._opener.failure = URLError("down")
        guidance = next(e for e in knowledge_package(self.store, failing, recheck=True)["findings"]
                        if e["id"] == bridge.id)["guidance"]
        self.assertFalse(guidance["eligible"])
        self.assertTrue(guidance["reasons"][0].startswith("recheck query for urn:gene:1 failed"))
        with patch.object(package_module, "RECHECK_LIMIT", 1):
            guidance = next(e for e in knowledge_package(self.store, self.source, recheck=True)["findings"]
                            if e["id"] == bridge.id)["guidance"]
        self.assertEqual(guidance["reasons"], ["recheck needs 2 queries, over the limit of 1"])

    def test_cli_remote_package_arguments_fail_closed(self):
        for extra in (["--recheck"], ["--profile", "x.toml", "data.trig"], ["--profile", "x.toml", "--graph", "urn:g:a"]):
            with self.subTest(extra=extra):
                result = subprocess.run([sys.executable, "-m", "ariadne", "package", "db.sqlite", *extra],
                                        capture_output=True, text=True, timeout=60, cwd=self.temp.name,
                                        env=os.environ | {"PYTHONPATH": str(Path(__file__).parents[1] / "src")})
                self.assertEqual((result.returncode, result.stdout), (2, ""))

    def test_every_outbound_query_stays_within_the_configured_graphs(self):
        """Ariadne bypasses the evaluation gateway, so its own admission must confine the actual query text."""
        from rdflib import Variable
        from ariadne.lint import _parse
        from test_value_maps import GLYCAN, GLYCANS, GRAPHS as MAPPED, PROTEIN as TARGET, SCOPE as MAPPED_SCOPE, data
        runs = [(self.endpoint, DATA.graphs, lambda: self.genes())]  # The fixture's system graph is not authorized.
        mapped = Endpoint(data())
        source = remote(mapped, MAPPED)
        runs.append((mapped, MAPPED, lambda: discover_bridge(source, self.store, MAPPED_SCOPE, GLYCANS, GLYCAN, TARGET,
                                                             value_maps=(GLYCAN,))))
        for endpoint, allowed, discover in runs:
            discover()
            knowledge_package(self.store, source if endpoint is mapped else self.source, recheck=True)
            self.assertGreater(len(endpoint.queries), 10)
            for query in endpoint.queries:
                with self.subTest(query=query[:80]):
                    parsed, clauses = _parse(query)
                    self.assertEqual((list(clauses), parsed["service"]), ([], False))  # No FROM, FROM NAMED or SERVICE.
                    self.assertTrue(all(t["graph"] is not None for t in parsed["triples"]))  # Every pattern is in a GRAPH.
                    for graph in parsed["graphs"]:
                        members = parsed["values"].get(graph, set()) if isinstance(graph, Variable) else {graph}
                        self.assertTrue(members and {str(g) for g in members} <= set(allowed))
            self.assertFalse(any("urn:g:system" in q or "GRAPH ?g {" in q and "VALUES ?g" not in q for q in endpoint.queries))


if __name__ == "__main__":
    unittest.main()
