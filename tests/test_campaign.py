# tests for the Track A campaign grid and its report (no EDA tools needed)
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from logicpilot import campaign
from logicpilot.synthesis import EvaluationError


def summary(method, design, seed, picks):
    # builds a run summary whose checkpoints map budget -> qor
    rows = {str(b): {"qor": q, "recipe": [], "index": 1, "lut_count": 1, "lut_depth": 1,
                     "proof": "pass"} for b, q in picks.items()}
    best = rows[max(rows, key=int)]
    return {"method": method, "design": design, "seed": seed, "best": best, "checkpoints": rows}


class CampaignTests(unittest.TestCase):
    # designs: tiers resolve, epfl drops hyp, unknown names are rejected
    def test_resolve_designs(self):
        self.assertEqual(len(campaign.resolve_designs("epfl")), 19)
        self.assertNotIn("hyp", campaign.resolve_designs("epfl"))
        self.assertEqual(campaign.resolve_designs("adder,sqrt"), ("adder", "sqrt"))
        with self.assertRaises(EvaluationError):
            campaign.resolve_designs("adder,nope")

    # cells: resyn2 runs once per design, other methods once per seed
    def test_cells_count(self):
        config = {"methods": ["resyn2", "random"], "designs": ["adder", "ctrl"], "seeds": 3}
        cells = campaign.cells(config)
        self.assertEqual(len(cells), 2 + 6)
        self.assertEqual(len(set(cells)), 8)

    # merge: new methods are appended, any other changed setting is refused
    def test_merge_config_only_adds_methods(self):
        stored = {"methods": ["resyn2", "random"], "seeds": 5}
        merged = campaign.merge_config(stored, {"methods": ["flowtune"], "seeds": 5})
        self.assertEqual(merged["methods"], ["resyn2", "random", "flowtune"])
        with self.assertRaises(EvaluationError):
            campaign.merge_config(stored, {"methods": ["random"], "seeds": 3})

    # report: mean ± std per design, bold winner, average row over designs
    def test_report_tables(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "t").mkdir()
            config = {"methods": ["resyn2", "random"], "designs": ["adder", "ctrl"],
                      "budgets": [5, 10], "seeds": 2, "space": "boils", "k": 6, "length": 20,
                      "proof": "best"}
            (root / "t" / "config.json").write_text(json.dumps(config))
            rows = [summary("resyn2", "adder", 0, {1: 2.0}),
                    summary("resyn2", "ctrl", 0, {1: 2.0}),
                    summary("random", "adder", 0, {5: 1.8, 10: 1.6}),
                    summary("random", "adder", 1, {5: 1.6, 10: 1.4}),
                    summary("random", "ctrl", 0, {5: 2.2, 10: 2.1})]
            (root / "t" / "summaries.jsonl").write_text(
                "".join(json.dumps(r) + "\n" for r in rows))
            with mock.patch.object(campaign, "CAMPAIGNS_DIR", root):
                text = campaign.report("t")
        # random at 10: adder mean 1.5, ctrl 2.1 -> average 1.8
        self.assertIn("| random | 1.9500 (2/2) | 1.8000 (2/2) |", text)
        self.assertIn("| adder | 2.0000 | **1.5000 ± 0.1414** |", text)
        self.assertIn("| ctrl | **2.0000** | 2.1000 |", text)


if __name__ == "__main__":
    unittest.main()
