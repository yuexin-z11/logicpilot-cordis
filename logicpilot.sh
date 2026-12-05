#!/usr/bin/env bash
# logicpilot: simulates a Verilog module + testbench locally, then asks the Cordis harness to explain failures
#
# usage: ./logicpilot.sh <module.v> <testbench.v>
# env:
#   LOGICPILOT_DRY_RUN=1        print the prompt instead of calling the model
#   LOGICPILOT_NO_CACHE=1       call the model even if this exact prompt was answered before
#   LOGICPILOT_SIM_TIMEOUT      seconds before vvp is stopped (default 20)
#   LOGICPILOT_AGENT_TIMEOUT    seconds before the model call is stopped (default 240)
#   LOGICPILOT_AGENT            command for the model call (default cordis-agent; tests use a fake)
# exit: 0 = PASS, 1 = design FAIL, 2 = usage or input error, 3 = model call failed (result still printed)
# the last line is always machine-readable: LOGICPILOT result=... kind=... model=...
set -uo pipefail

# max FAIL lines sent to the model
MAX_FAIL_LINES=20
# cordis-agent rejects prompts over 8000 chars
PROMPT_LIMIT=7900
# bytes
MAX_INPUT_BYTES=200000
MAX_LOG_BYTES=2000000
COMPILE_TIMEOUT=30

sim_timeout=${LOGICPILOT_SIM_TIMEOUT:-20}
agent_timeout=${LOGICPILOT_AGENT_TIMEOUT:-240}
agent=${LOGICPILOT_AGENT:-cordis-agent}
dry_run=${LOGICPILOT_DRY_RUN:-0}
no_cache=${LOGICPILOT_NO_CACHE:-0}
cache_dir=${XDG_CACHE_HOME:-$HOME/.cache}/logicpilot

# portability: GNU coreutils on Linux, BSD tools on macOS
if command -v sha256sum >/dev/null 2>&1; then
  sha256() { sha256sum "$@"; }
else
  sha256() { shasum -a 256 "$@"; }
fi
if command -v timeout >/dev/null 2>&1; then
  timeout_cmd=timeout
elif command -v gtimeout >/dev/null 2>&1; then
  timeout_cmd=gtimeout
else
  timeout_cmd=""
fi

# runs a command with a time limit (`$1` seconds); exit 124 on timeout, like GNU timeout
run_limited() {
  local secs=$1 rc
  shift
  if [[ -n $timeout_cmd ]]; then
    "$timeout_cmd" -k 2 "$secs" "$@"
    return
  fi
  # macOS without coreutils: perl alarm kills the command with SIGALRM (exit 142)
  perl -e 'alarm shift; exec @ARGV or exit 127' "$secs" "$@"
  rc=$?
  (( rc == 142 )) && rc=124
  return "$rc"
}

# absolute path of a file (realpath is missing on older macOS)
abs_path() {
  if command -v realpath >/dev/null 2>&1; then
    realpath "$1"
  else
    (cd "$(dirname "$1")" && printf '%s/%s\n' "$(pwd -P)" "$(basename "$1")")
  fi
}

# prints an input error plus the machine-readable line, then exits 2
die() {
  echo "error: $*" >&2
  echo "LOGICPILOT result=ERROR kind=INPUT model=skipped"
  exit 2
}

# removes the gateway key from text before it is printed
redact() {
  local text
  text=$(cat)
  if [[ -n ${CORDIS_GATEWAY_API_KEY:-} ]]; then
    text=${text//"$CORDIS_GATEWAY_API_KEY"/[redacted]}
  fi
  printf '%s\n' "$text"
}

# keeps printable ASCII only and caps each line at 300 chars
clean() {
  LC_ALL=C tr -cd '\11\12\40-\176' | cut -c1-300
}

# converts a decimal, signed decimal or 0x-hex token to an integer; fails on anything else
to_int() {
  local v=$1
  if [[ $v =~ ^0[xX]([0-9a-fA-F]{1,15})$ ]]; then
    echo $(( 16#${BASH_REMATCH[1]} ))
  elif [[ $v =~ ^(-?)([0-9]{1,18})$ ]]; then
    echo "${BASH_REMATCH[1]}$(( 10#${BASH_REMATCH[2]} ))"
  else
    return 1
  fi
}

# appends exact facts to each TEST FAIL line; x/z values get a note instead of arithmetic
annotate() {
  local line ev av e a x bits b
  while IFS= read -r line; do
    if [[ $line =~ expected=([^[:space:]]+)\ actual=([^[:space:]]+) ]]; then
      ev=${BASH_REMATCH[1]}
      av=${BASH_REMATCH[2]}
      if e=$(to_int "$ev") && a=$(to_int "$av"); then
        bits=""
        if (( e >= 0 && a >= 0 )); then
          x=$(( e ^ a ))
          for (( b = 0; b < 63 && (x >> b) > 0; b++ )); do
            if (( (x >> b) & 1 )); then bits+="${bits:+,}$b"; fi
          done
        fi
        printf '%s  [actual-expected=%+d%s]\n' "$line" $(( a - e )) "${bits:+, differing bit positions (bit 0 = LSB): $bits}"
      elif [[ $ev$av == *[xXzZ]* ]]; then
        printf '%s  [contains x/z: a signal is undriven, unconnected or uninitialized]\n' "$line"
      else
        printf '%s\n' "$line"
      fi
    else
      printf '%s\n' "$line"
    fi
  done
}

# a testbench drives the simulation from an initial block and prints or finishes
is_testbench() {
  grep -qE '\$(finish|display|monitor)' "$1" && grep -qE '(^|[^a-z_])initial([^a-z_]|$)' "$1"
}

# checks that `$1` is a usable Verilog source file
check_input() {
  local f=$1
  [[ -e $f ]] || die "$f does not exist"
  [[ -f $f ]] || die "$f is not a regular file"
  [[ -r $f ]] || die "$f is not readable"
  [[ -s $f ]] || die "$f is empty"
  (( $(wc -c <"$f") <= MAX_INPUT_BYTES )) || die "$f is larger than $MAX_INPUT_BYTES bytes"
  grep -Iq . "$f" || die "$f looks like a binary file"
  grep -qE '(^|[^a-z_])module([^a-z_]|$)' "$f" || die "$f has no Verilog module"
}

if [[ $# -ne 2 ]]; then
  echo "usage: $0 <module.v> <testbench.v>" >&2
  echo "LOGICPILOT result=ERROR kind=USAGE model=skipped"
  exit 2
fi
module=$1
tb=$2

for t in iverilog vvp; do
  command -v "$t" >/dev/null 2>&1 || die "$t is not installed"
done
command -v sha256sum >/dev/null 2>&1 || command -v shasum >/dev/null 2>&1 \
  || die "sha256sum or shasum is not installed"
[[ -n $timeout_cmd ]] || command -v perl >/dev/null 2>&1 \
  || die "timeout (or gtimeout, or perl) is not installed"
[[ $sim_timeout =~ ^[0-9]+$ && $sim_timeout -gt 0 ]] || die "LOGICPILOT_SIM_TIMEOUT must be a positive integer"
[[ $agent_timeout =~ ^[0-9]+$ && $agent_timeout -gt 0 ]] || die "LOGICPILOT_AGENT_TIMEOUT must be a positive integer"

check_input "$module"
check_input "$tb"
module_abs=$(abs_path "$module")
tb_abs=$(abs_path "$tb")
[[ $module_abs != "$tb_abs" ]] || die "module and testbench are the same file"

notes=()
if is_testbench "$module_abs" && ! is_testbench "$tb_abs"; then
  notes+=("arguments looked swapped; using $tb as the module and $module as the testbench")
  t=$module; module=$tb; tb=$t
  t=$module_abs; module_abs=$tb_abs; tb_abs=$t
fi

# folders holding the inputs; nothing may appear, vanish or change in them
dirs=("$(dirname "$module_abs")")
[[ $(dirname "$tb_abs") != "${dirs[0]}" ]] && dirs+=("$(dirname "$tb_abs")")

# hashes of both inputs plus a listing of their folders
snapshot() {
  sha256 "$module_abs" "$tb_abs"
  local d
  for d in "${dirs[@]}"; do
    LC_ALL=C ls -lAn "$d"
  done
}

# all build and simulation output goes here, never next to the inputs
work=$(mktemp -d "${TMPDIR:-/tmp}/logicpilot.XXXXXX") || die "cannot create a temp directory"
trap 'rm -rf "$work"' EXIT
trap 'exit 130' INT TERM

before=$(snapshot)

# copy memory-init files so relative $readmemh/$readmemb paths still resolve
for d in "${dirs[@]}"; do
  find "$d" -maxdepth 1 -type f \( -name '*.hex' -o -name '*.mem' -o -name '*.dat' \) \
    -exec cp {} "$work" \; 2>/dev/null
done

gen=()
if [[ $module_abs == *.sv || $tb_abs == *.sv ]]; then gen=(-g2012); fi
inc=()
for d in "${dirs[@]}"; do inc+=(-I "$d"); done

( cd "$work" && run_limited "$COMPILE_TIMEOUT" iverilog ${gen[@]+"${gen[@]}"} "${inc[@]}" \
    -o sim "$module_abs" "$tb_abs" ) >"$work/compile.log" 2>&1
compile_rc=$?

sim_rc=0
: >"$work/sim.raw"
if (( compile_rc == 0 )); then
  # -n: $stop acts like $finish; head caps runaway output; the subshell returns vvp's status
  ( cd "$work" && { run_limited "$sim_timeout" vvp -n sim 2>&1 | head -c "$MAX_LOG_BYTES"; \
      exit "${PIPESTATUS[0]}"; } ) >"$work/sim.raw"
  sim_rc=$?
fi
clean <"$work/sim.raw" >"$work/sim.log"
truncated=0
(( $(wc -c <"$work/sim.raw") >= MAX_LOG_BYTES )) && truncated=1

after=$(snapshot)
if [[ $before == "$after" ]]; then
  integrity="UNCHANGED (input sha256 and folder listing identical before and after)"
  integrity_ok=1
else
  integrity="CHANGED - an input file or its folder was modified!"
  integrity_ok=0
fi

grep -E '^TEST [0-9]+ FAIL' "$work/sim.log" >"$work/fails.txt"
total_fail=$(wc -l <"$work/fails.txt")
total_pass=$(grep -cE '^TEST [0-9]+ PASS' "$work/sim.log")
summary=$(grep -m1 '^SUMMARY' "$work/sim.log")

# the script, not the model, decides the verdict whenever the output allows it
verdict=FAIL
if (( compile_rc != 0 )); then
  kind=COMPILE_ERROR
elif (( sim_rc == 124 || sim_rc == 137 )); then
  kind=TIMEOUT
elif (( truncated )); then
  kind=OUTPUT_LIMIT
elif (( total_fail > 0 )); then
  kind=TEST_FAIL
  if [[ $summary == "SUMMARY PASS" ]]; then
    notes+=("testbench printed SUMMARY PASS but also $total_fail FAIL line(s); treating as FAIL")
  fi
elif [[ $summary == "SUMMARY PASS" ]]; then
  if (( sim_rc == 0 )); then
    kind=PASS
    verdict=PASS
  else
    kind=CRASH
  fi
elif [[ $summary == SUMMARY\ FAIL* ]]; then
  kind=TEST_FAIL
elif (( sim_rc != 0 )); then
  kind=CRASH
elif (( total_pass > 0 )); then
  kind=NO_SUMMARY
else
  kind=UNKNOWN_FORMAT
  verdict=UNKNOWN
fi

echo "=== LogicPilot: $module + $tb ==="
for n in ${notes[@]+"${notes[@]}"}; do echo "note: $n"; done
echo "inputs: $integrity"
sha256 "$module_abs" "$tb_abs" | sed 's/^/  /'
[[ -n $summary ]] && echo "simulator: $summary"

case $kind in
  PASS)
    echo "result: PASS"
    echo "(no model call: nothing to explain)"
    echo "LOGICPILOT result=PASS kind=PASS model=skipped integrity=$integrity_ok"
    (( integrity_ok )) || exit 1
    exit 0
    ;;
  COMPILE_ERROR)
    echo "result: FAIL (compile error)"
    clean <"$work/compile.log" | head -n 30 | sed 's/^/  /'
    situation="The iverilog compile FAILED. Real compiler output (paths are absolute; line numbers match the source below):"
    evidence=$(clean <"$work/compile.log" | head -n 40)
    ;;
  TIMEOUT)
    echo "result: FAIL (simulation did not finish within ${sim_timeout}s)"
    situation="The simulation did NOT finish within ${sim_timeout} seconds and was stopped (likely a missing \$finish, a wait that never ends, or a combinational loop). Last lines of real vvp output:"
    evidence=$(tail -n 15 "$work/sim.log")
    ;;
  OUTPUT_LIMIT)
    echo "result: FAIL (simulation printed more than $MAX_LOG_BYTES bytes and was stopped)"
    situation="The simulation printed more than $MAX_LOG_BYTES bytes and was stopped (likely a print inside an endless loop). First lines of real vvp output:"
    evidence=$(head -n 15 "$work/sim.log")
    ;;
  CRASH)
    echo "result: FAIL (simulation ended abnormally, vvp exit $sim_rc)"
    situation="The simulation ended abnormally (vvp exit code $sim_rc). Last lines of real vvp output:"
    evidence=$(tail -n 30 "$work/sim.log")
    ;;
  NO_SUMMARY)
    echo "result: FAIL (testbench ended without a SUMMARY line after $total_pass passing tests)"
    situation="The testbench ended early: $total_pass tests passed but no SUMMARY line was printed. Last lines of real vvp output:"
    evidence=$(tail -n 30 "$work/sim.log")
    ;;
  UNKNOWN_FORMAT)
    echo "result: UNKNOWN (testbench does not print TEST/SUMMARY lines; the model judges the output)"
    situation="The testbench does not use the TEST/SUMMARY format, so decide PASS or FAIL from its real output (last lines of vvp output):"
    evidence=$(tail -n 40 "$work/sim.log")
    ;;
  TEST_FAIL)
    # mixed sample: first 5, 10 spread through the middle, last 5 (all if few)
    awk -v n="$total_fail" -v max="$MAX_FAIL_LINES" '
      BEGIN { for (j = 0; j < 10; j++) pick[6 + int(j * (n - 10) / 10)] = 1 }
      n <= max || NR <= 5 || NR > n - 5 || (NR in pick) { print }
    ' "$work/fails.txt" >"$work/sample.txt"
    shown=$(wc -l <"$work/sample.txt")
    echo "result: FAIL ($total_fail failing tests; $shown sampled below)"
    sed 's/^/  /' "$work/sample.txt"
    situation="The simulation ran and FAILED ($total_fail tests failed). Sampled failing lines (real vvp output), each followed by facts computed by the script:"
    evidence=$(annotate <"$work/sample.txt")
    if (( total_fail == 0 )); then
      situation="The testbench reported failure but printed no individual FAIL lines. Last lines of real vvp output:"
      evidence=$(tail -n 30 "$work/sim.log")
    fi
    ;;
esac

# source with original line numbers; // comments stripped so hints cannot give away the bug
module_src=$(clean <"$module_abs" | awk '{ sub(/\/\/.*/, ""); if ($0 ~ /[^ \t]/) printf "%d: %s\n", NR, $0 }')
tb_hint=""
if [[ $kind == UNKNOWN_FORMAT || $kind == NO_SUMMARY || $kind == TIMEOUT ]]; then
  tb_hint=$(clean <"$tb_abs" | awk '{ sub(/\/\/.*/, ""); if ($0 ~ /[^ \t]/) printf "%d: %s\n", NR, $0 }')
fi

build_prompt() {
  printf '%s\n' "The simulation has ALREADY been run by a script; do not run, simulate, or invent any commands or output. Use only the real data below. Computed facts are exact; trust them over your own arithmetic."
  printf '\n%s\n%s\n%s\n' "$situation" "$evidence" "$summary"
  printf '\nModule source (%s), with original line numbers:\n%s\n' "$(basename "$module")" "$module_src"
  if [[ -n $tb_hint ]]; then
    printf '\nTestbench source (%s), with original line numbers:\n%s\n' "$(basename "$tb")" "$tb_hint"
  fi
  printf '\n%s\n' "Reply in exactly this format, with nothing before it:"
  printf '%s\n' "VERDICT: PASS or FAIL"
  printf '%s\n' "LINE: <line number of the faulty line in the module, or 0 if the module is not at fault>"
  printf '%s\n' "FIX: <the corrected line>"
  printf '%s\n' "EXPLANATION: <one plain-English paragraph explaining the bug and how it produces the failing values>"
}

prompt=$(build_prompt)
# shrink in order: testbench source, evidence lines, module source, then a hard cut
if (( ${#prompt} > PROMPT_LIMIT )) && [[ -n $tb_hint ]]; then
  tb_hint=""
  prompt=$(build_prompt)
fi
while (( ${#prompt} > PROMPT_LIMIT )) && (( $(wc -l <<<"$evidence") > 3 )); do
  evidence=$(head -n -1 <<<"$evidence")
  prompt=$(build_prompt)
done
if (( ${#prompt} > PROMPT_LIMIT )); then
  keep=$(( ${#module_src} - (${#prompt} - PROMPT_LIMIT) - 60 ))
  (( keep < 0 )) && keep=0
  module_src="${module_src:0:keep}
[module source truncated to fit the prompt limit]"
  prompt=$(build_prompt)
fi
prompt=${prompt:0:PROMPT_LIMIT}

# a code line exists at `$1` in the module (not blank, not only a comment)
is_code_line() {
  [[ $1 =~ ^[0-9]+$ ]] && (( $1 >= 1 )) || return 1
  local text
  text=$(sed -n "${1}p" "$module_abs" | sed 's://.*$::')
  [[ $text =~ [^[:space:]] ]]
}

echo
echo "=== Harness explanation ==="
model=called
reply=""
if [[ $dry_run == 1 ]]; then
  echo "[dry run] prompt (${#prompt} chars):"
  printf '%s\n' "$prompt"
  echo "LOGICPILOT result=$verdict kind=$kind model=dry-run integrity=$integrity_ok prompt_chars=${#prompt}"
  [[ $verdict == PASS ]] && exit 0
  exit 1
fi

# ask Cordis (works on Linux and macOS, follows rollbacks) instead of guessing its data folder
harness_ver=$(cordis-evolution status-json 2>/dev/null | grep -oE '"harness_version": *"[^"]*"')
key=$(printf '%s\n%s\n%s' "${CORDIS_BASE_MODEL:-default}" "${harness_ver:-none}" "$prompt" | sha256 | cut -c1-32)
if [[ $no_cache != 1 && -s $cache_dir/$key.txt ]]; then
  reply=$(cat "$cache_dir/$key.txt")
  model=cached
else
  if [[ $(basename "$agent") == cordis-agent && -z ${CORDIS_GATEWAY_API_KEY:-} ]]; then
    echo "error: CORDIS_GATEWAY_API_KEY is not set in this terminal (run the export lines first)" >&2
    echo "LOGICPILOT result=$verdict kind=$kind model=no-key integrity=$integrity_ok"
    exit 3
  fi
  # one retry, only for transient gateway or network errors
  for attempt in 1 2; do
    raw=$(run_limited "$agent_timeout" "$agent" "$prompt" 2>"$work/agent.err")
    agent_rc=$?
    # cordis-agent prints the reply, then a proposal JSON line and a status line
    reply=$(printf '%s\n' "$raw" | sed '/^{"ok":/,$d' | sed -e :a -e '/^\n*$/{$d;N;ba' -e '}')
    if [[ -n $reply ]]; then break; fi
    if (( attempt == 1 )) && grep -qiE 'HTTP (429|5[0-9][0-9])|fetch failed|ECONN|ETIMEDOUT|socket' "$work/agent.err"; then
      echo "(model call failed with a transient error; retrying once in 5 s)"
      sleep 5
      continue
    fi
    break
  done
  if [[ -z $reply ]]; then
    if (( agent_rc == 124 || agent_rc == 137 )); then
      echo "model call timed out after ${agent_timeout}s"
    else
      echo "model call failed (exit $agent_rc):"
      tail -n 5 "$work/agent.err" | clean | redact | sed 's/^/  /'
    fi
    echo "LOGICPILOT result=$verdict kind=$kind model=error integrity=$integrity_ok"
    exit 3
  fi
  if (( agent_rc != 0 )); then
    notes+=("model answered but $agent exited $agent_rc afterwards (e.g. the automatic proposal could not be sent)")
  fi
fi
printf '%s\n' "$reply" | redact

# check the reply against what the script knows
r_verdict=$(grep -m1 -oiE '^[*_ ]*VERDICT[*_ ]*:[*_ ]*(PASS|FAIL)' <<<"$reply" | grep -oiE '(PASS|FAIL)$' | tr '[:lower:]' '[:upper:]')
r_line=$(grep -m1 -oiE '^[*_ ]*LINE[*_ ]*:[*_ ]*[0-9]+' <<<"$reply" | grep -oE '[0-9]+$')

echo
echo "=== Checks ==="
for n in ${notes[@]+"${notes[@]}"}; do echo "note: $n"; done
format_ok=1
if [[ -z $r_verdict || -z $r_line ]]; then
  format_ok=0
  echo "format: reply is missing VERDICT or LINE; treat the explanation with care"
fi
verdict_check=ok
if [[ $verdict == UNKNOWN ]]; then
  verdict=${r_verdict:-UNKNOWN}
  echo "verdict: ${verdict} (judged by the model; the testbench has no TEST/SUMMARY lines)"
elif [[ -n $r_verdict && $r_verdict != "$verdict" ]]; then
  verdict_check=mismatch
  echo "verdict: $verdict (from the simulator; the model said $r_verdict and is overruled)"
else
  echo "verdict: $verdict (from the simulator)"
fi
line_check=none
if [[ -n $r_line ]]; then
  if [[ $r_line == 0 ]]; then
    line_check=not-module
    echo "cited line: 0 (model says the module is not at fault)"
  elif is_code_line "$r_line"; then
    line_check=ok
    echo "cited line $r_line: $(sed -n "${r_line}p" "$module_abs" | clean | sed 's/^[[:space:]]*//')"
  else
    line_check=bad
    echo "cited line $r_line: not a code line in $(basename "$module"); the explanation may be unreliable"
  fi
fi
echo "model call: $model"

# cache only well-formed answers, written atomically
if [[ $model == called && $format_ok == 1 ]]; then
  if mkdir -p "$cache_dir" 2>/dev/null; then
    printf '%s\n' "$reply" >"$cache_dir/$key.tmp.$$" && mv -f "$cache_dir/$key.tmp.$$" "$cache_dir/$key.txt"
  fi
fi

echo "LOGICPILOT result=$verdict kind=$kind model=$model line=${r_line:-none} line_check=$line_check verdict_check=$verdict_check format_ok=$format_ok integrity=$integrity_ok"
[[ $verdict == PASS && $integrity_ok == 1 ]] && exit 0
exit 1
