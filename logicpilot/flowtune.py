# FlowTune adapter: runs the real ftune under a hard evaluation budget, then replays its flows
from pathlib import Path
import os
import random
import shutil
import signal
import subprocess
import tempfile
import time

from . import benchmark
from .synthesis import EvaluationError

FTUNE_ABC = Path(os.environ.get("LOGICPILOT_FLOWTUNE_ABC",
                                benchmark.ROOT / "third_party" / "FlowTune" / "src" / "build" / "abc"))
# FlowTune's default_options() in abcBayestune.cpp, in its order
DEFAULT_OPS = ("rewrite", "rewrite -z", "refactor", "refactor -z", "resub -K 8", "dc2")
# one-word aliases so a reordered op list can go through ftune -C (which splits on commas)
ALIASES = {"rw": "rewrite", "rwz": "rewrite -z", "rf": "refactor", "rfz": "refactor -z",
           "rsk8": "resub -K 8", "dc2": "dc2"}
TO_ID = {"rewrite": "rewrite", "rewrite -z": "rewrite-zero", "refactor": "refactor",
         "refactor -z": "refactor-zero", "resub -K 8": "resub-k8", "dc2": "dc2"}
# logs one ftune evaluation, then runs the real FlowTune abc
SHIM = """#!/bin/sh
# logs one ftune evaluation, then runs the real FlowTune abc
printf '%s\\n' "$2" >> "$LOGICPILOT_FTUNE_LOG"
exec "$LOGICPILOT_FTUNE_ABC" "$@"
"""


def parse_flow(script):
    # turns one logged `abc -c` script into recipe ids (ops between the two strash calls)
    parts = [part.strip() for part in script.split(";") if part.strip()]
    if not parts or not parts[0].startswith("read "):
        raise EvaluationError(f"Unexpected ftune flow: {script[:120]}")
    # later bandit rounds add "read dontCare" (an unused library slot); drop every read
    parts = [part for part in parts if not part.startswith("read ")]
    if len(parts) < 2 or parts[0] != "strash" or "strash" not in parts[1:]:
        raise EvaluationError(f"Unexpected ftune flow: {script[:120]}")
    ops = []
    for op in parts[1:parts.index("strash", 1)]:
        name = ALIASES.get(op, op)
        if name not in TO_ID:
            raise EvaluationError(f"Unknown ftune operation: {op}")
        ops.append(TO_ID[name])
    return ops


def op_order(seed):
    # seed 0 keeps FlowTune's default order; other seeds shuffle it (ftune has no seed option)
    if seed == 0:
        return None
    names = list(ALIASES)
    random.Random(seed).shuffle(names)
    return names


def collect(design, budget, seed=0, repeats=3, target=4, timeout=6 * 3600):
    # runs ftune on `design` and returns its first `budget` evaluated flows as recipe ids
    if not FTUNE_ABC.is_file():
        raise EvaluationError(f"FlowTune ABC not found at {FTUNE_ABC}; run scripts/build-flowtune.sh")
    _, source, _ = benchmark.design_path(design)
    with tempfile.TemporaryDirectory(prefix="logicpilot-ftune-") as temporary:
        work = Path(temporary)
        (work / "bin").mkdir()
        shim = work / "bin" / "abc"
        shim.write_text(SHIM)
        shim.chmod(0o755)
        shutil.copyfile(source, work / "spec.aig")
        log = work / "calls.log"
        log.touch()
        # every iteration spends at least one evaluation, so budget iterations always suffice
        command = f"ftune -d spec.aig -r {repeats} -t {target} -p 1 -i {budget} -s 5"
        order = op_order(seed)
        if order:
            (work / "abc.rc").write_text("".join(
                f'alias {alias} "{ALIASES[alias]}"\n' for alias in ALIASES if alias != "dc2"))
            command += " -C " + ",".join(order)
        env = {"PATH": f"{work / 'bin'}:{os.environ.get('PATH', '')}", "HOME": str(work),
               "LC_ALL": "C", "OMP_NUM_THREADS": "1", "LOGICPILOT_FTUNE_LOG": str(log),
               "LOGICPILOT_FTUNE_ABC": str(FTUNE_ABC)}
        start = time.monotonic()
        with (work / "ftune.out").open("wb") as out:
            proc = subprocess.Popen([str(FTUNE_ABC), "-c", command], cwd=work, env=env,
                                    stdout=out, stderr=subprocess.STDOUT,
                                    start_new_session=True)
            # stop ftune once it has started more than `budget` evaluations
            while proc.poll() is None:
                with log.open() as stream:
                    count = sum(1 for _ in stream)
                if count > budget or time.monotonic() - start > timeout:
                    os.killpg(proc.pid, signal.SIGKILL)
                    proc.wait()
                    break
                time.sleep(0.2)
        lines = [line for line in log.read_text().splitlines() if line.strip()]
        if not lines:
            tail = (work / "ftune.out").read_text(errors="replace")[-500:]
            raise EvaluationError(f"ftune evaluated nothing: {tail}")
        flows = [parse_flow(line) for line in lines[:budget]]
        return flows, round(time.monotonic() - start, 1)


def flowtune(run, length=20):
    # FlowTune method: each op appears `length / 6` times, as ftune -r requires
    repeats = max(1, round(length / len(DEFAULT_OPS)))
    flows, seconds = collect(run.design, run.budget, run.seed, repeats)
    run.note({"kind": "external", "tool": "ftune", "flows": len(flows), "repeats": repeats,
              "op_order": op_order(run.seed), "ftune_seconds": seconds})
    for flow in flows:
        run.evaluate(flow)
