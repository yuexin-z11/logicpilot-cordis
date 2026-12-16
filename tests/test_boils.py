# tests for the BOiLS adapter (missing setup, and a short real run if the venv is built)
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from logicpilot import benchmark, boils
from logicpilot.ledger import Run, read_ledger
from logicpilot.synthesis import EvaluationError

HAVE_EPFL = (benchmark.BENCH_DIR / "arithmetic" / "adder.aig").is_file()


class BoilsUnitTests(unittest.TestCase):
    # missing venv: the adapter refuses with a setup hint instead of crashing
    def test_missing_setup_is_reported(self):
        fake = lambda design, flow, k, space, proof: {
            "design": design, "recipe": list(flow), "lut_count": 1, "lut_depth": 1,
            "proof": "skipped"}
        with tempfile.TemporaryDirectory() as directory, \
                mock.patch.object(boils, "BOILS_PYTHON", Path(directory) / "none"):
            run = Run("adder", "boils", 5, ledger_dir=directory, evaluate=fake)
            with self.assertRaises(EvaluationError):
                boils.boils(run)


@unittest.skipUnless(boils.available() and HAVE_EPFL, "BOiLS venv or EPFL not set up")
class BoilsToolTests(unittest.TestCase):
    # BOiLS on adder, 22 suggestions (20 initial + 2 GP steps): all length 20 from the boils set
    def test_short_run_respects_budget(self):
        with tempfile.TemporaryDirectory() as directory:
            run = Run("adder", "boils", 22, ledger_dir=directory, proof="none")
            boils.boils(run)
            rows = read_ledger(run.path)
        evals = [r for r in rows if r["kind"] == "eval"]
        note = [r for r in rows if r["kind"] == "external"][0]
        self.assertEqual(note["suggestions"], 22)
        self.assertLessEqual(len(evals), 22)
        for row in evals:
            self.assertEqual(len(row["recipe"]), 20)
            self.assertTrue(set(row["recipe"]) <= set(benchmark.ACTION_SPACES["boils"]))


if __name__ == "__main__":
    unittest.main()
