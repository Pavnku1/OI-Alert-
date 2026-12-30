"""LEADER BREAKOUT (TEST) - at most 2 calls a day, 3:12-3:29 (Pavan, 30 Dec 2026). Buy CE, 2-3 days. Replaces SWING 5%.

Idea from the four stock calls of the analyst Pavan follows: all were market leaders.
Leader = 120-day AND 250-day return in the top 15% of all F&O stocks. Today: above the 20-day high, in the top 20%
of the day's range, NIFTY above its 50-EMA. Several: the two most liquid. Half at +3%, rest +5%, SL -3%, 3 trading days.
Backtest with this file, daily closes: 2026 Jan-Jun 41 calls, 51% up, avg +0.46%; Jul-Dec 85 calls, 52% up, avg +0.06%
(Nov +0.86, Aug -0.65; none in Sep/Oct, NIFTY below its 50-EMA). Option estimate Jul-Dec -3.7% a call. Paper test only.
"""
from datetime import time as dtime

import numpy as np
import pandas as pd

from common import bhavcopy, call_card, candles, load, save

TOP, POS, MAX_PICKS, T1, T2, SL = 0.85, 0.8, 2, 3.0, 5.0, 3.0


def row(d):
    """Numbers for one stock from daily candles (last row = today), or None."""
    if d is None or len(d) < 255:
        return None
    c, h, l = d.c, d.h, d.l
    e, hi, lo = float(c.iloc[-1]), float(h.iloc[-1]), float(l.iloc[-1])
    if hi <= lo:
        return None
    return {"px": e, "r120": e / c.iloc[-121] - 1, "r250": e / c.iloc[-251] - 1, "h20": float(h.iloc[-21:-1].max()),
            "pos": (e - lo) / (hi - lo), "to": float((c * d.v).iloc[-20:].mean())}


def picks(rows):
    """rows: {sym: row()}. Leaders breaking out today, most liquid first."""
    R = pd.DataFrame({s: r for s, r in rows.items() if r}).T.astype(float)
    if len(R) < 50:
        return R.iloc[:0]
    R["q120"], R["q250"] = R.r120.rank(pct=True), R.r250.rank(pct=True)
    x = R[(R.q120 > TOP) & (R.q250 > TOP) & (R.px > R.h20) & (R.pos > POS)]
    return x.sort_values("to", ascending=False)


def nifty_ok(n):
    return bool(n.c.iloc[-1] > n.c.ewm(span=50).mean().iloc[-1])


def run(now, st, msgs):
    s = st.setdefault("leader", {})
    if s.get("sent") or not (dtime(15, 12) <= now.time() <= dtime(15, 29)):
        return
    today = now.date()
    _, bh = bhavcopy(today)
    univ = sorted(bh[bh.FinInstrmTp == "STO"].TckrSymb.unique())
    data = candles(univ + ["^NSEI"], rng="2y", interval="1d")
    n = data.get("^NSEI")
    if n is None or n.t.iloc[-1].date() != today or len(data) < 0.8 * len(univ):
        return                                              # data incomplete: the next scan tries again
    s["sent"] = True
    if not nifty_ok(n):
        s["why"] = "nifty 50-EMA se neeche"
        print("leader: nifty below 50-EMA, no call")
        return
    x = picks({k: row(d) for k, d in data.items() if k in set(univ) and d.t.iloc[-1].date() == today})
    s["n"], s["syms"] = len(x), []
    book = load("swing.json", {"open": [], "closed": []})
    held = {t["sym"] for t in book["open"] if t.get("source") == "leader"}
    for k, r in x.iterrows():
        if len(s["syms"]) >= MAX_PICKS:
            break
        if k in held:
            continue
        px = float(r.px)
        s["syms"].append(k)
        msgs.append(call_card("CE", f"{k} (LEADER BREAKOUT · TEST, 2-3 din, next month expiry)", px, px * (1 - SL / 100),
                              px * (1 + T1 / 100), px * (1 + T2 / 100),
                              f"6 mahine mein {r.r120 * 100:+.0f}%, aaj 20-din ka high toda · pehle target pe aadha book · 3 din baad bahar",
                              f"{k} share"))
        book["open"].append({"sym": k, "date": str(today), "entry": round(px, 2), "stop": round(px * (1 - SL / 100), 2),
                             "target": round(px * (1 + T2 / 100), 2), "level": round(px, 2), "source": "leader", "max_days": 3})
    print(f"leader: {len(data)} loaded, {len(x)} candidates, sent {s['syms']}")
    save("swing.json", book)
