#!/usr/bin/env bash
# run-round: runs logicpilot.sh on a set of designs and saves each report under results/<round>/
#
# usage: ./run-round.sh <round-name> <set>
# sets: new = unseen bug variants (up to 3 model calls; cached answers are reused),
#       repeat = original bugs with the cache off (3 model calls), pass = correct designs (0 calls)
set -euo pipefail

if [[ $# -ne 2 ]]; then
  echo "usage: $0 <round-name> <new|repeat|pass>" >&2
  exit 2
fi
round=$1
set_name=$2

here=$(cd "$(dirname "$0")" && pwd)
tests="$here/logicpilot-tests"

# each entry: <module file>:<testbench file>
case $set_name in
  new)    cases="adder4_bug2.v:tb_adder4.v mux2_bug2.v:tb_mux2.v counter4_bug2.v:tb_counter4.v" ;;
  repeat) cases="adder4_bug.v:tb_adder4.v mux2_bug.v:tb_mux2.v counter4_bug.v:tb_counter4.v" ;;
  pass)   cases="adder4.v:tb_adder4.v mux2.v:tb_mux2.v counter4.v:tb_counter4.v" ;;
  *)      echo "unknown set: $set_name" >&2; exit 2 ;;
esac

out="$here/results/$round"
if [[ -e $out ]]; then
  echo "error: $out already exists; pick a new round name" >&2
  exit 2
fi
mkdir -p "$out"

# sha256sum on Linux, shasum on macOS
if command -v sha256sum >/dev/null 2>&1; then sha256() { sha256sum "$@"; }; else sha256() { shasum -a 256 "$@"; }; fi

# checksums of every input before the round
before=$(cd "$tests" && sha256 ./*.v)

for c in $cases; do
  module=${c%%:*}
  tb=${c##*:}
  log="$out/${module%.v}.txt"
  echo ">>> $module"
  # keep going if one case errors, so the round still finishes; repeat rounds skip the cache
  if [[ $set_name == repeat ]]; then
    LOGICPILOT_NO_CACHE=1 "$here/logicpilot.sh" "$tests/$module" "$tests/$tb" 2>&1 | tee "$log" || true
  else
    "$here/logicpilot.sh" "$tests/$module" "$tests/$tb" 2>&1 | tee "$log" || true
  fi
  echo
done

after=$(cd "$tests" && sha256 ./*.v)
{
  echo "round: $round  set: $set_name  date: $(date +%Y-%m-%dT%H:%M:%S%z)"
  if [[ $before == "$after" ]]; then
    echo "all inputs unchanged"
  else
    echo "WARNING: some input files changed"
  fi
  score=0
  graded=0
  calls=0
  for c in $cases; do
    module=${c%%:*}
    f="$out/${module%.v}.txt"
    status=$(grep -m1 '^LOGICPILOT ' "$f" || echo 'LOGICPILOT result=? kind=? model=?')
    result=$(grep -oE 'result=[A-Z?]+ kind=[A-Z_?]+' <<<"$status")
    model=$(grep -oE 'model=[a-z?-]+' <<<"$status")
    [[ $model == model=called ]] && calls=$((calls + 1))
    grade=""
    # grade: model's LINE: must equal the answer key's faulty line number
    key=$(grep -F "$module|" "$tests/answers.txt" | cut -d'|' -f2- || true)
    if [[ -n $key ]]; then
      want=$(grep -nF "$key" "$tests/$module" | head -n1 | cut -d: -f1)
      got=$(grep -oE ' line=[0-9]+' <<<"$status" | grep -oE '[0-9]+' || true)
      graded=$((graded + 1))
      if [[ -n $got && $got == "$want" ]]; then
        grade="CORRECT (line $got)"
        score=$((score + 1))
      else
        grade="WRONG (said ${got:-none}, bug on line $want)"
      fi
    fi
    printf '%-16s %-36s %-14s %s\n' "${module%.v}" "$result" "$model" "$grade"
  done
  if (( graded > 0 )); then echo "score: $score of $graded faulty lines found"; fi
  echo "real model calls this round: $calls"
} | tee "$out/summary.txt"
