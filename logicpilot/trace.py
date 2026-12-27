# trace-driven pilot: the frozen pilot seeded (and optionally mutated) from other designs' traces
from functools import lru_cache
from pathlib import Path
import json

from . import benchmark
from .pilot import CROSSOVER, ELITE, OfflineProposer, _propose, _tournament, fit, pilot

# finished runs whose ledgers are the traces (12 fast designs, 5 seeds, boils space)
SOURCE = benchmark.ROOT / "runs" / "campaigns" / "trackA-fast"
# only these methods' runs are traces, so later trace runs never feed the prior
TRACE_METHODS = ("pilot", "random", "greedy")
# the two groups of fast designs; a test design learns only from the other group
ARITH = ("adder", "bar", "max", "sin")
CONTROL = ("arbiter", "cavlc", "ctrl", "dec", "i2c", "int2float", "priority", "router")
# share of each training design's distinct recipes, best first, that counts as good
TOP = 0.1
# chance that a mutated position draws from the trace instead of uniformly
MIX = 0.5
# seeds taken from the traces (pilot also starts from 4 library scripts)
SEEDS = 4
# only complete recipes count (greedy also logs its shorter prefixes)
LENGTH = 20


def train_designs(design):
    # returns the designs whose traces `design` may use: the other group only
    if design in ARITH:
        return CONTROL
    if design in CONTROL:
        return ARITH
    raise ValueError(f"{design} is in neither trace group")


@lru_cache(maxsize=None)
def _rows(source, space):
    # returns ({design: {recipe: best qor}}, {design: [ledger names]}) from campaign `source`
    table, files = {}, {}
    for line in (Path(source) / "summaries.jsonl").open():
        summary = json.loads(line)
        if summary.get("method") not in TRACE_METHODS:
            continue
        ledger = Path(summary["ledger"])
        if not ledger.is_file():
            continue
        rows = [json.loads(text) for text in ledger.open()]
        if not rows or rows[0].get("space") != space:
            continue
        seen = table.setdefault(summary["design"], {})
        files.setdefault(summary["design"], []).append(ledger.name)
        for row in rows:
            if row.get("kind") == "eval" and row.get("qor") is not None:
                recipe = tuple(row["recipe"])
                seen[recipe] = min(row["qor"], seen.get(recipe, row["qor"]))
    return table, files


class TracePrior:
    # bigram op counts and seed recipes from the good recipes of the training designs

    def __init__(self, designs, ops, source=None, space="boils"):
        table, files = _rows(str(source or SOURCE), space)
        self.ops = list(ops)
        self.designs = tuple(d for d in designs if d in table)
        # every ledger the prior read, so each run records exactly which traces it saw
        self.ledgers = sorted(name for d in self.designs for name in files[d])
        if not self.designs:
            raise ValueError("no traces for the training designs")
        # counts start at 1 (add-one smoothing); "^" is the start of a recipe
        self.counts = {prev: {op: 1 for op in self.ops} for prev in ["^"] + self.ops}
        best = []
        for design in self.designs:
            # lowest QoR first, ties broken by recipe text
            ranked = sorted(((r, q) for r, q in table[design].items() if len(r) == LENGTH),
                            key=lambda item: (item[1], " ".join(item[0])))
            if not ranked:
                continue
            good = ranked[:max(1, int(len(ranked) * TOP))]
            for recipe, _ in good:
                for prev, op in zip(("^",) + recipe[:-1], recipe):
                    if prev in self.counts and op in self.counts[prev]:
                        self.counts[prev][op] += 1
            best.append((ranked[0][1], design, ranked[0][0]))
        # seeds: each training design's best recipe, by QoR then design name, first 4 distinct
        self.seed_flows = []
        for _, _, recipe in sorted(best):
            if list(recipe) not in self.seed_flows and len(self.seed_flows) < SEEDS:
                self.seed_flows.append(list(recipe))

    def draw(self, rng, prev):
        # returns one op: uniform with chance 1 - MIX, else weighted by the bigram counts
        if rng.random() >= MIX:
            return rng.choice(self.ops)
        weights = self.counts.get(prev, self.counts["^"])
        return rng.choices(self.ops, weights=[weights[op] for op in self.ops])[0]


class TraceProposer(OfflineProposer):
    # seeds from the traces instead of the library; no refinement, like the offline pilot
    mode = "trace"

    def __init__(self, prior):
        super().__init__()
        self.prior = prior

    def seeds(self, run, length):
        return [fit(f, length, self.prior.ops) for f in self.prior.seed_flows]


def _mutate(run, flow, ops, prior):
    # pilot's mutation; with `prior`, each changed position draws from the trace
    flow = list(flow)
    if run.rng.random() < 0.25:
        op = flow.pop(run.rng.randrange(len(flow)))
        flow.insert(run.rng.randrange(len(flow) + 1), op)
        return flow
    changes = 1 + (run.rng.random() < 0.4) + (run.rng.random() < 0.2)
    for _ in range(changes):
        if prior is None:
            # same draw order as pilot: Python evaluates the new op before the index
            flow[run.rng.randrange(len(flow))] = run.rng.choice(ops)
        else:
            at = run.rng.randrange(len(flow))
            flow[at] = prior.draw(run.rng, flow[at - 1] if at else "^")
    return flow


def search(run, length=20, proposer=None, prior=None):
    # pilot's loop with an optional trace `prior` for mutations (None = pilot exactly)
    proposer = proposer or OfflineProposer()
    ops = list(benchmark.ACTION_SPACES[run.space])
    seeds = _propose(run, proposer, "seeds", length)[:max(1, run.budget // 4)]
    for flow in seeds:
        run.evaluate(flow)
    while run.used < min(run.budget, max(len(seeds) + 4, 10)):
        run.evaluate([run.rng.choice(ops) for _ in range(length)])
    refined = False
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
        run.evaluate(_mutate(run, child, ops, prior))


def _prior(run):
    # builds the trace prior for `run` from the other group's designs and notes what it used
    train = train_designs(run.design)
    prior = TracePrior(train, benchmark.ACTION_SPACES[run.space], space=run.space)
    run.note({"kind": "trace", "source": SOURCE.name, "methods": list(TRACE_METHODS),
              "train": list(prior.designs), "ledgers": prior.ledgers, "top": TOP, "mix": MIX,
              "seeds": prior.seed_flows})
    return prior


def pilot_trace(run, length=20):
    # the sprint's method: the frozen pilot itself, seeded from traces instead of the library
    return pilot(run, length, TraceProposer(_prior(run)))


def pilot_trace_mut(run, length=20):
    # secondary: library seeds as in pilot, trace mutations
    return search(run, length, OfflineProposer(), _prior(run))


def pilot_trace_both(run, length=20):
    # secondary: trace seeds and trace mutations
    prior = _prior(run)
    return search(run, length, TraceProposer(prior), prior)


__all__ = ["pilot_trace", "pilot_trace_mut", "pilot_trace_both", "search", "TracePrior",
           "train_designs"]
