# tests for the pilot search and its model proposers (fake evaluator, fake endpoint)
import json
import os
import tempfile
import unittest
from unittest import mock

from logicpilot import benchmark, pilot
from logicpilot.ledger import BudgetExhausted, Run, read_ledger
from tests.test_ledger import fake


class Scripted:
    # proposer that returns fixed recipes and counts calls like a model would
    mode = "scripted"

    def __init__(self, seeds, refine, fail=False):
        self._seeds, self._refine, self.fail, self.calls = seeds, refine, fail, 0

    def seeds(self, run, length):
        self.calls += 1
        if self.fail:
            raise OSError("network down")
        return self._seeds

    def refine(self, run, length, top):
        self.calls += 1
        self.top = top
        return self._refine


class Reply:
    # minimal urlopen response holding `body`
    def __init__(self, body):
        self.body = json.dumps(body).encode()

    def read(self, _limit):
        return self.body

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False


class PilotTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def run_of(self, budget, seed=0):
        return Run("adder", "pilot", budget, seed, ledger_dir=self.tmp.name, evaluate=fake())

    def search(self, run, proposer=None):
        try:
            pilot.pilot(run, 20, proposer)
        except BudgetExhausted:
            pass
        return run

    # library: every seed is 20 ops from the boils space
    def test_library_fits_space(self):
        run = self.run_of(4)
        flows = pilot.OfflineProposer().seeds(run, 20)
        self.assertEqual(len(flows), len(pilot.LIBRARY))
        for flow in flows:
            self.assertEqual(len(flow), 20)
            self.assertTrue(set(flow) <= set(benchmark.ACTION_SPACES["boils"]))

    # budget: pilot spends exactly the budget, all recipes length 20
    def test_spends_budget(self):
        run = self.search(self.run_of(40))
        self.assertEqual(run.used, 40)
        self.assertTrue(all(len(r["recipe"]) == 20 for r in run.rows))

    # offline seeds are evaluated first, in library order
    def test_seeds_first(self):
        run = self.search(self.run_of(40))
        seeds = pilot.OfflineProposer().seeds(run, 20)
        self.assertEqual([r["recipe"] for r in run.rows[:len(seeds)]], seeds)

    # seeds are capped at a quarter of the budget (budget 8 -> 2 seeds)
    def test_seed_cap(self):
        many = [[op] * 20 for op in benchmark.ACTION_SPACES["boils"]]
        run = self.search(self.run_of(8), Scripted(many, []))
        self.assertEqual([r["recipe"] for r in run.rows[:2]], many[:2])
        self.assertNotIn(many[2], [r["recipe"] for r in run.rows])

    # refine: called once at half budget with the best rows; its recipes are evaluated next
    def test_refine_at_half(self):
        extra = [["balance"] * 20, ["rewrite", "balance"] * 10]
        proposer = Scripted([], extra)
        run = self.search(self.run_of(30), proposer)
        self.assertEqual(proposer.calls, 2)
        self.assertEqual([r["recipe"] for r in run.rows[15:17]], extra)
        self.assertEqual(proposer.top[0]["qor"], min(r["qor"] for r in run.rows[:15]))

    # failed model call: logged with the error, search carries on and spends the budget
    def test_proposer_failure(self):
        run = self.search(self.run_of(20), Scripted([], [], fail=True))
        self.assertEqual(run.used, 20)
        lines = [ln for ln in read_ledger(run.path) if ln["kind"] == "proposal"]
        self.assertEqual(lines[0]["error"], "OSError: network down")
        self.assertEqual(lines[0]["recipes"], [])

    # same seed -> same recipes; different seed -> different recipes
    def test_seeded(self):
        first = [r["recipe"] for r in self.search(self.run_of(30, 3)).rows]
        again = [r["recipe"] for r in self.search(self.run_of(30, 3)).rows]
        other = [r["recipe"] for r in self.search(self.run_of(30, 4)).rows]
        self.assertEqual(first, again)
        self.assertNotEqual(first, other)

    # live proposer: refuses to start without https endpoint, model and key
    def test_live_needs_env(self):
        with mock.patch.dict(os.environ, {"CORDIS_BASE_API_URL": "http://x.test/v1",
                                          "CORDIS_BASE_MODEL": "m", "CORDIS_BASE_API_KEY": "k"}):
            with self.assertRaises(ValueError):
                pilot.LiveProposer()

    # live proposer: 2-call cap, bad ops dropped, short recipes padded, key never in the ledger
    def test_live_calls(self):
        env = {"CORDIS_BASE_API_URL": "https://x.test/v1", "CORDIS_BASE_MODEL": "m",
               "CORDIS_BASE_API_KEY": "sk-test-not-a-real-key"}
        content = json.dumps({"recipes": [["balance"] * 20, ["nope"] * 20, ["dsdb", "balance"]]})
        body = {"choices": [{"message": {"content": "```json\n" + content + "\n```"}}]}
        with mock.patch.dict(os.environ, env):
            live = pilot.LiveProposer()
        sent = []
        live._opener = mock.Mock(open=lambda req, timeout: sent.append(req) or Reply(body))
        run = self.search(self.run_of(30), live)
        self.assertEqual(live.calls, 2)
        self.assertEqual(sent[0].full_url, "https://x.test/v1/chat/completions")
        lines = [ln for ln in read_ledger(run.path) if ln["kind"] == "proposal"]
        self.assertEqual(len(lines[0]["recipes"]), 2)
        self.assertEqual(lines[0]["recipes"][1][:3], ["dsdb", "balance", "refactor"])
        self.assertNotIn("sk-test", run.path.read_text())
        with self.assertRaises(ValueError):
            live.seeds(run, 20)


if __name__ == "__main__":
    unittest.main()
