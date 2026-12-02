#!/usr/bin/env bash
# logicpilot: simulates a Verilog module + testbench locally, then asks the Cordis harness to explain failures
#
# usage: ./logicpilot.sh <module.v> <testbench.v>
# LOGICPILOT_DRY_RUN=1 prints the prompt instead of calling cordis-agent (no model call)
set -euo pipefail

# max FAIL lines sent to the model (keeps the prompt under the 8000 char limit)
MAX_FAIL_LINES=20
PROMPT_LIMIT=7900

if [[ $# -ne 2 ]]; then
  echo "usage: $0 <module.v> <testbench.v>" >&2
  exit 2
fi
module=$1
tb=$2

for f in "$module" "$tb"; do
  if [[ ! -f $f ]]; then
    echo "error: $f not found" >&2
    exit 2
  fi
done

dry_run=${LOGICPILOT_DRY_RUN:-0}
# only check the key is present; never print it
if [[ $dry_run != 1 && -z ${CORDIS_GATEWAY_API_KEY:-} ]]; then
  echo "error: CORDIS_GATEWAY_API_KEY is not set in this terminal (run the export lines first)" >&2
  exit 2
fi

# all build output goes here, never next to the inputs
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

# checksums before anything runs
before=$(sha256sum "$module" "$tb")

compile_ok=1
iverilog -o "$work/sim" "$module" "$tb" >"$work/compile.log" 2>&1 || compile_ok=0
if [[ $compile_ok == 1 ]]; then
  # -n: non-interactive, so $stop cannot hang the run
  vvp -n "$work/sim" >"$work/sim.log" 2>&1 || true
fi

# checksums after the run must match exactly
after=$(sha256sum "$module" "$tb")
if [[ $before == "$after" ]]; then
  integrity="UNCHANGED (sha256 before == after)"
else
  integrity="CHANGED - inputs were modified!"
fi

echo "=== LogicPilot: $module + $tb ==="
echo "inputs: $integrity"
echo "$before" | sed 's/^/  /'

if [[ $compile_ok == 0 ]]; then
  echo "result: FAIL (compile error)"
  sed 's/^/  /' "$work/compile.log"
  kind="The iverilog compile failed. Real compiler output:"
  evidence=$(cat "$work/compile.log")
else
  summary=$(grep -m1 '^SUMMARY' "$work/sim.log" || echo "SUMMARY MISSING")
  total_fail=$(grep -c '^TEST [0-9]* FAIL' "$work/sim.log" || true)
  echo "simulator: $summary"

  # PASS needs no explanation, so skip the model call
  if [[ $summary == "SUMMARY PASS" ]]; then
    echo "result: PASS"
    echo "(no model call: nothing to explain)"
    exit 0
  fi

  shown=$(( total_fail < MAX_FAIL_LINES ? total_fail : MAX_FAIL_LINES ))
  echo "result: FAIL ($total_fail failing tests; first $shown shown below)"
  grep '^TEST [0-9]* FAIL' "$work/sim.log" | head -n "$MAX_FAIL_LINES" | sed 's/^/  /'
  kind="The simulation ran and FAILED ($total_fail failing tests). First failing lines, real vvp output:"
  evidence=$(grep '^TEST [0-9]* FAIL' "$work/sim.log" | head -n "$MAX_FAIL_LINES"; echo "$summary")
fi

# strip // comments so hints in the source cannot give away the bug
module_src=$(sed -e 's://.*$::' -e '/^[[:space:]]*$/d' "$module")
build_prompt() {
  cat <<EOF
The simulation has ALREADY been run by a script; do not run, simulate, or invent any commands or output. Use only the real data below.

$kind
$1

Module source ($module):
$module_src

Reply with: (1) PASS or FAIL, (2) the failing TEST lines with expected and actual values, (3) one plain-English paragraph explaining the most likely bug in the module and the line that causes it.
EOF
}

prompt=$(build_prompt "$evidence")
# drop evidence lines until the prompt fits
while (( ${#prompt} > PROMPT_LIMIT )) && [[ -n $evidence ]]; do
  evidence=$(echo "$evidence" | head -n -1)
  prompt=$(build_prompt "$evidence")
done

echo
echo "=== Harness explanation (1 DeepSeek call) ==="
if [[ $dry_run == 1 ]]; then
  echo "[dry run] prompt (${#prompt} chars):"
  echo "$prompt"
else
  cordis-agent "$prompt"
fi
