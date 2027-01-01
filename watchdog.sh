#!/usr/bin/env bash
# Called every 5 min from the always-running crypto loop: makes sure the stock (9:15-15:30) and
# MCX evening (15:35-23:25) loops are running on weekdays, because GitHub's own schedules arrive late or not at all.
dow=$(TZ=Asia/Kolkata date +%u); hm=$(TZ=Asia/Kolkata date +%H%M)
[ "$dow" -gt 5 ] && exit 0
# GAMMA (expiry afternoons): one good run a day, started 14:05-15:10. A failed run is started again.
if [ "$hm" -ge 1405 ] && [ "$hm" -lt 1510 ]; then
  ran=$(gh api "repos/$GITHUB_REPOSITORY/actions/workflows/gamma.yml/runs?per_page=10&created=%3E%3D$(date -u +%F)T08:30:00Z" \
    --jq '[.workflow_runs[]|select(.status!="completed" or .conclusion=="success")]|length' 2>/dev/null || echo 1)
  [ "$ran" = "0" ] && gh api -X POST "repos/$GITHUB_REPOSITORY/actions/workflows/gamma.yml/dispatches" -f ref=main && echo "watchdog: started gamma"
fi
want=""
if [ "$hm" -ge 0912 ] && [ "$hm" -lt 1520 ]; then want=scan; fi
if [ "$hm" -ge 1535 ] && [ "$hm" -lt 2315 ]; then want=mcx; fi
[ -z "$want" ] && exit 0
busy=$(gh api "repos/$GITHUB_REPOSITORY/actions/workflows/$want.yml/runs?per_page=5" \
  --jq '[.workflow_runs[]|select(.status=="in_progress" or .status=="queued" or .status=="pending")]|length' 2>/dev/null || echo 1)
if [ "$busy" = "0" ]; then
  gh api -X POST "repos/$GITHUB_REPOSITORY/actions/workflows/$want.yml/dispatches" -f ref=main && echo "watchdog: started $want"
fi
