"""M2a: the versioned knowledge package exports only authorized, eligible knowledge; offline."""

import json
from datetime import datetime, timezone
from itertools import count
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from rdflib import Dataset, URIRef

from ariadne.ask import AskRuntime
from ariadne.evidence import EvidenceStore
from ariadne.exploration import discover_bridge
from ariadne.http_source import HttpSource
from ariadne.ir import GraphScope
from ariadne.package import FORMAT, VERSION, dumps, knowledge_package
from ariadne.provider import ScriptedProvider
from ariadne.sparql import LocalDatasetSource, LocalSource, _hash
from examples import VIEW as LOCAL_VIEW
from grounding import graph
from test_ambiguity import POOL, SCOPE, two_routes
from test_bridges import COMPOUND, COMPOUNDS, DATA, FIXTURE, GENE, GENES, PATHWAY, PROTEIN, VIEW, dataset
from test_interpretations import MEANING, SIGNATURE
from test_stage3 import PROFILE

EXAMPLE = Path(__file__).parents[1] / "docs" / "examples" / "knowledge-package.json"


def example():
    """The documented example: gene -> protein discovery on the bridge fixture, with fixed IDs and clock."""
    ids = count(1)
    class Fixed:
        def __init__(self): self.hex = f"{next(ids):032x}"
    with tempfile.TemporaryDirectory() as temp, patch("ariadne.evidence.uuid4", Fixed), \
            patch("ariadne.sparql.uuid4", Fixed), patch("ariadne.exploration.uuid4", Fixed):
        store = EvidenceStore(Path(temp) / "e.sqlite", clock=lambda: datetime(2026, 10, 13, tzinfo=timezone.utc))
        try:
            source = LocalDatasetSource(VIEW, dataset(), DATA)
            discover_bridge(source, store, DATA, GENES, GENE, PROTEIN)
            return dumps(knowledge_package(store, source))
        finally:
            store.close()


def masked(text):
    """Receipt hashes cover the stored receipt, which records the rdflib version; mask them to compare."""
    package = json.loads(text)
    for finding in package["findings"]:
        for item in finding["provenance"]["receipts"] + finding["provenance"]["near_miss"]:
            item["sha256"] = "*"
    return package


class PackageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "e.sqlite"
        self.store = EvidenceStore(self.path)
        self.addCleanup(lambda: self.store.close())
        self.source = LocalDatasetSource(VIEW, dataset(), DATA)

    def genes(self, **bounds):
        return discover_bridge(self.source, self.store, DATA, GENES, GENE, PROTEIN, **bounds)

    def entry(self, package, identifier):
        return next(f for f in package["findings"] if f["id"] == identifier)

    def test_discovered_bridge_is_exported_deterministically_with_honest_strength_and_no_results(self):
        bridge = self.genes()["findings"][0]
        text = dumps(knowledge_package(self.store, self.source))
        self.store.close()
        self.store = EvidenceStore(self.path, read_only=True)
        self.assertEqual(dumps(knowledge_package(self.store, LocalDatasetSource(VIEW, dataset(), DATA))), text)
        package = json.loads(text)
        self.assertEqual((package["format"], package["version"], package["interpretations"]), (FORMAT, VERSION, []))
        self.assertEqual(package["source"]["authorized_scope"], DATA.model_dump(mode="json"))
        entry = self.entry(package, bridge.id)
        self.assertEqual((entry["evidence"]["class"], entry["evidence"]["sample"]), ("sampled", [2, 3]))
        self.assertIn("2 of 3 supplied gene anchors", entry["evidence"]["statement"])
        self.assertEqual(entry["structure"]["guards"], [{"after_hop": 1, "prefix": "urn:key:"}, {"after_hop": 2, "prefix": "urn:acc:"}])
        self.assertEqual([h["graphs"] for h in entry["structure"]["hops"]], [list(h.graphs) for h in bridge.hops])  # As recorded.
        self.assertEqual((entry["guidance"]["eligible"], entry["search"]["complete"]), (True, True))
        self.assertEqual(entry["freshness"]["state"], "unchanged")
        for item in entry["provenance"]["receipts"] + entry["provenance"]["near_miss"]:  # Hashes, never contents.
            document = self.store._db.execute("SELECT document FROM receipts WHERE id=?", (item["id"],)).fetchone()[0]
            self.assertEqual(item["sha256"], _hash(document))
        for leaked in ("raw_result", "urn:gene:1", "urn:protein:1", "urn:protein:z", "urn:g:system", "urn:protein:9"):
            self.assertNotIn(leaked, text)  # No anchors, results or unauthorized graphs.
        exhaustive = [f for f in package["findings"] if f["kind"] == "occurrence" and f["evidence"]["class"] == "exhaustive"]
        self.assertTrue(exhaustive and all(f["guidance"]["eligible"] for f in exhaustive))
        witness = [f for f in package["findings"] if f["kind"] == "occurrence" and f["evidence"]["class"] == "witness"]
        self.assertTrue(witness and not any(f["guidance"]["eligible"] for f in witness))

    def test_witnessed_paths_keep_each_rows_graphs_together_and_apart_from_predicate_locations(self):
        data = Dataset()  # Gene 0 is joined through graph b, gene 1 through graph c; y also occurs in d without a join.
        for i, second in ((0, "urn:g:b"), (1, "urn:g:c")):
            data.graph(URIRef("urn:g:a")).add((URIRef(f"urn:gene:{i}"), URIRef("urn:p:x"), URIRef(f"urn:k:{i}")))
            data.graph(URIRef(second)).add((URIRef(f"urn:k:{i}"), URIRef("urn:p:y"), URIRef(f"urn:protein:{i}")))
        data.graph(URIRef("urn:g:d")).add((URIRef("urn:k:9"), URIRef("urn:p:y"), URIRef("urn:protein:9")))
        scope = GraphScope(mode="named_set", graphs=("urn:g:a", "urn:g:b", "urn:g:c", "urn:g:d"))
        source = LocalDatasetSource(VIEW, data, scope)
        bridge = discover_bridge(source, self.store, scope, ("urn:gene:0", "urn:gene:1"), GENE, PROTEIN)["findings"][0]
        entry = self.entry(knowledge_package(self.store, source), bridge.id)
        self.assertEqual([h["graphs"] for h in entry["structure"]["hops"]], [["urn:g:a"], ["urn:g:b", "urn:g:c", "urn:g:d"]])
        self.assertEqual([(p["graphs"], p["runs"]) for p in entry["witnessed_paths"]],
                         [([["urn:g:a"], ["urn:g:b"]], 1), ([["urn:g:a"], ["urn:g:c"]], 1)])  # Never merged across anchors.
        receipts = {r["id"] for r in entry["provenance"]["receipts"]}
        self.assertTrue(all(set(p["receipts"]) <= receipts for p in entry["witnessed_paths"]))
        self.assertNotIn("urn:gene:0", dumps(knowledge_package(self.store, source)))  # Graphs only; no anchors or targets.

    def test_only_the_requested_view_and_authorized_scope_are_exported_and_unestablished_authority_fails_closed(self):
        bridge = self.genes()["findings"][0]
        narrow = GraphScope(mode="named_set", graphs=tuple(g for g in DATA.graphs if g != "urn:g:bridge"))
        text = dumps(knowledge_package(self.store, LocalDatasetSource(VIEW, dataset(), narrow)))
        self.assertNotIn(bridge.id, text)
        self.assertNotIn("urn:g:bridge", text)  # Not even as a withheld reason.
        other = knowledge_package(self.store, LocalDatasetSource(VIEW.model_copy(update={"view": "other"}), dataset(), DATA))
        self.assertEqual((other["findings"], other["withheld"]), ([], []))
        remote = HttpSource(VIEW, "http://sparql.invalid/sparql")
        self.assertEqual(knowledge_package(self.store, remote)["findings"], [])  # Local evidence never vouches for HTTP.
        self.assertEqual(remote.query_count, 0)
        class Unscoped:
            view = VIEW
        class Malformed(Unscoped):
            revision, authorized_scope = "r", DATA.model_dump(mode="json")  # Not a validated GraphScope.
        for source in (Unscoped(), Malformed()):
            with self.assertRaisesRegex(ValueError, "nothing exported"):
                knowledge_package(self.store, source)

    def test_stale_revoked_and_tampered_knowledge_is_withheld_with_reasons_never_as_valid(self):
        bridge = self.genes()["findings"][0]
        changed = dataset()
        changed.graph(URIRef("urn:g:bridge")).add((URIRef("urn:acc:9"), URIRef("urn:p:link"), URIRef("urn:key:9")))
        stale = knowledge_package(self.store, LocalDatasetSource(VIEW, changed, DATA))
        self.assertNotIn(bridge.id, [f["id"] for f in stale["findings"]])
        self.assertIn("source changed", next(w for w in stale["withheld"] if w["id"] == bridge.id)["reasons"])
        receipt = bridge.receipts[0]
        record = self.store.inspect(receipt)
        record["answer"]["values"] = []
        self.store._write(receipt, record)
        tampered = next(w for w in knowledge_package(self.store, self.source)["withheld"] if w["id"] == bridge.id)
        self.assertTrue(any(r.startswith("receipts missing, tampered") for r in tampered["reasons"]))
        self.store.revoke(bridge.id, finding=True)
        self.assertIn("revoked", next(w for w in knowledge_package(self.store, self.source)["withheld"] if w["id"] == bridge.id)["reasons"])
        self.store._db.execute("UPDATE findings SET document=? WHERE id=?", ('{"forged": true}', bridge.id))
        self.store._db.commit()
        self.assertNotIn(bridge.id, dumps(knowledge_package(self.store, self.source)))  # Unverifiable: scope unknown.

    def test_ambiguous_and_incomplete_routes_stay_structural_with_their_warnings(self):
        ambiguous = LocalDatasetSource(VIEW, two_routes(lambda i: f"urn:protein:iso{i}"), SCOPE)
        result = discover_bridge(ambiguous, self.store, SCOPE, POOL, GENE, PROTEIN)
        package = knowledge_package(self.store, ambiguous)
        first, second = (self.entry(package, f.id) for f in result["findings"])
        self.assertEqual((first["search"]["alternatives"], second["search"]["alternatives"]), ([second["id"]], [first["id"]]))
        for entry in (first, second):  # Exported for investigation, never as guidance.
            self.assertFalse(entry["guidance"]["eligible"])
            self.assertTrue(any(r.startswith("competing route") for r in entry["guidance"]["reasons"]))
        cut = discover_bridge(self.source, self.store, DATA, COMPOUNDS, COMPOUND, PATHWAY, max_probes=14)
        entry = self.entry(knowledge_package(self.store, self.source), cut["findings"][0].id)
        self.assertFalse(entry["search"]["complete"])
        self.assertTrue(entry["guidance"]["reasons"][0].startswith("search incomplete"))
        self.assertEqual(entry["evidence"]["class"], "sampled")

    def test_meaning_is_separate_from_structure_and_needs_current_authority(self):
        path = Path(self.temp.name) / "local.sqlite"
        local = LocalSource(LOCAL_VIEW, graph())
        runtime = AskRuntime(local, ScriptedProvider([]), PROFILE, Path(self.temp.name) / "ask", knowledge_path=path)
        self.assertEqual(runtime.explore(("contextual_link",))["status"], "complete")
        store = EvidenceStore(path)
        self.addCleanup(store.close)
        configured = store.interpretations()[0]
        package = knowledge_package(store, local, profile_sha256=runtime.profile_hash)
        [meaning] = package["interpretations"]
        self.assertEqual((meaning["id"], meaning["authority"]["basis"], meaning["realized_by"]),
                         (configured.id, "configured", configured.finding))
        finding = self.entry(package, configured.finding)
        self.assertEqual((finding["kind"], finding["evidence"]["class"], finding["guidance"]["eligible"]), ("path", "witness", True))
        self.assertNotIn("meaning", finding)  # Structure never carries meaning itself.
        named = LocalDatasetSource(LOCAL_VIEW, Dataset(), GraphScope(mode="named_set", graphs=("urn:g:x",)))
        hidden = dumps(knowledge_package(store, named, profile_sha256=runtime.profile_hash))
        self.assertNotIn(configured.id, hidden)  # Meaning on out-of-scope evidence is not even named.
        unassessed = knowledge_package(store, local)  # No trusted profile digest: configured meaning withheld.
        self.assertEqual(unassessed["interpretations"], [])
        self.assertIn("current curated profile not supplied", unassessed["withheld"][0]["reasons"])
        self.assertFalse(self.entry(unassessed, configured.finding)["guidance"]["eligible"])
        approved = store._record_interpretation(configured.finding, SIGNATURE, MEANING, basis="operator",
                                                approved_by="operator:alice", proposed_by="model:scripted")
        store.revoke(configured.id, interpretation=True)
        [operator] = knowledge_package(store, local)["interpretations"]
        self.assertEqual((operator["id"], operator["authority"]["approved_by"], operator["authority"]["proposed_by"]),
                         (approved.id, "operator:alice", "model:scripted"))

    def test_historical_stores_package_read_only_without_migration(self):
        self.genes()
        before = knowledge_package(self.store, self.source)
        self.store._db.execute("DROP TABLE interpretations")
        self.store._db.execute("PRAGMA user_version = 3")
        self.store._db.commit()
        self.store.close()
        self.store = EvidenceStore(self.path, read_only=True)
        self.assertEqual(knowledge_package(self.store, self.source), before)
        self.assertEqual(self.store._db.execute("PRAGMA user_version").fetchone()[0], 3)
        self.store.close()
        empty = Path(self.temp.name) / "v0.sqlite"
        sqlite3.connect(empty).execute("CREATE TABLE receipts (id TEXT PRIMARY KEY, document TEXT, sha256 TEXT)").connection.commit()
        self.store = EvidenceStore(empty, read_only=True)
        self.assertEqual(knowledge_package(self.store, self.source)["findings"], [])

    def test_cli_matches_the_library_and_fails_closed(self):
        self.genes()
        command = [sys.executable, "-m", "ariadne", "package", str(self.path), str(FIXTURE), "--source", VIEW.source,
                   "--view", VIEW.view, *[arg for g in DATA.graphs for arg in ("--graph", g)]]
        result = subprocess.run(command, capture_output=True, text=True, timeout=60)
        self.assertEqual((result.returncode, result.stdout), (0, dumps(knowledge_package(self.store, self.source))))
        broken = subprocess.run(command[:5] + [str(self.path)] + command[6:], capture_output=True, text=True, timeout=60)
        self.assertEqual((broken.returncode, broken.stdout), (1, ""))
        self.assertIn("Package failed", broken.stderr)

    def test_documented_example_is_regenerated_from_the_fixture(self):
        self.assertEqual(masked(EXAMPLE.read_text(encoding="utf-8")), masked(example()))


if __name__ == "__main__":
    if sys.argv[1:] == ["--write-example"]:
        EXAMPLE.parent.mkdir(exist_ok=True)
        EXAMPLE.write_text(example(), encoding="utf-8")
    else:
        unittest.main()
