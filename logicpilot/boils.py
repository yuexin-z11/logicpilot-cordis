# BOiLS adapter: the original BOiLS optimizer suggests every recipe, our Run scores it
from pathlib import Path
import json
import os
import subprocess
import tempfile
import time

from . import benchmark
from .ledger import BudgetExhausted
from .synthesis import EvaluationError

TP = benchmark.ROOT / "third_party"
BOILS_ROOT = Path(os.environ.get("LOGICPILOT_BOILS_ROOT", TP / "HEBO" / "BOiLS"))
BOILS_PYTHON = Path(os.environ.get("LOGICPILOT_BOILS_PYTHON", TP / "boils-venv" / "bin" / "python"))
WORKER = Path(__file__).with_name("boils_worker.py")
# score sent back for a recipe the evaluator could not score (resyn2 = 2.0, so clearly bad)
PENALTY = 4.0
# CUDA device for the BOiLS GP (-1 = CPU); a GPU needs a CUDA build of torch in the venv
DEVICE = int(os.environ.get("LOGICPILOT_BOILS_DEVICE", "-1"))


def kernel_patched():
    # true when scripts/boils-kernel.patch is applied to the BOiLS checkout
    kernel = BOILS_ROOT / "resources" / "casmopolitan" / "bo" / "seq_kernel_fast.py"
    return kernel.is_file() and "X1_full = X1[indicies[:, 0]]" in kernel.read_text()


def available():
    # true when the BOiLS checkout and its pinned venv are both present
    return BOILS_PYTHON.is_file() and (BOILS_ROOT / "resources" / "casmopolitan").is_dir()


def boils(run, length=20):
    # BOiLS method: one suggestion per budget unit, as MultiBoilsExp.run does
    if not available():
        raise EvaluationError("BOiLS not set up; run scripts/fetch-boils.sh and "
                              "scripts/setup-boils-env.sh")
    ops = benchmark.ACTION_SPACES["boils"]
    env = {"PATH": os.environ.get("PATH", ""), "HOME": str(Path.home()), "LC_ALL": "C",
           "OMP_NUM_THREADS": "1", "MKL_NUM_THREADS": "1"}
    # the CUDA driver lookup needs these when they are set (for example under WSL)
    for name in ("LD_LIBRARY_PATH", "CUDA_VISIBLE_DEVICES"):
        if name in os.environ:
            env[name] = os.environ[name]
    start = time.monotonic()
    suggestions = 0
    with tempfile.TemporaryFile() as errors:
        proc = subprocess.Popen(
            [str(BOILS_PYTHON), "-I", str(WORKER), str(BOILS_ROOT), str(run.seed),
             str(run.budget), str(length), str(len(ops)), str(DEVICE)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=errors, text=True, env=env)
        try:
            while True:
                line = proc.stdout.readline()
                if not line:
                    errors.seek(0)
                    tail = errors.read().decode(errors="replace")[-800:]
                    raise EvaluationError(f"BOiLS worker stopped early: {tail}")
                message = json.loads(line)
                if message.get("done"):
                    break
                suggestions += 1
                try:
                    row = run.evaluate([ops[i] for i in message["x"]])
                except BudgetExhausted:
                    proc.stdin.write('{"stop": true}\n')
                    proc.stdin.flush()
                    break
                score = row["qor"] if row.get("qor") is not None else PENALTY
                proc.stdin.write(json.dumps({"y": score}) + "\n")
                proc.stdin.flush()
        finally:
            if proc.poll() is None:
                proc.kill()
            proc.wait()
    run.note({"kind": "external", "tool": "boils", "suggestions": suggestions,
              "kernel_patch": kernel_patched(), "random_seeded": True,
              "device": f"cuda:{DEVICE}" if DEVICE >= 0 else "cpu",
              "venv": BOILS_PYTHON.parent.parent.name,
              "boils_seconds": round(time.monotonic() - start, 1)})
