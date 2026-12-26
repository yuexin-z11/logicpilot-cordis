# reference searches (resyn2, random, greedy) that every method must beat at equal budget
from . import benchmark
from .ledger import BudgetExhausted, Run

# BOiLS fixes the sequence length at K = 20
LENGTH = 20


def resyn2(run, length=LENGTH):
    # spends one evaluation on resyn2 itself (QoR 2.0 by definition)
    run.evaluate(benchmark.RESYN2)


def random_search(run, length=LENGTH):
    # samples uniform recipes of `length` ops until the budget is spent
    ops = benchmark.ACTION_SPACES[run.space]
    # cached repeats are free, so cap attempts to avoid spinning on a tiny space
    for _ in range(run.budget * 50):
        if run.remaining == 0:
            return
        run.evaluate([run.rng.choice(ops) for _ in range(length)])


def greedy(run, length=LENGTH):
    # grows the recipe one op at a time, keeping the op with the best QoR at each step
    ops = list(benchmark.ACTION_SPACES[run.space])
    prefix = []
    while len(prefix) < length and run.remaining:
        # seeded shuffle so a partial final step does not always favour the same ops
        run.rng.shuffle(ops)
        scored = []
        for op in ops:
            try:
                row = run.evaluate(prefix + [op])
            except BudgetExhausted:
                break
            if row.get("qor") is not None:
                scored.append((row["qor"], op))
        if not scored:
            return
        prefix.append(min(scored)[1])


# flowtune lives in its own module because it drives an external binary
from .flowtune import flowtune  # noqa: E402
from .boils import boils  # noqa: E402
from .pilot import pilot, pilot_live  # noqa: E402
from .trace import pilot_trace, pilot_trace_mut, pilot_trace_seeds  # noqa: E402

METHODS = {"resyn2": resyn2, "random": random_search, "greedy": greedy, "flowtune": flowtune,
           "boils": boils, "pilot": pilot, "pilot-live": pilot_live, "pilot-trace": pilot_trace,
           "pilot-trace-mut": pilot_trace_mut, "pilot-trace-seeds": pilot_trace_seeds}
# methods that only work in their own action space
OWN_SPACE = {"resyn2": "all", "flowtune": "flowtune", "boils": "boils"}


def run_method(method, design, budget, seed=0, k=6, space="boils", proof="best", length=LENGTH,
               ledger_dir=None, evaluate=None, checkpoints=None):
    # runs reference `method` on `design` within `budget` and returns its summary
    if method not in METHODS:
        raise ValueError(f"Unknown method: {method}")
    space = OWN_SPACE.get(method, space)
    run = Run(design, method, budget, seed, k, space, proof, ledger_dir, evaluate)
    try:
        METHODS[method](run, length)
    except BudgetExhausted:
        pass
    return run.finish(checkpoints)
