"""The advice relay: Ariadne advice attached to answered run_sparql responses only; everything else unchanged (offline)."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import textwrap
import unittest

from ariadne.evidence import EvidenceStore
from ariadne.exploration import compare_paths
from ariadne.package import knowledge_package
from ariadne.sparql import LocalDatasetSource
from test_advice import ROUTE_A
from test_coverage import A, B, G, SCOPE, VIEW, sites

RELAY = Path(__file__).parents[1] / "evaluations" / "togomcp" / "advice_relay.py"
FAKE = textwrap.dedent('''
    import json, sys
    for line in sys.stdin:
        m = json.loads(line)
        if "id" not in m:
            continue
        name = (m.get("params") or {}).get("name")
        text = '"s"\\n"urn:ex:p1"\\n' if name == "run_sparql" else "other tool output"
        result = {"content": [{"type": "text", "text": text}], "structuredContent": {"result": text}, "isError": False}
        sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": m["id"], "result": result}) + "\\n")
        sys.stdout.flush()
''')


class RelayTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        folder = Path(self.temp.name)
        store = EvidenceStore(folder / "evidence.sqlite")
        source = LocalDatasetSource(VIEW, sites(), SCOPE)
        compare_paths(source, store, A, B)
        (folder / "package.json").write_text(json.dumps(knowledge_package(store, source)))
        store.close()
        (folder / "fake.py").write_text(FAKE)
        self.folder = folder

    def relay(self, calls):
        lines = "".join(json.dumps({"jsonrpc": "2.0", "id": i, "method": "tools/call", "params": {"name": name, "arguments": args}}) + "\n"
                        for i, (name, args) in enumerate(calls, 1))
        out = subprocess.run([sys.executable, "-I", str(RELAY), str(self.folder / "package.json"), str(self.folder / "log.jsonl"),
                              "--", sys.executable, "-I", str(self.folder / "fake.py")], input=lines, capture_output=True, text=True, timeout=60)
        return [json.loads(line)["result"] for line in out.stdout.splitlines()]

    def test_advice_is_appended_only_to_matching_run_sparql_answers_and_the_result_is_untouched(self):
        unrelated = f"SELECT ?s WHERE {{ GRAPH <{G}> {{ ?s <urn:ex:sacch> ?g }} }}"
        matched, plain, other = self.relay([("run_sparql", {"database": "x", "sparql_query": ROUTE_A}),
                                            ("run_sparql", {"database": "x", "sparql_query": unrelated}),
                                            ("get_MIE_file", {"database": "x"})])
        self.assertEqual(len(matched["content"]), 2)
        self.assertEqual(matched["content"][0]["text"], '"s"\n"urn:ex:p1"\n')  # The server's result, byte for byte.
        self.assertTrue(matched["content"][1]["text"].startswith("--- Ariadne advisory ("))
        self.assertIn("[route_coverage]", matched["content"][1]["text"])
        self.assertTrue(matched["structuredContent"]["result"].startswith('"s"\n"urn:ex:p1"\n\n\n--- Ariadne advisory ('))
        self.assertEqual(plain, {"content": [{"type": "text", "text": '"s"\n"urn:ex:p1"\n'}],
                                 "structuredContent": {"result": '"s"\n"urn:ex:p1"\n'}, "isError": False})
        self.assertEqual(other["content"][0]["text"], "other tool output")
        log = [json.loads(line) for line in (self.folder / "log.jsonl").read_text().splitlines()]
        self.assertEqual([[k for k, _ in r["advice"]] for r in log], [["route_coverage"], []])
        self.assertTrue(all("advice_ms" in r for r in log) and log[0]["chars"] == len(matched["content"][1]["text"]))


if __name__ == "__main__":
    unittest.main()
