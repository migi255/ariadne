"""M2b: narrow, evidence-backed SPARQL lint; warnings need recorded evidence, unknowns are never verdicts; offline."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from rdflib import Dataset, URIRef

from ariadne.evidence import EvidenceStore
from ariadne.exploration import discover_bridge, observe_graph_occurrence
from ariadne.http_source import HttpSource
from ariadne.ir import GraphScope
from ariadne.lint import lint
from ariadne.package import dumps, knowledge_package
from ariadne.sparql import LocalDatasetSource
from test_ambiguity import POOL, SCOPE, two_routes
from test_bridges import COMPOUND, COMPOUNDS, DATA, FIXTURE, GENE, GENES, PATHWAY, PROTEIN, VIEW, dataset

P = "PREFIX p: <urn:p:> "
GOOD = P + """SELECT ?protein WHERE { VALUES ?gene { <urn:gene:1> }
  GRAPH <urn:g:genes> { ?gene p:link ?key } GRAPH <urn:g:bridge> { ?acc p:link ?key }
  GRAPH <urn:g:proteins> { ?protein p:link ?acc }
  FILTER(STRSTARTS(STR(?key), "urn:key:")) FILTER(STRSTARTS(STR(?acc), "urn:acc:")) }"""
UNGUARDED = GOOD.replace('FILTER(STRSTARTS(STR(?acc), "urn:acc:"))', "")
NO_GUARDS = UNGUARDED.replace('FILTER(STRSTARTS(STR(?key), "urn:key:"))', "")
WRONG_GRAPH = GOOD.replace("GRAPH <urn:g:proteins> { ?protein", "GRAPH <urn:g:pathways> { ?protein")
PATHWAYS = P + """SELECT ?pathway WHERE { GRAPH <urn:g:reactions> { ?compound p:participatesIn ?step }
  GRAPH <urn:g:pathways> { ?step p:partOf ?pathway } FILTER(STRSTARTS(STR(?step), "urn:step:")) }"""


def codes(report, level=None):
    return [d["code"] for d in report["diagnostics"] if level in (None, d["level"])]


class LintTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "e.sqlite"
        self.store = EvidenceStore(self.path)
        self.addCleanup(lambda: self.store.close())
        self.source = LocalDatasetSource(VIEW, dataset(), DATA)

    def genes(self):
        return discover_bridge(self.source, self.store, DATA, GENES, GENE, PROTEIN)["findings"][0]

    def lint(self, query, source=None):
        return lint(query, self.store, source or self.source)

    def test_recorded_route_with_its_guards_and_graphs_draws_no_warning_but_is_not_called_correct(self):
        bridge = self.genes()
        report = self.lint(GOOD)
        self.assertEqual((report["status"], report["diagnostics"], report["recognized_routes"]),
                         ("no_evidence_based_issues", [], [bridge.id]))
        self.assertIn("not evidence that a query is correct", report["notice"])
        self.assertEqual(dumps(report), dumps(self.lint(GOOD)))  # Deterministic.

    def test_wrong_graph_and_missing_demonstrated_guard_are_evidence_backed_warnings(self):
        bridge = self.genes()
        wrong = self.lint(WRONG_GRAPH)
        [warning] = [d for d in wrong["diagnostics"] if d["level"] == "warning"]
        self.assertEqual(warning["code"], "predicate-not-in-graph")
        occurrence = self.store.finding(warning["evidence"][0])
        self.assertEqual((occurrence.kind, occurrence.evidence, occurrence.predicate), ("occurrence", "exhaustive", "urn:p:link"))
        self.assertNotIn("urn:g:pathways", occurrence.graphs)
        self.assertIn("urn:g:pathways", occurrence.scope.graphs)  # Absence is complete within the stated scope.
        # Per-hop provenance is kept apart from predicate location: it is reported, never a warning.
        self.assertIn("hop-graph-unwitnessed", codes(wrong, "unknown"))
        missing = self.lint(NO_GUARDS)
        [guard] = [d for d in missing["diagnostics"] if d["level"] == "warning"]
        self.assertEqual((guard["code"], guard["evidence"]), ("bridge-guard-missing", [bridge.id, *bridge.near_miss]))
        self.assertIn("urn:acc:", guard["message"])
        # Near-miss runs dropped all guards together: dropping one alone is not shown to matter.
        partial = self.lint(UNGUARDED)
        self.assertEqual((partial["status"], codes(partial)), ("no_evidence_based_issues", ["bridge-guard-partial"]))
        self.assertEqual({(str(r[0]),) for r in dataset().query(UNGUARDED)}, {(str(r[0]),) for r in dataset().query(GOOD)})

    def test_false_positive_controls(self):
        self.genes()
        discover_bridge(self.source, self.store, DATA, COMPOUNDS, COMPOUND, PATHWAY)
        unneeded = self.lint(PATHWAYS)  # A guard the evidence never required is not a problem.
        self.assertEqual((unneeded["status"], codes(unneeded)), ("no_evidence_based_issues", []))
        regex = self.lint(GOOD.replace('FILTER(STRSTARTS(STR(?acc), "urn:acc:"))', 'FILTER(REGEX(STR(?acc), "^urn:acc:"))'))
        self.assertEqual((regex["status"], codes(regex)), ("no_evidence_based_issues", ["guard-unrecognized"]))
        text = self.lint(P + 'SELECT * WHERE { # GRAPH <urn:g:system> { ?a p:Link ?b } GRAPH <urn:g:pathways> { ?a p:link ?b }\n'
                         'GRAPH <urn:g:genes> { ?a p:link "GRAPH <urn:g:pathways> { p:Link }" } }')
        self.assertEqual((text["status"], codes(text)), ("no_evidence_based_issues", []))  # Parsed structure, not text.
        unknown = self.lint(P + "SELECT * WHERE { GRAPH <urn:g:genes> { ?a p:label ?b } GRAPH <urn:g:genes> { ?a p:never ?b } }")
        self.assertEqual(codes(unknown), ["no-occurrence-evidence"] * 2)  # No completeness proof: no verdict.
        self.assertEqual(unknown["status"], "no_evidence_based_issues")
        some = self.lint(P + "SELECT * WHERE { VALUES ?g { <urn:g:genes> <urn:g:pathways> } GRAPH ?g { ?a p:link ?b } }")
        self.assertEqual(codes(some), [])  # Present in one of the allowed graphs: the pattern can match.
        wrong = self.lint(GOOD.replace('STR(?acc), "urn:acc:"', 'STR(?acc), "urn:ext:"'))
        self.assertEqual(codes(wrong), ["guard-unrecognized"])  # Not the demonstrated guard, but filtered: no verdict.

    def test_case_mismatch_needs_complete_evidence_of_absence(self):
        self.genes()
        query = P + "SELECT * WHERE { GRAPH <urn:g:genes> { ?a p:Link ?b } }"
        before = self.lint(query)
        self.assertEqual(codes(before), ["no-occurrence-evidence"])
        self.assertIn("differing only in case is observed: urn:p:link", before["diagnostics"][0]["message"])
        absent = observe_graph_occurrence(self.source, self.store, "urn:p:Link", DATA)["finding"]
        [warning] = self.lint(query)["diagnostics"]
        self.assertEqual((warning["level"], warning["code"], warning["evidence"]), ("warning", "predicate-case-mismatch", [absent.id]))
        both = dataset()  # Where both spellings occur, neither is a mistake.
        both.graph(URIRef("urn:g:literature")).add((URIRef("urn:x:1"), URIRef("urn:p:Link"), URIRef("urn:x:2")))
        source = LocalDatasetSource(VIEW, both, DATA)
        for predicate in ("urn:p:link", "urn:p:Link"):
            observe_graph_occurrence(source, self.store, predicate, DATA)
        self.assertEqual(codes(lint(P + "SELECT * WHERE { GRAPH <urn:g:genes> { ?a p:link ?b } }", self.store, source)), [])

    def test_policy_violations_are_blocked_without_disclosing_whether_graphs_exist(self):
        self.genes()
        cases = {
            P + "SELECT * WHERE { GRAPH <urn:g:system> { ?a p:link ?b } }": "graph-outside-authorized-scope",
            P + "SELECT * FROM <urn:g:genes> WHERE { GRAPH <urn:g:genes> { ?a p:link ?b } }": "dataset-clause-not-admitted",
            P + "SELECT * WHERE { GRAPH ?g { ?a p:link ?b } }": "unrestricted-graph-variable",
            P + "SELECT * WHERE { VALUES ?g { <urn:g:genes> <urn:g:system> } GRAPH ?g { ?a p:link ?b } }": "graph-outside-authorized-scope",
            P + "SELECT * WHERE { ?a p:link ?b }": "unscoped-pattern",
            P + "SELECT * WHERE { SERVICE <http://other.invalid/sparql> { ?a p:link ?b } }": "service-not-admitted",
            P + "SELECT * FROM NAMED <urn:g:secret> WHERE { GRAPH ?g { ?a p:link ?b } }": "graph-outside-authorized-scope",
            P + "SELECT * WHERE { GRAPH <urn:g:genes> { ?a p:link ?b } FILTER EXISTS { GRAPH <urn:g:system> { ?b p:link ?c } } }":
                "graph-outside-authorized-scope",
            "DROP GRAPH <urn:g:genes>": "update-not-admitted",
        }
        for query, code in cases.items():
            with self.subTest(code=code):
                report = self.lint(query)
                self.assertEqual(report["status"], "blocked")
                self.assertIn(code, codes(report, "blocked"))
        named = self.lint(P + "SELECT * FROM NAMED <urn:g:secret> WHERE { GRAPH ?g { ?a p:link ?b } }")
        self.assertIn("urn:g:secret", named["diagnostics"][0]["message"])  # The clause's own IRI, not a key name.
        restricted = self.lint(P + "SELECT * WHERE { GRAPH <urn:g:system> { ?a p:link ?b } }")["diagnostics"][0]["message"]
        invented = self.lint(P + "SELECT * WHERE { GRAPH <urn:g:nowhere> { ?a p:link ?b } }")["diagnostics"][0]["message"]
        self.assertEqual(restricted.replace("urn:g:system", "X"), invented.replace("urn:g:nowhere", "X"))
        allowed = self.lint(P + "SELECT * WHERE { VALUES ?g { <urn:g:genes> <urn:g:bridge> } GRAPH ?g { ?a p:link ?b } }")
        self.assertEqual(allowed["status"], "no_evidence_based_issues")

    def test_unsupported_constructs_never_get_a_confident_verdict(self):
        self.genes()
        for construct, body in {
            "OPTIONAL": "GRAPH <urn:g:genes> { ?a p:link ?b OPTIONAL { ?b p:link ?c } }",
            "UNION": "{ GRAPH <urn:g:genes> { ?a p:link ?b } } UNION { GRAPH <urn:g:bridge> { ?a p:link ?b } }",
            "property path": "GRAPH <urn:g:genes> { ?a p:link+ ?b }",
            "subquery": "{ SELECT ?a WHERE { GRAPH <urn:g:genes> { ?a p:link ?b } } }",
            "EXISTS": "GRAPH <urn:g:genes> { ?a p:link ?b } FILTER NOT EXISTS { GRAPH <urn:g:bridge> { ?b p:link ?c } }",
        }.items():
            with self.subTest(construct=construct):
                report = self.lint(P + "SELECT * WHERE { " + body + " }")
                self.assertEqual(report["status"], "not_fully_analysed")
                self.assertIn(construct, report["analysis"]["unsupported"])
                self.assertIn("construct-not-analysed", codes(report, "unknown"))
        unparsed = self.lint("SELECT * WHERE { ?a ?b }")
        self.assertEqual((unparsed["status"], codes(unparsed)), ("not_fully_analysed", ["not-parsed"]))
        # Evidence still applies to a pattern whose graph is explicit, even inside OPTIONAL: it can never match.
        inside = self.lint(P + "SELECT * WHERE { GRAPH <urn:g:genes> { ?a p:link ?b } OPTIONAL { GRAPH <urn:g:pathways> { ?b p:link ?c } } }")
        self.assertIn("predicate-not-in-graph", codes(inside, "warning"))

    def test_ambiguous_incomplete_stale_and_tampered_routes_are_flagged(self):
        ambiguous = LocalDatasetSource(VIEW, two_routes(lambda i: f"urn:protein:iso{i}"), SCOPE)
        discover_bridge(ambiguous, self.store, SCOPE, POOL, GENE, PROTEIN)
        query = P + "SELECT * WHERE { GRAPH <urn:g:a> { ?g p:x ?k } GRAPH <urn:g:b> { ?k p:y ?p } }"
        [warning] = [d for d in lint(query, self.store, ambiguous)["diagnostics"] if d["level"] == "warning"]
        self.assertEqual(warning["code"], "relationship-not-answer-safe")
        self.assertIn("competing route", warning["message"])
        discover_bridge(self.source, self.store, DATA, COMPOUNDS, COMPOUND, PATHWAY, max_probes=14)
        incomplete = [d for d in self.lint(PATHWAYS)["diagnostics"] if d["level"] == "warning"]
        self.assertEqual([d["code"] for d in incomplete], ["relationship-not-answer-safe"])
        self.assertIn("search incomplete", incomplete[0]["message"])
        bridge = self.genes()
        changed = dataset()
        changed.graph(URIRef("urn:g:bridge")).add((URIRef("urn:acc:9"), URIRef("urn:p:link"), URIRef("urn:key:9")))
        stale = lint(GOOD, self.store, LocalDatasetSource(VIEW, changed, DATA))
        self.assertIn("relationship-evidence-ineligible", codes(stale, "warning"))
        self.assertNotIn("predicate-not-in-graph", codes(lint(WRONG_GRAPH, self.store, LocalDatasetSource(VIEW, changed, DATA))))
        record = self.store.inspect(bridge.receipts[0])
        record["answer"]["values"] = []
        self.store._write(bridge.receipts[0], record)
        [tampered] = [d for d in self.lint(GOOD)["diagnostics"] if d["level"] == "warning"]
        self.assertIn("receipts missing, tampered", tampered["message"])

    def test_observed_fan_out_is_a_warning_only_where_tested_anchors_showed_it(self):
        data = Dataset()
        for i in range(3):
            data.graph(URIRef("urn:g:a")).add((URIRef(f"urn:gene:{i}"), URIRef("urn:p:x"), URIRef(f"urn:k:{i}")))
            for j in range(1 + (i < 2)):
                data.graph(URIRef("urn:g:b")).add((URIRef(f"urn:k:{i}"), URIRef("urn:p:y"), URIRef(f"urn:protein:{i}-{j}")))
        scope = GraphScope(mode="named_set", graphs=("urn:g:a", "urn:g:b"))
        source = LocalDatasetSource(VIEW, data, scope)
        discover_bridge(source, self.store, scope, ("urn:gene:0", "urn:gene:1", "urn:gene:2"), GENE, PROTEIN)
        query = P + "SELECT * WHERE { GRAPH <urn:g:a> { ?g p:x ?k } GRAPH <urn:g:b> { ?k p:y ?p } }"
        [warning] = [d for d in lint(query, self.store, source)["diagnostics"] if d["level"] == "warning"]
        self.assertEqual(warning["code"], "fan-out-observed")
        self.assertIn("On 2 of 3 supporting tested anchors", warning["message"])
        self.genes()
        self.assertEqual(codes(self.lint(GOOD)), [])  # One target per tested anchor: no fan-out claimed.

    def test_two_callers_with_overlapping_scopes_see_nothing_of_each_other(self):
        first = GraphScope(mode="named_set", graphs=("urn:g:bridge", "urn:g:genes", "urn:g:literature", "urn:g:proteins"))
        second = GraphScope(mode="named_set", graphs=("urn:g:bridge", "urn:g:literature", "urn:g:pathways", "urn:g:reactions"))
        alice, bob = LocalDatasetSource(VIEW, dataset(), first), LocalDatasetSource(VIEW, dataset(), second)
        genes = discover_bridge(alice, self.store, first, GENES, GENE, PROTEIN)["findings"]
        pathways = discover_bridge(bob, self.store, second, COMPOUNDS, COMPOUND, PATHWAY)["findings"]
        own = {"alice": {f.id for f in genes}, "bob": {f.id for f in pathways}}
        private = {"alice": ("urn:g:genes", "urn:g:proteins"), "bob": ("urn:g:pathways", "urn:g:reactions")}
        queries = {"alice": GOOD, "bob": PATHWAYS}
        for me, other, source in (("alice", "bob", alice), ("bob", "alice", bob)):
            with self.subTest(caller=me):
                mine = lint(queries[me], self.store, source)
                self.assertTrue(set(mine["recognized_routes"]) <= own[me] and mine["recognized_routes"])
                theirs = lint(queries[other], self.store, source)  # Their query, under my authorization.
                self.assertEqual(theirs["status"], "blocked")
                self.assertEqual(theirs["recognized_routes"], [])
                outputs = dumps(mine) + dumps(knowledge_package(self.store, source))
                outputs += dumps({k: v for k, v in theirs.items() if k != "diagnostics"})
                for identifier in own[other]:
                    self.assertNotIn(identifier, outputs + dumps(theirs))
                for graph in private[other]:
                    self.assertNotIn(graph, outputs)  # Only my own query text may name their graphs.
        remote = HttpSource(VIEW, "http://sparql.invalid/sparql")
        report = lint(P + "SELECT * WHERE { ?a p:link ?b }", self.store, remote)
        self.assertEqual((codes(report), remote.query_count), (["no-occurrence-evidence"], 0))
        self.assertEqual(lint(GOOD, self.store, remote)["status"], "blocked")  # HTTP admits no graph-scoped plans.

    def test_cli_matches_the_library_and_reads_nothing_but_its_inputs(self):
        self.genes()
        query = Path(self.temp.name) / "q.rq"
        query.write_text(UNGUARDED, encoding="utf-8")
        command = [sys.executable, "-m", "ariadne", "lint", str(self.path), str(FIXTURE), "--source", VIEW.source,
                   "--view", VIEW.view, "--query", str(query), *[arg for g in DATA.graphs for arg in ("--graph", g)]]
        result = subprocess.run(command, capture_output=True, text=True, timeout=60)
        self.assertEqual((result.returncode, result.stdout), (0, dumps(self.lint(UNGUARDED))))
        piped = subprocess.run(command[:11] + ["-"] + command[12:],
                               input=UNGUARDED, capture_output=True, text=True, timeout=60)
        self.assertEqual(piped.stdout, result.stdout)
        missing = subprocess.run(command[:10] + command[12:], capture_output=True, text=True, timeout=60)  # No --query.
        self.assertEqual((missing.returncode, missing.stdout), (1, ""))
        self.assertIn("Lint failed", missing.stderr)


if __name__ == "__main__":
    unittest.main()
