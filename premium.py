"""PREMIUM (TEST, 2 Jan 2027) - Pavan's own index method, read on the OPTION's chart. NIFTY, BANKNIFTY, SENSEX.

Strikes : CE and PE ~0.6% away from the day's open (NIFTY ~150 points), nearest expiry after today.
ENTRY   : 15-min MACD of the premium crosses up (candle closing 9:30 - 14:30) while the premium is 2%+ below its day VWAP.
          SELL order for lot 1 at VWAP at once. SL 20%; out when the 15-min MACD turns down again or at 3:10.
VWAP    : touched -> lot 1 sold, SL of lot 2 to entry. First 5-min close above VWAP (within 15 min) decides lot 2 by 3 signs:
          volume >= 1.2x of the last 2 hours | body >= average candle | index 0.1%+ on the right side of its day average.
          2-3 signs -> hold for the 15-min Supertrend, out if a 15-min candle closes below VWAP. 0-1 -> book all.
Tested on real premiums 17 Dec 2026 - 1 Jan 2027: VWAP reached 11 of 15 (avg +6.7%, +2% without the best one); Supertrend reached
9 of 17 with 2-3 signs, 0 of 14 with 0-1. Only 8-9 separate occasions, no costs. OI wall distance did not help: shown, not used.

This is the every-minute process loop.sh starts (vwap_fast.py is now only a library). It also feeds cross15.py (recorded only since 2 Jan 2027).
FYERS calls: 6 contracts every 5 min + the open ones every minute + futures when needed = ~600 a day (VWAP PAAR used ~1,000).
"""
import json
import math
import os
import sys
import time
from datetime import date, datetime, time as dtime, timedelta

import numpy as np
import pandas as pd

import cross15
import vwap_fast as K
from common import CACHE, IST, STATE, WALL_FRAC, fmt, telegram

OFF, FILE, LOG = 0.006, "premium.json", os.path.join(STATE, "premium_log.json")
FIRST, LAST, OUT = dtime(9, 30), dtime(14, 30), dtime(15, 10)
ROOM, MINP, SL, MAXN, MOVE = 0.02, 3.0, 0.20, 2, 0.04
MIN5, MIN15 = pd.Timedelta(minutes=5), pd.Timedelta(minutes=15)


# ------------------------------------------------------------------ candles
def prep(x, now):
    """x: 5-min candles of one contract (several days, running one included) -> (5-min with VWAP, closed 15-min with MACD/Supertrend)"""
    x = x[x.t < now].copy()
    x["d"] = x.t.dt.date
    tp = (x.h + x.l + x.c) / 3 * x.v
    x["vw"] = (tp.groupby(x.d).cumsum() / x.v.groupby(x.d).cumsum().replace(0, np.nan)).groupby(x.d).ffill()
    k = x.t.dt.normalize() + pd.to_timedelta(555 + (x.t.dt.hour * 60 + x.t.dt.minute - 555) // 15 * 15, unit="min")
    b = x.groupby(k.values).agg(h=("h", "max"), l=("l", "min"), c=("c", "last"), vw=("vw", "last")).rename_axis("t").reset_index()
    b = b[b.t + MIN15 <= now].reset_index(drop=True)
    if len(b) < 30:
        return x.reset_index(drop=True), None
    m = b.c.ewm(span=12, adjust=False).mean() - b.c.ewm(span=26, adjust=False).mean()
    b["mh"] = m - m.ewm(span=9, adjust=False).mean()
    b["sd"], b["sl"], _ = cross15.supertrend(b.h.values, b.l.values, b.c.values)
    return x.reset_index(drop=True), b


def signs(x, i, g, fut):
    """3 signs of the 5-min candle i that closed above VWAP. fut: today's closed candles of the index future (None = unknown)."""
    r, p = x.iloc[i], x.iloc[max(0, i - 14):i]
    vol = r.v >= 1.2 * max(x.v.iloc[max(0, i - 24):i].mean(), 1)
    body = r.c - r.o >= (p.h - p.l).mean()
    idx = False
    if fut is not None and len(fut):
        s = fut.c.iloc[-1]
        idx = g * (s - (fut.h + fut.l + fut.c).mean() / 3) / s * 100 >= 0.1
    return {"volume": bool(vol), "badi candle": bool(body), "index saath": bool(idx)}


# ------------------------------------------------------------------ the rule
def step(s, x, now, g, fut_fn):
    """One look at a contract. s: its day state {n, seen, tr}. -> list of (event, trade)."""
    x, b = prep(x, now)
    if b is None or b.t.iloc[-1].date() != now.date():
        return []
    ev, q, tr = [], b.iloc[-1], s.get("tr")
    te, fresh = q.t + MIN15, str(q.t) != s.get("seen")
    s["seen"] = str(q.t)
    if not tr:
        if fresh and now - te <= pd.Timedelta(minutes=4) and FIRST <= te.time() <= LAST and s.get("n", 0) < MAXN \
                and q.mh > 0 >= b.mh.iloc[-2]:
            e = float(x.c.iloc[-1])
            if e >= MINP and q.c < q.vw and q.vw >= e * (1 + ROOM):
                s["n"] = s.get("n", 0) + 1
                s["tr"] = tr = {"time": f"{now:%H:%M}", "from": str(te), "entry": e, "sl": e * (1 - SL), "order": float(q.vw), "phase": "wait",
                                "st": float(q.sl) if q.sd < 0 else None, "last": e}
                ev.append(("entry", tr))
        return ev
    day = x[x.t >= pd.Timestamp(tr["from"])]
    if not len(day):
        return ev
    last = float(day.c.iloc[-1])
    tr["last"] = last

    def close(why, px):
        tr.update(phase="closed", why=why, exit=float(px), out=f"{now:%H:%M}")
        s["tr"] = None
        ev.append((why, tr))
        return ev

    if tr["phase"] == "wait":
        for r in day.itertuples():
            if r.l <= tr["sl"]:
                return close("sl", tr["sl"])
            if r.h >= tr["order"]:
                tr.update(phase="vwap", sold=max(tr["order"], r.o), hit=str(r.t), hit_at=f"{now:%H:%M}")
                ev.append(("vwap", tr))
                break
        else:
            if now.time() >= OUT:
                return close("time", last)
            if fresh and te > pd.Timestamp(tr["from"]):
                if q.mh < 0:
                    return close("macd", last)
                if abs(q.vw / tr["order"] - 1) >= MOVE and q.vw > tr["entry"] * 1.01:
                    tr["order"] = float(q.vw)
                    ev.append(("move", tr))
            return ev
    # lot 2: SL at entry from now on (earlier lows of the candle that touched VWAP do not count)
    hit = pd.Timestamp(tr["hit"])
    if (day[day.t > hit].l <= tr["entry"]).any() or (ev == [] and last <= tr["entry"]):
        return close("cost", tr["entry"])
    if now.time() >= OUT:
        return close("time", last)
    if tr["phase"] == "vwap":
        c = day[(day.t >= hit) & (day.t + MIN5 <= now)]
        up = c[c.c > c.vw]
        if len(up):
            i = up.index[0]
            tr["signs"] = signs(x, i, g, fut_fn(x.t.iloc[i] + MIN5))
            tr["st"] = float(q.sl) if q.sd < 0 and q.sl > last else None
            if sum(tr["signs"].values()) < 2:
                return close("book", last)
            tr.update(phase="hold", held=str(x.t.iloc[i] + MIN5))
            ev.append(("hold", tr))
        elif len(c) >= 4:
            return close("nobreak", last)
        return ev
    h = day[day.t >= pd.Timestamp(tr["held"])]
    if tr["st"]:
        if q.sd < 0:
            tr["st"] = float(q.sl)
        r = h[h.h >= tr["st"]]
        if len(r):
            return close("target", max(tr["st"], r.o.iloc[0]))
        if q.sd > 0 and fresh:
            return close("target", last)
    if fresh and te > pd.Timestamp(tr["held"]) and q.c < q.vw:
        return close("below", last)
    return ev


# ------------------------------------------------------------------ messages
def text(nm, ce, why, t, info=""):
    p = lambda v: f"₹{v:,.1f}"
    r = lambda v: f"{(v / t['entry'] - 1) * 100:+.0f}%"
    nm2 = f"{nm} (PREMIUM)"
    both = f"Lot 1: {r(t['sold'])} · Lot 2: {r(t['exit'])}" if t.get("sold") and t.get("exit") else ""
    if why == "entry":
        return (f"{'🟢 CALL LO' if ce else '🔴 PUT LO'} — {nm} (PREMIUM · TEST)\nPremium abhi: {p(t['entry'])}\n"
                f"📌 SELL order lagao (lot 1): {p(t['order'])} = VWAP ({r(t['order'])})\n🛑 SL: {p(t['sl'])} (−{SL * 100:.0f}%)\n"
                + (f"Aage Supertrend: {p(t['st'])} (lot 2 ka target, batayenge)\n" if t.get("st") and t["st"] > t["order"] else "")
                + "15-min MACD cross, premium VWAP ke neeche" + info + "\n(Not financial advice)")
    if why == "move":
        return f"📌 {nm2} — VWAP khiska\nLot 1 ka SELL order badal kar {p(t['order'])} karo"
    if why == "vwap":
        return f"✅ {nm2} — VWAP {p(t['sold'])} chhua ({r(t['sold'])})\nLot 1 bik gaya hoga. Lot 2 ka SL ab entry {p(t['entry'])} pe rakho"
    if why == "hold":
        k = [n for n, v in t["signs"].items() if v]
        return (f"🟢 {nm2} — VWAP toota, RUKO (lot 2)\n" + (f"Target: Supertrend {p(t['st'])} ({r(t['st'])}), wo hilta rahega" if t["st"] else
                "Supertrend pehle se hara: VWAP ke upar rahe tab tak ruko") + f"\nNishaan {len(k)}/3: {', '.join(k)} · SL entry {p(t['entry'])}")
    return {"sl": f"🛑 EXIT {nm2} — SL {p(t['exit'])} laga, sab bahar",
            "macd": f"⏰ EXIT {nm2} — MACD palat gaya, VWAP nahi aaya. Sab becho, SELL order cancel\n{p(t['exit'])} ({r(t['exit'])})",
            "book": f"✅ EXIT {nm2} — nishaan kam ({sum(t.get('signs', {}).values())}/3), lot 2 bhi becho\n{both}",
            "nobreak": f"⏰ EXIT {nm2} — VWAP paar nahi hua, lot 2 bhi becho\n{both}",
            "cost": f"⏰ EXIT {nm2} — entry pe wapas, lot 2 ka SL laga\n{both}",
            "target": f"✅ EXIT {nm2} — Supertrend {p(t.get('exit', 0))} chhua, sab book karo\n{both}",
            "below": f"⏰ EXIT {nm2} — 15-min candle VWAP ke neeche band, lot 2 becho\n{both}",
            "time": f"⏰ EXIT {nm2} — 3:10, sab bahar\n" + (both or f"{p(t.get('exit', 0))} ({r(t.get('exit', t['entry']))})")}[why]


def points(spot, k, exp, g, p, target, now):
    """Index points needed for the premium to get from p to target today (Black-Scholes, same volatility), or None."""
    T = (datetime.combine(exp, dtime(15, 30)) - now).total_seconds() / 31536000
    N = lambda z: 0.5 * (1 + math.erf(z / 2 ** 0.5))

    def bs(s, v):
        a = v * T ** 0.5
        d = (math.log(s / k) + a * a / 2) / a
        c = s * N(d) - k * N(d - a)
        return c if g > 0 else c - s + k
    lo, hi = 0.02, 1.5
    for _ in range(40):
        m = (lo + hi) / 2
        lo, hi = (lo, m) if bs(spot, m) > p else (m, hi)
    return next((n for n in range(0, int(spot * 0.04), max(1, int(spot / 12000))) if bs(spot + g * n, lo) >= target), None)


def wall_line(d, c, t, now):
    """Information only."""
    try:
        u = {"UnderlyingScrip": K.NAMES[c["name"]][1], "UnderlyingSeg": "IDX_I"}
        j = d._post("/optionchain", {**u, "Expiry": c["exp"]})
        spot, g, sd = float(j["last_price"]), c["g"], "ce" if c["g"] > 0 else "pe"
        oi = {float(k): (v.get(sd) or {}).get("oi", 0) for k, v in j["oc"].items() if abs(float(k) / spot - 1) < 0.04}
        far = [g * (k - spot) for k, v in oi.items() if v >= WALL_FRAC * max(oi.values()) and g * (k - spot) > 0]
        n = points(spot, c["k"], date.fromisoformat(c["exp"]), g, t["entry"], t["st"] or t["order"], now)
        return (f"\n{c['name']} {fmt(round(spot))}" + (f" · {'Supertrend' if t['st'] else 'VWAP'} ke liye ~{n} point" if n else "")
                + (f" · OI wall {round(min(far))} point door" if far else ""))
    except Exception as e:
        print("premium wall:", type(e).__name__, flush=True)
        return ""


# ------------------------------------------------------------------ live
def contracts(d, today):
    """{ticker: {name, g, k, exp}} chosen once a day from the index open."""
    from fyers_api import IDX, master
    out = {}
    for name, (seg, sid, _) in K.NAMES.items():
        try:
            v = d._get("quotes", {"symbols": IDX[sid]})["d"][0]["v"]
            op = float(v.get("open_price") or v["lp"])
            m = master(seg)
            m = m[(m.und == name) & m.otype.isin(["CE", "PE"])].copy()
            m["exp"] = pd.to_datetime(pd.to_numeric(m.expiry, errors="coerce"), unit="s", utc=True).dt.tz_convert(IST).dt.date
            m["strike"] = m.strike.astype(float)
            m = m[m.exp > today]
            m = m[m.exp == m.exp.min()]
            for o, g in (("CE", 1), ("PE", -1)):
                h = m[m.otype == o]
                r = h.iloc[(h.strike - op * (1 + g * OFF)).abs().argmin()]
                out[str(r.ticker)] = {"name": name, "g": g, "k": float(r.strike), "exp": str(r.exp)}
        except Exception as e:
            print("premium contracts", name, type(e).__name__, d._clean(str(e))[:90], flush=True)
    return out


def load(today):
    for p in (os.path.join(CACHE, FILE), os.path.join(STATE, FILE)):
        try:
            s = json.load(open(p))
            if s.get("day") == str(today):
                return s
        except Exception:
            pass
    return {"day": str(today), "c": {}, "s": {}}


def book(today, c, tr):
    try:
        b = json.load(open(LOG))
    except Exception:
        b = []
    b.append({"day": str(today), **c, **tr})
    json.dump(b, open(LOG, "w"), indent=1, default=str)


def main():
    from fyers_api import Fyers
    files = [os.path.abspath(__file__), cross15.__file__, K.__file__]
    age = lambda: max(os.path.getmtime(f) for f in files)
    today, born, d, sym, old5 = datetime.now(IST).date(), age(), None, {}, {}
    S = load(today)
    print("premium started", flush=True)
    while True:
        now = datetime.now(IST).replace(tzinfo=None)
        if now.time() >= dtime(15, 14) or age() != born:       # day over / new code pulled: loop.sh starts it again
            print("premium stop", flush=True)
            return
        if now.time() >= dtime(9, 29):
            if d is None or not d.ok:
                d = Fyers()
            five = now.minute % 5 == 0
            fut = {}

            def future(name):
                """today's closed 1-min candles of the near future, fetched at most once a minute"""
                if name not in fut:
                    if name not in sym:
                        sym[name] = K._future(name, today)
                        o = K._candles(K._hist(d, sym[name], "5", today - timedelta(days=28), today - timedelta(days=1), 1))
                        old5[name] = o[o.t.dt.date < today].reset_index(drop=True)
                    x = K._candles(K._hist(d, sym[name], "1", today, today, 0))
                    fut[name] = x[(x.t.dt.date == today) & (x.t <= now - timedelta(minutes=1))].reset_index(drop=True)
                return fut[name]

            if d.ok:
                if len({c["name"] for c in S["c"].values()}) < 3 and (five or not S["c"]):
                    S["c"] = {**contracts(d, today), **S["c"]}
                for k, c in S["c"].items():
                    s = S["s"].setdefault(k, {})
                    if not (five or s.get("tr")):
                        continue
                    try:
                        x = K._candles(K._hist(d, k, "5", today - timedelta(days=12), today, 0))
                        nm = f"{c['name']} {fmt(c['k'])} {'CE' if c['g'] > 0 else 'PE'} ({c['exp'][8:10]}-{c['exp'][5:7]})"
                        for why, tr in step(s, x, now, c["g"], lambda t: future(c["name"])[lambda f: f.t < t]):
                            telegram(text(nm, c["g"] > 0, why, tr, wall_line(d, c, tr, now) if why == "entry" else ""))
                            if tr["phase"] == "closed":
                                book(today, c, tr)
                    except Exception as e:
                        print("premium", k, type(e).__name__, d._clean(str(e))[:90], flush=True)
                try:
                    live = cross15.load()["open"]
                except Exception:
                    live = {}
                for name in K.NAMES:                            # 15M CROSS: new entries at 15-min closes, open ones every 5 min
                    if (five and name in live) or (now.minute % 15 == 0 and now.time() < dtime(12, 50)):
                        try:
                            x = future(name)
                            cross15.run(d, name, sym[name], x, old5[name], now, lambda: K._spot(d, name),
                                        send=lambda m: print(m, flush=True))     # recorded only, no Telegram (Pavan, 2 Jan 2027)
                        except Exception as e:
                            print("cross15", name, type(e).__name__, d._clean(str(e))[:90], flush=True)
            json.dump(S, open(os.path.join(CACHE, FILE), "w"), indent=1, default=str)
        time.sleep(max(60 - datetime.now(IST).second + 4, 5))


if __name__ == "__main__":
    sys.exit(main())
