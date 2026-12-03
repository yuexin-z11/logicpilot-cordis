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

# appends exact facts to each TEST FAIL line: actual - expected and which bits differ
annotate() {
  local line e a x bits b
  while IFS= read -r line; do
    if [[ $line =~ expected=([0-9a-fA-Fx]+)\ actual=([0-9a-fA-Fx]+) ]]; then
      e=$(( BASH_REMATCH[1] ))
      a=$(( BASH_REMATCH[2] ))
      x=$(( e ^ a ))
      bits=""
      for (( b = 0; x >> b; b++ )); do
        if (( (x >> b) & 1 )); then bits+="${bits:+,}$b"; fi
      done
      printf '%s  [actual-expected=%+d, differing bits: %s]\n' "$line" $(( a - e )) "$bits"
    else
      printf '%s\n' "$line"
    fi
  done
}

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

  grep '^TEST [0-9]* FAIL' "$work/sim.log" >"$work/fails.txt"
  # mixed sample: first 5, 10 spread through the middle, last 5 (all if few)
  awk -v n="$total_fail" -v max="$MAX_FAIL_LINES" '
    BEGIN { for (j = 0; j < 10; j++) pick[6 + int(j * (n - 10) / 10)] = 1 }
    n <= max || NR <= 5 || NR > n - 5 || (NR in pick) { print }
  ' "$work/fails.txt" >"$work/sample.txt"
  shown=$(wc -l <"$work/sample.txt")
  echo "result: FAIL ($total_fail failing tests; $shown sampled below)"
  sed 's/^/  /' "$work/sample.txt"
  kind="The simulation ran and FAILED ($total_fail tests failed). Sampled failing lines (real vvp output), each followed by facts computed by the script:"
  evidence=$(annotate <"$work/sample.txt")
fi

# source with original line numbers; // comments stripped so hints cannot give away the bug
module_src=$(awk '{ sub(/\/\/.*/, ""); if ($0 ~ /[^ \t]/) printf "%d: %s\n", NR, $0 }' "$module")
build_prompt() {
  cat <<EOF
The simulation has ALREADY been run by a script; do not run, simulate, or invent any commands or output. Use only the real data below. The computed facts are exact; trust them over your own arithmetic.

$kind
$1
${summary:-}

Module source ($module), with original line numbers:
$module_src

Reply in exactly this format, with nothing before it:
VERDICT: PASS or FAIL
LINE: <line number of the faulty line>
FIX: <the corrected line>
EXPLANATION: <one plain-English paragraph explaining the bug and how it produces the failing values>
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
  # only check the key is present; never print it
  if [[ -z ${CORDIS_GATEWAY_API_KEY:-} ]]; then
    echo "error: CORDIS_GATEWAY_API_KEY is not set in this terminal (run the export lines first)" >&2
    exit 2
  fi
  cordis-agent "$prompt"
fi
