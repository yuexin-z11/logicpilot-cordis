# tests for the FlowTune adapter (flow parsing, seeding, and a real ftune run if built)
import unittest
from collections import Counter

from logicpilot import benchmark, flowtune
from logicpilot.synthesis import EvaluationError

HAVE_FTUNE = flowtune.FTUNE_ABC.is_file()
HAVE_EPFL = (benchmark.BENCH_DIR / "arithmetic" / "adder.aig").is_file()
TAIL = ";strash;ifraig;scorr;dc2;strash;dch -f;if -K 6;mfs2;lutpack -S 1;print_stats;"


class FlowTuneUnitTests(unittest.TestCase):
    # parse: full op names and -C aliases both map to recipe ids
    def test_parse_flow_names_and_aliases(self):
        full = "read spec.aig;strash;rewrite;resub -K 8;refactor -z;dc2" + TAIL
        self.assertEqual(flowtune.parse_flow(full),
                         ["rewrite", "resub-k8", "refactor-zero", "dc2"])
        alias = "read spec.aig;strash;read dontCare;rwz;rf;rsk8" + TAIL
        self.assertEqual(flowtune.parse_flow(alias), ["rewrite-zero", "refactor", "resub-k8"])

    # parse: anything outside the FlowTune op set is rejected
    def test_parse_flow_rejects_unknown(self):
        for bad in ("strash;rewrite" + TAIL, "read spec.aig;strash;balance" + TAIL,
                    "read spec.aig;strash;rewrite"):
            with self.subTest(bad=bad), self.assertRaises(EvaluationError):
                flowtune.parse_flow(bad)

    # seeds: 0 keeps the default order, others are fixed permutations of all six ops
    def test_op_order(self):
        self.assertIsNone(flowtune.op_order(0))
        self.assertEqual(flowtune.op_order(3), flowtune.op_order(3))
        self.assertEqual(sorted(flowtune.op_order(3)), sorted(flowtune.ALIASES))
        self.assertNotEqual(flowtune.op_order(1), flowtune.op_order(2))


@unittest.skipUnless(HAVE_FTUNE and HAVE_EPFL, "FlowTune not built or EPFL not fetched")
class FlowTuneToolTests(unittest.TestCase):
    # ftune on adder: stopped at exactly 40 flows of 18 ops; the arm's head op replaces one
    # copy of the first default op, so each op appears 2-4 times (-r 3)
    def test_collect_respects_budget(self):
        flows, _ = flowtune.collect("adder", 40, seed=1)
        self.assertEqual(len(flows), 40)
        for flow in flows:
            self.assertEqual(len(flow), 18)
            self.assertTrue(set(Counter(flow).values()) <= {2, 3, 4})


if __name__ == "__main__":
    unittest.main()
