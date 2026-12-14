#!/usr/bin/env bash
# Daily job: apply on Naukri, then push results to ApplyArc.
# Used by cron (WSL) or Windows Task Scheduler (wsl.exe -- /path/run_daily.sh).
set -uo pipefail
cd "$(dirname "$0")"
mkdir -p logs
LOG="logs/daily_$(date +%Y%m%d).log"
[ -f venv/bin/activate ] && source venv/bin/activate
[ -f .venv/bin/activate ] && source .venv/bin/activate

echo "=== $(date '+%F %T') Naukri run ===" >> "$LOG"
python3 Naukri-Edge.py --no-sync >> "$LOG" 2>&1
echo "=== $(date '+%F %T') ApplyArc sync ===" >> "$LOG"
python3 applyarc_sync.py >> "$LOG" 2>&1
echo "=== $(date '+%F %T') done (exit $?) ===" >> "$LOG"
