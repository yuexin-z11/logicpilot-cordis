# frozen AIG evaluator that matches the BOiLS and FlowTune benchmark setup
from hashlib import sha256
from pathlib import Path
import os
import re
import shutil
import subprocess
import tempfile
import time

from .synthesis import EvaluationError, tool

ROOT = Path(__file__).resolve().parent.parent
BENCH_DIR = ROOT / "benchmarks" / "epfl"
MANIFEST = ROOT / "benchmarks" / "epfl.sha256"

# id -> ABC command; ids stay shell-safe and match the starter's naming
OPERATIONS = {
    "rewrite": "rewrite",
    "rewrite-zero": "rewrite -z",
    "refactor": "refactor",
    "refactor-zero": "refactor -z",
    "resub": "resub",
    "resub-zero": "resub -z",
    "balance": "balance",
    "fraig": "fraig",
    # gia-only passes go through &get/&put, as in BOiLS action_space.py
    "sopb": "&get -n; &sopb; &put",
    "blut": "&get -n; &blut; &put",
    "dsdb": "&get -n; &dsdb; &put",
    # FlowTune default operations not in the BOiLS set
    "resub-k8": "resub -K 8",
    "dc2": "dc2",
}
ACTION_SPACES = {
    # BOiLS EXTENDED_ACTION_SPACE (11 ops)
    "boils": ("rewrite", "rewrite-zero", "refactor", "refactor-zero", "resub", "resub-zero",
              "balance", "fraig", "sopb", "blut", "dsdb"),
    # FlowTune ftune default op list (6 ops)
    "flowtune": ("rewrite", "rewrite-zero", "refactor", "refactor-zero", "resub-k8", "dc2"),
    "all": tuple(OPERATIONS),
}
# resyn2 is the reference flow both papers normalise against
RESYN2 = ("balance", "rewrite", "refactor", "balance", "rewrite", "rewrite-zero", "balance",
          "refactor-zero", "rewrite-zero", "balance")
MAX_RECIPE = 64
STATS = re.compile(r"nd\s*=\s*(\d+).*?lev\s*=\s*(\d+)")
ANSI = re.compile(r"\x1b\[[0-9;]*m")
# proof status: pass = proven equivalent, fail = counterexample, undecided = limit hit
CEC_PASS = re.compile(r"(?im)^\s*Networks are equivalent")
CEC_FAIL = re.compile(r"(?i)networks are not equivalent")


def manifest():
    # reads the pinned checksums as {"arithmetic/adder.aig": sha256}
    rows = {}
    for line in MANIFEST.read_text().splitlines():
        if line.strip() and not line.startswith("#"):
            digest, name = line.split()
            rows[name] = digest
    return rows


def design_path(name):
    # resolves `name` (adder or arithmetic/adder) to a checksum-verified AIG
    pinned = manifest()
    matches = [rel for rel in pinned if rel == name or Path(rel).stem == name]
    if len(matches) != 1:
        raise EvaluationError(f"Unknown benchmark design: {name}")
    rel = matches[0]
    path = BENCH_DIR / rel
    if not path.is_file():
        raise EvaluationError(f"{rel} is missing; run scripts/fetch-epfl.sh")
    data = path.read_bytes()
    if sha256(data).hexdigest() != pinned[rel]:
        raise EvaluationError(f"{rel} does not match its pinned checksum")
    return Path(rel).stem, path, pinned[rel]


def designs():
    # lists every pinned design as `(id, relative path)`
    return [(Path(rel).stem, rel) for rel in manifest()]


def recipe(value, space="all"):
    # validates a recipe as 1..MAX_RECIPE ids from action space `space`
    allowed = ACTION_SPACES.get(space)
    if allowed is None:
        raise EvaluationError(f"Unknown action space: {space}")
    if (not isinstance(value, (list, tuple)) or not 1 <= len(value) <= MAX_RECIPE
            or any(not isinstance(op, str) or op not in allowed for op in value)):
        raise EvaluationError(f"Use 1-{MAX_RECIPE} operation IDs from the {space} action space")
    return tuple(value)


def run(args, cwd, timeout):
    # runs an EDA tool without credentials in its env; returns (output, timed_out)
    allowed = {"PATH", "SYSTEMROOT", "WINDIR", "PATHEXT", "TMPDIR", "TEMP", "TMP"}
    env = {key: value for key, value in os.environ.items() if key.upper() in allowed}
    env.update({"HOME": str(cwd), "LC_ALL": "C"})
    try:
        result = subprocess.run(args, cwd=cwd, env=env, timeout=timeout, capture_output=True,
                                check=False)
    except subprocess.TimeoutExpired:
        return "", True
    output = ANSI.sub("", (result.stdout + result.stderr).decode(errors="replace"))
    if result.returncode:
        concise = " ".join(output.splitlines()[-6:])[:900]
        raise EvaluationError(f"{args[0]} failed (exit {result.returncode}): {concise}")
    return output, False


def parse_stats(output):
    # reads LUT count (nd) and depth (lev) from the last print_stats line
    found = STATS.findall(output)
    if not found:
        raise EvaluationError("ABC printed no mapped statistics")
    lut, lev = found[-1]
    return int(lut), int(lev)


def cec_status(output):
    # classifies ABC cec output; anything not proven either way counts as undecided
    if CEC_FAIL.search(output):
        return "fail"
    return "pass" if CEC_PASS.search(output) else "undecided"


def prove(abc, spec, mapped, work, timeout):
    # checks `mapped` against `spec` with ABC cec; returns pass, fail or undecided
    output, timed_out = run([abc, "-c", f"cec -T {timeout} {spec} {mapped}"], work, timeout + 30)
    return "undecided" if timed_out else cec_status(output)


def evaluate(name, flow, k=6, space="all", proof=True, eval_timeout=900, proof_timeout=600):
    # maps design `name` after recipe `flow` with `if -K k`, then proves the result
    operations = recipe(flow, space)
    if type(k) is not int or not 2 <= k <= 16:
        raise EvaluationError("LUT size must be an integer in 2-16")
    design, source, digest = design_path(name)
    abc = tool("yosys-abc", "berkeley-abc", "abc")
    with tempfile.TemporaryDirectory(prefix="logicpilot-bench-") as temporary:
        work = Path(temporary)
        shutil.copyfile(source, work / "spec.aig")
        script = "; ".join(["read spec.aig", "strash", *(OPERATIONS[op] for op in operations),
                            f"if -K {k}", "print_stats", "write_blif mapped.blif"])
        start = time.monotonic()
        output, timed_out = run([abc, "-c", script], work, eval_timeout)
        if timed_out:
            raise EvaluationError(f"{design}: evaluation exceeded {eval_timeout} s")
        eval_seconds = time.monotonic() - start
        lut, lev = parse_stats(output)
        mapped = work / "mapped.blif"
        if not mapped.is_file():
            raise EvaluationError("ABC did not write the mapped netlist")
        row = {"design": design, "recipe": list(operations), "lut_k": k, "lut_count": lut,
               "lut_depth": lev, "input_sha256": digest,
               "mapped_sha256": sha256(mapped.read_bytes()).hexdigest(),
               "eval_seconds": round(eval_seconds, 3), "proof": "skipped"}
        if proof:
            start = time.monotonic()
            row["proof"] = prove(abc, "spec.aig", "mapped.blif", work, proof_timeout)
            row["proof_seconds"] = round(time.monotonic() - start, 3)
        return row


def qor(row, reference):
    # BOiLS QoR: LUT and depth each normalised by resyn2 (lower is better, resyn2 = 2.0)
    return row["lut_count"] / reference["lut_count"] + row["lut_depth"] / reference["lut_depth"]
