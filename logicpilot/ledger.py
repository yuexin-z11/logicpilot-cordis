# one search run on one design: hard evaluation budget, JSON-lines ledger, final proofs
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
import json
import random
import shutil
import subprocess
import uuid

from . import benchmark
from .synthesis import EvaluationError

RUNS_DIR = benchmark.ROOT / "runs"


# raised when a search asks for more evaluations than its budget allows
class BudgetExhausted(Exception):
    pass


def evaluator_fingerprint():
    # identifies the frozen evaluator: ABC binary hash and version line
    abc = shutil.which("yosys-abc") or shutil.which("berkeley-abc") or shutil.which("abc")
    if abc is None:
        return {"abc": None}
    binary = Path(abc).resolve()
    out = subprocess.run([abc, "-c", "version"], capture_output=True, text=True, check=False)
    line = next((ln for ln in out.stdout.splitlines() if "ABC" in ln and "command" not in ln), "")
    return {"abc": str(binary), "abc_sha256": sha256(binary.read_bytes()).hexdigest(),
            "abc_version": line.strip()}


class Run:
    # `budget` counts distinct recipes; repeats come from the cache for free
    def __init__(self, design, method, budget, seed=0, k=6, space="boils", proof="best",
                 ledger_dir=None, evaluate=None):
        if type(budget) is not int or budget < 1:
            raise EvaluationError("Budget must be a positive integer")
        # proof: best = prove the best-QoR row after search, front = also the Pareto front,
        # all = prove during search, none = never
        if proof not in ("best", "front", "all", "none"):
            raise EvaluationError("Proof mode must be best, front, all or none")
        self.design, self.method, self.budget, self.seed = design, method, budget, seed
        self.k, self.space, self.proof = k, space, proof
        self.rng = random.Random(seed)
        self._evaluate = evaluate or benchmark.evaluate
        self.used = 0
        self.cache = {}
        self.rows = []
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        self.run_id = f"{stamp}-{design}-{method}-s{seed}-{uuid.uuid4().hex[:6]}"
        directory = Path(ledger_dir) if ledger_dir else RUNS_DIR
        directory.mkdir(parents=True, exist_ok=True)
        self.path = directory / f"{self.run_id}.jsonl"
        # resyn2 reference is free: both papers normalise by it outside the search budget
        self.reference = self._call(benchmark.RESYN2, proof=False, space="all")
        self._log({"kind": "header", "design": design, "method": method, "budget": budget,
                   "seed": seed, "lut_k": k, "space": space, "proof_mode": proof,
                   "evaluator": (evaluator_fingerprint() if evaluate is None
                                 or getattr(evaluate, "frozen", False) else {"abc": "fake"}),
                   "resyn2": {key: self.reference[key] for key in ("lut_count", "lut_depth")}})

    @property
    def remaining(self):
        return self.budget - self.used

    def _call(self, flow, proof, space=None):
        return self._evaluate(self.design, list(flow), self.k, space or self.space, proof=proof)

    def _log(self, row):
        row = {"run_id": self.run_id, "time": datetime.now(timezone.utc).isoformat(), **row}
        with self.path.open("a") as stream:
            stream.write(json.dumps(row, separators=(",", ":")) + "\n")

    def note(self, row):
        # writes an extra ledger line (for example what an external tool did)
        self._log(row)

    def evaluate(self, flow):
        # evaluates recipe `flow`, spending one unit of budget unless it is cached
        flow = benchmark.recipe(flow, self.space)
        if flow in self.cache:
            return self.cache[flow]
        if self.used >= self.budget:
            raise BudgetExhausted(f"{self.method}: budget of {self.budget} evaluations spent")
        self.used += 1
        try:
            row = self._call(flow, proof=self.proof == "all")
            row["qor"] = round(benchmark.qor(row, self.reference), 6)
        except EvaluationError as exc:
            # a tool failure still spends budget, so the search cannot retry it for free
            row = {"design": self.design, "recipe": list(flow), "error": str(exc), "qor": None}
        row["index"] = self.used
        self.cache[flow] = row
        self.rows.append(row)
        self._log({"kind": "eval", **row})
        return row

    def best(self, limit=None):
        # returns scored rows from the first `limit` evaluations sorted by QoR, failed proofs out
        rows = [r for r in self.rows if r.get("qor") is not None and r.get("proof") != "fail"
                and (limit is None or r["index"] <= limit)]
        return sorted(rows, key=lambda r: (r["qor"], r["index"]))

    def pareto(self):
        # returns the (LUT, depth) Pareto front among scored rows
        rows = self.best()
        return [r for r in rows if not any(
            o["lut_count"] <= r["lut_count"] and o["lut_depth"] <= r["lut_depth"]
            and (o["lut_count"], o["lut_depth"]) != (r["lut_count"], r["lut_depth"])
            for o in rows)]

    def _prove(self, row):
        # proves one evaluated row in place and logs the outcome (no budget spent)
        proved = self._call(row["recipe"], proof=True)
        row["proof"] = proved["proof"]
        row["proof_seconds"] = proved.get("proof_seconds")
        self._log({"kind": "proof", "index": row["index"], "proof": row["proof"],
                   "proof_seconds": row["proof_seconds"]})

    def finish(self, checkpoints=None):
        # proves what the proof mode asks for and returns the run summary
        if self.proof == "front":
            # a failed proof drops a row, which can expose new front members; repeat until settled
            while True:
                pending = [r for r in self.pareto() if r.get("proof") == "skipped"]
                if not pending:
                    break
                for row in pending:
                    self._prove(row)
        # checkpoints: best found within the first c evaluations (anytime curve)
        limits = sorted({c for c in checkpoints or () if 0 < c < self.budget} | {self.budget})
        picks = {}
        for limit in limits:
            if self.proof in ("best", "front"):
                # the best-QoR row may fail or be undecided; walk down until one passes
                for row in self.best(limit):
                    if row.get("proof") == "skipped":
                        self._prove(row)
                    if row.get("proof") == "pass":
                        break
            proven = [r for r in self.best(limit)
                      if r.get("proof") == "pass" or self.proof == "none"]
            picks[limit] = None if not proven else {key: proven[0].get(key) for key in (
                "index", "recipe", "lut_count", "lut_depth", "qor", "proof")}
        front = [{key: r.get(key) for key in ("index", "lut_count", "lut_depth", "qor", "proof")}
                 for r in self.pareto()]
        summary = {"kind": "summary", "design": self.design, "method": self.method,
                   "seed": self.seed, "budget": self.budget, "used": self.used,
                   "best": picks[self.budget],
                   "checkpoints": {str(limit): pick for limit, pick in picks.items()},
                   "pareto": front, "ledger": str(self.path)}
        self._log(summary)
        return summary


def read_ledger(path):
    # loads a ledger file as a list of dicts
    return [json.loads(line) for line in Path(path).read_text().splitlines() if line.strip()]
