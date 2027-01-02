#!/usr/bin/env bash
# Runs bot.py every 5 minutes inside ONE GitHub job (GitHub's */5 cron is unreliable).
# Stops at 15:30 IST or after ~5h45m (job limit is 6h); a queued backup run continues after.
set -u
git config user.name "oi-bot"; git config user.email "oi-bot@users.noreply.github.com"
start=$(date +%s)
# a late/ghost schedule before 9:00 IST would hold yesterday's Dhan token all day -> exit, a later run picks the new one
[ "$(TZ=Asia/Kolkata date +%H%M)" -lt 0900 ] && { echo "too early"; exit 0; }
close=$(TZ=Asia/Kolkata date -d "15:30" +%s)
while :; do
  now=$(date +%s)
  [ "$now" -ge "$close" ] && break
  [ $((now - start)) -ge 19800 ] && break
  git pull -q --rebase origin main || true   # latest code + state
  # every-minute option-premium watcher (2 Jan, replaced vwap_fast.py): runs beside bot.py, restarted here when its code changes
  pgrep -f "python premium.py" >/dev/null || { python premium.py & }
  ./watchdog.sh || true      # second starter for GAMMA (the first one is the crypto loop)
  python bot.py || echo "bot.py error (continuing)"
  python commodity_live.py || echo "mcx error (continuing)"
  cp cache/premium.json state/premium.json 2>/dev/null || true
  git add state/*.json 2>/dev/null || true
  git diff --cached --quiet || (git commit -qm "state $(date -u +%H:%M)" && git pull -q --rebase origin main && git push -q origin HEAD:main) || echo "state push failed"
  # sleep to next 5-minute boundary (+20s so 5m candles are closed)
  now=$(date +%s); next=$(( (now/300 + 1)*300 + 20 )); sleep $(( next - now ))
done
echo "loop done"
