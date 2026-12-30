"""Two TEST calls from bigger charts (Pavan, 31 Dec 2026). Target 4%, SL 2% on the share, out after 3 trading days.

CALL: 4-hour chart (9:15-1:15, 1:15-close), at most 1 a day. Share in the top 15% of F&O by BOTH 6-month and 1-year
  return; its 4H Supertrend(10,3) turns green; NIFTY above its own 4H 20-EMA.
  Jan 2024 - Dec 2026: 161 signals, 57% up, avg +1.05% (2024 +1.64, 2025 +0.36, 2026 +1.19).
PUT: 1-hour chart, at most 1 a day, candles closing 11:15 to 3:15. Share in the bottom 15% by both returns; 1H
  MACD(12,26,9) crosses down; NIFTY below its own 1H 20-EMA. (Candle closing 10:15 left out: weak.)
Best of about 200 combinations looked at, so live results may well be lower.
"""
from datetime import date, datetime, time as dtime, timedelta

import numpy as np
import pandas as pd

from common import bhavcopy, call_card, candles, load, save
from stock_v2 import _supertrend

TGT, SL, MIN_CR = 4.0, 2.0, 100
Q = 0.15


def groups(daily, today):
    """(leaders, laggards) from daily candles up to yesterday, strongest / weakest first."""
    r = {}
    for s, d in daily.items():
        d = d[(d.t.dt.date < today) & (d.v > 0)]
        if len(d) < 260:
            continue
        c = d.c
        r[s] = (c.iloc[-1] / c.iloc[-121] - 1, c.iloc[-1] / c.iloc[-251] - 1, float((c * d.v).iloc[-20:].mean()) / 1e7)
    R = pd.DataFrame(r, index=["a", "b", "to"]).T
    if len(R) < 80:
        return [], []
    R["qa"], R["qb"] = R.a.rank(pct=True), R.b.rank(pct=True)
    R["q"] = R.qa + R.qb
    R = R[R.to > MIN_CR]
    up = R[(R.qa > 1 - Q) & (R.qb > 1 - Q)].sort_values("q", ascending=False)
    dn = R[(R.qa < Q) & (R.qb < Q)].sort_values("q")
    return list(up.index), list(dn.index)


def bars(df, tf, end):
    """Candles closed by `end` (datetime). tf '4H' or '1H'."""
    x = df[(df.t.dt.time >= dtime(9, 15)) & (df.t.dt.time <= dtime(15, 29)) & (df.t < end)]
    if tf == "1H":
        return x.reset_index(drop=True)
    k = x.t.dt.date.astype(str) + np.where(x.t.dt.time < dtime(13, 15), "a", "b")
    g = x.groupby(k, sort=True)
    return pd.DataFrame({"t": g.t.first(), "h": g.h.max(), "l": g.l.min(), "c": g.c.last()}).reset_index(drop=True)


def nifty_side(ndf, tf, end):
    c = bars(ndf, tf, end).c
    return 1 if c.iloc[-1] > c.ewm(span=20).mean().iloc[-1] else -1


def turned_green(b):
    st = np.asarray(_supertrend(b.h, b.l, b.c)[0])
    return st[-1] > 0 and st[-2] < 0


def macd_down(b):
    m = b.c.ewm(span=12).mean() - b.c.ewm(span=26).mean()
    g = (m - m.ewm(span=9).mean()).values
    return g[-1] < 0 <= g[-2]


def slots(t):
    """Which checks are due at clock time t: [(kind, slot name, candle end)]."""
    out = []
    if dtime(13, 16) <= t <= dtime(13, 50):
        out.append(("CE", "4a", dtime(13, 15)))
    if dtime(15, 15) <= t <= dtime(15, 29):
        out.append(("CE", "4b", dtime(15, 30)))
    for h in range(11, 16):
        if dtime(h, 16) <= t <= (dtime(h, 45) if h < 15 else dtime(15, 29)):
            out.append(("PE", f"1h{h}", dtime(h, 15)))
    return out


def run(now, st, msgs):
    s_ = st.setdefault("ltf", {})
    due = [x for x in slots(now.time()) if x[1] not in s_.get("done", []) and x[0] not in s_.get("called", [])]
    if not due:
        return
    today = now.date()
    if "up" not in s_:
        _, bh = bhavcopy(today)
        univ = sorted(bh[bh.FinInstrmTp == "STO"].TckrSymb.unique())
        daily = candles(univ, rng="2y", interval="1d")
        if len(daily) < 0.8 * len(univ):
            return                                          # data incomplete: the next scan tries again
        s_["up"], s_["dn"] = groups(daily, today)
        print(f"leader_tf: {len(daily)} daily, leaders {s_['up']}, weak {s_['dn']}")
    nd = candles(["^NSEI"], rng="6mo", interval="60m").get("^NSEI")
    if nd is None or nd.t.iloc[-1].date() != today:
        return
    book = load("swing.json", {"open": [], "closed": []})
    for side, slot, endt in due:
        ce = side == "CE"
        tf, end = ("4H" if ce else "1H"), datetime.combine(today, endt)
        want = dtime(9, 15) if slot == "4a" else dtime(13, 15) if slot == "4b" else dtime(endt.hour - 1, 15)
        nb = bars(nd, tf, end)
        if nb.t.iloc[-1].date() != today or nb.t.iloc[-1].time() != want:
            continue                                        # NIFTY candle not there yet: the next scan tries again
        if nifty_side(nd, tf, end) != (1 if ce else -1):
            s_.setdefault("done", []).append(slot)
            print(f"leader_tf {slot}: NIFTY not on the {side} side")
            continue
        names = s_["up"] if ce else s_["dn"]
        data = candles(names, rng="6mo", interval="60m")
        if len(data) < 0.8 * len(names):
            print(f"leader_tf {slot}: only {len(data)}/{len(names)} loaded, will retry")
            continue
        s_.setdefault("done", []).append(slot)
        hits = []
        for s in names:                                     # strongest / weakest first
            try:
                b = bars(data[s], tf, end)
                last = b.t.iloc[-1]
                if last.date() != today or last.time() != want or len(b) < 80:
                    continue
                if (turned_green(b) if ce else macd_down(b)):
                    hits.append((s, float(b.c.iloc[-1])))
            except Exception:
                continue
        print(f"leader_tf {slot}: {len(data)}/{len(names)} loaded, hits {[h[0] for h in hits]}")
        hits = [h for h in hits if not any(x["sym"] == h[0] and x.get("side", "CE") == side for x in book["open"])]
        if not hits:
            continue
        s, px = hits[0]
        s_.setdefault("called", []).append(side)
        g = 1 if ce else -1
        sl, tg = px * (1 - g * SL / 100), px * (1 + g * TGT / 100)
        why = "Leader share, 4H Supertrend green hua" if ce else "Kamzor share, 1H MACD neeche cross hua"
        msgs.append(call_card(side, f"{s} ({'LEADER 4H' if ce else 'KAMZOR 1H'} · TEST, 2-3 din, next month expiry)", px, sl,
                              tg, None, f"{why} · 3 din baad bahar", f"{s} share"))
        e = {"sym": s, "date": str(today), "entry": round(px, 2), "stop": round(sl, 2), "target": round(tg, 2),
             "level": round(px, 2), "source": "leader 4h" if ce else "weak 1h", "max_days": 3}
        if not ce:
            e["side"] = "PE"
        book["open"].append(e)
        save("swing.json", book)
