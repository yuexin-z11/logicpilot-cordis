# tests for the evaluation budget, ledger, final proofs and reference searches (fake evaluator)
import tempfile
import unittest

from logicpilot import benchmark
from logicpilot.ledger import BudgetExhausted, Run, read_ledger
from logicpilot.references import run_method
from logicpilot.synthesis import EvaluationError


def fake(fail=(), error=()):
    # LUTs drop 10 per balance; depth 10 + len; resyn2 -> 100 LUT, 20 lev
    calls = []

    def evaluate(design, flow, k, space, proof):
        flow = tuple(flow)
        calls.append((flow, proof))
        if flow in error:
            raise EvaluationError("tool crashed")
        if flow == benchmark.RESYN2:
            lut, lev = 100, 20
        else:
            lut, lev = 100 - 10 * flow.count("balance"), 10 + len(flow)
        status = ("fail" if flow in fail else "pass") if proof else "skipped"
        return {"design": design, "recipe": list(flow), "lut_count": lut, "lut_depth": lev,
                "proof": status}
    evaluate.calls = calls
    return evaluate


class LedgerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def run_of(self, budget, **kw):
        return Run("adder", "test", budget, ledger_dir=self.tmp.name, **kw)

    # budget: resyn2 reference is free, the third distinct recipe raises
    def test_budget_counts_distinct_recipes(self):
        run = self.run_of(2, evaluate=fake())
        run.evaluate(["balance"])
        run.evaluate(["balance"])
        run.evaluate(["rewrite"])
        self.assertEqual(run.used, 2)
        with self.assertRaises(BudgetExhausted):
            run.evaluate(["fraig"])

    # qor: balance -> 90/100 + 11/20 = 1.45
    def test_qor_uses_resyn2_reference(self):
        run = self.run_of(1, evaluate=fake())
        self.assertEqual(run.evaluate(["balance"])["qor"], 1.45)

    # tool error: spends budget, logged with qor None, never picked as best
    def test_tool_error_spends_budget(self):
        run = self.run_of(2, evaluate=fake(error={("fraig",)}))
        self.assertIsNone(run.evaluate(["fraig"])["qor"])
        run.evaluate(["rewrite"])
        self.assertEqual(run.used, 2)
        self.assertEqual(run.finish()["best"]["recipe"], ["rewrite"])

    # final proofs: best row fails -> next best is proven and reported instead
    def test_failed_proof_falls_back(self):
        evaluate = fake(fail={("balance", "balance")})
        run = self.run_of(3, evaluate=evaluate)
        for flow in (["balance", "balance"], ["balance"], ["rewrite"]):
            run.evaluate(flow)
        summary = run.finish()
        self.assertEqual(summary["best"]["recipe"], ["balance"])
        self.assertEqual(summary["best"]["proof"], "pass")
        # search calls never prove in best mode
        self.assertTrue(all(not proof for flow, proof in evaluate.calls[:4]))

    # proof modes: best proves one row, front also proves the other Pareto point
    def test_best_and_front_modes(self):
        # balance x2: 80 LUT, depth 12; rewrite: 100 LUT, depth 11 -> both on the front
        flows = (["balance", "balance"], ["rewrite"])
        counts = {}
        for mode in ("best", "front"):
            evaluate = fake()
            run = self.run_of(2, evaluate=evaluate, proof=mode)
            for flow in flows:
                run.evaluate(flow)
            summary = run.finish()
            self.assertEqual(summary["best"]["recipe"], ["balance", "balance"])
            counts[mode] = sum(proof for _, proof in evaluate.calls)
        self.assertEqual(counts, {"best": 1, "front": 2})

    # checkpoints: best within the first 1 eval vs within all 3 (anytime curve)
    def test_checkpoints_pick_best_prefix(self):
        run = self.run_of(3, evaluate=fake())
        for flow in (["rewrite"], ["balance"], ["balance", "balance"]):
            run.evaluate(flow)
        picks = run.finish(checkpoints=[1, 3, 50])["checkpoints"]
        # rewrite -> 1.0 + 11/20 = 1.55; balance x2 -> 0.8 + 12/20 = 1.4
        self.assertEqual(set(picks), {"1", "3"})
        self.assertEqual((picks["1"]["recipe"], picks["1"]["qor"]), (["rewrite"], 1.55))
        self.assertEqual((picks["3"]["recipe"], picks["3"]["qor"]), (["balance", "balance"], 1.4))

    # ledger: header, one line per eval, proof lines, then summary
    def test_ledger_lines(self):
        run = self.run_of(2, evaluate=fake())
        run.evaluate(["balance"])
        run.evaluate(["rewrite"])
        run.finish()
        kinds = [row["kind"] for row in read_ledger(run.path)]
        self.assertEqual(kinds[0], "header")
        self.assertEqual(kinds.count("eval"), 2)
        self.assertIn("proof", kinds)
        self.assertEqual(kinds[-1], "summary")

    # random: spends exactly the budget with length-20 recipes
    def test_random_spends_budget(self):
        summary = run_method("random", "adder", 7, seed=3, ledger_dir=self.tmp.name,
                             evaluate=fake())
        self.assertEqual(summary["used"], 7)
        self.assertEqual(len(summary["best"]["recipe"]), 20)

    # greedy: with one step of budget (11 ops) it picks balance, the best single op
    def test_greedy_picks_best_op(self):
        summary = run_method("greedy", "adder", 11, ledger_dir=self.tmp.name, evaluate=fake())
        self.assertEqual(summary["best"]["recipe"], ["balance"])
        self.assertEqual(summary["used"], 11)

    # same seed -> same recipes; the ledger makes runs reproducible
    def test_seed_reproducible(self):
        a = run_method("random", "adder", 5, seed=9, ledger_dir=self.tmp.name, evaluate=fake())
        b = run_method("random", "adder", 5, seed=9, ledger_dir=self.tmp.name, evaluate=fake())
        self.assertEqual(a["best"]["recipe"], b["best"]["recipe"])


if __name__ == "__main__":
    unittest.main()
