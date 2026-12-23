"""M2c: the TogoMCP MIE projection is a thin, faithful transformation of the knowledge package; offline."""

import difflib
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from rdflib import URIRef

from ariadne.evidence import EvidenceStore
from ariadne.exploration import discover_bridge
from ariadne.ir import GraphScope
from ariadne.lint import lint
from ariadne.package import knowledge_package
from ariadne.sparql import LocalDatasetSource, path_plan
from test_ambiguity import POOL, SCOPE, two_routes
from test_bridges import COMPOUND, COMPOUNDS, DATA, GENE, GENES, PATHWAY, PROTEIN, VIEW, dataset
from test_interpretations import MEANING

ROOT = Path(__file__).parents[1]
ADAPTER = ROOT / "adapters" / "mie" / "ariadne_mie.py"
CURATED = (Path(__file__).parent / "fixtures" / "mie_curated.yaml").read_text(encoding="utf-8")
_spec = importlib.util.spec_from_file_location("ariadne_mie", ADAPTER)
mie = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mie)


def load_yaml(text):
    """Parse with PyYAML when this interpreter or the system one has it; Ariadne itself never depends on it."""
    try:
        import yaml
        return yaml.safe_load(text)
    except ImportError:
        python = shutil.which("python3")
        script = ("import json, sys\ntry:\n    import yaml\nexcept ImportError:\n    sys.exit(3)\n"
                  "print(json.dumps(yaml.safe_load(sys.stdin.read())))")
        result = subprocess.run([python, "-I", "-c", script], input=text, capture_output=True, text=True, timeout=60) if python else None
        if result is None or result.returncode == 3:
            raise unittest.SkipTest("No YAML parser available")
        if result.returncode:  # A parse error is a failure, never a skip.
            raise AssertionError("Invalid YAML: " + result.stderr[-500:])
        return json.loads(result.stdout)


class MieAdapterTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = EvidenceStore(Path(self.temp.name) / "e.sqlite")
        self.addCleanup(lambda: self.store.close())
        self.source = LocalDatasetSource(VIEW, dataset(), DATA)

    def project(self, source=None):
        return mie.project(json.loads(json.dumps(knowledge_package(self.store, source or self.source))))

    def test_discovered_bridge_becomes_a_pinned_guarded_example_merged_without_touching_curated_content(self):
        bridge = discover_bridge(self.source, self.store, DATA, GENES, GENE, PROTEIN)["findings"][0]
        projection = self.project()
        self.assertEqual((len(projection["examples"]), projection["skipped"]), (1, []))
        merged = mie.merge(CURATED, projection)
        opcodes = difflib.SequenceMatcher(a=CURATED.splitlines(), b=merged.splitlines(), autojunk=False).get_opcodes()
        self.assertEqual({op for op, *_ in opcodes}, {"equal", "insert"})  # Every curated line kept, in order.
        document, original = load_yaml(merged), load_yaml(CURATED)
        for key, value in original.items():
            if key not in ("examples", "id_join_map"):
                self.assertEqual(document[key], value)
        self.assertEqual(document["examples"][:-1], original["examples"])
        example = document["examples"][-1]
        self.assertEqual(set(example) - {"traps_avoided"}, {"id", "intent", "question", "complexity", "sparql", "verified", "teaches"})
        self.assertEqual(example["verified"], {"min_rows": 2, "date": bridge.observed_at[:10]})
        self.assertIn("not an established biological relationship", example["teaches"])
        joins = document["id_join_map"]["same_endpoint_joins"]
        self.assertEqual(list(joins)[:1], ["compound_pathway"])
        self.assertTrue(set(original["id_join_map"]["same_endpoint_joins"].items()) <= set(joins.items()))
        with self.assertRaisesRegex(ValueError, "already merged"):
            mie.merge(merged, projection)
        with self.assertRaisesRegex(ValueError, "mie_spec: 3"):
            mie.merge(CURATED.replace("mie_spec: 3", "mie_spec: 2"), projection)

    def test_every_trap_carries_a_runnable_check_and_the_guard_set_is_explained_not_asserted(self):
        # MIE v3 sections 3.6 and 4.1: falsifiable traps carry a check; TogoMCP's check_mie_gotchas.py reads
        # global_gotchas[].say and traps_avoided only, so explanation belongs in `teaches`.
        discover_bridge(self.source, self.store, DATA, GENES, GENE, PROTEIN)
        [example] = load_yaml(mie.supplement(self.project()))["examples"]
        required = {"absent": {"query"}, "zero_rows": {"query"}, "error": {"query"}, "count": {"query", "expect"}}
        for trap in example["traps_avoided"]:
            self.assertIsInstance(trap, dict)
            self.assertEqual(set(trap), {"say", "check"})
            self.assertLessEqual(required[trap["check"]["kind"]] | {"kind", "date"}, set(trap["check"]))
        self.assertIn("Keep the namespace filters on ?k1 (urn:key:), ?k2 (urn:acc:) together", example["teaches"])
        self.assertIn("no single filter was shown to matter on its own", example["teaches"])
        self.assertNotIn("Keep", " ".join(t["say"] for t in example["traps_avoided"]))

    def test_generated_query_and_checks_hold_on_the_fixture_and_match_admitted_reference_runs(self):
        bridge = discover_bridge(self.source, self.store, DATA, GENES, GENE, PROTEIN)["findings"][0]
        example = load_yaml(mie.supplement(self.project()))["examples"][0]
        rows = {(str(r[0]), str(r[1])) for r in dataset().query(example["sparql"])}
        reference = set()  # The same route, run per anchor through Ariadne's own compilation and admission.
        for anchor in GENES:
            source = LocalDatasetSource(VIEW, dataset(), DATA)
            plan = path_plan(VIEW, bridge.hops, bridge.guards, anchor, PROTEIN, DATA)
            reference |= {(anchor, v[0].key) for v in source.execute(source.prepare(plan), self.store).values}
        self.assertEqual(rows, reference)
        self.assertGreaterEqual(len(rows), example["verified"]["min_rows"])
        checks = [t["check"] for t in example["traps_avoided"] if isinstance(t, dict)]
        self.assertTrue(checks and all(c["kind"] == "absent" for c in checks))
        for check in checks:
            self.assertEqual(len(dataset().query(check["query"])), 0)
        unguarded = example["sparql"].replace('FILTER(STRSTARTS(STR(?k2), "urn:acc:"))', "").replace(
            'FILTER(STRSTARTS(STR(?k1), "urn:key:"))', "")
        self.assertGreater({(str(r[0]), str(r[1])) for r in dataset().query(unguarded)}, rows)  # The guard matters.
        report = lint(example["sparql"], self.store, self.source)  # Within scope, guards kept, no evidence of problems.
        self.assertEqual((report["status"], report["recognized_routes"]), ("no_evidence_based_issues", [bridge.id]))

    def test_unsafe_unpinnable_or_meaningless_knowledge_never_becomes_an_example(self):
        ambiguous = LocalDatasetSource(VIEW, two_routes(lambda i: f"urn:protein:iso{i}"), SCOPE)
        discover_bridge(ambiguous, self.store, SCOPE, POOL, GENE, PROTEIN)
        projection = self.project(ambiguous)
        self.assertEqual(projection["examples"], [])
        self.assertTrue(all("competing route" in s["reason"] for s in projection["skipped"]))
        discover_bridge(self.source, self.store, DATA, COMPOUNDS, COMPOUND, PATHWAY, max_probes=14)
        self.assertIn("search incomplete", self.project()["skipped"][0]["reason"])
        changed = dataset()
        changed.graph(URIRef("urn:g:reactions")).add((URIRef("urn:compound:9"), URIRef("urn:p:participatesIn"), URIRef("urn:step:9")))
        stale = self.project(LocalDatasetSource(VIEW, changed, DATA))
        self.assertEqual(stale["examples"], [])
        self.assertTrue(any("source changed" in s["reason"] for s in stale["skipped"]))
        bridge = discover_bridge(self.source, self.store, DATA, GENES, GENE, PROTEIN)["findings"][0]
        package = json.loads(json.dumps(knowledge_package(self.store, self.source)))
        for finding in package["findings"]:
            finding.pop("witnessed_paths", None)
        package["version"] = "1"
        old = mie.project(package)  # A format 1.0 package has only possible hop locations: no examples.
        self.assertEqual(old["examples"], [])
        self.assertIn("format 1.0", next(s["reason"] for s in old["skipped"] if s["id"] == bridge.id))
        with self.assertRaisesRegex(ValueError, "major version 1"):
            mie.project(package | {"version": "2.0"})
        local = {"format": "ariadne-knowledge-package", "version": "1.1", "source": {}, "withheld": [],
                 "findings": [{"id": "p", "kind": "path"}],
                 "interpretations": [{"id": "i", "meaning": MEANING, "realized_by": "p"}]}
        projected = mie.project(local)
        self.assertEqual(([s["id"] for s in projected["skipped"]], projected["examples"]), (["p", "i"], []))
        self.assertNotIn(MEANING, mie.supplement(projected))  # Meaning is never written without a pinnable route.

    def test_each_example_pins_one_witnessed_combination_never_possible_locations(self):
        from rdflib import Dataset
        data = Dataset()  # Gene 0 joins through graph b, gene 1 through c; y also occurs in d, never in a join.
        for i, second in ((0, "urn:g:b"), (1, "urn:g:c")):
            data.graph(URIRef("urn:g:a")).add((URIRef(f"urn:gene:{i}"), URIRef("urn:p:x"), URIRef(f"urn:k:{i}")))
            data.graph(URIRef(second)).add((URIRef(f"urn:k:{i}"), URIRef("urn:p:y"), URIRef(f"urn:protein:{i}")))
        data.graph(URIRef("urn:g:d")).add((URIRef("urn:k:9"), URIRef("urn:p:y"), URIRef("urn:protein:9")))
        scope = GraphScope(mode="named_set", graphs=("urn:g:a", "urn:g:b", "urn:g:c", "urn:g:d"))
        source = LocalDatasetSource(VIEW, data, scope)
        discover_bridge(source, self.store, scope, ("urn:gene:0", "urn:gene:1"), GENE, PROTEIN)
        examples = load_yaml(mie.supplement(self.project(source)))["examples"]
        pins = [{g for g in ("urn:g:a", "urn:g:b", "urn:g:c", "urn:g:d") if f"<{g}>" in e["sparql"]} for e in examples]
        self.assertEqual(pins, [{"urn:g:a", "urn:g:b"}, {"urn:g:a", "urn:g:c"}])
        rows = [{(str(r[0]), str(r[1])) for r in data.query(e["sparql"])} for e in examples]
        self.assertEqual(rows, [{("urn:gene:0", "urn:protein:0")}, {("urn:gene:1", "urn:protein:1")}])
        self.assertEqual([e["verified"]["min_rows"] for e in examples], [1, 1])

    def test_merge_adds_a_missing_joins_block_inside_the_curated_id_join_map(self):
        discover_bridge(self.source, self.store, DATA, GENES, GENE, PROTEIN)
        curated = CURATED.replace('  same_endpoint_joins:             # curated joins\n'
                                  '    compound_pathway: "participatesIn then partOf, across reactions and pathways"\n', "")
        merged = load_yaml(mie.merge(curated, self.project()))
        original = load_yaml(curated)["id_join_map"]
        self.assertEqual({k: v for k, v in merged["id_join_map"].items() if k != "same_endpoint_joins"}, original)
        self.assertEqual(len(merged["id_join_map"]["same_endpoint_joins"]), 1)

    def test_projection_carries_only_the_callers_package_and_runs_without_ariadne(self):
        first = GraphScope(mode="named_set", graphs=("urn:g:bridge", "urn:g:genes", "urn:g:literature", "urn:g:proteins"))
        second = GraphScope(mode="named_set", graphs=("urn:g:bridge", "urn:g:literature", "urn:g:pathways", "urn:g:reactions"))
        alice, bob = LocalDatasetSource(VIEW, dataset(), first), LocalDatasetSource(VIEW, dataset(), second)
        genes = discover_bridge(alice, self.store, first, GENES, GENE, PROTEIN)["findings"]
        discover_bridge(bob, self.store, second, COMPOUNDS, COMPOUND, PATHWAY)
        text = mie.supplement(self.project(bob))
        for secret in ("urn:g:genes", "urn:g:proteins", *(f.id[:12] for f in genes)):
            self.assertNotIn(secret, text)
        self.assertNotRegex(ADAPTER.read_text(encoding="utf-8"), r"(?m)^\s*(from|import) ariadne")
        path = Path(self.temp.name) / "package.json"
        path.write_text(json.dumps(knowledge_package(self.store, alice)), encoding="utf-8")
        result = subprocess.run([shutil.which("python3") or "python3", "-I", str(ADAPTER), str(path)],
                                capture_output=True, text=True, timeout=60)
        self.assertEqual((result.returncode, result.stdout), (0, mie.supplement(self.project(alice))))

    def test_documented_projection_is_regenerated_from_the_documented_package(self):
        package = json.loads((ROOT / "docs" / "examples" / "knowledge-package.json").read_text(encoding="utf-8"))
        expected = (ROOT / "docs" / "examples" / "mie-projection.yaml").read_text(encoding="utf-8")
        self.assertEqual(mie.merge(CURATED, mie.project(package)), expected)


if __name__ == "__main__":
    unittest.main()
