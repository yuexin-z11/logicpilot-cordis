import shutil
import tempfile
import unittest
from pathlib import Path

from logicpilot.cli import evaluate, load_suite, project_case, simulate
from logicpilot.optimize import Adapter, SEED, holdout_gate
from logicpilot.synthesis import BASELINES, EvaluationError, measure_blif, recipe, source_bytes


class LogicPilotTests(unittest.TestCase):
    def test_recipe_rejects_unlisted_commands_and_oversize(self):
        for invalid in (["read_blif"], ["balance"]*11, "balance", []):
            with self.subTest(invalid=invalid), self.assertRaises(EvaluationError):
                recipe(invalid)

    def test_frozen_sources_reject_file_reads(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            (path / "external.v").write_text('`include "private.v"')
            with self.assertRaises(EvaluationError):
                source_bytes(path, "external.v")

    def test_measurement_follows_dag_and_excludes_alias(self):
        network = ".model simple\n.inputs a b\n.outputs y\n.names a b x\n11 1\n.names x y\n1 1\n.end\n"
        self.assertEqual(measure_blif(network), {"lut_count": 1, "lut_depth": 1})
        with self.assertRaises(EvaluationError):
            measure_blif(network.replace(".names x y", ".names unknown y"))

    def test_holdout_requires_strict_improvement_and_two_proofs(self):
        parent = {"design": "a", "input_sha256": "p", "lut_count": 10, "lut_depth": 3,
                  "feasible": True, "abc_cec": "pass", "yosys_sat": "pass"}
        self.assertTrue(holdout_gate([parent], [{**parent, "lut_count": 9}]))
        for changes in ({}, {"lut_count": 9, "yosys_sat": "fail"},
                        {"lut_count": 9, "lut_depth": 4}, {"input_sha256": "other", "lut_count": 9}):
            self.assertFalse(holdout_gate([parent], [{**parent, **changes}]))

    @unittest.skipUnless(shutil.which("yosys") and shutil.which("yosys-abc"), "EDA tools not installed")
    def test_gepa_adapter_runs_proofs_on_all_splits(self):
        suite = load_suite()
        cases = [case for rows in suite.values() for case in rows]
        result = Adapter(len(cases)).evaluate(cases, SEED)
        self.assertTrue(all(score > 0 for score in result.scores))
        self.assertTrue(all(row["abc_cec"] == row["yosys_sat"] == "pass" for row in result.outputs))
        self.assertEqual([r["lut_count"] for r in result.outputs], [8,14,56,7,7,32])

    @unittest.skipUnless(shutil.which("iverilog") and shutil.which("vvp"), "Icarus not installed")
    def test_simulation_checks_pass_and_failure(self):
        self.assertTrue(simulate(project_case(None))["passed"])
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "bad.v").write_text("module tb; initial begin $fatal(1); end endmodule")
            case = {**project_case(None), "root": root, "testbench": "bad.v", "testbench_top": "tb"}
            self.assertFalse(simulate(case)["passed"])

    @unittest.skipUnless(shutil.which("yosys") and shutil.which("yosys-abc"), "EDA tools not installed")
    def test_rejects_sequential_design(self):
        case = {"id":"seq","top":"seq","frozen_sources":(
            (b"module seq(input c,d,output reg q); always @(posedge c) q<=d; endmodule",".v"),)}
        with self.assertRaises(EvaluationError):
            evaluate(case, BASELINES["short"])


if __name__ == "__main__":
    unittest.main()
