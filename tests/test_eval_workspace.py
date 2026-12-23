"""Evaluation workspace: freezing an authored question from Claude Code artifacts; offline."""

import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

_spec = importlib.util.spec_from_file_location(
    "workspace", Path(__file__).parents[1] / "evaluations" / "togomcp" / "workspace.py")
workspace = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(workspace)

RECORD = {"question": "Q?", "reference_sparql": "SELECT 1", "expected_answer": ["a"], "graphs": ["g"],
          "verification": {"row_count": 1}, "rationale": "r"}


def assistant(text):
    return json.dumps({"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": text}]}})


class FreezeQuestionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.original = workspace.RUNS
        workspace.RUNS = self.root
        self.addCleanup(lambda: setattr(workspace, "RUNS", self.original))

    def test_transcript_block_is_frozen_verbatim_with_question_apart_from_reference(self):
        transcript = self.root / "session.jsonl"
        fenced = "```json\n" + json.dumps(RECORD, indent=2) + "\n```"
        transcript.write_text("\n".join([assistant("draft ```json\n{\"question\": \"old\"}\n```"),
                                         json.dumps({"type": "user", "message": {"content": "```json\n{}\n```"}}),
                                         assistant("Final.\n\n" + fenced)]) + "\n")
        workspace.freeze_question("q7", transcript)
        private = self.root / "private"
        self.assertEqual((private / "q7.txt").read_text(), "Q?\n")
        self.assertEqual(json.loads((private / "q7.reference.json").read_text()), RECORD)
        self.assertNotIn("SELECT", (private / "q7.txt").read_text())
        self.assertEqual(len((private / "q7.sha256").read_text().splitlines()), 2)
        self.assertIn(str(transcript), (private / "q7.source").read_text())

    def test_a_rendered_export_without_fences_is_refused_with_the_fix(self):
        export = self.root / "export.txt"
        export.write_text("● Final.\n\n  {\n    \"question\": \"Q?\",\n  }\n")  # /export strips fences and indents.
        with self.assertRaisesRegex(SystemExit, "session ID"):
            workspace.freeze_question("q7", export)
        placeholder = self.root / "copy.txt"
        placeholder.write_text("```json\n{\n  ...paste here\n}\n```\n")
        with self.assertRaisesRegex(SystemExit, "not valid JSON"):
            workspace.freeze_question("q7", placeholder)
        self.assertFalse((self.root / "private" / "q7.sha256").exists())



class McpFilterTests(unittest.TestCase):
    def test_only_get_mie_file_gains_the_result_size_annotation(self):
        spec = importlib.util.spec_from_file_location(
            "mcp_filter", Path(__file__).parents[1] / "evaluations" / "togomcp" / "mcp_filter.py")
        mcp_filter = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mcp_filter)
        listing = {"jsonrpc": "2.0", "id": 2, "result": {"tools": [
            {"name": "get_MIE_file", "inputSchema": {}}, {"name": "run_sparql", "inputSchema": {}}]}}
        out = json.loads(mcp_filter.annotate(json.dumps(listing) + "\n"))
        self.assertEqual(out["result"]["tools"][0]["_meta"], {"anthropic/maxResultSizeChars": 200000})
        self.assertNotIn("_meta", out["result"]["tools"][1])
        for line in ('{"jsonrpc":"2.0","id":3,"result":{"content":[{"type":"text","text":"x"}]}}\n', "not json\n"):
            self.assertEqual(mcp_filter.annotate(line), line)  # Every other message passes byte for byte.



class RoundThreeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.original = workspace.RUNS
        workspace.RUNS = self.root
        self.addCleanup(lambda: setattr(workspace, "RUNS", self.original))

    def test_three_questions_freeze_from_one_block_and_assign_to_chosen_conditions(self):
        items = [dict(RECORD, question=f"Q{i}?") for i in range(3)]
        transcript = self.root / "s.jsonl"
        transcript.write_text(assistant("```json\n" + json.dumps({"questions": items}) + "\n```") + "\n")
        workspace.freeze_question("q3,q4,q5", transcript)
        for i, name in enumerate(("q3", "q4", "q5")):
            self.assertEqual((self.root / "private" / f"{name}.txt").read_text(), f"Q{i}?\n")
            self.assertIn(str(transcript), (self.root / "private" / f"{name}.source").read_text())
        self.assertEqual(sorted(p.name for p in (self.root / "private").iterdir() if p.name.startswith(".")), [])
        for c in "AEBF":
            (self.root / "mie" / c).mkdir(parents=True)
            (self.root / "mie" / f"{c}.manifest.json").write_text("{}")
        (self.root / "trials").mkdir()
        (self.root / "assignments.json").write_text(json.dumps({"trials": {"t18": ["B", "q2"]}}))
        workspace.assign("1", "--conditions=A,E,B,F", "q3", "q4", "q5")
        trials = json.loads((self.root / "assignments.json").read_text())["trials"]
        new = {k: v for k, v in trials.items() if v[1] != "q2"}
        self.assertEqual((sorted(new), {v[0] for v in new.values()}), ([f"t{n}" for n in range(19, 31)], set("AEBF")))
        with self.assertRaises(SystemExit):
            workspace.freeze_question("q6,q7", transcript)  # Two names for a three-item block.

    def test_control_condition_joins_assigned_questions_but_no_pair_repeats(self):
        for c in "AG":
            (self.root / "mie" / c).mkdir(parents=True)
            (self.root / "mie" / f"{c}.manifest.json").write_text("{}")
        private = self.root / "private"
        private.mkdir()
        for q in ("q3", "q4"):
            (private / f"{q}.sha256").write_text("")
        (self.root / "trials").mkdir()
        (self.root / "assignments.json").write_text(json.dumps({"trials": {"t19": ["A", "q3"], "t20": ["A", "q4"]}}))
        workspace.assign("2", "--conditions=G", "q3", "q4")
        trials = json.loads((self.root / "assignments.json").read_text())["trials"]
        self.assertEqual({k: v[0] for k, v in trials.items() if k not in ("t19", "t20")}, {"t21": "G", "t22": "G"})
        for conditions in ("--conditions=G", "--conditions=A"):
            with self.assertRaisesRegex(SystemExit, "already assigned"):
                workspace.assign("3", conditions, "q3")

    def test_explicit_pairs_repeat_earlier_trials_only_when_asked_and_keep_them(self):
        for c in "AEG":
            (self.root / "mie" / c).mkdir(parents=True)
            (self.root / "mie" / f"{c}.manifest.json").write_text("{}")
        (self.root / "private").mkdir()
        for q in ("q3", "q4"):
            (self.root / "private" / f"{q}.sha256").write_text("")
        (self.root / "trials").mkdir()
        before = {"t20": ["A", "q4"], "t29": ["E", "q4"], "t30": ["G", "q3"]}
        (self.root / "assignments.json").write_text(json.dumps({"trials": before}))
        with self.assertRaisesRegex(SystemExit, "--repeat"):
            workspace.assign("5", "--pairs=G:q4,A:q4")
        with self.assertRaises(SystemExit):
            workspace.assign("5", "--pairs=G:q4", "q3")  # Pairs replace the question list.
        workspace.assign("5", "--repeat", "--pairs=G:q4,A:q4,E:q4")
        data = json.loads((self.root / "assignments.json").read_text())
        new = {t: v for t, v in data["trials"].items() if t not in before}
        self.assertEqual({k: v for k, v in data["trials"].items() if k in before}, before)
        self.assertEqual((sorted(new), sorted(map(tuple, new.values()))),
                         (["t31", "t32", "t33"], [("A", "q4"), ("E", "q4"), ("G", "q4")]))
        repeats = data["rounds"][-1]["repeats"]
        self.assertEqual({new[t][0]: v for t, v in repeats.items()}, {"A": ["t20"], "E": ["t29"]})

    def test_another_study_names_its_database_and_prompt_label_and_glycosmos_stays_the_default(self):
        self.assertEqual((workspace.study()["database"], workspace.mie_name()), ("glycosmos", "glycosmos.yaml"))
        (self.root / "study.json").write_text(json.dumps({"database": "researchkb", "label": "ResearchKB"}))
        self.assertEqual(workspace.mie_name(), "researchkb.yaml")
        private = self.root / "private"
        private.mkdir()
        (private / "q1.txt").write_text("Q?\n")
        digest = __import__("hashlib").sha256(b"Q?\n").hexdigest()
        (private / "q1.sha256").write_text(f"{digest}  q1.txt\n")
        (self.root / "assignments.json").write_text(json.dumps({"trials": {"t01": ["B", "q1"]}}))
        self.assertTrue(workspace.trial_prompt("t01").startswith("Answer the question below about the ResearchKB database"))

    def test_reference_rows_given_as_lists_score_like_identifier_and_count_records(self):
        spec = importlib.util.spec_from_file_location(
            "report", Path(__file__).parents[1] / "evaluations" / "togomcp" / "report.py")
        report = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(report)
        original = report.w.RUNS
        report.w.RUNS = self.root
        self.addCleanup(lambda: setattr(report.w, "RUNS", original))
        private = self.root / "private"
        private.mkdir()
        (private / "q9.reference.json").write_text(json.dumps({"expected_answer": [["V01", 3], ["V07", 12]]}))
        answer = "Final answer:\n- V01: 3\n- V07: 12\n"
        self.assertTrue(report.score("q9", answer, answer)["exact"])
        wrong = "Final answer:\n- V01: 3\n- V07: 11\n"
        self.assertEqual((report.score("q9", wrong, wrong)["items_found"], report.score("q9", wrong, wrong)["exact"]), (2, False))


class InventoryOnlyTests(unittest.TestCase):
    def test_inventory_keeps_the_profiled_graphs_in_order_and_none_of_their_structure(self):
        spec = importlib.util.spec_from_file_location(
            "profiles_context", Path(__file__).parents[1] / "evaluations" / "togomcp" / "profiles_context.py")
        try:
            profiles_context = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(profiles_context)
        except ImportError:
            self.skipTest("profiles_context needs PyYAML")
        profile = {"evidence": "sampled", "statement": "s", "limits": ["l"], "classes": [["urn:C", 3]],
                   "subject_forms": [["iri urn:", 3]], "predicates": [["urn:p", 2, [["iri urn:", 2]]]]}
        summary = {"profiles": [dict(profile, profile="urn:g2"), {"profile": "urn:bad", "error": "timeout"},
                                dict(profile, profile="urn:g1")]}
        full = profiles_context.render(summary)["ariadne_graph_profiles"]["graphs"]
        block = profiles_context.render_inventory(summary)
        self.assertEqual(list(block), ["graph_inventory"])
        self.assertEqual(block["graph_inventory"]["graphs"], [g["graph"] for g in full])
        self.assertEqual(set(block["graph_inventory"]), {"note", "graphs"})
        self.assertNotIn("urn:p", json.dumps(block))


if __name__ == "__main__":
    unittest.main()


class CompareTests(unittest.TestCase):
    def test_table_costs_in_input_token_equivalents_and_marks_repeats_and_overrides(self):
        spec = importlib.util.spec_from_file_location(
            "compare", Path(__file__).parents[1] / "evaluations" / "togomcp" / "compare.py")
        compare = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(compare)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        original = compare.w.RUNS
        compare.w.RUNS = root
        self.addCleanup(lambda: setattr(compare.w, "RUNS", original))
        (root / "assignments.json").write_text(json.dumps({"trials": {"t31": ["G", "q4"], "t32": ["A", "q4"]}}))
        tokens = {"input_tokens": 10, "cache_creation_input_tokens": 8, "cache_read_input_tokens": 100, "output_tokens": 2}
        for trial, exact in (("t31", True), ("t32", False)):
            (root / "trials" / trial).mkdir(parents=True)
            (root / "trials" / trial / "report.json").write_text(json.dumps({
                "gateway": {"counted": 3, "refused": {"r": 2}, "outcomes": {"ok": 2, "timeout": 1}, "query_ms": 1500},
                "session_ms": 40000, "tokens": tokens, "repeat_of": ["t20"] if trial == "t32" else None,
                "score": {"exact": exact, "items_found": 1, "items_expected": 2}}))
        self.assertEqual(compare.ite(tokens), 10 + 10 + 10 + 10)
        rows = [compare.row("t31"), compare.row("t32", {"t32": {"exact": True, "note": "n"}})]
        text = compare.table(rows)
        self.assertIn("| q4 | A (original MIE) | t32 (repeat of t20) | yes* | 1/2 | 3 | 2 | 1 | 1.5 s | 40 s | 40 |", text)
        self.assertIn("| G (A + graph names) | 1/1 | 3 | 2 | 1.5 s | 40 s | 40 | 40 |", text)
        (root / "trials" / "t33").mkdir()
        with self.assertRaisesRegex(SystemExit, "no scored report"):
            compare.row("t33")
