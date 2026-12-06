#!/usr/bin/env bash
# run-experiment: bounded synthesis experiment; approved recipes first, then model-proposed recipes
# until the frozen evaluation budget is spent, then the Pareto front of cells vs delay
#
# usage: ./run-experiment.sh <experiment-name>
#        (rerun the same name to resume; it refuses if the frozen inputs changed)
# env:
#   SYNTH_CONSTRAINTS    constraints file (default design/constraints.txt)
#   SYNTH_DRY_RUN=1      print the first proposal prompt instead of calling the model
#   SYNTH_AGENT          command for the model call (default cordis-agent; tests use a fake)
#   SYNTH_AGENT_TIMEOUT  seconds before the model call is stopped (default 240)
#   SYNTH_RESULTS        results folder (default results/)
#   SYNTH_APPROVED       approved recipe folder (default recipes/approved/)
# exit: 0 = finished, 2 = usage or input error, 3 = model call failed (results so far are kept)
set -uo pipefail

here=$(cd "$(dirname "$0")" && pwd)
constraints=${SYNTH_CONSTRAINTS:-$here/design/constraints.txt}
agent=${SYNTH_AGENT:-cordis-agent}
agent_timeout=${SYNTH_AGENT_TIMEOUT:-240}
dry_run=${SYNTH_DRY_RUN:-0}
results_root=${SYNTH_RESULTS:-$here/results}
approved_dir=${SYNTH_APPROVED:-$here/recipes/approved}
# cordis-agent rejects prompts over 8000 chars
PROMPT_LIMIT=7900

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

# runs a command with a time limit (`$1` seconds); exit 124 on timeout
run_limited() {
  local secs=$1 rc
  shift
  if [[ -n $timeout_cmd ]]; then
    "$timeout_cmd" -k 5 "$secs" "$@"
    return
  fi
  perl -e 'alarm shift; exec @ARGV or exit 127' "$secs" "$@"
  rc=$?
  (( rc == 142 )) && rc=124
  return "$rc"
}

die() { echo "error: $*" >&2; exit 2; }

# removes the gateway key from text before it is printed
redact() {
  local text
  text=$(cat)
  if [[ -n ${CORDIS_GATEWAY_API_KEY:-} ]]; then text=${text//"$CORDIS_GATEWAY_API_KEY"/[redacted]}; fi
  printf '%s\n' "$text"
}

# reads `key` from the constraints file (spaces around '=', comments and CRLF line ends allowed)
get() {
  grep -E "^[[:space:]]*$1[[:space:]]*=" "$constraints" | head -n1 | cut -d= -f2- \
    | sed 's/#.*//; s/^[[:space:]]*//; s/[[:space:]]*$//' | tr -d '\r'
}

[[ $# -eq 1 ]] || die "usage: $0 <experiment-name>"
name=$1
[[ $name =~ ^[A-Za-z0-9._-]+$ ]] || die "experiment name may only use letters, digits, '.', '_' and '-'"
[[ -f $constraints ]] || die "constraints file not found: $constraints"
[[ $agent_timeout =~ ^[0-9]+$ && $agent_timeout -gt 0 ]] || die "SYNTH_AGENT_TIMEOUT must be a positive integer"

budget=$(get budget)
max_delay=$(get max_delay)
top=$(get top)
[[ $budget =~ ^[0-9]+$ ]] || die "budget in constraints must be a whole number"
shopt -s nullglob
approved=("$approved_dir"/*.abc)
shopt -u nullglob
(( ${#approved[@]} > 0 )) || die "no approved recipes in $approved_dir"
(( budget >= ${#approved[@]} )) || die "budget ($budget) is smaller than the number of approved recipes (${#approved[@]})"
(( budget <= 50 )) || die "budget ($budget) is above the hard cap of 50 evaluations"
# every approved recipe must pass the allowlist before any budget is spent
for f in "${approved[@]}"; do
  "$here/synth-eval.sh" --validate "$f" >/dev/null 2>&1 \
    || die "approved recipe $(basename "$f") is invalid: $("$here/synth-eval.sh" --validate "$f" 2>&1 | head -n1)"
done

rtl=$(get rtl); lib=$(get library)
[[ $rtl == /* ]] || rtl=$here/$rtl
[[ $lib == /* ]] || lib=$here/$lib

out=$results_root/$name
ledger=$out/ledger.tsv
frozen=$out/frozen.txt

# one run per experiment at a time: mkdir is atomic, and the lock holds the owner's pid
mkdir -p "$results_root" || die "cannot create $results_root"
lock=$results_root/.$name.lock
if ! mkdir "$lock" 2>/dev/null; then
  owner=$(cat "$lock/pid" 2>/dev/null)
  if [[ -n $owner ]] && kill -0 "$owner" 2>/dev/null; then
    die "experiment '$name' is already running (pid $owner)"
  fi
  # the previous run died without cleaning up; take its lock over
  echo "note: removing a stale lock left by pid ${owner:-unknown}"
  rm -rf "$lock"
  mkdir "$lock" 2>/dev/null || die "experiment '$name' is already running"
fi
echo $$ >"$lock/pid"
# pid of the running child (model call or evaluation), stopped too if this run is interrupted
child=""
trap 'rm -rf "$lock"' EXIT
# stops `$1` and its own children (timeout -> model call, or synth-eval -> yosys/abc)
stop_tree() {
  local kid
  for kid in $(pgrep -P "$1" 2>/dev/null); do stop_tree "$kid"; done
  kill -TERM "$1" 2>/dev/null
}
trap '[[ -n $child ]] && stop_tree "$child"; exit 130' INT TERM

# runs a command in the background and waits, so INT/TERM are handled at once, not after it ends
run_child() {
  "$@" &
  child=$!
  wait "$child"
  local rc=$?
  child=""
  return "$rc"
}

# hashes of everything the experiment depends on; the budget lives in the constraints file
freeze_state() {
  (cd "$here" && sha256 "$constraints" "$rtl" "$lib" "$here/lib/cells.v" "${approved[@]}" "$here/synth-eval.sh") \
    | sed "s|$here/||"
}

if [[ -d $out ]]; then
  [[ -f $frozen && -f $ledger ]] || die "$out exists but is not an experiment folder"
  if [[ $(freeze_state) != "$(cat "$frozen")" ]]; then
    echo "error: the frozen inputs changed since experiment '$name' started:" >&2
    diff <(cat "$frozen") <(freeze_state) | sed 's/^/  /' >&2
    die "start a new experiment name instead of changing a running one"
  fi
  echo "resuming experiment $name"
else
  mkdir -p "$out"
  freeze_state >"$frozen"
  printf 'n\tsource\trecipe\tstatus\tequiv\tcells\tarea\tdelay\tfeasible\n' >"$ledger"
  echo "started experiment $name (budget $budget, frozen in $(basename "$frozen"))"
fi

used() { echo $(( $(wc -l <"$ledger") - 1 )); }

# runs synth-eval on `$2` (a recipe file) and appends one ledger row labelled `$1`
evaluate() {
  local source=$1 file=$2 n log line recipe status equiv cells area delay feasible
  n=$(( $(used) + 1 ))
  log=$out/eval-$n
  mkdir -p "$log"
  run_child "$here/synth-eval.sh" "$file" "$log" >"$log/report.txt" 2>&1
  line=$(grep -m1 '^EVAL ' "$log/report.txt")
  recipe=$(grep -m1 '^recipe: ' "$log/report.txt" | cut -d' ' -f2-)
  [[ -z $recipe ]] && recipe=$(sed 's/#.*//' "$file" | tr '\n' ' ' | tr -s ' ' | sed 's/^ //; s/ $//' | cut -c1-200)
  field() { grep -oE "(^| )$1=[^ ]*" <<<"$line" | cut -d= -f2; }
  status=$(field status); equiv=$(field equiv); cells=$(field cells)
  area=$(field area); delay=$(field delay); feasible=$(field feasible)
  printf '%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\n' "$n" "$source" "$recipe" "${status:-TOOL_ERROR}" \
    "${equiv:--}" "${cells:--}" "${area:--}" "${delay:--}" "${feasible:--}" >>"$ledger"
  printf '  #%-2s %-18s %-14s cells=%-4s delay=%-6s %s\n' "$n" "$source" "${status:-TOOL_ERROR}" \
    "${cells:--}" "${delay:--}" "$recipe"
}

# 1) approved recipes (skips ones already in the ledger when resuming)
echo "approved recipes:"
for f in "${approved[@]}"; do
  label="approved:$(basename "$f" .abc)"
  if cut -f2 "$ledger" | grep -qxF "$label"; then continue; fi
  (( $(used) < budget )) || break
  evaluate "$label" "$f"
done

# builds the proposal prompt with at most `$2` of the newest ledger rows
build_prompt() {
  local remaining=$1 rows=$2
  printf '%s\n' "You are choosing the next ABC synthesis recipe in a bounded experiment. Do not run anything; a script evaluates your recipe and checks equivalence."
  printf '\n%s\n' "Design: $top (8-bit ALU), mapped to a small cell library. Objectives: minimize cell count and minimize delay. Constraint: delay <= $max_delay. A result counts only if it is equivalent to the RTL."
  printf '\n%s\n' "Allowed commands, separated by ';' (the script adds strash at the start and after every if):"
  printf '%s\n' "strash, balance, balance -l, rewrite, rewrite -z, rewrite -l, refactor, refactor -z, refactor -l, resub, resub -z, resub -K <4-16>, resub -K <4-16> -N <1-3>, dch, dch -f, dc2, dc2 -l, fraig, ifraig, if -g, if -K <2-6>"
  printf '%s\n' "The last command must be one of: map, map -a, amap. At most 20 commands."
  printf '\n%s\n' "Results so far (n, source, status, cells, area, delay, feasible, recipe):"
  tail -n +2 "$ledger" | tail -n "$rows" | awk -F'\t' '{ printf "%s %s %s cells=%s area=%s delay=%s feasible=%s | %s\n", $1, $2, $4, $6, $7, $8, $9, $3 }'
  printf '\n%s\n' "Remaining evaluations: $remaining (this proposal uses one)."
  printf '%s\n' "Propose ONE recipe that is not already in the table and could add a new point to the Pareto front (fewer cells, or lower delay, than the current points)."
  printf '\n%s\n' "Reply in exactly this format, with nothing before it:"
  printf '%s\n' "RECIPE: <commands separated by ;>"
  printf '%s\n' "REASON: <one sentence>"
}

# 2) model-proposed recipes until the budget is spent; every proposal uses one slot, valid or not
calls=0
model_failed=0
while (( $(used) < budget )); do
  remaining=$(( budget - $(used) ))
  # drop the oldest rows until the prompt fits; the format instructions are never cut
  rows=$(used)
  prompt=$(build_prompt "$remaining" "$rows")
  while (( ${#prompt} > PROMPT_LIMIT && rows > 1 )); do
    rows=$((rows - 1))
    prompt=$(build_prompt "$remaining" "$rows")
  done
  if [[ $dry_run == 1 ]]; then
    echo "[dry run] proposal prompt (${#prompt} chars):"
    printf '%s\n' "$prompt"
    break
  fi
  if [[ $(basename "$agent") == cordis-agent && -z ${CORDIS_GATEWAY_API_KEY:-} ]]; then
    echo "error: CORDIS_GATEWAY_API_KEY is not set in this terminal; approved results are saved, rerun to resume" >&2
    model_failed=1
    break
  fi
  n=$(( $(used) + 1 ))
  echo "asking the model for recipe #$n (budget left: $remaining)"
  run_child run_limited "$agent_timeout" "$agent" "$prompt" >"$out/agent-$n.raw" 2>"$out/agent-$n.err"
  agent_rc=$?
  raw=$(cat "$out/agent-$n.raw")
  rm -f "$out/agent-$n.raw"
  calls=$((calls + 1))
  # the error log may echo the key back; keep only a redacted copy on disk
  redact <"$out/agent-$n.err" >"$out/agent-$n.err.tmp" && mv "$out/agent-$n.err.tmp" "$out/agent-$n.err"
  # cordis-agent prints the reply, then a proposal JSON line and a status line
  reply=$(printf '%s\n' "$raw" | sed '/^{"ok":/,$d')
  printf '%s\n' "$reply" | redact >"$out/proposal-$n.txt"
  recipe_line=$(grep -m1 -iE '^[*_ `]*RECIPE[*_ `]*:' <<<"$reply" | sed -E 's/^[*_ `]*[Rr][Ee][Cc][Ii][Pp][Ee][*_ `]*:[*_ ]*//; s/`//g')
  if [[ -z $reply ]] || { (( agent_rc != 0 )) && [[ -z $recipe_line ]]; }; then
    echo "  model call failed (exit $agent_rc):"
    redact <"$out/agent-$n.err" | tail -n 5 | sed 's/^/    /'
    printf '%s\t%s\t%s\t%s\t-\t-\t-\t-\t-\n' "$n" model "(no reply)" MODEL_ERROR >>"$ledger"
    model_failed=1
    continue
  fi
  if [[ -z $recipe_line ]]; then
    printf '%s\t%s\t%s\t%s\t-\t-\t-\t-\t-\n' "$n" model "(no RECIPE line)" INVALID_RECIPE >>"$ledger"
    echo "  #$n reply had no RECIPE: line (slot used)"
    continue
  fi
  printf '%s\n' "$recipe_line" >"$out/proposal-$n.abc"
  # a recipe already in the ledger wastes the slot instead of re-running it
  norm=$(printf '%s' "$recipe_line" | tr -s ' ' | sed 's/ *; */; /g; s/^ //; s/[ ;]*$//')
  if cut -f3 "$ledger" | grep -qxF "$norm"; then
    printf '%s\t%s\t%s\t%s\t-\t-\t-\t-\t-\n' "$n" model "$norm" DUPLICATE >>"$ledger"
    echo "  #$n repeated an earlier recipe (slot used): $norm"
    continue
  fi
  evaluate model "$out/proposal-$n.abc"
done

# 3) Pareto front over equivalent, feasible results: minimize cells and delay
awk -F'\t' 'NR > 1 && $4 == "OK" && $9 == "yes" { print }' "$ledger" >"$out/ok.tsv"
awk -F'\t' '
  { n[NR] = $1; c[NR] = $6 + 0; d[NR] = $8 + 0; row[NR] = $0 }
  END {
    for (i = 1; i <= NR; i++) {
      dominated = 0
      for (j = 1; j <= NR; j++)
        if (j != i && c[j] <= c[i] && d[j] <= d[i] && (c[j] < c[i] || d[j] < d[i])) dominated = 1
      if (!dominated) print row[i]
    }
  }' "$out/ok.tsv" | sort -t$'\t' -k6,6n >"$out/pareto.tsv"
rm -f "$out/ok.tsv"

{
  echo "# Experiment $name"
  echo
  echo "Design \`$top\`, budget $budget evaluations (used $(used)), delay limit $max_delay."
  echo "Model calls this run: $calls."
  echo
  echo "| # | Source | Status | Equivalent | Cells | Area | Delay | Feasible | Recipe |"
  echo "|---|---|---|---|---|---|---|---|---|"
  tail -n +2 "$ledger" | awk -F'\t' '{ printf "| %s | %s | %s | %s | %s | %s | %s | %s | `%s` |\n", $1, $2, $4, $5, $6, $7, $8, $9, $3 }'
  echo
  echo "## Pareto front (equivalent and feasible; fewer cells vs lower delay)"
  echo
  echo "| # | Source | Cells | Delay | Area | Recipe |"
  echo "|---|---|---|---|---|---|"
  awk -F'\t' '{ printf "| %s | %s | %s | %s | %s | `%s` |\n", $1, $2, $6, $8, $7, $3 }' "$out/pareto.tsv"
  [[ -s $out/pareto.tsv ]] || printf '\nNo result was both equivalent and within max_delay=%s.\n' "$max_delay"
} >"$out/report.md"

echo
echo "pareto front (cells vs delay):"
[[ -s $out/pareto.tsv ]] || echo "  (empty: no result was both equivalent and within max_delay=$max_delay)"
awk -F'\t' '{ printf "  #%-2s %-18s cells=%-4s delay=%-6s %s\n", $1, $2, $6, $8, $3 }' "$out/pareto.tsv"
echo "evaluations used: $(used) of $budget; model calls this run: $calls"
echo "report: ${out#"$here"/}/report.md"
echo "EXPERIMENT name=$name used=$(used) budget=$budget calls=$calls pareto=$(wc -l <"$out/pareto.tsv" | tr -d ' ')"
(( model_failed )) && exit 3
exit 0
