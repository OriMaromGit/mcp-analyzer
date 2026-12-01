#!/bin/bash
# One entry point for both cron and manual runs.
#   scripts/run.sh daily     # purge old raw responses, then the daily probe run (capped at 150 calls/day)
#   scripts/run.sh repeat    # weekly noise block: 10 phrasings x 3 repeats
#   scripts/run.sh purge     # delete raw responses older than 24h
set -euo pipefail
cd "$(dirname "$0")/.."
export DATABASE_URL="${DATABASE_URL:-postgresql:///mcp_analyzer}"
mkdir -p log
job="${1:-daily}"
case "$job" in
  daily)  cmd=(mcp-analyzer daily --interval 60) ;;
  repeat) cmd=(mcp-analyzer repeat --times 3 --sample 10 --interval 60) ;;
  purge)  cmd=(mcp-analyzer purge) ;;
  *) echo "usage: $0 daily|repeat|purge" >&2; exit 2 ;;
esac
# Never run two jobs at once (manual + cron overlap would double the call rate).
exec 9>log/.lock
flock -n 9 || { echo "another run is in progress" >&2; exit 1; }
echo "== $(date -u +%FT%TZ) $job" | tee -a "log/$job.log"
"${cmd[@]}" 2>&1 | tee -a "log/$job.log"
