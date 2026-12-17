# Track B transfer: learn one recipe on one EPFL family, apply it unchanged to the other family
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from statistics import mean, stdev
import json
import time

from . import benchmark
from .campaign import CAMPAIGNS_DIR, load, merge_config
from .references import METHODS, run_method
from .synthesis import EvaluationError

ARITHMETIC = ("adder", "bar", "div", "log2", "max", "multiplier", "sin", "sqrt", "square")
CONTROL = ("arbiter", "cavlc", "ctrl", "dec", "i2c", "int2float", "mem_ctrl", "priority",
           "router", "voter")
# fold -> (train designs, test designs); training uses the fast designs of one family, and
# testing uses the whole other family (hyp is left out: its proof alone takes ~5 min)
FOLDS = {
    "arith-to-control": (("adder", "bar", "max", "sin"), CONTROL),
    "control-to-arith": (("arbiter", "cavlc", "ctrl", "dec", "i2c", "int2float", "priority",
                          "router"), ARITHMETIC),
}
DEFAULT_BUDGETS = (25, 50, 100, 200)
# a test design whose recipe fails or is not proven falls back to resyn2 (QoR 2.0)
FALLBACK = 2.0


def group_evaluator(designs, threads=4, evaluate=None):
    # returns an evaluator that maps one recipe on every design in `designs` and reports
    # mean LUT and depth ratios to resyn2, so the Run's QoR is the mean per-design QoR
    evaluate = evaluate or benchmark.evaluate
    references = {}

    def reference(design, k):
        if (design, k) not in references:
            references[(design, k)] = evaluate(design, list(benchmark.RESYN2), k, "all",
                                               proof=False)
        return references[(design, k)]

    def group(_name, flow, k, space, proof):
        def one(design):
            ref = reference(design, k)
            row = evaluate(design, flow, k, space, proof=proof)
            return row, ref
        with ThreadPoolExecutor(max_workers=min(threads, len(designs))) as pool:
            pairs = list(pool.map(one, designs))
        statuses = {row["proof"] for row, _ in pairs}
        status = (statuses.pop() if len(statuses) == 1
                  else "fail" if "fail" in statuses else "undecided")
        return {"design": "+".join(designs), "recipe": list(flow), "lut_k": k,
                "lut_count": mean(row["lut_count"] / ref["lut_count"] for row, ref in pairs),
                "lut_depth": mean(row["lut_depth"] / ref["lut_depth"] for row, ref in pairs),
                "per_design": {row["design"]: [row["lut_count"], row["lut_depth"]]
                               for row, _ in pairs},
                "proof": status}
    group.frozen = evaluate is benchmark.evaluate
    return group


def apply_recipe(flow, designs, k=6, threads=4, evaluate=None):
    # maps `flow` on each test design with a proof; returns {design: row with qor}
    evaluate = evaluate or benchmark.evaluate

    def one(design):
        ref = evaluate(design, list(benchmark.RESYN2), k, "all", proof=False)
        try:
            row = evaluate(design, flow, k, "boils", proof=True)
        except EvaluationError as exc:
            return design, {"error": str(exc)[:200], "proof": "error", "qor": FALLBACK}
        proven = row["proof"] == "pass"
        value = benchmark.qor(row, ref) if proven else FALLBACK
        return design, {"lut_count": row["lut_count"], "lut_depth": row["lut_depth"],
                        "proof": row["proof"], "qor": round(value, 6)}
    with ThreadPoolExecutor(max_workers=min(threads, len(designs))) as pool:
        return dict(pool.map(one, designs))


def _run_cell(cell, config, ledger_dir, evaluate=None):
    # trains `method` on the fold's training family, then transfers each checkpoint pick
    method, fold, seed = cell
    train, test = FOLDS[fold]
    start = time.monotonic()
    group = group_evaluator(train, config["threads"], evaluate)
    summary = run_method(method, fold, max(config["budgets"]), seed, config["k"], "boils",
                         "none", config["length"], ledger_dir, evaluate=group,
                         checkpoints=config["budgets"])
    tested = {}
    summary["transfer"] = {}
    for budget, pick in summary["checkpoints"].items():
        if pick is None:
            continue
        flow = tuple(pick["recipe"])
        if flow not in tested:
            tested[flow] = apply_recipe(list(flow), test, config["k"], config["threads"],
                                        evaluate)
        rows = tested[flow]
        summary["transfer"][budget] = {
            "train_qor": pick["qor"], "test_qor": round(mean(r["qor"] for r in rows.values()), 6),
            "unproven": sorted(d for d, r in rows.items() if r["proof"] != "pass"),
            "designs": rows}
    summary["fold"] = fold
    summary["wall_seconds"] = round(time.monotonic() - start, 1)
    return summary


def run_transfer(name, methods, folds=tuple(FOLDS), budgets=DEFAULT_BUDGETS, seeds=3, k=6,
                 length=20, jobs=3, threads=4, log=print):
    # runs every missing (method, fold, seed) cell of transfer campaign `name`
    unknown = [m for m in methods if m not in METHODS or m in ("flowtune", "resyn2")]
    if unknown or any(f not in FOLDS for f in folds):
        raise EvaluationError(f"Track B needs search methods and known folds: {unknown}")
    config = {"track": "B", "methods": list(methods), "folds": list(folds),
              "budgets": sorted(set(budgets)), "seeds": seeds, "k": k, "length": length,
              "threads": threads}
    directory = CAMPAIGNS_DIR / name
    directory.mkdir(parents=True, exist_ok=True)
    frozen = directory / "config.json"
    if frozen.exists():
        config = merge_config(json.loads(frozen.read_text()), config, name)
    frozen.write_text(json.dumps(config, indent=2) + "\n")
    done = {(r["method"], r["fold"], r["seed"]) for r in load(name)}
    todo = [(m, f, s) for m in methods for f in config["folds"] for s in range(seeds)
            if (m, f, s) not in done]
    log(f"{name}: {len(done)} done, {len(todo)} to run, {jobs} jobs x {threads} threads")
    failures = 0
    with ProcessPoolExecutor(max_workers=jobs) as pool:
        futures = {pool.submit(_run_cell, cell, config, directory / "ledgers"): cell
                   for cell in todo}
        for count, future in enumerate(as_completed(futures), 1):
            cell = futures[future]
            try:
                summary = future.result()
            except Exception as exc:
                failures += 1
                with (directory / "errors.jsonl").open("a") as stream:
                    stream.write(json.dumps({"cell": cell, "error": str(exc)[:500],
                                             "time": datetime.now(timezone.utc).isoformat()})
                                 + "\n")
                log(f"[{count}/{len(todo)}] {cell} ERROR {exc}")
                continue
            with (directory / "summaries.jsonl").open("a") as stream:
                stream.write(json.dumps(summary, separators=(",", ":")) + "\n")
            last = summary["transfer"].get(str(max(config["budgets"])), {})
            log(f"[{count}/{len(todo)}] {cell} train={last.get('train_qor')} "
                f"test={last.get('test_qor')} {summary['wall_seconds']} s")
    return {"campaign": name, "ran": len(todo) - failures, "failed": failures}


def _stat(values):
    if not values:
        return "-"
    return f"{mean(values):.4f}" + (f" ± {stdev(values):.4f}" if len(values) > 1 else "")


def report(name):
    # renders transfer campaign `name`: test QoR (and train QoR) per fold and budget
    config = json.loads((CAMPAIGNS_DIR / name / "config.json").read_text())
    rows = load(name)
    budgets = config["budgets"]
    lines = [f"# Track B campaign {name}", "",
             "One recipe is learned on the training family (mean QoR over its designs), then "
             "applied unchanged to every design of the other family with a proof; unproven "
             f"designs count as resyn2 ({FALLBACK}). resyn2 = 2.0, lower is better; "
             f"{config['seeds']} seeds, if -K {config['k']}.", ""]
    for fold in config["folds"]:
        train, test = FOLDS[fold]
        lines += [f"## {fold}", "", f"train: {', '.join(train)}; test: {', '.join(test)}", "",
                  "| method | " + " | ".join(f"test @{b}" for b in budgets)
                  + f" | train @{budgets[-1]} | unproven |",
                  "|---|" + "---|" * (len(budgets) + 2)]
        for method in config["methods"]:
            cells = [r for r in rows if r["method"] == method and r["fold"] == fold]
            cols = [_stat([c["transfer"][str(b)]["test_qor"] for c in cells
                           if str(b) in c["transfer"]]) for b in budgets]
            top = [c["transfer"][str(budgets[-1])] for c in cells
                   if str(budgets[-1]) in c["transfer"]]
            cols.append(_stat([t["train_qor"] for t in top]))
            cols.append(str(sum(len(t["unproven"]) for t in top)))
            lines.append(f"| {method} ({len(cells)}) | " + " | ".join(cols) + " |")
        lines.append("")
    text = "\n".join(lines)
    (CAMPAIGNS_DIR / name / "report.md").write_text(text)
    return text
