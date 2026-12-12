"""Use GEPA to search closed synthesis recipes, then test against a sealed holdout."""
from argparse import ArgumentParser
from datetime import datetime, timezone
from hashlib import sha256
from importlib.metadata import version
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
import json
import os
import sys

from gepa import optimize
from gepa.core.adapter import EvaluationBatch

from .cli import IDENTITY, load_suite
from .synthesis import BASELINES, TRANSFORMS, EvaluationError, recipe, run_case

SEED = {"recipe": json.dumps(BASELINES["short"], separators=(",", ":"))}
OFFLINE_MUTATIONS = (BASELINES["refactor"], BASELINES["choices"], ["dch"], ["rewrite", "dc2"],
                     ["balance", "resub", "rewrite-zero"])


def as_candidate(flow):
    return {"recipe": json.dumps(recipe(flow), separators=(",", ":"))}


def decode_candidate(candidate):
    if set(candidate) != {"recipe"} or not isinstance(candidate["recipe"], str):
        raise EvaluationError("Only the synthesis recipe may evolve")
    if len(candidate["recipe"]) > 200:
        raise EvaluationError("Recipe text exceeds 200 characters")
    return recipe(json.loads(candidate["recipe"]))


class Adapter:
    propose_new_texts = None

    def __init__(self, limit):
        self.count = 0
        self.limit = limit
        self.cache = {}

    def evaluate(self, batch, candidate, capture_traces=False):
        flow = decode_candidate(candidate)
        rows = []
        for case in batch:
            self.count += 1
            if self.count > self.limit:
                raise EvaluationError("Hard evaluation limit reached")
            key = (case["id"], flow)
            if key not in self.cache:
                try:
                    self.cache[key] = run_case(case, list(flow), case.get("depth_limit"))
                except EvaluationError:
                    # Failed proofs and tools always score zero. Do not send raw logs to a provider.
                    self.cache[key] = {"design": case["id"], "recipe": list(flow), "feasible": False,
                                       "error": "Evaluator or equivalence check failed"}
            rows.append(self.cache[key])
        scores = [1 / (1 + r["lut_count"] + 2 * r["lut_depth"]) if r["feasible"] else 0
                  for r in rows]
        return EvaluationBatch(outputs=rows, scores=scores,
                               trajectories=rows if capture_traces else None)

    def make_reflective_dataset(self, candidate, evaluation, components_to_update):
        return {"recipe": [
            {"Inputs": {"design": row["design"], "recipe": row["recipe"]},
             "Generated Outputs": {key: row.get(key) for key in ("lut_count", "lut_depth", "feasible",
                                                                "abc_cec", "yosys_sat")},
             "Feedback": "Passed the independent checks" if row["feasible"] else "Infeasible or proof failed"}
            for row in evaluation.outputs
        ]}


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *_args, **_kwargs):
        return None


def proposer(mode, limit):
    attempted = 0
    seen = {decode_candidate(SEED)}
    if mode == "live":
        endpoint = os.environ["CORDIS_BASE_API_URL"].rstrip("/")
        model = os.environ["CORDIS_BASE_MODEL"]
        key = os.environ["CORDIS_BASE_API_KEY"]
        location = urlsplit(endpoint)
        if (location.scheme != "https" or not location.hostname or location.username or
                location.password or location.query or location.fragment or not model or not key):
            raise EvaluationError("Use a configured HTTPS OpenAI-compatible base URL, model and key")
        if not endpoint.endswith("/chat/completions"):
            endpoint += "/chat/completions"
        opener = build_opener(NoRedirect())

    def propose(parent, traces, components):
        nonlocal attempted
        if components != ["recipe"] or attempted >= limit:
            return parent.copy()
        attempted += 1
        if mode == "offline":
            next_flow = OFFLINE_MUTATIONS[attempted - 1]
        else:
            payload = {
                "model": model, "temperature": 0, "max_tokens": 240,
                "messages": [{"role": "system", "content":
                    "Return only JSON with a recipe array. Use 1–10 operation IDs from the given "
                    "allowlist. Choose a different recipe from those already tried. Reduce LUT count "
                    "and depth based on measurements. Every proposal must pass independent proofs."},
                    {"role": "user", "content": json.dumps({"current": json.loads(parent["recipe"]),
                        "allowlist": list(TRANSFORMS), "seen": sorted(seen),
                        "measurements": traces["recipe"]})}],
            }
            req = Request(endpoint, data=json.dumps(payload).encode(), headers={
                "Authorization": f"Bearer {key}", "Content-Type": "application/json",
            })
            try:
                with opener.open(req, timeout=35) as response:
                    data = json.loads(response.read(65536))
                parsed = json.loads(data["choices"][0]["message"]["content"])
                if not isinstance(parsed, dict) or set(parsed) != {"recipe"}:
                    raise EvaluationError("Unexpected model result")
                next_flow = recipe(parsed["recipe"])
            except (OSError, ValueError, TypeError, KeyError, IndexError):
                return parent.copy()
        canonical = decode_candidate(as_candidate(next_flow))
        if canonical in seen:
            return parent.copy()
        seen.add(canonical)
        return as_candidate(next_flow)

    return propose, lambda: attempted


def holdout_gate(parent, candidate):
    if len(parent) != len(candidate) or not parent:
        return False
    strict = False
    for old, new in zip(parent, candidate, strict=True):
        if any(old.get(field) != new.get(field) for field in ("design", "input_sha256")):
            return False
        if not old.get("feasible") or not new.get("feasible"):
            return False
        if any(row.get("abc_cec") != "pass" or row.get("yosys_sat") != "pass" for row in (old, new)):
            return False
        for metric in ("lut_count", "lut_depth"):
            if new[metric] > old[metric]:
                return False
            strict |= new[metric] < old[metric]
    return strict


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("offline", "live"), default="offline")
    parser.add_argument("--out", type=Path, default=Path("gepa-result"))
    parser.add_argument("--budget", type=int, choices=range(12, 65), default=28, metavar="12..64")
    parser.add_argument("--reflections", type=int, choices=range(1, 6), default=5)
    args = parser.parse_args()
    try:
        if args.out.exists():
            raise EvaluationError("Choose a new output directory")
        suite = load_suite()
        train, validation, heldout = (suite[k] for k in ("train", "validation", "heldout"))
        reserved = 2 * len(heldout)
        search = Adapter(args.budget - reserved)
        reflect, reflected = proposer(args.mode, args.reflections)
        result = optimize(
            seed_candidate=SEED, trainset=train, valset=validation, adapter=search,
            custom_candidate_proposer=reflect, max_metric_calls=search.limit - len(validation),
            reflection_minibatch_size=2, seed=21, display_progress_bar=False,
            track_best_outputs=False, skip_perfect_score=True,
        )
        winner = result.best_candidate
        judge = Adapter(reserved)
        parent_rows = judge.evaluate(heldout, SEED).outputs
        candidate_rows = judge.evaluate(heldout, winner).outputs
        passed = winner != SEED and holdout_gate(parent_rows, candidate_rows)
        report = {"identity": IDENTITY, "gepa_version": version("gepa"), "mode": args.mode,
                  "created_at_utc": datetime.now(timezone.utc).isoformat(),
                  "requested_evaluation_budget": args.budget,
                  "search_evaluations": search.count,
                  "unique_search_tool_evaluations": len(search.cache),
                  "holdout_evaluations": judge.count,
                  "unique_holdout_tool_evaluations": len(judge.cache),
                  "proposal_attempts": reflected(),
                  "provider_calls_max": reflected() if args.mode == "live" else 0,
                  "case_ids": {key: [case["id"] for case in rows] for key, rows in suite.items()},
                  "candidate_count": len(result.candidates),
                  "validation_scores": result.val_aggregate_scores,
                  "holdout_parent": parent_rows, "holdout_candidate": candidate_rows,
                  "eligible_for_review": passed, "activated": False}
        args.out.mkdir(parents=True, exist_ok=False)
        (args.out / "report.json").write_text(json.dumps(report, indent=2) + "\n")
        if passed:
            evidence = (args.out / "report.json").read_bytes()
            proposal = {"schema": "cogentive.logicpilot-gepa.proposal.v1",
                        "tracking_id": IDENTITY["tracking_id"], "base_version": IDENTITY["version"],
                        "component": "recipe", "recipe": list(decode_candidate(winner)),
                        "report_sha256": sha256(evidence).hexdigest(),
                        "gate": "dual-proof-feasible-strict-improvement-no-heldout-regression"}
            (args.out / "proposal.json").write_text(json.dumps(proposal, indent=2) + "\n")
        print(json.dumps({k: v for k, v in report.items() if not k.startswith("holdout_")}, indent=2))
        return 0
    except (EvaluationError, KeyError, OSError) as exc:
        print(f"LogicPilot: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
