"""M1c acceptance: persistent learning compared with static, no-memory and naive-cache baselines.

Runs the evaluation harness on a seed not used for the published report, so the criteria are
checked on fresh randomized worlds every time. Deterministic apart from elapsed times.
"""

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "evaluations" / "m1c"))
from harness import CONTROLS, HELD_OUT, LAYOUTS, evaluate, summarize  # noqa: E402


class M1cEvaluationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.records = evaluate(seeds=[11])
        cls.summary = summarize(cls.records)

    def test_persistent_learning_is_correct_cheaper_and_never_stale(self):
        s = self.summary["supported"]
        questions = 3 * len(LAYOUTS)
        self.assertEqual((s["persistent"]["correct"], s["persistent"]["questions"]), (questions, questions))
        self.assertEqual(s["persistent"]["correct_held_out"], s["persistent"]["held_out"])
        self.assertTrue(HELD_OUT and s["persistent"]["held_out"] > 0)
        self.assertEqual(s["persistent"]["q2_bridge_probes"], 0)            # The learned bridge served Q2.
        self.assertEqual(s["persistent"]["reused"], len(LAYOUTS))
        self.assertGreater(s["no_memory"]["q2_bridge_probes"], 0)           # Without memory it was rediscovered.
        self.assertLess(s["persistent"]["discovery_probes"], s["no_memory"]["discovery_probes"])
        self.assertEqual(s["no_memory"]["correct"], questions)              # Efficiency, not accuracy, differs.
        self.assertEqual((s["persistent"]["stale_errors"], s["persistent"]["stale_uses"]), (0, 0))
        self.assertGreater(s["naive"]["stale_errors"], 0)                   # Without invalidation, stale reuse.
        self.assertEqual((s["static"]["correct"], s["static"]["abstained"]), (0, questions))
        self.assertEqual(self.summary["scope_violations"], 0)

    def test_the_learned_bridge_composes_into_a_structurally_different_query(self):
        q2 = [r for r in self.records if r.get("question") == "Q2" and r["condition"] == "persistent"]
        self.assertEqual(len(q2), len(LAYOUTS))
        for record in q2:  # A gene outside the discovery anchors, answered via bridge + one more hop.
            self.assertEqual((record["outcome"], record["discovery_probes"], record["correct"]), ("reused", 0, True))
            self.assertTrue(record["reference"])

    def test_unsupported_cases_are_reported_not_counted_as_discoveries(self):
        controls = self.summary["controls"]
        self.assertEqual(set(controls), set(CONTROLS))
        for kind in ("blank_node", "missing", "incomplete", "ambiguous", "agree_tested_only"):
            for condition, result in controls[kind].items():
                self.assertEqual(result["answered"], 0, (kind, condition))  # Abstention, never a guessed answer.
        self.assertIn("ambiguous", controls["ambiguous"]["persistent"]["outcomes"])  # Reported, not hidden.
        self.assertEqual(controls["blank_node"]["persistent"]["outcomes"], ["inconclusive"])  # Not "not found".
        agreeing = controls["agreeing"]["persistent"]  # Routes that agree everywhere still answer, correctly.
        self.assertEqual((agreeing["answered"], agreeing["matches_reference"]), (agreeing["questions"],) * 2)


if __name__ == "__main__":
    unittest.main()
