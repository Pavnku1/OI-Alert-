#!/usr/bin/env bash
# Evening MCX loop: commodity_live.py every 5 min until 23:25 IST (or ~5h45m, then a queued backup run continues).
set -u
git config user.name "oi-bot"; git config user.email "oi-bot@users.noreply.github.com"
start=$(date +%s); close=$(TZ=Asia/Kolkata date -d "23:25" +%s)
while :; do
  now=$(date +%s)
  [ "$now" -ge "$close" ] && break
  [ $((now - start)) -ge 19800 ] && break
  git pull -q --rebase origin main || true
  python commodity_live.py || echo "mcx error (continuing)"
  python chartscan.py || echo "chartscan error (continuing)"
  git add state/*.json 2>/dev/null || true
  git diff --cached --quiet || (git commit -qm "mcx state $(date -u +%H:%M)" && git pull -q --rebase origin main && git push -q origin HEAD:main) || echo "state push failed"
  now=$(date +%s); next=$(( (now/300 + 1)*300 + 20 )); sleep $(( next - now ))
done
