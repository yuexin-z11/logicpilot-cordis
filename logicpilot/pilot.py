# pilot: seeded evolutionary recipe search with at most 2 batched model proposals per run
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
import json
import os

from . import benchmark
from .ledger import BudgetExhausted

# hard cap on model calls per run (course rule: 1-2 calls, no retries)
MAX_CALLS = 2
# recipes asked for per model call
BATCH = 8
# parents are drawn from the best `ELITE` distinct recipes
ELITE = 8
TOURNAMENT = 3
CROSSOVER = 0.3

R2 = list(benchmark.RESYN2)
# generic ABC scripts written in the boils ops, not tuned on any benchmark result
LIBRARY = {
    # resyn2 run twice
    "resyn2x2": R2 + R2,
    # resyn2, then DSD-based balancing to cut LUT depth
    "resyn2-dsd": R2 + ["dsdb", "rewrite", "dsdb", "refactor", "dsdb", "rewrite-zero", "balance",
                        "dsdb", "rewrite", "dsdb"],
    # compress2 without the -l and -K/-N options, padded with balance + rewrite
    "compress2": ["balance", "resub", "rewrite", "resub", "refactor", "resub", "balance", "resub",
                  "rewrite", "resub", "rewrite-zero", "resub", "balance", "resub", "refactor-zero",
                  "resub", "rewrite-zero", "balance", "balance", "rewrite"],
    # fraig sweep, resyn2, then SOP and DSD balancing
    "fraig-sop": ["fraig"] + R2 + ["resub", "resub-zero", "sopb", "dsdb", "balance", "rewrite",
                                   "sopb", "blut", "dsdb"],
}

SYSTEM = ("You tune logic synthesis recipes for an ABC flow that ends in 6-input LUT mapping. "
          "Score = LUTs/LUTs_resyn2 + depth/depth_resyn2, lower is better. Reply with JSON only: "
          '{"recipes": [[op, ...], ...]}. Each recipe has exactly LENGTH ops from the allowed '
          "list. Do not repeat recipes already tried.")


def fit(flow, length, ops):
    # trims or pads `flow` to `length` ops (padding cycles through `ops` deterministically)
    flow = list(flow)[:length]
    while len(flow) < length:
        flow.append(ops[len(flow) % len(ops)])
    return flow


class OfflineProposer:
    # stands in for the model: seeds come from LIBRARY, refinement adds nothing
    mode = "offline"

    def __init__(self):
        self.calls = 0

    def seeds(self, run, length):
        ops = benchmark.ACTION_SPACES[run.space]
        flows = [f for f in LIBRARY.values() if all(op in ops for op in f)]
        return [fit(f, length, ops) for f in flows]

    def refine(self, run, length, top):
        return []


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *_args, **_kwargs):
        return None


class LiveProposer:
    # asks an OpenAI-compatible endpoint; the key is read from the environment and never logged
    mode = "live"

    def __init__(self, timeout=90):
        endpoint = os.environ.get("CORDIS_BASE_API_URL", "").rstrip("/")
        self.model = os.environ.get("CORDIS_BASE_MODEL", "")
        self._key = os.environ.get("CORDIS_BASE_API_KEY", "")
        place = urlsplit(endpoint)
        if (place.scheme != "https" or not place.hostname or place.username or place.password
                or place.query or place.fragment or not self.model or not self._key):
            raise ValueError("set CORDIS_BASE_API_URL (https), CORDIS_BASE_MODEL and "
                             "CORDIS_BASE_API_KEY in this terminal")
        self.endpoint = endpoint if endpoint.endswith("/chat/completions") else (
            endpoint + "/chat/completions")
        self.timeout = timeout
        self.calls = 0
        self._opener = build_opener(NoRedirect())

    def _ask(self, run, length, task):
        # one model call (no retry); returns parsed recipes or raises ValueError / OSError
        if self.calls >= MAX_CALLS:
            raise ValueError("model call cap reached")
        self.calls += 1
        ops = list(benchmark.ACTION_SPACES[run.space])
        system = SYSTEM.replace("LENGTH", str(length))
        payload = {"model": self.model, "temperature": 0.7, "max_tokens": 1500,
                   "messages": [{"role": "system", "content": system},
                                {"role": "user", "content": json.dumps({"allowed": ops, **task})}]}
        request = Request(self.endpoint, data=json.dumps(payload).encode(), headers={
            "Authorization": f"Bearer {self._key}", "Content-Type": "application/json"})
        with self._opener.open(request, timeout=self.timeout) as response:
            data = json.loads(response.read(262144))
        text = data["choices"][0]["message"]["content"].strip()
        # tolerate a ```json fence around the object
        text = text[text.find("{"):text.rfind("}") + 1]
        recipes = json.loads(text)["recipes"]
        if not isinstance(recipes, list):
            raise ValueError("recipes is not a list")
        return [fit(r, length, ops) for r in recipes[:BATCH]
                if isinstance(r, list) and r and all(op in ops for op in r)]

    def seeds(self, run, length):
        ref = run.reference
        return self._ask(run, length, {
            "task": f"propose {BATCH} diverse starting recipes",
            "resyn2": {"luts": ref["lut_count"], "depth": ref["lut_depth"]}})

    def refine(self, run, length, top):
        return self._ask(run, length, {
            "task": f"propose {BATCH} new recipes likely to beat the best ones tried",
            "tried": [{"recipe": r["recipe"], "luts": r["lut_count"], "depth": r["lut_depth"],
                       "score": r["qor"]} for r in top]})


def _propose(run, proposer, kind, *args):
    # calls proposer.`kind`, logs what came back and falls back to no proposals on failure
    try:
        flows = getattr(proposer, kind)(run, *args)
        error = None
    except (OSError, ValueError, TypeError, KeyError, IndexError) as exc:
        # keep only the exception type and a short message, never request headers
        flows, error = [], f"{type(exc).__name__}: {str(exc)[:120]}"
    run.note({"kind": "proposal", "step": kind, "mode": proposer.mode, "calls": proposer.calls,
              "recipes": flows, "error": error})
    return flows


def _tournament(run, pool):
    # returns the best of TOURNAMENT random picks from `pool` (sorted best first)
    picks = [run.rng.randrange(len(pool)) for _ in range(TOURNAMENT)]
    return pool[min(picks)]["recipe"]


def _mutate(run, flow, ops):
    # applies 1-3 point changes, or moves one op to another position
    flow = list(flow)
    if run.rng.random() < 0.25:
        op = flow.pop(run.rng.randrange(len(flow)))
        flow.insert(run.rng.randrange(len(flow) + 1), op)
        return flow
    changes = 1 + (run.rng.random() < 0.4) + (run.rng.random() < 0.2)
    for _ in range(changes):
        flow[run.rng.randrange(len(flow))] = run.rng.choice(ops)
    return flow


def pilot(run, length=20, proposer=None):
    # seeded steady-state evolution; spends `run.budget` evaluations of length-`length` recipes
    proposer = proposer or OfflineProposer()
    ops = list(benchmark.ACTION_SPACES[run.space])
    # seeds: at most a quarter of the budget, then random recipes up to the initial population
    seeds = _propose(run, proposer, "seeds", length)[:max(1, run.budget // 4)]
    for flow in seeds:
        run.evaluate(flow)
    while run.used < min(run.budget, max(len(seeds) + 4, 10)):
        run.evaluate([run.rng.choice(ops) for _ in range(length)])
    refined = False
    # cached repeats are free, so cap attempts to avoid spinning once the space is exhausted
    for _ in range(run.budget * 50):
        if run.remaining == 0:
            return
        pool = run.best()[:ELITE] if run.best() else None
        if not refined and run.used >= run.budget // 2 and pool:
            refined = True
            for flow in _propose(run, proposer, "refine", length, pool):
                run.evaluate(flow)
            continue
        if pool is None:
            run.evaluate([run.rng.choice(ops) for _ in range(length)])
            continue
        child = _tournament(run, pool)
        if run.rng.random() < CROSSOVER and len(pool) > 1:
            other = _tournament(run, pool)
            cut = run.rng.randrange(1, length)
            child = list(child[:cut]) + list(other[cut:])
        run.evaluate(_mutate(run, child, ops))


def pilot_live(run, length=20):
    # pilot with model proposals; needs the CORDIS_BASE_* variables set in this terminal
    return pilot(run, length, LiveProposer())


__all__ = ["pilot", "pilot_live", "BudgetExhausted", "OfflineProposer", "LiveProposer"]
