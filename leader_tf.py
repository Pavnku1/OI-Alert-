"""TEST calls from bigger charts (Pavan, 31 Dec 2026). Target 4%, SL 2% on the share, out after 3 trading days.

CALL: 4-hour chart (9:15-1:15, 1:15-close), at most 1 a day. Share in the top 15% of F&O by BOTH 6-month and 1-year
  return; its 4H Supertrend(10,3) turns green; NIFTY above its own 4H 20-EMA.
  Jan 2024 - Dec 2026: 161 signals, 57% up, avg +1.05% (2024 +1.64, 2025 +0.36, 2026 +1.19).
PUT: 1-hour chart, at most 1 a day, candles closing 11:15 to 3:15. Share in the bottom 15% by both returns; 1H
  MACD(12,26,9) crosses down; NIFTY below its own 1H 20-EMA. (Candle closing 10:15 left out: weak.)
DAILY CALL: at most 1 a day after 3:15. Leader share above its 55-day high (first day), NIFTY above its daily 20-EMA.
  Target 15%, SL 5%, out after 20 trading days. 2018-2026: 1,217 signals, 44% up, 21% hit 15%, avg +1.74% on the share
  (any leader on any day: +1.08%). The most traded share first when there are several (easier option fills; +1.90%).
EXPIRY (31 Dec, Pavan): everything is reckoned on the CURRENT series, never next month's. A trade ends the day before
  that expiry at the latest. DAILY rule, NIFTY up, by trading days left: 11+ days +1.63% (663), 1-10 days about +0.4%
  (554; 6-10 days: option estimate negative), so a short-time note is added to the card when 10 or fewer are left.
NIFTY BELOW ITS AVERAGE (31 Dec, Pavan ok): both CALL rules still send, marked RISK, and are saved with "risk": True so
  they can be reviewed apart. Backtest there is weak: DAILY 316 signals 35% up, avg 0.0%; 4H 102 signals 39% up, -0.03%.
Best of about 200 combinations looked at, so live results may well be lower.
"""
from datetime import date, datetime, time as dtime, timedelta

import numpy as np
import pandas as pd

from common import bhavcopy, call_card, candles, load, save
from stock_v2 import _supertrend
import opt_pick

TGT, SL, MIN_CR = 4.0, 2.0, 100
Q = 0.15
RISK = "⚠️ NIFTY NEECHE, RISKY · sirf paper pe dekho"


def risk_card(card):
    """The warning goes right under the first line of the call."""
    a, b = card.split("\n", 1)
    return f"{a}\n{RISK}\n{b}"


MON = "JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC".split()


def series(exps, today):
    """(label, trading days left, last day to hold) of the running series. With 1 day or less left: the one after it."""
    ds = [date.fromisoformat(x) for x in exps]
    left = lambda e: int(np.busday_count(today, e))
    e = next((x for x in ds if left(x) > 1), None)
    if e is None:
        return "is mahine ki expiry", 99, None, None
    last = np.busday_offset(e, -1, roll="backward").astype(object)
    return f"{MON[e.month - 1]} expiry, {e.day} {MON[e.month - 1].title()}", left(e), str(last), str(e)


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


def daily_break(names, today):
    """([(turnover, share, price, volume surge)] of leaders above their 55-day high today (not yesterday), NIFTY below its
    daily 20-EMA?); None = no data yet."""
    data = candles(list(names) + ["^NSEI"], rng="1y", interval="1d")
    n = data.pop("^NSEI", None)
    if n is None or n.t.iloc[-1].date() != today or len(data) < 0.8 * len(names):
        return None
    risk = bool(n.c.iloc[-1] <= n.c.ewm(span=20).mean().iloc[-1])
    out = []
    for s, d in data.items():
        if len(d) < 80 or d.t.iloc[-1].date() != today:
            continue
        hh = d.h.shift(1).rolling(55).max()
        if d.c.iloc[-1] > hh.iloc[-1] and d.c.iloc[-2] <= hh.iloc[-2]:
            out.append((float((d.c * d.v).iloc[-20:].mean()), s, float(d.c.iloc[-1]),
                        float(d.v.iloc[-1] / max(d.v.iloc[-21:-1].mean(), 1))))
    print(f"leader_tf daily: {len(data)}/{len(names)} loaded, NIFTY {'neeche' if risk else 'upar'}, hits {[x[1] for x in out]}")
    return sorted(out, reverse=True), risk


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


def run(now, st, msgs, dhan=None):
    s_ = st.setdefault("ltf", {})
    day_due = dtime(15, 15) <= now.time() <= dtime(15, 29) and "daily" not in s_.get("done", [])
    due = [x for x in slots(now.time()) if x[1] not in s_.get("done", []) and x[0] not in s_.get("called", [])]
    if not due and not day_due:
        return
    today = now.date()
    if "up" not in s_:
        _, bh = bhavcopy(today)
        univ = sorted(bh[bh.FinInstrmTp == "STO"].TckrSymb.unique())
        daily = candles(univ, rng="2y", interval="1d")
        if len(daily) < 0.8 * len(univ):
            return                                          # data incomplete: the next scan tries again
        s_["up"], s_["dn"] = groups(daily, today)
        s_["exp"] = sorted({str(x)[:10] for x in bh[bh.FinInstrmTp == "STO"].XpryDt.dropna()})
        print(f"leader_tf: {len(daily)} daily, leaders {s_['up']}, weak {s_['dn']}")
    exp, dleft, last, eiso = series(s_.get("exp", []), today)
    late = f"\n⏳ Expiry mein sirf {dleft} din, option mein time kam" if dleft <= 10 else ""
    if day_due:
        res = daily_break(s_["up"], today)
        if res is not None:
            hits, risk = res
            book = load("swing.json", {"open": [], "closed": []})
            hits = [h for h in hits if not any(x["sym"] == h[1] and x.get("source") == "leader daily" for x in book["open"])]
            if hits:                                        # no hit: every scan till 15:29 looks again (ETERNAL, 31 Dec)
                s_.setdefault("done", []).append("daily")
                _, s, px, vx = hits[0]
                card = call_card("CE", f"{s} (LEADER DAILY · TEST, {exp})", px, px * 0.95,
                                      px * 1.15, None, f"Leader share, 55 din ka high toda, volume {vx:.1f}x · bada target · "
                                      f"{'expiry se 1 din pehle' if dleft <= 20 else '20 din baad'} bahar{late}", f"{s} share")
                otxt, orec = opt_pick.pick(dhan, s, "CE", px, eiso, dleft, today) if eiso else ("", None)
                card += otxt
                msgs.append(risk_card(card) if risk else card)
                book["open"].append({"sym": s, "date": str(today), "entry": round(px, 2), "stop": round(px * 0.95, 2),
                                     "target": round(px * 1.15, 2), "level": round(px, 2), "source": "leader daily",
                                     "max_days": 20, "last": last, "dte": dleft, "nobe": True, "opt": orec, **({"risk": True} if risk else {})})
                save("swing.json", book)
    if not due:
        return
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
        risk = ce and nifty_side(nd, tf, end) < 0            # CALL with NIFTY down: sent with a warning
        if (not ce and nifty_side(nd, tf, end) > 0) or (risk and "CE risk" in s_.get("called", [])):
            if slot != "4b":
                s_.setdefault("done", []).append(slot)
            print(f"leader_tf {slot}: NIFTY not on the {side} side, or risky call already sent")
            continue
        names = s_["up"] if ce else s_["dn"]
        data = candles(names, rng="6mo", interval="60m")
        if len(data) < 0.8 * len(names):
            print(f"leader_tf {slot}: only {len(data)}/{len(names)} loaded, will retry")
            continue
        if slot != "4b":                                    # 4b's candle is still running: look again till a call is made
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
        if slot not in s_.setdefault("done", []):
            s_["done"].append(slot)
        s_.setdefault("called", []).append("CE risk" if risk else side)   # a risky call does not block a normal one later
        g = 1 if ce else -1
        sl, tg = px * (1 - g * SL / 100), px * (1 + g * TGT / 100)
        why = "Leader share, 4H Supertrend green hua" if ce else "Kamzor share, 1H MACD neeche cross hua"
        card = call_card(side, f"{s} ({'LEADER 4H' if ce else 'KAMZOR 1H'} · TEST, 2-3 din, {exp})", px, sl,
                              tg, None, f"{why} · {'expiry se 1 din pehle' if dleft <= 3 else '3 din baad'} bahar{late}", f"{s} share")
        otxt, orec = opt_pick.pick(dhan, s, side, px, eiso, dleft, today) if eiso else ("", None)
        card += otxt
        msgs.append(risk_card(card) if risk else card)
        e = {"sym": s, "date": str(today), "entry": round(px, 2), "stop": round(sl, 2), "target": round(tg, 2),
             "level": round(px, 2), "source": "leader 4h" if ce else "weak 1h", "max_days": 3, "last": last, "dte": dleft, "opt": orec}
        if not ce:
            e["side"] = "PE"
        if risk:
            e["risk"] = True
        book["open"].append(e)
        save("swing.json", book)
