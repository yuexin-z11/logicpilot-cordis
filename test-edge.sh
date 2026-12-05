#!/usr/bin/env bash
# test-edge: runs logicpilot.sh through edge cases with a fake model; makes zero real model calls
#
# usage: ./test-edge.sh
set -uo pipefail

here=$(cd "$(dirname "$0")" && pwd)
lp="$here/logicpilot.sh"
T="$here/logicpilot-tests"
E="$T/edge"
fake="$E/fake-agent.sh"

# isolated cache and call counter so tests never touch the real cache
scratch=$(mktemp -d)
trap 'rm -rf "$scratch"' EXIT

pass=0
fail=0
failed_names=()

# runs a case: check <name> <expected exit> <must match regex> <must not match regex> -- <env/args...>
# an empty regex skips that check; the command always runs with the fake agent and no real key
check() {
  local name=$1 want_rc=$2 want=$3 notwant=$4
  shift 5
  local out rc
  out=$(cd "$E" && env -u CORDIS_GATEWAY_API_KEY LOGICPILOT_AGENT="$fake" \
    XDG_CACHE_HOME="$scratch/cache" FAKE_AGENT_COUNT="$scratch/count" "$@" 2>&1)
  rc=$?
  local problems=()
  [[ $rc == "$want_rc" ]] || problems+=("exit $rc, wanted $want_rc")
  if [[ -n $want ]] && ! grep -qE -- "$want" <<<"$out"; then problems+=("missing /$want/"); fi
  if [[ -n $notwant ]] && grep -qE -- "$notwant" <<<"$out"; then problems+=("unexpected /$notwant/"); fi
  if (( ${#problems[@]} == 0 )); then
    pass=$((pass + 1))
    printf '  ok    %s\n' "$name"
  else
    fail=$((fail + 1))
    failed_names+=("$name")
    printf '  FAIL  %s: %s\n' "$name" "${problems[*]}"
    printf '%s\n' "$out" | tail -n 8 | sed 's/^/          | /'
  fi
}

calls() { if [[ -f $scratch/count ]]; then wc -l <"$scratch/count"; else echo 0; fi; }

# snapshot of every file under logicpilot-tests, to prove the suite writes nothing there
# sha256sum on Linux, shasum on macOS (xargs needs a real command, not a function)
if command -v sha256sum >/dev/null 2>&1; then sha_cmd=(sha256sum); else sha_cmd=(shasum -a 256); fi
tree_state() { (cd "$T" && find . -type f -print0 | sort -z | xargs -0 "${sha_cmd[@]}" && find . -print | LC_ALL=C sort) }
before=$(tree_state)

echo "input errors"
check "no arguments" 2 "usage:" "" -- "$lp"
check "missing file" 2 "does not exist" "" -- "$lp" nope.v "$T/tb_mux2.v"
check "directory as input" 2 "not a regular file" "" -- "$lp" "$E/data dir" "$T/tb_mux2.v"
check "empty file" 2 "is empty" "" -- "$lp" empty.v "$T/tb_mux2.v"
check "binary file" 2 "binary" "" -- "$lp" not_verilog.v "$T/tb_mux2.v"
check "same file twice" 2 "same file" "" -- "$lp" "$T/mux2.v" "$T/mux2.v"
check "bad timeout value" 2 "positive integer" "" -- env LOGICPILOT_SIM_TIMEOUT=abc "$lp" "$T/mux2.v" "$T/tb_mux2.v"

echo "simulation edge cases (dry run)"
start=$SECONDS
check "hang is stopped" 1 "kind=TIMEOUT" "" -- env LOGICPILOT_DRY_RUN=1 LOGICPILOT_SIM_TIMEOUT=2 "$lp" "$T/mux2.v" tb_hang.v
(( SECONDS - start < 15 )) || { fail=$((fail + 1)); failed_names+=("hang took too long"); echo "  FAIL  hang took $((SECONDS - start)) s"; }
check "hang prompt shows testbench" 1 "Testbench source" "" -- env LOGICPILOT_DRY_RUN=1 LOGICPILOT_SIM_TIMEOUT=2 "$lp" "$T/mux2.v" tb_hang.v
check "runaway output is capped" 1 "kind=(OUTPUT_LIMIT|TIMEOUT)" "" -- env LOGICPILOT_DRY_RUN=1 LOGICPILOT_SIM_TIMEOUT=10 "$lp" "$T/mux2.v" tb_spam.v
check "undriven output -> x/z note" 1 "contains x/z" "actual-expected=" -- env LOGICPILOT_DRY_RUN=1 "$lp" mux2_undriven.v "$T/tb_mux2.v"
check "leading zero is decimal" 1 "inputs=leading_zero  \[actual-expected=\+1" "" -- env LOGICPILOT_DRY_RUN=1 "$lp" "$T/mux2.v" tb_weird.v
check "negative value" 1 "inputs=negative  \[actual-expected=\+8\]" "" -- env LOGICPILOT_DRY_RUN=1 "$lp" "$T/mux2.v" tb_weird.v
check "hex z gets a note" 1 "inputs=hex_z  \[contains x/z" "" -- env LOGICPILOT_DRY_RUN=1 "$lp" "$T/mux2.v" tb_weird.v
check "huge number has no facts" 1 "inputs=huge$" "inputs=huge  \[actual" -- env LOGICPILOT_DRY_RUN=1 "$lp" "$T/mux2.v" tb_weird.v
check "control chars stripped" 1 "inputs=ctrl" $'\x07|\x1b' -- env LOGICPILOT_DRY_RUN=1 "$lp" "$T/mux2.v" tb_weird.v
check "free-form testbench" 1 "kind=UNKNOWN_FORMAT" "" -- env LOGICPILOT_DRY_RUN=1 "$lp" "$T/mux2_bug.v" tb_freeform.v
check "vcd stays in temp dir" 0 "integrity=1" "" -- "$lp" "$T/mux2.v" tb_vcd.v
[[ ! -e $E/wave.vcd ]] && pass=$((pass + 1)) && echo "  ok    no wave.vcd next to inputs" || { fail=$((fail + 1)); failed_names+=("wave.vcd written"); echo "  FAIL  wave.vcd written next to inputs"; rm -f "$E/wave.vcd"; }
check "SUMMARY PASS with FAIL line" 1 "treating as FAIL" "result=PASS" -- env LOGICPILOT_DRY_RUN=1 "$lp" "$T/mux2.v" tb_liar.v
check "\$fatal is a crash" 1 "kind=CRASH" "" -- env LOGICPILOT_DRY_RUN=1 "$lp" "$T/mux2.v" tb_fatal.v
check "no SUMMARY line" 1 "kind=NO_SUMMARY" "" -- env LOGICPILOT_DRY_RUN=1 "$lp" "$T/mux2.v" tb_early.v
check "compile error" 1 "kind=COMPILE_ERROR" "" -- env LOGICPILOT_DRY_RUN=1 "$lp" mux2_syntax.v "$T/tb_mux2.v"
check "compile error keeps line numbers" 1 "^9: +assign y" "" -- env LOGICPILOT_DRY_RUN=1 "$lp" mux2_syntax.v "$T/tb_mux2.v"
check "readmemh + spaces in paths" 0 "result=PASS" "" -- "$lp" "data dir/rom.v" "data dir/tb rom.v"
check "SystemVerilog .sv file" 0 "result=PASS" "" -- "$lp" counter4_sv.sv "$T/tb_counter4.v"
check "oversized source fits limit" 1 "prompt_chars=(7[0-8][0-9][0-9]|7900|[1-6][0-9]{3})( |$)" "" -- env LOGICPILOT_DRY_RUN=1 "$lp" mux2_big.v "$T/tb_mux2.v"
check "swapped arguments" 1 "looked swapped" "" -- env LOGICPILOT_DRY_RUN=1 "$lp" "$T/tb_mux2.v" "$T/mux2_bug.v"
check "swapped -> module is the design" 1 "Module source \(mux2_bug.v\)" "" -- env LOGICPILOT_DRY_RUN=1 "$lp" "$T/tb_mux2.v" "$T/mux2_bug.v"

echo "regression: all original designs"
for d in adder4 mux2 counter4; do
  check "$d correct -> PASS" 0 "result=PASS kind=PASS model=skipped" "" -- "$lp" "$T/$d.v" "$T/tb_$d.v"
  for v in "${d}_bug" "${d}_bug2"; do
    check "$v -> TEST_FAIL" 1 "kind=TEST_FAIL" "" -- env LOGICPILOT_DRY_RUN=1 "$lp" "$T/$v.v" "$T/tb_$d.v"
  done
done

echo "model replies (fake agent)"
rm -rf "$scratch/cache" "$scratch/count"
check "good reply, trailer stripped" 1 "line=10 line_check=ok verdict_check=ok format_ok=1" "Cordis created" -- env FAKE_AGENT_MODE=ok "$lp" "$T/mux2_bug.v" "$T/tb_mux2.v"
check "same prompt -> cached" 1 "model=cached" "" -- env FAKE_AGENT_MODE=ok "$lp" "$T/mux2_bug.v" "$T/tb_mux2.v"
[[ $(calls) == 1 ]] && pass=$((pass + 1)) && echo "  ok    cache saved a call (1 call for 2 runs)" || { fail=$((fail + 1)); failed_names+=("cache"); echo "  FAIL  cache: $(calls) calls"; }
check "NO_CACHE forces a call" 1 "model=called" "" -- env FAKE_AGENT_MODE=ok LOGICPILOT_NO_CACHE=1 "$lp" "$T/mux2_bug.v" "$T/tb_mux2.v"
check "markdown bold fields" 1 "line=10 line_check=ok" "" -- env FAKE_AGENT_MODE=bold LOGICPILOT_NO_CACHE=1 "$lp" "$T/mux2_bug.v" "$T/tb_mux2.v"
check "garbage reply flagged" 1 "format_ok=0" "" -- env FAKE_AGENT_MODE=garbage LOGICPILOT_NO_CACHE=1 "$lp" "$T/adder4_bug.v" "$T/tb_adder4.v"
rm -f "$scratch/count"
check "garbage reply not cached" 1 "model=called" "" -- env FAKE_AGENT_MODE=garbage "$lp" "$T/adder4_bug2.v" "$T/tb_adder4.v"
check "garbage reply not cached (2nd)" 1 "model=called" "" -- env FAKE_AGENT_MODE=garbage "$lp" "$T/adder4_bug2.v" "$T/tb_adder4.v"
check "model verdict overruled" 1 "result=FAIL .*verdict_check=mismatch" "" -- env FAKE_AGENT_MODE=wrong-verdict LOGICPILOT_NO_CACHE=1 "$lp" "$T/mux2_bug.v" "$T/tb_mux2.v"
check "cited line not code" 1 "line_check=bad" "" -- env FAKE_AGENT_MODE=bad-line LOGICPILOT_NO_CACHE=1 "$lp" "$T/mux2_bug.v" "$T/tb_mux2.v"
check "free-form judged by model" 0 "result=PASS kind=UNKNOWN_FORMAT" "" -- env FAKE_AGENT_MODE=pass LOGICPILOT_NO_CACHE=1 "$lp" "$T/mux2.v" tb_freeform.v
check "agent error -> exit 3, key redacted" 3 "\[redacted\]" "sk-test-SECRET123" -- env CORDIS_GATEWAY_API_KEY=sk-test-SECRET123 FAKE_AGENT_MODE=error LOGICPILOT_NO_CACHE=1 "$lp" "$T/mux2_bug.v" "$T/tb_mux2.v"
check "transient error retried once" 1 "retrying once" "" -- env FAKE_AGENT_MODE=transient FAKE_STATE="$scratch/transient" LOGICPILOT_NO_CACHE=1 "$lp" "$T/mux2_bug.v" "$T/tb_mux2.v"
check "transient error -> answer used" 1 "line=10 line_check=ok" "" -- env FAKE_AGENT_MODE=transient FAKE_STATE="$scratch/transient2" LOGICPILOT_NO_CACHE=1 "$lp" "$T/mux2_bug.v" "$T/tb_mux2.v"
check "proposal failure tolerated" 1 "exited 1 afterwards" "" -- env FAKE_AGENT_MODE=proposal-fail LOGICPILOT_NO_CACHE=1 "$lp" "$T/mux2_bug.v" "$T/tb_mux2.v"
check "slow model times out" 3 "timed out" "" -- env FAKE_AGENT_MODE=slow LOGICPILOT_AGENT_TIMEOUT=2 LOGICPILOT_NO_CACHE=1 "$lp" "$T/mux2_bug.v" "$T/tb_mux2.v"
check "empty reply -> exit 3" 3 "model=error" "" -- env FAKE_AGENT_MODE=empty LOGICPILOT_NO_CACHE=1 "$lp" "$T/mux2_bug.v" "$T/tb_mux2.v"
check "no key -> no real call" 3 "model=no-key" "" -- env LOGICPILOT_AGENT=cordis-agent LOGICPILOT_NO_CACHE=1 "$lp" "$T/mux2_bug.v" "$T/tb_mux2.v"

echo "parallel runs"
rm -rf "$scratch/cache"
pids=()
for i in 1 2 3 4 5 6; do
  (cd "$E" && env -u CORDIS_GATEWAY_API_KEY LOGICPILOT_AGENT="$fake" XDG_CACHE_HOME="$scratch/cache" \
    FAKE_AGENT_MODE=ok "$lp" "$T/counter4_bug.v" "$T/tb_counter4.v" >"$scratch/par$i.txt" 2>&1) &
  pids+=($!)
done
par_ok=1
for i in "${!pids[@]}"; do
  wait "${pids[$i]}"
  [[ $? == 1 ]] && grep -q "line_check=ok" "$scratch/par$((i + 1)).txt" || par_ok=0
done
(( par_ok )) && pass=$((pass + 1)) && echo "  ok    6 parallel runs" || { fail=$((fail + 1)); failed_names+=("parallel"); echo "  FAIL  parallel runs"; }

after=$(tree_state)
if [[ $before == "$after" ]]; then
  pass=$((pass + 1)); echo "  ok    logicpilot-tests/ untouched by the whole suite"
else
  fail=$((fail + 1)); failed_names+=("tree changed"); echo "  FAIL  files under logicpilot-tests/ changed"
  diff <(echo "$before") <(echo "$after") | head -n 10
fi

echo
echo "passed $pass, failed $fail"
(( fail == 0 )) || { printf 'failed: %s\n' "${failed_names[@]}"; exit 1; }
