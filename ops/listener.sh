#!/usr/bin/env bash
# Token-free listener: runs the deterministic ping and starts an LLM only when the ping says WAKE (exit code 10).
# Run it from cron or a loop on any machine that has this repo, Python 3 and the Alpaca paper keys in its
# environment (APCA_API_KEY_ID / APCA_API_SECRET_KEY). QUIET pings cost no tokens at all.
#   crontab:  35 10-15 * * 1-5  TZ=America/New_York /path/to/agentic-options-fund/ops/listener.sh
cd "$(dirname "$0")/.." || exit 1
out=$(python3 run_desk.py ping 2>&1); code=$?
echo "$(date -Is) $(echo "$out" | head -1)" >> state/desk/listener.log
[ "$code" -ne 10 ] && exit 0
claude -p "DUET_FIN desk wake (paper only). The ping said:
$out
You are the portfolio manager. Run 'python3 ops/docs.py boot portfolio-manager', follow docs/ops/desk-run.md for these reasons, decide yourself, sync the sheet with ops/sheet.py, and end with the debrief (3 lines max)." \
  --allowedTools "Bash,Read,Edit,Agent"
