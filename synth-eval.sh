#!/usr/bin/env bash
# synth-eval: synthesizes the design with one ABC recipe, proves equivalence and measures cells and delay
#
# usage: ./synth-eval.sh <recipe file> [output dir]
#        ./synth-eval.sh --check <netlist.blif>     (equivalence check only)
# env:
#   SYNTH_CONSTRAINTS    constraints file (default design/constraints.txt)
#   SYNTH_TIMEOUT        seconds per tool run (default 120)
# exit: 0 = equivalent, 1 = NOT equivalent, 2 = invalid recipe or input, 3 = tool error or timeout
# the last line is always machine-readable: EVAL status=... equiv=... cells=... area=... delay=...
set -uo pipefail

here=$(cd "$(dirname "$0")" && pwd)
constraints=${SYNTH_CONSTRAINTS:-$here/design/constraints.txt}
tool_timeout=${SYNTH_TIMEOUT:-120}
# max commands and characters in one recipe
MAX_CMDS=20
MAX_CHARS=300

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

# prints the machine-readable line for an early stop, then exits with `$1`
finish() {
  local rc=$1 status=$2
  echo "EVAL status=$status equiv=- cells=- area=- delay=- feasible=-"
  exit "$rc"
}

# reads `key` from the constraints file
get() { grep -E "^$1=" "$constraints" | head -n1 | cut -d= -f2- | sed 's/[[:space:]]*#.*//; s/[[:space:]]*$//'; }

# ABC commands a recipe may use; mappers are only allowed as the last command
# strash/balance/rewrite/refactor/resub/dch/dc2/fraig restructure the AIG; if -g / if -K map to SOPs or LUTs
allowed_cmd='^(strash|balance|balance -l|rewrite|rewrite -z|rewrite -l|rewrite -z -l|refactor|refactor -z|refactor -l|refactor -z -l|resub|resub -z|resub -K ([4-9]|1[0-6])|resub -K ([4-9]|1[0-6]) -N [1-3]|resub -z -K ([4-9]|1[0-6])|dch|dch -f|dc2|dc2 -l|fraig|ifraig|if -g|if -K [2-6])$'
allowed_mapper='^(map|map -a|amap)$'

# checks recipe text and prints it normalized as "cmd; cmd; mapper", or an error on stderr
validate_recipe() {
  local text cmds=() c i n
  # drop comments, join lines, split on ';'
  text=$(sed 's/#.*//' | tr '\n' ';')
  if (( ${#text} > MAX_CHARS * 2 )); then echo "recipe is longer than $MAX_CHARS characters" >&2; return 1; fi
  IFS=';' read -r -a raw <<<"$text"
  for c in "${raw[@]}"; do
    # collapse spaces and trim
    c=$(printf '%s' "$c" | tr -s ' \t' '  ' | sed 's/^ //; s/ $//')
    [[ -z $c ]] && continue
    cmds+=("$c")
  done
  n=${#cmds[@]}
  if (( n == 0 )); then echo "recipe is empty" >&2; return 1; fi
  if (( n > MAX_CMDS )); then echo "recipe has $n commands (max $MAX_CMDS)" >&2; return 1; fi
  for (( i = 0; i < n; i++ )); do
    c=${cmds[i]}
    if (( i == n - 1 )); then
      [[ $c =~ $allowed_mapper ]] || { echo "last command must be map, map -a or amap (got: $c)" >&2; return 1; }
    else
      if [[ $c =~ $allowed_mapper ]]; then echo "mapper must be the last command (got $c at position $(( i + 1 )))" >&2; return 1; fi
      [[ $c =~ $allowed_cmd ]] || { echo "command not allowed: $c" >&2; return 1; }
    fi
  done
  local out=${cmds[0]}
  for (( i = 1; i < n; i++ )); do out+="; ${cmds[i]}"; done
  if (( ${#out} > MAX_CHARS )); then echo "recipe is longer than $MAX_CHARS characters" >&2; return 1; fi
  printf '%s\n' "$out"
}

# turns a normalized recipe into the ABC script: strash first, and strash after every if (which
# leaves a SOP/LUT network); no strash before the mapper, so choices from dch/dch -f survive
abc_script() {
  local r=$1 out="strash" c last=strash
  IFS=';' read -r -a parts <<<"$r"
  for c in "${parts[@]}"; do
    c=$(printf '%s' "$c" | sed 's/^ //; s/ $//')
    # skip a strash that would repeat the one just added
    [[ $c == strash && $last == strash ]] && continue
    out+="; $c"
    last=$c
    if [[ $c == if* ]]; then out+="; strash"; last=strash; fi
  done
  printf '%s\n' "$out"
}

for t in yosys yosys-abc; do
  command -v "$t" >/dev/null 2>&1 || { echo "error: $t is not installed (it comes with Yosys)" >&2; finish 2 INPUT_ERROR; }
done
[[ -f $constraints ]] || { echo "error: constraints file not found: $constraints" >&2; finish 2 INPUT_ERROR; }
[[ $tool_timeout =~ ^[0-9]+$ && $tool_timeout -gt 0 ]] || { echo "error: SYNTH_TIMEOUT must be a positive integer" >&2; finish 2 INPUT_ERROR; }

top=$(get top)
rtl=$(get rtl)
lib=$(get library)
max_delay=$(get max_delay)
[[ $rtl == /* ]] || rtl=$here/$rtl
[[ $lib == /* ]] || lib=$here/$lib
cells_v=$here/lib/cells.v
[[ $top =~ ^[A-Za-z_][A-Za-z0-9_]*$ ]] || { echo "error: bad top module name in constraints: $top" >&2; finish 2 INPUT_ERROR; }
for f in "$rtl" "$lib" "$cells_v"; do
  [[ -f $f && -s $f ]] || { echo "error: missing or empty file: $f" >&2; finish 2 INPUT_ERROR; }
done
[[ $max_delay =~ ^[0-9]+([.][0-9]+)?$ ]] || { echo "error: max_delay must be a number" >&2; finish 2 INPUT_ERROR; }

# all tool output goes here, never next to the inputs
work=$(mktemp -d "${TMPDIR:-/tmp}/synth-eval.XXXXXX") || finish 3 TOOL_ERROR
trap 'rm -rf "$work"' EXIT
trap 'exit 130' INT TERM

# proves the netlist at `$1` matches the RTL with a Yosys SAT miter; prints PASS or FAIL
yosys_equiv() {
  ( cd "$work" && run_limited "$tool_timeout" yosys -q -p "
    read_verilog $(printf '%q' "$rtl"); prep -top $top -flatten; splitnets -ports; rename $top gold; design -stash gold
    read_verilog $(printf '%q' "$cells_v"); read_blif $(printf '%q' "$1"); hierarchy -top $top; flatten; rename $top gate; design -stash gate
    design -copy-from gold -as gold gold; design -copy-from gate -as gate gate
    miter -equiv -flatten -make_assert gold gate miter; hierarchy -top miter
    sat -verify -prove-asserts miter" ) >"$work/yosys-equiv.log" 2>&1
  local rc=$?
  if (( rc == 0 )); then echo PASS
  elif grep -q 'proof did fail' "$work/yosys-equiv.log"; then echo FAIL
  elif (( rc == 124 )); then echo TIMEOUT
  else echo ERROR
  fi
}

# rtl -> generic gates (blif) for ABC; also the reference for ABC's cec
make_gold() {
  ( cd "$work" && run_limited "$tool_timeout" yosys -q -p "
    read_verilog $(printf '%q' "$rtl"); synth -top $top -flatten -noabc; write_blif gold.blif" ) >"$work/yosys-synth.log" 2>&1
}

if [[ ${1:-} == --check ]]; then
  [[ $# -eq 2 && -f $2 ]] || { echo "usage: $0 --check <netlist.blif>" >&2; finish 2 INPUT_ERROR; }
  netlist=$(cd "$(dirname "$2")" && pwd)/$(basename "$2")
  make_gold || { echo "error: yosys could not read the RTL" >&2; sed 's/^/  /' "$work/yosys-synth.log" | tail -n 5; finish 3 TOOL_ERROR; }
  cec=$( (cd "$work" && run_limited "$tool_timeout" yosys-abc -c "read_genlib $(printf '%q' "$lib"); read_blif $(printf '%q' "$netlist"); cec gold.blif") 2>&1 )
  if grep -q 'are equivalent' <<<"$cec"; then abc_cec=PASS; elif grep -q 'NOT EQUIVALENT' <<<"$cec"; then abc_cec=FAIL; else abc_cec=ERROR; fi
  ysat=$(yosys_equiv "$netlist")
  echo "equivalence: abc_cec=$abc_cec yosys_sat=$ysat"
  if [[ $abc_cec == PASS && $ysat == PASS ]]; then
    echo "EVAL status=OK equiv=PASS cells=- area=- delay=- feasible=-"; exit 0
  elif [[ $abc_cec == FAIL || $ysat == FAIL ]]; then
    echo "EVAL status=NOT_EQUIVALENT equiv=FAIL cells=- area=- delay=- feasible=-"; exit 1
  fi
  echo "EVAL status=TOOL_ERROR equiv=- cells=- area=- delay=- feasible=-"; exit 3
fi

if [[ $# -lt 1 || $# -gt 2 ]]; then
  echo "usage: $0 <recipe file> [output dir]" >&2
  finish 2 USAGE
fi
recipe_file=$1
out_dir=${2:-}
[[ -f $recipe_file && -r $recipe_file ]] || { echo "error: recipe file not found: $recipe_file" >&2; finish 2 INPUT_ERROR; }

if ! recipe=$(validate_recipe <"$recipe_file" 2>"$work/validate.err"); then
  echo "recipe rejected: $(cat "$work/validate.err")"
  finish 2 INVALID_RECIPE
fi
script=$(abc_script "$recipe")

# hashes of every input, compared after the run
inputs=("$rtl" "$lib" "$cells_v" "$constraints")
before=$(sha256 "${inputs[@]}")

echo "=== synth-eval: $top ==="
echo "recipe: $recipe"
echo "abc:    $script"

if ! make_gold; then
  echo "error: yosys could not synthesize the RTL" >&2
  sed 's/^/  /' "$work/yosys-synth.log" | tail -n 10 >&2
  finish 3 TOOL_ERROR
fi

abc_out=$( (cd "$work" && run_limited "$tool_timeout" yosys-abc -c "read_genlib $(printf '%q' "$lib"); read_blif gold.blif; $script; print_stats; write_blif mapped.blif; cec gold.blif") 2>&1 )
abc_rc=$?
printf '%s\n' "$abc_out" >"$work/abc.log"
if (( abc_rc == 124 )); then echo "error: ABC did not finish within ${tool_timeout}s" >&2; finish 3 TIMEOUT; fi
if [[ ! -s $work/mapped.blif ]] || grep -qiE '^\*\*|error|unknown command' <<<"$abc_out"; then
  echo "error: ABC failed on this recipe:" >&2
  grep -iE 'error|unknown|cannot' <<<"$abc_out" | head -n 5 | sed 's/^/  /' >&2
  finish 3 TOOL_ERROR
fi

# cells = gate instances in the mapped netlist; area and delay from ABC's mapped-network stats
cells=$(grep -c '^\.gate ' "$work/mapped.blif")
area=$(grep -oE 'area *= *[0-9.]+' <<<"$abc_out" | tail -n1 | grep -oE '[0-9.]+$')
delay=$(grep -oE 'delay *= *[0-9.]+' <<<"$abc_out" | tail -n1 | grep -oE '[0-9.]+$')
if grep -q 'are equivalent' <<<"$abc_out"; then abc_cec=PASS; elif grep -q 'NOT EQUIVALENT' <<<"$abc_out"; then abc_cec=FAIL; else abc_cec=ERROR; fi
ysat=$(yosys_equiv "$work/mapped.blif")

feasible=no
if [[ -n $delay ]] && awk -v d="$delay" -v m="$max_delay" 'BEGIN { exit !(d <= m) }'; then feasible=yes; fi

after=$(sha256 "${inputs[@]}")
integrity=1
[[ $before == "$after" ]] || { integrity=0; echo "WARNING: an input file changed during the run"; }

echo "equivalence: abc_cec=$abc_cec yosys_sat=$ysat"
echo "cells: $cells   area: ${area:-?}   delay: ${delay:-?} (max $max_delay, feasible: $feasible)"

if [[ -n $out_dir ]]; then
  mkdir -p "$out_dir"
  cp "$work/mapped.blif" "$out_dir/mapped.blif"
  cp "$work/abc.log" "$out_dir/abc.log"
  cp "$work/yosys-equiv.log" "$out_dir/yosys-equiv.log"
  printf '%s\n' "$recipe" >"$out_dir/recipe.abc"
fi

if [[ $abc_cec == PASS && $ysat == PASS ]]; then
  status=OK; equiv=PASS; rc=0
elif [[ $abc_cec == FAIL || $ysat == FAIL ]]; then
  status=NOT_EQUIVALENT; equiv=FAIL; rc=1
else
  status=TOOL_ERROR; equiv=-; rc=3
fi
echo "EVAL status=$status equiv=$equiv cells=$cells area=${area:--} delay=${delay:--} feasible=$feasible integrity=$integrity"
exit "$rc"
