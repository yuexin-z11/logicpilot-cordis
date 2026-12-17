# tests for Track B transfer: group evaluator, proven transfer, one full cell (fake evaluator)
import tempfile
import unittest

from logicpilot import benchmark, transfer
from logicpilot.ledger import Run
from logicpilot.synthesis import EvaluationError


def fake(fail=(), error=()):
    # resyn2 -> 100 LUT, 10 lev on every design; each balance cuts 10 LUT; designs scale LUTs
    scale = {"a": 1, "b": 2}

    def evaluate(design, flow, k, space, proof):
        if (design, tuple(flow)) in error:
            raise EvaluationError("tool crashed")
        s = scale.get(design, 1)
        if tuple(flow) == benchmark.RESYN2:
            lut, lev = 100 * s, 10
        else:
            lut, lev = (100 - 10 * flow.count("balance")) * s, 10 + flow.count("rewrite")
        status = ("fail" if design in fail else "pass") if proof else "skipped"
        return {"design": design, "recipe": list(flow), "lut_count": lut, "lut_depth": lev,
                "proof": status}
    return evaluate


class TransferTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    # group QoR: resyn2 = 2.0, so the reference ratios are 1.0; the score is the mean QoR
    def test_group_qor_is_mean(self):
        group = transfer.group_evaluator(("a", "b"), evaluate=fake())
        run = Run("fold", "test", 5, ledger_dir=self.tmp.name, evaluate=group)
        self.assertEqual(run.reference["lut_count"], 1.0)
        row = run.evaluate(["balance", "balance", "rewrite"])
        # LUT ratio 80/100 and 160/200 = 0.8; depth 11/10 = 1.1
        self.assertAlmostEqual(row["qor"], 1.9)
        self.assertEqual(row["per_design"], {"a": [80, 11], "b": [160, 11]})
        self.assertEqual(run.rows[0]["proof"], "skipped")

    # group proof: any fail -> fail, all pass -> pass
    def test_group_proof(self):
        group = transfer.group_evaluator(("a", "b"), evaluate=fake(fail={"b"}))
        self.assertEqual(group("fold", ["balance"], 6, "boils", True)["proof"], "fail")
        group = transfer.group_evaluator(("a", "b"), evaluate=fake())
        self.assertEqual(group("fold", ["balance"], 6, "boils", True)["proof"], "pass")

    # transfer: proven designs keep their QoR, failed proof and tool error fall back to 2.0
    def test_apply_fallback(self):
        flow = ["balance", "balance"]
        rows = transfer.apply_recipe(flow, ("a", "b", "c"), evaluate=fake(
            fail={"b"}, error={("c", tuple(flow))}))
        self.assertAlmostEqual(rows["a"]["qor"], 1.8)
        self.assertEqual((rows["b"]["proof"], rows["b"]["qor"]), ("fail", 2.0))
        self.assertEqual((rows["c"]["proof"], rows["c"]["qor"]), ("error", 2.0))

    # one cell: random on a fold records train and test QoR at every checkpoint
    def test_cell(self):
        config = {"budgets": [5, 10], "k": 6, "length": 20, "threads": 2}
        summary = transfer._run_cell(("random", "arith-to-control", 0), config, self.tmp.name,
                                     evaluate=fake())
        self.assertEqual(summary["used"], 10)
        self.assertEqual(set(summary["transfer"]), {"5", "10"})
        top = summary["transfer"]["10"]
        self.assertEqual(set(top["designs"]), set(transfer.CONTROL))
        self.assertEqual(top["unproven"], [])
        self.assertLessEqual(top["train_qor"], summary["transfer"]["5"]["train_qor"])

    # folds: train and test families never share a design
    def test_folds_disjoint(self):
        for train, test in transfer.FOLDS.values():
            self.assertFalse(set(train) & set(test))
        self.assertNotIn("hyp", transfer.ARITHMETIC + transfer.CONTROL)

    # flowtune cannot learn a shared recipe, so Track B refuses it
    def test_refuses_flowtune(self):
        with self.assertRaises(EvaluationError):
            transfer.run_transfer("unused", ["flowtune"])


if __name__ == "__main__":
    unittest.main()
