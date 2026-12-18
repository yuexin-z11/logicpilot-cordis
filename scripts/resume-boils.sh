#!/usr/bin/env bash
# resume-boils: shows or restarts the BOiLS Track A runs (arbiter + max at 200, 10 designs at 100)
# usage: scripts/resume-boils.sh status | start
set -u
cd "$(dirname "$0")/.."
LOG=runs/campaigns/boils-resume.log
LONG="arbiter max"
SHORT="adder,bar,sin,cavlc,ctrl,dec,i2c,int2float,priority,router"

# prints how many finished boils runs campaign `$1` holds
count() { cat "runs/campaigns/$1/summaries.jsonl" 2>/dev/null | grep -c '"method":"boils"'; }

# prints "yes" if design `$1` has a finished 200-eval boils run in the old or its own campaign
long_done() {
  # trackA-fast-boils200 is where driver.sh reruns arbiter and max if the old run died
  cat runs/campaigns/trackA-fast-boils/summaries.jsonl \
      runs/campaigns/trackA-fast-boils200/summaries.jsonl \
      runs/campaigns/trackA-fast-boils200-"$1"/summaries.jsonl 2>/dev/null \
    | grep '"method":"boils"' | grep -q "\"design\":\"$1\"" && echo yes || echo no
}

running() {
  ps -eo args | grep -E "[b]oils_worker|[d]river\.sh|[r]esume-boils\.sh --worker" | wc -l
}

status() {
  echo "processes running: $(running)"
  for d in $LONG; do echo "  $d at 200 evals done: $(long_done "$d")"; done
  echo "  other 10 designs at 100 evals done: $(count trackA-fast-boils100) / 10"
  for f in runs/campaigns/trackA-fast-boils*/ledgers/*-boils-*.jsonl; do
    [ -f "$f" ] || continue
    echo "  ledger $(basename "$f"): $(grep -c '"kind":"eval"' "$f") evals"
  done
  for f in runs/campaigns/trackA-fast-boils/driver.log "$LOG"; do
    [ -f "$f" ] && { echo "last lines of $f:"; tail -n 3 "$f"; }
  done
}

work() {
  echo "$(date -u +%FT%TZ) resume started"
  # each unfinished 200-eval design gets its own campaign, both run side by side
  for d in $LONG; do
    [ "$(long_done "$d")" = yes ] && continue
    echo "$(date -u +%FT%TZ) running $d at 200 evals"
    mkdir -p "runs/campaigns/trackA-fast-boils200-$d"
    python3 -m logicpilot.cli bench-campaign --name "trackA-fast-boils200-$d" --designs "$d" \
      --methods boils --seeds 1 --jobs 1 >/dev/null \
      2>> "runs/campaigns/trackA-fast-boils200-$d/progress.log" &
  done
  wait
  echo "$(date -u +%FT%TZ) running the other 10 designs at 100 evals"
  mkdir -p runs/campaigns/trackA-fast-boils100
  python3 -m logicpilot.cli bench-campaign --name trackA-fast-boils100 --designs "$SHORT" \
    --methods boils --seeds 1 --budgets 25,50,100 --jobs 2 \
    >/dev/null 2>> runs/campaigns/trackA-fast-boils100/progress.log
  echo "$(date -u +%FT%TZ) ALL DONE: boils100 has $(count trackA-fast-boils100) / 10 runs"
}

case "${1:-status}" in
  status) status ;;
  start)
    if [ "$(running)" -gt 0 ]; then
      echo "BOiLS is already running; not starting a second copy"; status; exit 1
    fi
    # detaches so closing the terminal or the agent session does not stop it
    setsid nohup "$0" --worker >> "$LOG" 2>&1 < /dev/null &
    echo "started in the background; log: $LOG" ;;
  --worker) work ;;
  *) echo "usage: $0 status | start"; exit 2 ;;
esac
