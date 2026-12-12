# tests for the frozen AIG evaluator used in the BOiLS/FlowTune comparison
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from logicpilot import benchmark
from logicpilot.synthesis import EvaluationError

HAVE_ABC = shutil.which("yosys-abc") is not None
HAVE_EPFL = (benchmark.BENCH_DIR / "arithmetic" / "adder.aig").is_file()


class BenchmarkUnitTests(unittest.TestCase):
    # recipe: action spaces restrict ops, length is 1..64
    def test_recipe_respects_action_space_and_length(self):
        self.assertEqual(benchmark.recipe(["fraig", "sopb"], "boils"), ("fraig", "sopb"))
        for flow, space in ((["fraig"], "flowtune"), (["dc2"], "boils"), ([], "all"),
                            (["balance"] * 65, "all"), ("balance", "all"), (["strash"], "all"),
                            (["balance"], "nope")):
            with self.subTest(flow=flow, space=space), self.assertRaises(EvaluationError):
                benchmark.recipe(flow, space)

    # action spaces: BOiLS has 11 ops, FlowTune 6, all ids map to ABC commands
    def test_action_spaces_match_papers(self):
        self.assertEqual(len(benchmark.ACTION_SPACES["boils"]), 11)
        self.assertEqual(len(benchmark.ACTION_SPACES["flowtune"]), 6)
        for ops in benchmark.ACTION_SPACES.values():
            self.assertTrue(set(ops) <= set(benchmark.OPERATIONS))
        self.assertEqual(len(benchmark.RESYN2), 10)

    # print_stats: last line wins, ANSI-free text with nd and lev
    def test_parse_stats_reads_last_line(self):
        text = ("adder: i/o = 256/ 129 lat = 0 and = 1020 lev = 255\n"
                "adder: i/o = 256/ 129 lat = 0 nd = 257 edge = 1000 aig = 1500 lev = 51\n")
        self.assertEqual(benchmark.parse_stats(text), (257, 51))
        with self.assertRaises(EvaluationError):
            benchmark.parse_stats("no stats here")

    # cec output: equivalent -> pass, not equivalent -> fail, anything else -> undecided
    def test_cec_status_has_three_outcomes(self):
        self.assertEqual(benchmark.cec_status("Networks are equivalent.  Time = 0.03 sec"), "pass")
        self.assertEqual(benchmark.cec_status("Networks are NOT EQUIVALENT."), "fail")
        self.assertEqual(benchmark.cec_status("Networks are UNDECIDED.  Time = 20 sec"),
                         "undecided")
        self.assertEqual(benchmark.cec_status(""), "undecided")

    # qor: resyn2 itself scores 2.0; half the LUTs at equal depth scores 1.5
    def test_qor_normalises_by_resyn2(self):
        ref = {"lut_count": 200, "lut_depth": 40}
        self.assertEqual(benchmark.qor(ref, ref), 2.0)
        self.assertEqual(benchmark.qor({"lut_count": 100, "lut_depth": 40}, ref), 1.5)

    # design lookup: unknown names and tampered files are rejected
    def test_design_lookup_checks_checksum(self):
        with self.assertRaises(EvaluationError):
            benchmark.design_path("no_such_design")
        with tempfile.TemporaryDirectory() as directory:
            fake = Path(directory)
            (fake / "arithmetic").mkdir()
            (fake / "arithmetic" / "adder.aig").write_bytes(b"aig 0 0 0 0 0\n")
            with mock.patch.object(benchmark, "BENCH_DIR", fake), self.assertRaises(EvaluationError):
                benchmark.design_path("adder")


@unittest.skipUnless(HAVE_ABC and HAVE_EPFL, "yosys-abc or EPFL benchmarks not available")
class BenchmarkToolTests(unittest.TestCase):
    # resyn2 + if -K 6 on adder: 257 LUTs, depth 51, proven (yosys-abc 0.52)
    def test_resyn2_reference_on_adder(self):
        row = benchmark.evaluate("adder", benchmark.RESYN2)
        self.assertEqual((row["lut_count"], row["lut_depth"], row["proof"]), (257, 51, "pass"))

    # gia ops (&sopb) run through &get/&put and still prove equivalent
    def test_gia_operation_on_adder(self):
        row = benchmark.evaluate("adder", ["sopb", "rewrite", "balance"], space="boils")
        self.assertEqual((row["lut_count"], row["lut_depth"], row["proof"]), (362, 22, "pass"))

    # cec on a wrong netlist: a AND b vs a OR b -> fail
    def test_prove_detects_difference(self):
        abc = shutil.which("yosys-abc")
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            (work / "spec.blif").write_text(
                ".model t\n.inputs a b\n.outputs y\n.names a b y\n11 1\n.end\n")
            (work / "bad.blif").write_text(
                ".model t\n.inputs a b\n.outputs y\n.names a b y\n1- 1\n-1 1\n.end\n")
            self.assertEqual(benchmark.prove(abc, "spec.blif", "bad.blif", work, 10), "fail")
            self.assertEqual(benchmark.prove(abc, "spec.blif", "spec.blif", work, 10), "pass")


if __name__ == "__main__":
    unittest.main()
