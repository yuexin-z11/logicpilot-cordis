# Track A campaign: methods x designs x seeds at matched budgets, resumable and parallel
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import datetime, timezone
from statistics import mean, stdev
import json
import time

from . import benchmark
from .references import METHODS, run_method
from .synthesis import EvaluationError

CAMPAIGNS_DIR = benchmark.ROOT / "runs" / "campaigns"
# fast = resyn2 evaluation under 0.5 s; epfl = everything but hyp (proof alone takes ~5 min)
TIERS = {
    "fast": ("adder", "bar", "max", "sin", "arbiter", "cavlc", "ctrl", "dec", "i2c",
             "int2float", "priority", "router"),
    "epfl": tuple(name for name, _ in benchmark.designs() if name != "hyp"),
    "all": tuple(name for name, _ in benchmark.designs()),
}
DEFAULT_BUDGETS = (25, 50, 100, 200)


def resolve_designs(value):
    # turns a tier name or a comma list into design ids
    names = TIERS.get(value) or tuple(part for part in value.split(",") if part)
    known = {name for name, _ in benchmark.designs()}
    unknown = [name for name in names if name not in known]
    if unknown or not names:
        raise EvaluationError(f"Unknown designs: {', '.join(unknown) or value}")
    return names


def cells(config):
    # lists every (method, design, seed) run; resyn2 is deterministic, so one seed
    out = []
    for method in config["methods"]:
        seeds = [0] if method == "resyn2" else range(config["seeds"])
        for design in config["designs"]:
            for seed in seeds:
                out.append((method, design, seed))
    # largest AIGs first so long runs start early
    size = {name: (benchmark.BENCH_DIR / rel).stat().st_size for name, rel in benchmark.designs()}
    return sorted(out, key=lambda cell: -size[cell[1]])


def merge_config(stored, config, name="campaign"):
    # settings are frozen so results stay comparable; only new methods may be added
    if ({k: v for k, v in stored.items() if k != "methods"}
            != {k: v for k, v in config.items() if k != "methods"}):
        raise EvaluationError(f"Campaign {name} exists with different settings")
    added = [m for m in config["methods"] if m not in stored["methods"]]
    return {**config, "methods": stored["methods"] + added}


def key(row):
    return (row["method"], row["design"], row["seed"])


def _run_cell(cell, config, ledger_dir):
    # runs one cell in a worker process and returns its summary
    method, design, seed = cell
    start = time.monotonic()
    budget = 1 if method == "resyn2" else max(config["budgets"])
    summary = run_method(method, design, budget, seed, config["k"], config["space"],
                         config["proof"], config["length"], ledger_dir,
                         checkpoints=config["budgets"])
    summary["wall_seconds"] = round(time.monotonic() - start, 1)
    return summary


def run_campaign(name, methods, designs, budgets=DEFAULT_BUDGETS, seeds=5, space="boils", k=6,
                 length=20, proof="best", jobs=4, log=print):
    # runs every missing cell of campaign `name`; rerunning resumes where it stopped
    unknown = [m for m in methods if m not in METHODS]
    if unknown:
        raise EvaluationError(f"Unknown methods: {', '.join(unknown)}")
    config = {"methods": list(methods), "designs": list(designs),
              "budgets": sorted(set(budgets)), "seeds": seeds, "space": space, "k": k,
              "length": length, "proof": proof}
    directory = CAMPAIGNS_DIR / name
    directory.mkdir(parents=True, exist_ok=True)
    frozen = directory / "config.json"
    if frozen.exists():
        config = merge_config(json.loads(frozen.read_text()), config, name)
    frozen.write_text(json.dumps(config, indent=2) + "\n")
    # only the methods asked for this time are run
    config_run = {**config, "methods": [m for m in config["methods"] if m in methods]}
    summaries = directory / "summaries.jsonl"
    done = {key(row) for row in load(name)}
    todo = [cell for cell in cells(config_run) if cell not in done]
    log(f"{name}: {len(done)} done, {len(todo)} to run, {jobs} jobs")
    ledger_dir = directory / "ledgers"
    failures = 0
    with ProcessPoolExecutor(max_workers=jobs) as pool:
        futures = {pool.submit(_run_cell, cell, config, ledger_dir): cell for cell in todo}
        for count, future in enumerate(as_completed(futures), 1):
            cell = futures[future]
            try:
                summary = future.result()
            except Exception as exc:
                # one failed cell is logged and skipped; a rerun tries it once more
                failures += 1
                with (directory / "errors.jsonl").open("a") as stream:
                    stream.write(json.dumps({"cell": cell, "error": str(exc)[:500],
                                             "time": datetime.now(timezone.utc).isoformat()})
                                 + "\n")
                log(f"[{count}/{len(todo)}] {cell} ERROR {exc}")
                continue
            with summaries.open("a") as stream:
                stream.write(json.dumps(summary, separators=(",", ":")) + "\n")
            best = summary["best"] or {}
            log(f"[{count}/{len(todo)}] {cell} qor={best.get('qor')} "
                f"{summary['wall_seconds']} s")
    return {"campaign": name, "ran": len(todo) - failures, "failed": failures,
            "summaries": str(summaries)}


def load(name):
    # reads all finished summaries of campaign `name`
    path = CAMPAIGNS_DIR / name / "summaries.jsonl"
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def _qor_at(summary, budget):
    # QoR of the best proven result within `budget` evaluations (resyn2 is flat)
    if summary["method"] == "resyn2":
        pick = summary["best"]
    else:
        pick = summary["checkpoints"].get(str(budget))
    return None if pick is None else pick["qor"]


def table(name):
    # returns {(method, design, budget): [qor per seed]} for campaign `name`
    out = {}
    config = json.loads((CAMPAIGNS_DIR / name / "config.json").read_text())
    for summary in load(name):
        for budget in config["budgets"]:
            qor = _qor_at(summary, budget)
            if qor is not None:
                out.setdefault((summary["method"], summary["design"], budget), []).append(qor)
    return config, out


def _cell_text(values, best):
    if not values:
        return "-"
    text = f"{mean(values):.4f}"
    if len(values) > 1:
        text += f" ± {stdev(values):.4f}"
    return f"**{text}**" if best else text


def report(name):
    # renders campaign `name` as markdown: averages per budget, then one table per budget
    config, data = table(name)
    methods, designs, budgets = config["methods"], config["designs"], config["budgets"]
    lines = [f"# Campaign {name}", "",
             f"QoR = LUT/LUT_resyn2 + lev/lev_resyn2 (lower is better, resyn2 = 2.0); "
             f"if -K {config['k']}, action space {config['space']}, length {config['length']}, "
             f"{config['seeds']} seeds, best proven result within each budget.", "",
             "## Average over designs", "",
             "| method | " + " | ".join(f"{b} evals" for b in budgets) + " |",
             "|---|" + "---|" * len(budgets)]
    for method in methods:
        cols = []
        for budget in budgets:
            means = [mean(data[(method, d, budget)]) for d in designs
                     if (method, d, budget) in data]
            cols.append(f"{mean(means):.4f} ({len(means)}/{len(designs)})" if means else "-")
        lines.append(f"| {method} | " + " | ".join(cols) + " |")
    for budget in budgets:
        lines += ["", f"## Budget {budget}", "", "| design | " + " | ".join(methods) + " |",
                  "|---|" + "---|" * len(methods)]
        for design in designs:
            row = {m: data.get((m, design, budget), []) for m in methods}
            scored = [mean(v) for v in row.values() if v]
            top = min(scored) if scored else None
            cols = [_cell_text(v, bool(v) and mean(v) == top) for v in row.values()]
            lines.append(f"| {design} | " + " | ".join(cols) + " |")
    text = "\n".join(lines) + "\n"
    (CAMPAIGNS_DIR / name / "report.md").write_text(text)
    return text
