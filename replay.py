"""Replay a finished trading day through bot.py, 5 minutes at a time, and send ONE Telegram digest.
Usage: python replay.py [YYYY-MM-DD]   (default: today, IST). Dhan live OI is switched off (it can't be replayed)."""
import os
import sys
from datetime import datetime, date, timedelta

for k in ("DHAN_CLIENT_ID", "DHAN_ACCESS_TOKEN"):
    os.environ.pop(k, None)

import pandas as pd
import bot
from common import IST, bhavcopy, candles, telegram, walls_from_bhav, STATE

day = date.fromisoformat(sys.argv[1]) if len(sys.argv) > 1 else datetime.now(IST).date()
bh = bhavcopy(day)
syms = sorted(walls_from_bhav(bh[1], day))
data = candles(syms + [bot.NIFTY], rng="5d", interval="5m")
log = []
t = datetime.combine(day, datetime.min.time()).replace(hour=9, minute=20)
end = t.replace(hour=15, minute=15)
sfile = os.path.join(STATE, f"day_{day}_replay.json")
if os.path.exists(sfile):
    os.remove(sfile)
while t <= end:
    bot.main(now=t, data={k: v.copy() for k, v in data.items()}, bhav=bh,
             send=lambda m, t=t: log.append((t, m)), state_suffix="_replay")
    t += timedelta(minutes=5)
os.remove(sfile) if os.path.exists(sfile) else None

lines = []
for t, m in log:
    for blk in m.split("\n\n")[1:-1]:
        first = blk.split("\n")
        lines.append(f"{t:%H:%M} " + " | ".join(x.strip() for x in first[:3 if 'ENTRY' in first[0] or 'AIR' in first[0] else 1]))
head = f"🔁 EQUITY REPLAY {day:%d-%b} (OI: bhavcopy {bh[0]:%d-%b}, Dhan live off)\n{len(lines)} alerts\n"
msg = head + "\n".join(lines) + "\n\n(Replay test · Not financial advice)"
print(msg)
telegram(msg)
