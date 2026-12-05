#!/usr/bin/env bash
# test-synth: edge-case checks for synth-eval.sh and run-experiment.sh with a fake model (no real calls)
#
# usage: ./test-synth.sh
set -uo pipefail

here=$(cd "$(dirname "$0")" && pwd)
ev=$here/synth-eval.sh
ex=$here/run-experiment.sh
fake=$here/tests/fake-agent.sh
scratch=$(mktemp -d "${TMPDIR:-/tmp}/test-synth.XXXXXX")
trap 'rm -rf "$scratch"' EXIT
pass=0
fail=0

# sha256sum on Linux, shasum on macOS (xargs needs a real command, not a function)
if command -v sha256sum >/dev/null 2>&1; then sha_cmd=(sha256sum); else sha_cmd=(shasum -a 256); fi

# runs `cmd` and checks its exit code, a pattern that must appear and one that must not
# usage: check <name> <exit> <must-match> <must-not-match> -- cmd...
check() {
  local name=$1 want_rc=$2 must=$3 mustnot=$4 out rc problems=()
  shift 5
  out=$("$@" 2>&1)
  rc=$?
  [[ $rc == "$want_rc" ]] || problems+=("exit $rc, wanted $want_rc")
  if [[ -n $must ]] && ! grep -qE -- "$must" <<<"$out"; then problems+=("missing /$must/"); fi
  if [[ -n $mustnot ]] && grep -qE -- "$mustnot" <<<"$out"; then problems+=("found /$mustnot/"); fi
  if (( ${#problems[@]} == 0 )); then
    pass=$((pass + 1)); printf '  ok    %s\n' "$name"
  else
    fail=$((fail + 1)); printf '  FAIL  %s: %s\n' "$name" "${problems[*]}"
    printf '%s\n' "$out" | tail -n 8 | sed 's/^/          | /'
  fi
}

# checks a plain condition; usage: assert <name> <test...>
assert() {
  local name=$1
  shift
  if "$@"; then pass=$((pass + 1)); printf '  ok    %s\n' "$name"
  else fail=$((fail + 1)); printf '  FAIL  %s\n' "$name"; fi
}

# writes `$2` to a recipe file named `$1` in the scratch folder and prints its path
recipe() { printf '%s\n' "$2" >"$scratch/$1.abc"; printf '%s' "$scratch/$1.abc"; }

# constraints copy with a different budget (`$1`) and delay limit (`$2`)
constraints() {
  sed -e "s/^budget=.*/budget=$1/" -e "s/^max_delay=.*/max_delay=${2:-30}/" "$here/design/constraints.txt" >"$scratch/c-$1-${2:-30}.txt"
  printf '%s' "$scratch/c-$1-${2:-30}.txt"
}

calls() { if [[ -f $scratch/count ]]; then wc -l <"$scratch/count" | tr -d ' '; else echo 0; fi; }

# runs an experiment with the fake model; usage: exp <mode> <name> <constraints> [extra env...]
exp() {
  local mode=$1 name=$2 c=$3
  shift 3
  env -u CORDIS_GATEWAY_API_KEY SYNTH_RESULTS="$scratch/results" SYNTH_AGENT="$fake" \
    FAKE_AGENT_MODE="$mode" FAKE_AGENT_COUNT="$scratch/count" SYNTH_CONSTRAINTS="$c" "$@" "$ex" "$name"
}

# hashes of every committed input, to prove the suite writes nothing there
tree_state() { (cd "$here" && find design lib recipes tests -type f -print0 | sort -z | xargs -0 "${sha_cmd[@]}") }
before=$(tree_state)

echo "approved recipes"
for f in "$here"/recipes/approved/*.abc; do
  check "$(basename "$f" .abc) is equivalent" 0 "status=OK equiv=PASS cells=[0-9]+ area=[0-9.]+ delay=[0-9.]+" "" -- "$ev" "$f"
done
check "both checkers agree" 0 "abc_cec=PASS yosys_sat=PASS" "" -- "$ev" "$here/recipes/approved/area.abc"

echo "recipe allowlist"
check "shell command rejected" 2 "INVALID_RECIPE" "status=OK" -- "$ev" "$(recipe sys 'dch; system touch pwned; map')"
check "command substitution rejected" 2 "INVALID_RECIPE" "" -- "$ev" "$(recipe sub '$(touch pwned); map')"
check "file write rejected" 2 "command not allowed: write_blif" "" -- "$ev" "$(recipe wr 'dch; write_blif out.blif; map')"
check "script include rejected" 2 "command not allowed: source" "" -- "$ev" "$(recipe src 'source x.abc; map')"
check "pipe and redirect rejected" 2 "INVALID_RECIPE" "" -- "$ev" "$(recipe pipe 'dch > x; map')"
check "mapper not last rejected" 2 "mapper must be the last command" "" -- "$ev" "$(recipe mid 'dch; map; dch')"
check "missing mapper rejected" 2 "last command must be map" "" -- "$ev" "$(recipe nomap 'dch; dc2')"
check "empty recipe rejected" 2 "recipe is empty" "" -- "$ev" "$(recipe empty '# only a comment')"
check "out-of-range option rejected" 2 "command not allowed: if -K 9" "" -- "$ev" "$(recipe k9 'if -K 9; map')"
check "21 commands rejected" 2 "max 20" "" -- "$ev" "$(recipe long "$(printf 'balance; %.0s' {1..20})map")"
check "spacing normalized" 0 "recipe: rewrite -z; dch; amap" "" -- "$ev" "$(recipe sp '  rewrite   -z ;dch;  amap  ')"
check "comments and newlines allowed" 0 "recipe: dch; map" "" -- "$ev" "$(printf '# c\ndch\nmap\n' >"$scratch/nl.abc"; echo "$scratch/nl.abc")"
check "if gets a strash after it" 0 "abc: +strash; if -K 4; strash; map" "" -- "$ev" "$(recipe lut 'if -K 4; map')"
assert "nothing was created by hostile recipes" test ! -e "$here/pwned" -a ! -e "$here/out.blif" -a ! -e "$here/x"

echo "equivalence checking"
"$ev" "$here/recipes/approved/area.abc" "$scratch/good" >/dev/null 2>&1
check "--check passes the mapped netlist" 0 "status=OK equiv=PASS" "" -- "$ev" --check "$scratch/good/mapped.blif"
# swap one gate for its complement, e.g. XOR2 -> XNOR2
awk '!done && /^\.gate XOR2 / { sub(/XOR2/, "XNOR2"); done = 1 } { print }' "$scratch/good/mapped.blif" >"$scratch/broken.blif"
check "--check catches a flipped gate" 1 "status=NOT_EQUIVALENT" "status=OK" -- "$ev" --check "$scratch/broken.blif"
check "both checkers catch it" 1 "abc_cec=FAIL yosys_sat=FAIL" "" -- "$ev" --check "$scratch/broken.blif"
grep -v '^\.gate' "$scratch/good/mapped.blif" | head -n 4 >"$scratch/cut.blif"
check "truncated netlist is not a pass" 3 "TOOL_ERROR|NOT_EQUIVALENT" "status=OK" -- "$ev" --check "$scratch/cut.blif"

echo "inputs and constraints"
check "missing recipe file" 2 "recipe file not found" "" -- "$ev" "$scratch/nope.abc"
check "missing constraints" 2 "constraints file not found" "" -- env SYNTH_CONSTRAINTS="$scratch/none.txt" "$ev" "$here/recipes/approved/area.abc"
sed 's/^top=.*/top=alu8; rm -rf x/' "$here/design/constraints.txt" >"$scratch/badtop.txt"
check "bad top name" 2 "bad top module name" "" -- env SYNTH_CONSTRAINTS="$scratch/badtop.txt" "$ev" "$here/recipes/approved/area.abc"
check "bad timeout value" 2 "SYNTH_TIMEOUT" "" -- env SYNTH_TIMEOUT=abc "$ev" "$here/recipes/approved/area.abc"
check "tight delay limit marks infeasible" 0 "feasible=no" "" -- env SYNTH_CONSTRAINTS="$(constraints 6 5)" "$ev" "$here/recipes/approved/area.abc"

echo "other designs and file formats"
fx=$here/tests/fixtures
# constraints for fixture design `$2` with top `$1`
design() { sed -e "s|^top=.*|top=$1|" -e "s|^rtl=.*|rtl=$2|" "$here/design/constraints.txt" >"$scratch/d-$1.txt"; printf '%s' "$scratch/d-$1.txt"; }
area_recipe=$here/recipes/approved/area.abc
check "other design, spaces in path" 0 "status=OK equiv=PASS" "" -- env SYNTH_CONSTRAINTS="$(design mul4 "$fx/dir with space/mul4.v")" "$ev" "$area_recipe"
check "SystemVerilog .sv" 0 "status=OK equiv=PASS" "" -- env SYNTH_CONSTRAINTS="$(design sv1 "$fx/sv1.sv")" "$ev" "$area_recipe"
check "hierarchy and parameters" 0 "status=OK equiv=PASS" "" -- env SYNTH_CONSTRAINTS="$(design top2 "$fx/top2.v")" "$ev" "$area_recipe"
check "constant outputs -> delay 0" 0 "status=OK equiv=PASS cells=[0-9]+ area=[0-9.]+ delay=0.00 feasible=yes" "" -- env SYNTH_CONSTRAINTS="$(design konst "$fx/konst.v")" "$ev" "$area_recipe"
check "flip-flops rejected" 2 "SEQUENTIAL_UNSUPPORTED" "status=OK" -- env SYNTH_CONSTRAINTS="$(design cnt "$fx/cnt.v")" "$ev" "$area_recipe"
check "inferred latch rejected" 2 "SEQUENTIAL_UNSUPPORTED" "status=OK" -- env SYNTH_CONSTRAINTS="$(design lat "$fx/lat.v")" "$ev" "$area_recipe"
check "RTL syntax error shown" 3 "ERROR: syntax error" "status=OK" -- env SYNTH_CONSTRAINTS="$(design bad "$fx/bad.v")" "$ev" "$area_recipe"
check "top not found shown" 3 "Module .nosuch. not found" "" -- env SYNTH_CONSTRAINTS="$(design nosuch "$here/design/alu8.v")" "$ev" "$area_recipe"
cp "$here/design/alu8.v" "$scratch/alu8.txt"
check "rtl must be .v or .sv" 2 "must be a .v or .sv file" "" -- env SYNTH_CONSTRAINTS="$(design alu8 "$scratch/alu8.txt")" "$ev" "$area_recipe"
printf 'dch; map -a\r\n' >"$scratch/crlf.abc"
check "CRLF recipe accepted" 0 "recipe: dch; map -a$" "" -- "$ev" "$scratch/crlf.abc"
sed 's/$/\r/' "$here/design/constraints.txt" >"$scratch/crlf.txt"
check "CRLF constraints accepted" 0 "status=OK" "" -- env SYNTH_CONSTRAINTS="$scratch/crlf.txt" "$ev" "$area_recipe"
sed 's/^max_delay=/max_delay = /' "$here/design/constraints.txt" >"$scratch/sp.txt"
check "spaces around = accepted" 0 "max 30" "" -- env SYNTH_CONSTRAINTS="$scratch/sp.txt" "$ev" "$area_recipe"
grep -v '^library=' "$here/design/constraints.txt" >"$scratch/nolib.txt"
check "missing key named" 2 "missing 'library='" "" -- env SYNTH_CONSTRAINTS="$scratch/nolib.txt" "$ev" "$area_recipe"
printf 'dch\342\200\213; map\n' >"$scratch/zw.abc"
check "non-ASCII recipe rejected" 2 "plain ASCII" "" -- "$ev" "$scratch/zw.abc"
head -c 512 /dev/urandom >"$scratch/bin.abc"
check "binary recipe rejected" 2 "plain ASCII" "warning" -- "$ev" "$scratch/bin.abc"
check "--validate accepts a good recipe" 0 "status=VALID" "" -- "$ev" --validate "$area_recipe"
check "--validate rejects a bad one" 2 "INVALID_RECIPE" "" -- "$ev" --validate "$scratch/zw.abc"

echo "experiments (fake model)"
c6=$(constraints 6)
check "full run spends the budget exactly" 0 "used=6 budget=6 calls=3" "" -- exp good e1 "$c6"
assert "ledger has budget rows" test "$(( $(wc -l <"$scratch/results/e1/ledger.tsv") - 1 ))" -eq 6
assert "3 model calls for 3 open slots" test "$(calls)" -eq 3
# every Pareto row is equivalent and feasible, and none is dominated by another OK row
pareto_ok() {
  awk -F'\t' '$4 != "OK" || $5 != "PASS" || $9 != "yes" { bad = 1 } END { exit bad }' "$scratch/results/e1/pareto.tsv" &&
  awk -F'\t' 'NR == FNR { c[NR] = $6; d[NR] = $8; n = NR; next }
    FNR > 1 && $4 == "OK" && $9 == "yes" { for (i = 1; i <= n; i++) if ($6 + 0 <= c[i] + 0 && $8 + 0 <= d[i] + 0 && ($6 + 0 < c[i] + 0 || $8 + 0 < d[i] + 0)) bad = 1 }
    END { exit bad }' "$scratch/results/e1/pareto.tsv" "$scratch/results/e1/ledger.tsv"
}
assert "Pareto front is equivalent, feasible and non-dominated" pareto_ok
assert "report written" grep -q "## Pareto front" "$scratch/results/e1/report.md"
check "rerun spends nothing more" 0 "used=6 budget=6 calls=0" "" -- exp good e1 "$c6"
assert "still 3 model calls in total" test "$(calls)" -eq 3
check "changed inputs refused on resume" 2 "frozen inputs changed" "" -- exp good e1 "$(constraints 7)"
check "budget below approved count" 2 "smaller than the number of approved" "" -- exp good e2 "$(constraints 2)"
check "budget above hard cap" 2 "hard cap" "" -- exp good e3 "$(constraints 51)"
check "bad experiment name" 2 "may only use" "" -- exp good "../escape" "$c6"
c4=$(constraints 4)
check "duplicate recipe uses the slot" 0 "repeated an earlier recipe" "" -- exp dup e4 "$c4"
assert "duplicate logged, not re-run" awk -F'\t' '$1 == 4 && $2 == "model" && $3 == "dch; map -a" && $4 == "DUPLICATE" { f = 1 } END { exit !f }' "$scratch/results/e4/ledger.tsv"
check "hostile proposal rejected" 0 "INVALID_RECIPE" "" -- exp invalid e5 "$c4"
assert "hostile proposal did nothing" test ! -e "$HOME/pwned"
check "markdown fields accepted" 0 "model +OK +cells=" "" -- exp bold e6 "$c4"
check "reply without RECIPE uses the slot" 0 "no RECIPE: line" "" -- exp garbage e7 "$c4"
check "agent error -> exit 3, key redacted" 3 "model call failed" "sk-test-secret" -- exp error e8 "$c4" CORDIS_GATEWAY_API_KEY=sk-test-secret
assert "key not written to result files" bash -c "! grep -rq sk-test-secret '$scratch/results/e8'"
check "slow model times out" 3 "model call failed" "" -- exp slow e9 "$c4" SYNTH_AGENT_TIMEOUT=2
check "no key -> no real call" 3 "CORDIS_GATEWAY_API_KEY is not set" "asking the model" -- exp good e10 "$c4" SYNTH_AGENT=cordis-agent
check "dry run prints prompt only" 0 "RECIPE: <commands separated by ;>" "asking the model" -- exp good e11 "$c4" SYNTH_DRY_RUN=1
check "prompt lists the results" 0 "approved:area OK cells=275" "" -- exp good e12 "$c4" SYNTH_DRY_RUN=1
check "budget = approved -> no model calls" 0 "calls=0 pareto=3" "asking the model" -- exp good e13 "$(constraints 3)"
check "nothing feasible -> empty front" 0 "pareto=0" "" -- exp good e14 "$(constraints 4 5)"
assert "empty front explained in report" grep -q "No result was both equivalent" "$scratch/results/e14/report.md"
mkdir -p "$scratch/badapproved"
cp "$here"/recipes/approved/*.abc "$scratch/badapproved/"
printf 'dch; write_blif x; map\n' >"$scratch/badapproved/zz-bad.abc"
check "invalid approved recipe stops before spending" 2 "approved recipe zz-bad.abc is invalid" "approved recipes:" -- \
  exp good e15 "$(constraints 6)" SYNTH_APPROVED="$scratch/badapproved"
assert "no experiment folder for the refused run" test ! -d "$scratch/results/e15"

echo "concurrency and interrupts"
cc=$(constraints 6)
# two runs of the same experiment at once: one must refuse, the ledger must stay clean
exp good same "$cc" >"$scratch/same1.out" 2>&1 &
exp good same "$cc" >"$scratch/same2.out" 2>&1 &
wait
assert "second concurrent run refused" grep -q "already running" "$scratch/same1.out" "$scratch/same2.out"
assert "ledger numbered 1..6 with no repeats" test "$(cut -f1 "$scratch/results/same/ledger.tsv" | tail -n +2 | tr '\n' ' ')" == "1 2 3 4 5 6 "
assert "no lock left behind" test ! -e "$scratch/results/.same.lock"
mkdir -p "$scratch/results/.stale.lock"
echo 999999 >"$scratch/results/.stale.lock/pid"
check "stale lock is taken over" 0 "removing a stale lock" "" -- exp good stale "$cc"
# interrupt during a slow model call, then resume
exp slow intr "$cc" SYNTH_AGENT_TIMEOUT=60 >"$scratch/intr.out" 2>&1 &
for _ in $(seq 120); do grep -q 'asking the model' "$scratch/intr.out" 2>/dev/null && break; sleep 0.25; done
sleep 0.5
ipid=$(cat "$scratch/results/.intr.lock/pid" 2>/dev/null)
kill -TERM "$ipid" 2>/dev/null
for _ in $(seq 50); do kill -0 "$ipid" 2>/dev/null || break; sleep 0.1; done
sleep 1
assert "interrupted run stops within 5 s" bash -c "! kill -0 '$ipid' 2>/dev/null"
assert "interrupt leaves no model process" test "$(ps -eo args= | awk -v f="$fake" '$2 == f' | wc -l)" -eq 0
assert "interrupt removes the lock" test ! -e "$scratch/results/.intr.lock"
assert "interrupted slot not counted" test "$(( $(wc -l <"$scratch/results/intr/ledger.tsv") - 1 ))" -eq 3
check "resume after interrupt finishes" 0 "used=6 budget=6" "" -- exp good intr "$cc"

after=$(tree_state)
assert "design/, lib/, recipes/ and tests/ untouched by the whole suite" test "$before" == "$after"

echo
echo "passed $pass, failed $fail"
(( fail == 0 ))
