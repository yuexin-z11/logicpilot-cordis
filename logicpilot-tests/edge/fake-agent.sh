#!/usr/bin/env bash
# fake-agent: stands in for cordis-agent in tests; FAKE_AGENT_MODE picks the behaviour
# counts calls in $FAKE_AGENT_COUNT so tests can prove the cache skipped the model
[[ -n ${FAKE_AGENT_COUNT:-} ]] && echo call >>"$FAKE_AGENT_COUNT"
line=${FAKE_LINE:-10}
# cordis-agent prints a proposal JSON line and a status line after the answer
trailer() {
  echo '{"ok":true,"local_proposal_id":"test","remote_proposal_id":"prop_test","manager":"background"}'
  echo
  echo "Cordis created reactive evolution proposal test; APM is managing it in the background."
}
case ${FAKE_AGENT_MODE:-ok} in
  ok)
    printf 'VERDICT: FAIL\nLINE: %s\nFIX: assign y = sel ? b : a;\nEXPLANATION: select is inverted.\n' "$line"
    trailer ;;
  bold)
    printf '**VERDICT:** FAIL\n**LINE:** %s\n**FIX:** x\n**EXPLANATION:** y\n' "$line"
    trailer ;;
  pass)
    printf 'VERDICT: PASS\nLINE: 0\nFIX: none\nEXPLANATION: output looks right.\n'
    trailer ;;
  garbage)
    echo "Sure! Here is my analysis of the design in prose with no fields."
    trailer ;;
  wrong-verdict)
    printf 'VERDICT: PASS\nLINE: %s\nFIX: x\nEXPLANATION: y\n' "$line"
    trailer ;;
  bad-line)
    printf 'VERDICT: FAIL\nLINE: 999\nFIX: x\nEXPLANATION: y\n'
    trailer ;;
  error)
    echo "Error: model returned HTTP 401 for key ${CORDIS_GATEWAY_API_KEY:-none}" >&2
    exit 1 ;;
  transient)
    if [[ ! -e ${FAKE_STATE:-/nonexistent} ]]; then
      touch "$FAKE_STATE"
      echo "Error: model returned HTTP 503" >&2
      exit 1
    fi
    printf 'VERDICT: FAIL\nLINE: %s\nFIX: x\nEXPLANATION: recovered after retry.\n' "$line"
    trailer ;;
  proposal-fail)
    printf 'VERDICT: FAIL\nLINE: %s\nFIX: x\nEXPLANATION: y\n' "$line"
    echo "Error: could not reach evolve.cogentive.co" >&2
    exit 1 ;;
  slow)
    sleep 30 ;;
  empty)
    trailer ;;
esac
