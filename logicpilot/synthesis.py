"""Bounded four-input LUT synthesis, checked by ABC CEC and Yosys SAT."""
from collections import defaultdict, deque
from hashlib import sha256
from pathlib import Path
import os
import re
import shutil
import subprocess
import tempfile

PASSED_CEC = re.compile(r"(?im)^\s*Networks are equivalent(?:[ .!]|$)")
PASSED_SAT = re.compile(r"(?im)^.*SAT proof finished.*SUCCESS!")
MODULE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
TRANSFORMS = {
    "balance": "balance",
    "rewrite": "rewrite",
    "rewrite-zero": "rewrite -z",
    "refactor": "refactor",
    "refactor-zero": "refactor -z",
    "resub": "resub",
    "dc2": "dc2",
    "dch": "dch",
}
BASELINES = {
    "short": ["balance", "rewrite"],
    "refactor": ["balance", "refactor", "rewrite-zero", "balance"],
    "choices": ["dc2", "dch"],
}
MAX_SOURCE_BYTES = 256 * 1024
MAX_NETLIST_BYTES = 4 * 1024 * 1024
HOST_FILE_OPERATIONS = re.compile(
    r"`\s*(?:include|pragma)\b|\$\s*(?:system|fopen|fclose|fread|fwrite|fdisplay|"
    r"fmonitor|fscanf|fseek|fgetc|ungetc|fflush|fgets|ftell|rewind|readmem[bh]|writemem[bh]|"
    r"dumpfile|test\$plusargs|value\$plusargs)\b|\bDPI(?:-C)?\b|\(\*[^*]*"
    r"\b(?:blackbox|whitebox|lib_whitebox|techmap_celltype|techmap_wrap|techmap_replace)\b",
    re.IGNORECASE,
)


class EvaluationError(ValueError):
    """Expected invalid input or failed tool/proof."""


def recipe(value):
    if (
        not isinstance(value, list)
        or not 1 <= len(value) <= 10
        or any(not isinstance(step, str) or step not in TRANSFORMS for step in value)
    ):
        raise EvaluationError("Use 1–10 operation IDs from the recipe allowlist")
    return tuple(value)


def source_bytes(root, relative):
    root = root.resolve(strict=True)
    if not isinstance(relative, str) or not relative or "\\" in relative:
        raise EvaluationError("Provide a relative Verilog path inside the selected project")
    candidate = root / relative
    path = candidate.resolve(strict=True)
    if (Path(relative).is_absolute() or not path.is_relative_to(root)
            or not path.is_file() or path.suffix.lower() not in {".v", ".sv"}):
        raise EvaluationError("Source must be a Verilog file inside the selected project")
    with path.open("rb") as stream:
        data = stream.read(MAX_SOURCE_BYTES + 1)
    if not data or len(data) > MAX_SOURCE_BYTES:
        raise EvaluationError("Source is empty or exceeds 256 KiB")
    text = data.decode("utf-8")
    if HOST_FILE_OPERATIONS.search(text):
        raise EvaluationError("External includes, file operations and simulator extensions are outside the supported input subset")
    return data, path.suffix.lower()


def tool(*names):
    for name in names:
        path = shutil.which(name)
        if path:
            return path
    raise EvaluationError(f"Missing dependency: {' or '.join(names)}")


def step(args, cwd, label, timeout=45):
    # Keep model credentials and any unrelated application state out of EDA processes.
    allowed = {"PATH", "SYSTEMROOT", "WINDIR", "PATHEXT", "TMPDIR", "TEMP", "TMP"}
    env = {key: value for key, value in os.environ.items() if key.upper() in allowed}
    env.update({"HOME": str(cwd), "LC_ALL": "C"})
    log = cwd / f"{label}.log"
    try:
        with log.open("wb") as stream:
            result = subprocess.run(args, cwd=cwd, env=env, timeout=timeout,
                                    stdout=stream, stderr=subprocess.STDOUT, check=False)
    except subprocess.TimeoutExpired:
        raise EvaluationError(f"{label} timed out") from None
    if log.stat().st_size > MAX_NETLIST_BYTES:
        raise EvaluationError(f"{label} exceeded the log limit")
    output = log.read_text(errors="replace")
    if result.returncode:
        concise = " ".join(output.splitlines()[-6:])[:900]
        raise EvaluationError(f"{label} failed (exit {result.returncode}): {concise}")
    return output


def measure_blif(text):
    """Measure functional LUTs and longest input-to-output LUT depth."""
    lines = text.replace("\\\n", " ").splitlines()
    known = set()
    outputs = []
    drivers = {}
    index = 0
    while index < len(lines):
        fields = lines[index].split()
        index += 1
        if not fields or fields[0].startswith("#"):
            continue
        directive, *names = fields
        if directive == ".inputs":
            known.update(names)
        elif directive == ".outputs":
            outputs.extend(names)
        elif directive == ".names":
            if not names:
                raise EvaluationError("Empty LUT declaration")
            signal = names[-1]
            sources = names[:-1]
            if len(sources) > 4 or signal in drivers:
                raise EvaluationError("Invalid four-input LUT network")
            rows = []
            while index < len(lines):
                row = lines[index].strip()
                if row.startswith("."):
                    break
                index += 1
                if row and not row.startswith("#"):
                    rows.append(" ".join(row.split()))
            # Wires, identity aliases, and constants do not consume LUTs.
            drivers[signal] = (sources, int(bool(sources) and rows != ["1 1"]))
        elif directive not in {".model", ".end"}:
            raise EvaluationError(f"Unexpected mapped directive {directive}")
    if not outputs:
        raise EvaluationError("The mapped design has no outputs")
    if known.intersection(drivers):
        raise EvaluationError("Mapped network drives an input")
    consumers = defaultdict(list)
    pending = {}
    for signal, (sources, _) in drivers.items():
        pending[signal] = 0
        for source in sources:
            if source in known:
                continue
            if source not in drivers:
                raise EvaluationError("The mapped design contains an undriven net")
            consumers[source].append(signal)
            pending[signal] += 1
    queue = deque(signal for signal in pending if pending[signal] == 0)
    depths = dict.fromkeys(known, 0)
    while queue:
        signal = queue.popleft()
        sources, cost = drivers[signal]
        depths[signal] = max((depths[source] for source in sources), default=0) + cost
        for consumer in consumers[signal]:
            pending[consumer] -= 1
            if pending[consumer] == 0:
                queue.append(consumer)
    if len(depths) != len(known) + len(drivers) or any(signal not in depths for signal in outputs):
        raise EvaluationError("The mapped design contains a cycle or an invalid output")
    return {"lut_count": sum(cost for _, cost in drivers.values()),
            "lut_depth": max(depths[signal] for signal in outputs)}


def run_case(case, flow, depth_limit=None):
    operations = recipe(flow)
    abc = tool("yosys-abc", "berkeley-abc", "abc")
    yosys = tool("yosys")
    with tempfile.TemporaryDirectory(prefix="logicpilot-") as temporary:
        work = Path(temporary)
        input_names = []
        inputs = sha256()
        for index, (data, suffix) in enumerate(case["frozen_sources"]):
            fixed_name = f"source{index}{suffix}"
            (work / fixed_name).write_bytes(data)
            inputs.update(len(data).to_bytes(8, "big") + data)
            input_names.append(fixed_name)
        top = case["top"]
        if not isinstance(top, str) or not MODULE.fullmatch(top):
            raise EvaluationError("Top module must be a simple Verilog identifier")
        if top in {"lp_gold", "lp_gate", "lp_miter"}:
            raise EvaluationError("Top module name collides with a proof name")
        read = "; ".join(f"read_verilog -noautowire {'-sv ' if name.endswith('.sv') else ''}{name}"
                         for name in input_names)
        step([yosys, "-p", f"{read}; hierarchy -check -top {top}; proc; flatten; opt; "
              "check -assert; techmap; opt; check -assert; "
              "select -assert-none t:$_DFF* t:$_SDFF* t:$_ADFF* t:$_ALDFF* t:$_DLATCH* "
              "t:$_SR* t:*dff* t:*latch* t:*$mem*; write_blif gold.blif"],
             work, "yosys_lower")
        script = "; ".join(["read_blif gold.blif", "strash", *(TRANSFORMS[x] for x in operations),
                            "if -K 4", "write_blif mapped.blif"])
        step([abc, "-s", "-c", script], work, "abc_map")
        mapped = work / "mapped.blif"
        if not mapped.is_file() or mapped.stat().st_size > MAX_NETLIST_BYTES:
            raise EvaluationError("ABC did not emit a valid-sized netlist")
        mapped_text = mapped.read_text()
        cec = step([abc, "-s", "-c", "cec gold.blif mapped.blif"], work, "abc_cec")
        if not PASSED_CEC.search(cec) or re.search(r"not equivalent|undecided|timed out", cec, re.I):
            raise EvaluationError("ABC CEC did not prove equivalence")
        model = re.findall(r"(?m)^\.model\s+(\S+)\s*$", mapped_text)
        if len(model) != 1 or not MODULE.fullmatch(model[0]) or model[0] in {"lp_gold", "lp_gate", "lp_miter"}:
            raise EvaluationError("The mapped netlist lacks a unique supported model name")
        sat = step([yosys, "-p", f"read_blif -wideports gold.blif; rename {top} lp_gold; "
                    f"read_blif -wideports mapped.blif; rename {model[0]} lp_gate; "
                    "miter -equiv -flatten lp_gold lp_gate lp_miter; hierarchy -top lp_miter; "
                    "sat -verify -prove trigger 0"], work, "yosys_sat")
        if not PASSED_SAT.search(sat):
            raise EvaluationError("Yosys SAT did not prove equivalence")
        metrics = measure_blif(mapped_text)
        return {"design": case["id"], "recipe": list(operations), "input_sha256": inputs.hexdigest(),
                "mapped_sha256": sha256(mapped.read_bytes()).hexdigest(), "abc_cec": "pass",
                "yosys_sat": "pass", **metrics,
                "feasible": depth_limit is None or metrics["lut_depth"] <= depth_limit}


def pareto(rows):
    eligible = [row for row in rows if row.get("feasible") and
                row.get("abc_cec") == row.get("yosys_sat") == "pass"]
    return [row for row in eligible if not any(
        (other["lut_count"] <= row["lut_count"] and other["lut_depth"] <= row["lut_depth"])
        and (other["lut_count"], other["lut_depth"]) != (row["lut_count"], row["lut_depth"])
        for other in eligible)]
