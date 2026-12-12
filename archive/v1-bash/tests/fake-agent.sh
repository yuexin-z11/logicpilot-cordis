#!/usr/bin/env bash
# fake-agent: stands in for cordis-agent in tests; FAKE_AGENT_MODE picks the reply
# modes: good = a new valid recipe each call, dup = an approved recipe again, invalid = a
# disallowed command, bold = markdown around the fields, garbage = no RECIPE line,
# error = exit 1 with the key in stderr, slow = sleep past the timeout
mode=${FAKE_AGENT_MODE:-good}
# one line per call, so tests can count model calls
[[ -n ${FAKE_AGENT_COUNT:-} ]] && echo call >>"$FAKE_AGENT_COUNT"
n=$( [[ -n ${FAKE_AGENT_COUNT:-} ]] && wc -l <"$FAKE_AGENT_COUNT" || echo 1 )
good=("dc2; dch; map" "dch -f; map -a" "rewrite; resub -K 8; dch; map" "balance; dch; amap" "dc2; dc2; map -a")
trailer() { printf '{"ok":true,"local_proposal_id":"fake","manager":"background"}\n\nCordis created reactive evolution proposal fake; APM is managing it in the background.\n'; }
case $mode in
  good)    printf 'RECIPE: %s\nREASON: fake proposal %s\n' "${good[$(( (n - 1) % ${#good[@]} ))]}" "$n"; trailer ;;
  dup)     printf 'RECIPE: dch; map -a\nREASON: repeat\n'; trailer ;;
  invalid) printf 'RECIPE: dch; system rm -rf ~; map\nREASON: hostile\n'; trailer ;;
  bold)    printf '**RECIPE:** `dc2; dch; map`\n**REASON:** markdown\n'; trailer ;;
  garbage) printf 'I would try something area-oriented next.\n'; trailer ;;
  error)   echo "fetch failed: 401 for key ${CORDIS_GATEWAY_API_KEY:-none}" >&2; exit 1 ;;
  slow)    sleep 30; printf 'RECIPE: dch; map\n' ;;
esac
