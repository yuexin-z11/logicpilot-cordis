"""LogicPilot CLI and local MCP entry points for Cordis Closed Beta."""
from argparse import ArgumentParser
from hashlib import sha256
from pathlib import Path
import json
import os
import re
import sys
import tempfile

from . import benchmark
from .synthesis import (BASELINES, MODULE, TRANSFORMS, EvaluationError, pareto, recipe,
                        run_case, source_bytes, step, tool)

ROOT = Path(__file__).resolve().parent.parent
IDENTITY = json.loads((ROOT / "harness-identity.json").read_text())
SPLITS = ("train", "validation", "heldout")


def load_case(root, spec):
    if (not isinstance(spec, dict) or not {"id", "top", "sources"} <= spec.keys()
            or set(spec) - {"id", "top", "sources", "testbench", "testbench_top", "depth_limit"}):
        raise EvaluationError("Invalid design manifest fields")
    if any(not isinstance(spec[key], str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_-]{0,63}", spec[key])
           for key in ("id", "top")) or not MODULE.fullmatch(spec["top"]):
        raise EvaluationError("Invalid design ID or top module name")
    files = spec["sources"]
    if not isinstance(files, list) or not 1 <= len(files) <= 8:
        raise EvaluationError("Provide between one and eight relative source files")
    if any(not isinstance(file, str) for file in files) or len(set(files)) != len(files):
        raise EvaluationError("Source paths must be distinct text values")
    depth = spec.get("depth_limit")
    if depth is not None and (type(depth) is not int or not 1 <= depth <= 10000):
        raise EvaluationError("Depth limit must be an integer in 1–10000")
    if ("testbench" in spec) != ("testbench_top" in spec):
        raise EvaluationError("Supply both testbench and testbench_top")
    if "testbench_top" in spec and (not isinstance(spec["testbench_top"], str)
                                     or not MODULE.fullmatch(spec["testbench_top"])):
        raise EvaluationError("Invalid testbench top module")
    return {**spec, "root": root, "frozen_sources": tuple(source_bytes(root, file) for file in files)}


def load_suite():
    root = ROOT / "fixtures"
    suite = json.loads((root / "suite.json").read_text())
    if set(suite) != set(SPLITS) or any(not suite[name] for name in SPLITS):
        raise EvaluationError("Expected nonempty train, validation and holdout splits")
    cases = {name: [load_case(root, value) for value in suite[name]] for name in SPLITS}
    flattened = [case for split in cases.values() for case in split]
    if len({case["id"] for case in flattened}) != len(flattened):
        raise EvaluationError("A case ID appears in multiple splits")
    owners = {}
    for name, rows in cases.items():
        for case in rows:
            for data, _ in case["frozen_sources"]:
                fingerprint = sha256(data).hexdigest()
                if fingerprint in owners and owners[fingerprint] != name:
                    raise EvaluationError("Source bytes overlap across splits")
                owners[fingerprint] = name
    return cases


def project_case(project):
    if project is None:
        return load_suite()["train"][0]
    root = Path(project).resolve(strict=True)
    manifest = root / "logicpilot.json"
    if manifest.is_symlink() or not manifest.is_file() or manifest.stat().st_size > 12000:
        raise EvaluationError("Expected an ordinary logicpilot.json inside the selected project")
    return load_case(root, json.loads(manifest.read_text(encoding="utf-8")))


def evaluate(case, flow):
    return run_case(case, flow, case.get("depth_limit"))


def baseline(case):
    runs = [{"baseline": label, **evaluate(case, flow)} for label, flow in BASELINES.items()]
    return {"design": case["id"], "mapper": "ABC if -K 4", "runs": runs, "pareto": pareto(runs)}


def simulate(case):
    if "testbench" not in case:
        raise EvaluationError("This project has no testbench configured")
    with tempfile.TemporaryDirectory(prefix="logicpilot-sim-") as temporary:
        work = Path(temporary)
        data = [*case["frozen_sources"], source_bytes(case["root"], case["testbench"])]
        inputs = []
        for index, (content, suffix) in enumerate(data):
            file = f"input{index}{suffix}"
            (work / file).write_bytes(content)
            inputs.append(file)
        try:
            step([tool("iverilog"), "-g2012", "-s", case["testbench_top"], "-o", "check.vvp", *inputs],
                 work, "iverilog_compile")
            log = step([tool("vvp"), "check.vvp"], work, "vvp_simulation")
        except EvaluationError as exc:
            return {"design": case["id"], "passed": False, "diagnostic": str(exc)}
        passed = any(line.strip() == "LOGICPILOT_TESTBENCH_PASS" for line in log.splitlines())
        diagnostic = "Testbench exit and pass marker verified" if passed else "Missing testbench pass marker"
        return {"design": case["id"], "passed": passed, "diagnostic": diagnostic}


def serve():
    allowed_project = os.environ.get("LOGICPILOT_PROJECT")
    tools = [
        {"name": "harness_list", "description": "Return LogicPilot's APM tracking ID and version",
         "inputSchema": {"type": "object", "maxProperties": 0}},
        {"name": "logicpilot_baselines",
         "description": "Evaluate the three fixed synthesis recipes on the configured local design",
         "inputSchema": {"type": "object", "maxProperties": 0}},
        {"name": "logicpilot_evaluate", "description": "Check one allowlisted synthesis recipe",
         "inputSchema": {"type": "object", "required": ["recipe"], "additionalProperties": False,
                         "properties": {"recipe": {"type": "array", "minItems": 1, "maxItems": 10,
                                                   "items": {"enum": list(TRANSFORMS)}}}}},
        {"name": "logicpilot_simulate", "description": "Run the configured trusted Icarus testbench",
         "inputSchema": {"type": "object", "maxProperties": 0}},
    ]
    remaining = 12
    for line in sys.stdin:
        try:
            request = json.loads(line)
        except ValueError:
            print(json.dumps({"jsonrpc": "2.0", "id": None,
                              "error": {"code": -32700, "message": "Invalid JSON"}}), flush=True)
            continue
        if not isinstance(request, dict) or "id" not in request:
            continue
        response = {"jsonrpc": "2.0", "id": request["id"]}
        try:
            method = request.get("method")
            if method == "initialize":
                supported = ("2025-11-25", "2025-06-18", "2024-11-05")
                preferred = (request.get("params") or {}).get("protocolVersion")
                result = {"protocolVersion": preferred if preferred in supported else supported[0],
                          "capabilities": {"tools": {}},
                          "serverInfo": {"name": IDENTITY["slug"], "version": IDENTITY["version"]}}
            elif method == "tools/list":
                result = {"tools": tools}
            elif method == "ping":
                result = {}
            elif method == "tools/call":
                params = request.get("params") or {}
                name = params.get("name")
                args = params.get("arguments", {})
                cost = 3 if name == "logicpilot_baselines" else 1
                if name == "harness_list" and args == {}:
                    value = {"harnesses": [IDENTITY]}
                elif not isinstance(args, dict) or name not in {"logicpilot_baselines", "logicpilot_evaluate", "logicpilot_simulate"}:
                    raise EvaluationError("Unknown tool or invalid arguments")
                elif cost > remaining:
                    raise EvaluationError("This MCP session has spent its local evaluation budget")
                elif name == "logicpilot_evaluate" and set(args) == {"recipe"}:
                    flow = recipe(args["recipe"])
                    remaining -= cost
                    value = evaluate(project_case(allowed_project), flow)
                elif args == {} and name in {"logicpilot_baselines", "logicpilot_simulate"}:
                    remaining -= cost
                    action = baseline if name == "logicpilot_baselines" else simulate
                    value = action(project_case(allowed_project))
                else:
                    raise EvaluationError("Invalid arguments for this tool")
                result = {"content": [{"type": "text", "text": json.dumps(value)}], "structuredContent": value}
            else:
                response["error"] = {"code": -32601, "message": "Unknown method"}
                print(json.dumps(response), flush=True)
                continue
        except (EvaluationError, OSError, ValueError, AttributeError, TypeError) as exc:
            result = {"isError": True, "content": [{"type": "text", "text": str(exc)}]}
        response["result"] = result
        print(json.dumps(response), flush=True)


def main():
    parser = ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    for action in ("identity", "smoke", "mcp"):
        commands.add_parser(action)
    # bench-eval / bench-reference: frozen AIG evaluator for the BOiLS/FlowTune comparison
    for action in ("bench-eval", "bench-reference"):
        group = commands.add_parser(action)
        group.add_argument("--design", required=True, help="EPFL design, e.g. adder")
        group.add_argument("--k", type=int, default=6, help="LUT size for if -K (default 6)")
        group.add_argument("--no-proof", action="store_true", help="skip the CEC proof")
        if action == "bench-eval":
            group.add_argument("--space", default="all", choices=tuple(benchmark.ACTION_SPACES))
            group.add_argument("recipe", nargs="+", choices=tuple(benchmark.OPERATIONS))
    # bench-run: one reference search on one design, logged to runs/<run_id>.jsonl
    group = commands.add_parser("bench-run")
    group.add_argument("--design", required=True)
    group.add_argument("--method", required=True, choices=(
        "resyn2", "random", "greedy", "flowtune", "boils", "pilot", "pilot-live", "pilot-trace",
        "pilot-trace-mut", "pilot-trace-seeds"))
    group.add_argument("--budget", type=int, required=True)
    group.add_argument("--seed", type=int, default=0)
    group.add_argument("--k", type=int, default=6)
    group.add_argument("--space", default="boils", choices=tuple(benchmark.ACTION_SPACES))
    group.add_argument("--proof", default="best", choices=("best", "front", "all", "none"))
    group.add_argument("--length", type=int, default=20)
    # bench-campaign / bench-report: Track A grid of methods x designs x seeds
    group = commands.add_parser("bench-campaign")
    group.add_argument("--name", required=True)
    group.add_argument("--methods", default="resyn2,random,greedy")
    group.add_argument("--designs", default="fast", help="tier (fast, epfl, all) or a comma list")
    group.add_argument("--budgets", default="25,50,100,200")
    group.add_argument("--seeds", type=int, default=5)
    group.add_argument("--space", default="boils", choices=tuple(benchmark.ACTION_SPACES))
    group.add_argument("--k", type=int, default=6)
    group.add_argument("--length", type=int, default=20)
    group.add_argument("--proof", default="best", choices=("best", "front", "all", "none"))
    group.add_argument("--jobs", type=int, default=4)
    group = commands.add_parser("bench-report")
    group.add_argument("--name", required=True)
    # bench-transfer: Track B, learn on one EPFL family and apply unchanged to the other
    group = commands.add_parser("bench-transfer")
    group.add_argument("--name", required=True)
    group.add_argument("--methods", default="random,greedy,pilot")
    group.add_argument("--folds", default="arith-to-control,control-to-arith")
    group.add_argument("--budgets", default="25,50,100,200")
    group.add_argument("--seeds", type=int, default=3)
    group.add_argument("--k", type=int, default=6)
    group.add_argument("--length", type=int, default=20)
    group.add_argument("--jobs", type=int, default=3)
    group.add_argument("--threads", type=int, default=4)
    for action in ("baseline", "evaluate", "simulate"):
        group = commands.add_parser(action)
        group.add_argument("--project", type=Path, help="Directory containing logicpilot.json")
        if action == "evaluate":
            group.add_argument("recipe", nargs="+", choices=tuple(TRANSFORMS))
    args = parser.parse_args()
    try:
        if args.action == "mcp":
            serve()
            return 0
        if args.action == "identity":
            value = IDENTITY
        elif args.action == "bench-campaign":
            from . import campaign
            value = campaign.run_campaign(
                args.name, args.methods.split(","), campaign.resolve_designs(args.designs),
                [int(b) for b in args.budgets.split(",")], args.seeds, args.space, args.k,
                args.length, args.proof, args.jobs, log=lambda m: print(m, file=sys.stderr))
        elif args.action == "bench-report":
            from . import campaign, transfer
            config = json.loads((campaign.CAMPAIGNS_DIR / args.name / "config.json").read_text())
            module = transfer if config.get("track") == "B" else campaign
            print(module.report(args.name), end="")
            return 0
        elif args.action == "bench-transfer":
            from . import transfer
            value = transfer.run_transfer(
                args.name, args.methods.split(","), args.folds.split(","),
                [int(b) for b in args.budgets.split(",")], args.seeds, args.k, args.length,
                args.jobs, args.threads, log=lambda m: print(m, file=sys.stderr))
        elif args.action == "bench-run":
            from .references import run_method
            value = run_method(args.method, args.design, args.budget, args.seed, args.k,
                               args.space, args.proof, args.length)
        elif args.action in ("bench-eval", "bench-reference"):
            reference = benchmark.evaluate(args.design, benchmark.RESYN2, args.k,
                                           proof=not args.no_proof)
            if args.action == "bench-reference":
                value = reference
            else:
                value = benchmark.evaluate(args.design, args.recipe, args.k, args.space,
                                           proof=not args.no_proof)
                value["qor"] = round(benchmark.qor(value, reference), 6)
                value["resyn2"] = {key: reference[key] for key in ("lut_count", "lut_depth")}
        elif args.action == "smoke":
            suite = load_suite()
            value = {"identity": IDENTITY, "designs_by_split": {k: len(v) for k, v in suite.items()}}
        else:
            case = project_case(args.project)
            if args.action == "evaluate":
                value = evaluate(case, args.recipe)
            else:
                value = (baseline if args.action == "baseline" else simulate)(case)
        print(json.dumps(value, indent=2))
        return 1 if value.get("passed") is False else 0
    except (EvaluationError, OSError, ValueError) as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
