"""POSITIONAL CALL (2-3 din) — gap-up setup, once a day at 3:12-3:25 (Pavan, 29 Dec 2026).

Tested on every 2026 F&O stock-day (entry at the close, +3% before -3% within 3 days):
  A: gap-up >= 1% + fast stock (ATR% in its top 30% of 120 days) + Nifty up (above 20-EMA and above 20 days ago)
  B: gap-up >= 1% + ATR expanding (ATR14 > 1.2x 20 days ago) + RSI 60-75
  A or B: 45% hit +3% first, 25% hit -3% first, avg 3-day +1.17%, every quarter 43-47% (base 31% / 33%).
  (The 4-hour MACD rule was tested too and did NOT work for 2-3 days: SL twice as often as target.)
Call: BUY CE (next month expiry), SL -3%, target +3%, exit after 3 trading days. Tracked in the swing book.
"""
from datetime import time as dtime

import pandas as pd

from common import _yahoo, bhavcopy, call_card, load, save

MAX_PICKS = 5


def _rsi(c, n=14):
    d = c.diff()
    return 100 - 100 / (1 + d.clip(lower=0).ewm(alpha=1 / n).mean() / (-d.clip(upper=0)).ewm(alpha=1 / n).mean())


def run(now, st, msgs):
    ps = st.setdefault("positional", {})
    if ps.get("sent") or not (dtime(15, 12) <= now.time() <= dtime(15, 25)):
        return
    ps["sent"] = True
    today = now.date()
    try:
        _, bh = bhavcopy(today)
        univ = sorted(bh[bh.FinInstrmTp == "STO"].TckrSymb.unique())
    except Exception:
        return
    n = _yahoo("^NSEI", "1y", "1d")
    nifty_up = False
    if n is not None and len(n) > 30:
        nc = n.c
        nifty_up = bool(nc.iloc[-1] > nc.ewm(span=20).mean().iloc[-1] and nc.iloc[-1] > nc.iloc[-21])
    picks = []
    for s in univ:
        d = _yahoo(s, "1y", "1d")
        if d is None or len(d) < 140 or d.t.iloc[-1].date() != today:
            continue
        o, h, l, c = d.o, d.h, d.l, d.c
        gap = (o.iloc[-1] / c.iloc[-2] - 1) * 100
        if gap < 1:
            continue
        pc = c.shift(1)
        tr = pd.concat([h - l, (h - pc).abs(), (l - pc).abs()], axis=1).max(axis=1)
        atr = tr.ewm(alpha=1 / 14).mean()
        atr_rank = (atr / c).rolling(120).rank(pct=True).iloc[-1]
        atr_x = atr.iloc[-1] / atr.iloc[-21]
        rsi = _rsi(c).iloc[-1]
        a = atr_rank > 0.7 and nifty_up
        b = atr_x > 1.2 and 60 <= rsi <= 75
        if a or b:
            picks.append((gap, s, float(c.iloc[-1]), "A" if a else "B"))
    if not picks:
        return
    picks.sort(reverse=True)
    book = load("swing.json", {"open": [], "closed": []})
    picks = [p for p in picks if p[1] not in st.get("leader", {}).get("syms", [])]      # already sent as LEADER BREAKOUT
    for gap, s, px, why in picks[:MAX_PICKS]:
        msgs.append(call_card("CE", f"{s} (positional 2-3 din, next month expiry)", px, px * 0.97, px * 1.03, None,
                              f"Gap-up {gap:+.1f}% · 3 din baad bahar", f"{s} share"))
        if not any(t["sym"] == s and t.get("source") == "positional" for t in book["open"]):
            book["open"].append({"sym": s, "date": str(today), "entry": round(px, 2), "stop": round(px * 0.97, 2),
                                 "target": round(px * 1.03, 2), "level": round(px, 2), "source": "positional",
                                 "max_days": 3, "setup": why})
    save("swing.json", book)
