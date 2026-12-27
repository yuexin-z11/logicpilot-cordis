# tests for the trace-driven pilot (fake evaluator, fake trace campaign)
import json
import random
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from logicpilot import benchmark, pilot, trace
from logicpilot.ledger import Run, read_ledger
from tests.test_ledger import fake

OPS = benchmark.ACTION_SPACES["boils"]


# writes a fake trace campaign under `root`: one ledger per (design, space, recipes[, method])
def make_source(root, runs):
    root = Path(root)
    (root / "ledgers").mkdir(parents=True)
    with (root / "summaries.jsonl").open("w") as summaries:
        for number, (design, space, recipes, *method) in enumerate(runs):
            ledger = root / "ledgers" / f"run{number}.jsonl"
            rows = [{"kind": "header", "design": design, "space": space}]
            rows += [{"kind": "eval", "design": design, "recipe": r, "qor": q}
                     for r, q in recipes]
            ledger.write_text("".join(json.dumps(row) + "\n" for row in rows))
            summaries.write(json.dumps({"design": design, "method": (method or ["random"])[0],
                                        "ledger": str(ledger)}) + "\n")
    return root


class TraceTests(unittest.TestCase):
    def setUp(self):
        trace._rows.cache_clear()

    def tearDown(self):
        trace._rows.cache_clear()

    # groups: arithmetic learns from control and back; a design in neither is refused
    def test_train_designs_are_the_other_group(self):
        self.assertEqual(trace.train_designs("adder"), trace.CONTROL)
        self.assertEqual(trace.train_designs("router"), trace.ARITH)
        self.assertNotIn("adder", trace.train_designs("adder"))
        with self.assertRaises(ValueError):
            trace.train_designs("hyp")

    # no prior + library seeds: the trace loop picks exactly pilot's recipes
    def test_search_without_prior_is_pilot(self):
        picked = []
        for method in (pilot.pilot, trace.search):
            with tempfile.TemporaryDirectory() as directory:
                run = Run("adder", "pilot", 60, seed=4, ledger_dir=directory, proof="none",
                          evaluate=fake())
                method(run)
                picked.append([r["recipe"] for r in read_ledger(run.path) if r["kind"] == "eval"])
        self.assertEqual(len(picked[0]), 60)
        self.assertEqual(picked[0], picked[1])

    # prior: only full-length boils recipes of the asked designs count; seeds = best per design
    def test_prior_counts_and_seeds(self):
        good = ["rewrite"] * 20
        best = ["balance"] + ["resub"] * 19
        with tempfile.TemporaryDirectory() as directory:
            source = make_source(directory, [
                ("arbiter", "boils", [(good, 1.5), (best, 1.2), (["fraig"] * 20, 1.9)]),
                ("ctrl", "boils", [(good, 1.4)]),
                # other space, short recipe and a design not asked for: all ignored
                ("cavlc", "flowtune", [(["dsdb"] * 20, 1.0)]),
                ("arbiter", "boils", [(["sopb"], 0.5)]),
                ("adder", "boils", [(["blut"] * 20, 0.1)])])
            prior = trace.TracePrior(("arbiter", "ctrl", "cavlc"), OPS, source=source)
        self.assertEqual(prior.designs, ("arbiter", "ctrl"))
        # (seeds sorted by QoR: arbiter 1.2, then ctrl 1.4)
        self.assertEqual(prior.seed_flows, [best, good])
        # (top 10% of 3 arbiter recipes = 1 recipe: best; ctrl: good)
        self.assertEqual(prior.counts["^"]["balance"], 2)
        self.assertEqual(prior.counts["resub"]["resub"], 19)
        self.assertEqual(prior.counts["rewrite"]["rewrite"], 20)
        self.assertEqual(prior.counts["^"]["sopb"], 1)
        self.assertEqual(prior.counts["dsdb"]["dsdb"], 1)
        self.assertEqual(prior.counts["blut"]["blut"], 1)
        # (ledgers of arbiter and ctrl only: run0, run1, run3)
        self.assertEqual(prior.ledgers, ["run0.jsonl", "run1.jsonl", "run3.jsonl"])

    # seeds: equal QoR -> design name order; a recipe best on two designs is used once
    def test_seeds_are_distinct_and_ordered(self):
        same = ["rewrite"] * 20
        other = ["dsdb"] * 20
        with tempfile.TemporaryDirectory() as directory:
            source = make_source(directory, [
                ("ctrl", "boils", [(other, 1.3)]),
                ("arbiter", "boils", [(same, 1.3)]),
                ("cavlc", "boils", [(same, 1.0)])])
            prior = trace.TracePrior(("arbiter", "cavlc", "ctrl"), OPS, source=source)
        # (cavlc 1.0 same; arbiter 1.3 same again, skipped; ctrl 1.3 other)
        self.assertEqual(prior.seed_flows, [same, other])

    # runs of the trace methods themselves never become traces
    def test_trace_runs_are_not_traces(self):
        with tempfile.TemporaryDirectory() as directory:
            source = make_source(directory, [
                ("arbiter", "boils", [(["rewrite"] * 20, 1.5)]),
                ("arbiter", "boils", [(["dsdb"] * 20, 1.0)], "pilot-trace")])
            prior = trace.TracePrior(("arbiter",), OPS, source=source)
        self.assertEqual(prior.seed_flows, [["rewrite"] * 20])
        self.assertEqual(prior.counts["dsdb"]["dsdb"], 1)

    # draw: MIX = 0 is uniform; MIX = 1 follows a dominant bigram
    def test_draw_follows_counts(self):
        with tempfile.TemporaryDirectory() as directory:
            source = make_source(directory, [("arbiter", "boils", [(["rewrite"] * 20, 1.0)])])
            prior = trace.TracePrior(("arbiter",), OPS, source=source)
        rng = random.Random(0)
        with mock.patch.object(trace, "MIX", 1.0):
            draws = [prior.draw(rng, "rewrite") for _ in range(300)]
        # (rewrite -> rewrite has weight 20 of 30, so about 200 of 300)
        self.assertGreater(draws.count("rewrite"), 150)
        with mock.patch.object(trace, "MIX", 0.0):
            draws = [prior.draw(rng, "rewrite") for _ in range(330)]
        self.assertLess(draws.count("rewrite"), 60)

    # pilot-trace: spends the budget, starts from the trace seeds, notes only other-group designs
    # and the exact ledgers read
    def test_pilot_trace_run(self):
        seed_a = ["dsdb"] * 20
        seed_b = ["sopb"] * 20
        with tempfile.TemporaryDirectory() as directory:
            source = make_source(Path(directory) / "src", [
                ("arbiter", "boils", [(seed_a, 1.1)]), ("ctrl", "boils", [(seed_b, 1.3)]),
                ("adder", "boils", [(["blut"] * 20, 0.1)])])
            with mock.patch.object(trace, "SOURCE", source):
                run = Run("adder", "pilot-trace", 40, seed=1, ledger_dir=directory,
                          proof="none", evaluate=fake())
                trace.pilot_trace(run)
            rows = read_ledger(run.path)
        evals = [r for r in rows if r["kind"] == "eval"]
        note = [r for r in rows if r["kind"] == "trace"][0]
        self.assertEqual(len(evals), 40)
        self.assertEqual([evals[0]["recipe"], evals[1]["recipe"]], [seed_a, seed_b])
        self.assertEqual(note["train"], ["arbiter", "ctrl"])
        self.assertNotIn("adder", note["train"])
        self.assertEqual(note["ledgers"], ["run0.jsonl", "run1.jsonl"])

    # pilot-trace is the frozen pilot with only the proposer swapped; pilot-trace-both spends
    # the same budget
    def test_pilot_trace_is_pilot_with_trace_seeds(self):
        with tempfile.TemporaryDirectory() as directory:
            source = make_source(Path(directory) / "src", [
                ("arbiter", "boils", [(["dsdb"] * 20, 1.1)])])
            picked = []
            with mock.patch.object(trace, "SOURCE", source):
                prior = trace.TracePrior(("arbiter", "ctrl"), OPS)
                for method in ("trace", "pilot", "both"):
                    run = Run("adder", "pilot-trace", 50, seed=2, ledger_dir=directory,
                              proof="none", evaluate=fake())
                    if method == "trace":
                        trace.pilot_trace(run)
                    elif method == "pilot":
                        pilot.pilot(run, 20, trace.TraceProposer(prior))
                    else:
                        trace.pilot_trace_both(run)
                    picked.append([r["recipe"] for r in read_ledger(run.path)
                                   if r["kind"] == "eval"])
        self.assertEqual(picked[0], picked[1])
        self.assertEqual(len(picked[2]), 50)


if __name__ == "__main__":
    unittest.main()
