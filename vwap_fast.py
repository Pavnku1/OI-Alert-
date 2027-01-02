"""OFF since 2 Jan 2027 (premium.py runs instead and uses the helpers here).
VWAP PAAR (TEST, 1 Jan 2027) - Pavan's pattern, looked at EVERY MINUTE for NIFTY, BANKNIFTY and SENSEX.

Runs beside bot.py (loop.sh starts it): 1-min candles + OI of the near index future from FYERS, once a minute.
  WATCH   : (silent, only in the log) price stayed on one side of the future's VWAP for ~40 min, is now within 0.10% of it, OI fell in the last 5 min
  CALL    : VWAP touched while OI was falling (0.1%+ in 5 min), then 3 straight 1-min closes beyond it
  SL 0.2% behind VWAP | T1 = 15-min Supertrend if it stands ahead (0.1-0.6%), else 0.2% | T2 = 0.4% | half at T1, SL to entry
  out when the 15-min MACD turns against the trade (if it was with it), or at 3:10
Why not faster: NSE futures OI changes about once a minute (SENSEX: in 1 minute out of 4), and 1 close was worse than 3
(+0.06% v +0.09%). This file replayed on 5 Oct - 31 Dec 2026: 23 calls on 19 days,
61% up, avg +0.09% on the index (halves +0.10 / +0.09; NIFTY 6, BANKNIFTY 8, SENSEX 9 calls), about 2 TAIYAAR a day.
The same touch WITHOUT falling OI: about -0.05%. Small sample and one of many variants tried, so TEST / paper only.
"""
import json
import os
import sys
import time
from datetime import datetime, time as dtime, timedelta

import numpy as np
import pandas as pd

from common import CACHE, IST, STATE, call_card, fmt, telegram

NAMES = {"NIFTY": ("NSE_FO", 13, 50), "BANKNIFTY": ("NSE_FO", 25, 100), "SENSEX": ("BSE_FO", 51, 100)}
SIDE_N, SIDE_SH, NEAR, OI5, CLOSES, WIN = 40, 0.9, 0.10, -0.1, 3, 20
SL, T1, T2, RAN, MAX_CALL, MAX_READY = 0.2, 0.2, 0.4, 0.15, 2, 3
FILE = "vwap_fast.json"
MINE = os.path.abspath(__file__)


# ------------------------------------------------------------------ indicators (15 min, on the future)
def ind15(q):
    """q: closed 15-min candles. (MACD histogram now, supertrend side now, its line now)."""
    m = q.c.ewm(span=12, adjust=False).mean() - q.c.ewm(span=26, adjust=False).mean()
    hist = float((m - m.ewm(span=9, adjust=False).mean()).iloc[-1])
    h, l, c = q.h.values, q.l.values, q.c.values
    pc = np.r_[c[0], c[:-1]]
    tr = np.maximum(h - l, np.maximum(abs(h - pc), abs(l - pc)))
    a = pd.Series(tr).ewm(alpha=0.1, adjust=False).mean().values
    up, lo = (h + l) / 2 + 3 * a, (h + l) / 2 - 3 * a
    s = 1
    for i in range(1, len(c)):
        up[i] = min(up[i], up[i - 1]) if c[i - 1] <= up[i - 1] else up[i]
        lo[i] = max(lo[i], lo[i - 1]) if c[i - 1] >= lo[i - 1] else lo[i]
        s = 1 if c[i] > up[i - 1] else -1 if c[i] < lo[i - 1] else s
    return hist, s, float(lo[-1] if s > 0 else up[-1])


def bars15(old, x):
    """Earlier days' 15-min candles + today's closed ones built from the 1-min candles."""
    k = (len(x) // 15) * 15
    if not k:
        return old
    y = x.iloc[:k]
    g = np.arange(k) // 15
    t = pd.DataFrame({"h": y.h.groupby(g).max(), "l": y.l.groupby(g).min(), "c": y.c.groupby(g).last()})
    return pd.concat([old[["h", "l", "c"]], t], ignore_index=True)


# ------------------------------------------------------------------ the rule
def step(s, x, old, now, vw=None, peers=()):
    """One look at today's closed 1-min candles x (t,h,l,c,v,oi). s: this index's day state. -> [events]"""
    i, ev = len(x) - 1, []
    if i < SIDE_N + 5:
        return ev
    c, h, l, oi, t = x.c.values, x.h.values, x.l.values, x.oi.values, x.t.iloc[i]
    if vw is None:
        vw = (((x.h + x.l + x.c) / 3 * x.v).cumsum() / x.v.cumsum()).values
    if s.get("bar") == str(t):
        return ev
    first = i if not s.get("bar") else max(int((x.t <= pd.Timestamp(s["bar"])).sum()), i - 5)   # catch up on missed minutes
    s["bar"] = str(t)
    for b in range(max(first, SIDE_N + 5), i + 1):
        tt = x.t.iloc[b]
        tr = s.get("trade")
        if tr and not tr.get("closed"):
            ev += _manage(tr, h[b], l[b], c[b], tt, old, x.iloc[:b + 1])
        for g in (1, -1):
            k = "up" if g > 0 else "dn"
            away = (g * (c[b - SIDE_N:b] - vw[b - SIDE_N:b]) < 0).mean() >= SIDE_SH
            fall = (oi[b - 1] / oi[b - 6] - 1) * 100 if oi[b - 6] > 0 else 0
            touch = h[b] >= vw[b] if g > 0 else l[b] <= vw[b]
            lastt = pd.Timestamp(s[k]["t"]) if s.get(k) else None
            if dtime(10, 0) <= tt.time() <= dtime(14, 30) and away:
                if touch and (lastt is None or (tt - lastt).total_seconds() >= SIDE_N * 60):
                    s[k] = {"t": str(tt), "fall": round(float(fall), 2), "clue": clues(g, x, vw, b, old, peers)}
                    ev.append(("touch", g, s[k]))
                elif not touch and 0 < g * (vw[b] / c[b] - 1) * 100 <= NEAR and (oi[b] / oi[b - 5] - 1) * 100 < OI5 \
                        and b == i and s.get("ready_n", 0) < MAX_READY and not _live(s) \
                        and (not s.get("ready_t") or (tt - pd.Timestamp(s["ready_t"])).total_seconds() >= 1800):
                    s["ready_n"], s["ready_t"] = s.get("ready_n", 0) + 1, str(tt)
                    ev.append(("ready", g, float(c[b]), float(vw[b]), float((oi[b] / oi[b - 5] - 1) * 100)))
            e = s.get(k)
            if not e or e.get("done") or (tt - pd.Timestamp(e["t"])).total_seconds() > WIN * 60:
                continue
            if e["fall"] >= OI5 or not all(g * (c[b - n] - vw[b - n]) > 0 for n in range(CLOSES)) \
                    or x.t.iloc[b - CLOSES + 1] < pd.Timestamp(e["t"]):
                continue
            e["done"] = True
            if b < i - 2 or _live(s) or s.get("calls", 0) >= MAX_CALL or g * (c[b] / vw[b] - 1) * 100 > RAN:
                continue
            px = float(c[b])
            hist, sd, line = ind15(bars15(old, x.iloc[:b + 1]))
            ahead = g * (line / px - 1) * 100 if sd * g < 0 else None
            st = ahead is not None and 0.1 <= ahead <= 0.6
            p1 = line if st else px * (1 + g * T1 / 100)
            p2 = px * (1 + g * max(T2, ahead + 0.2 if st else 0) / 100)
            s["calls"] = s.get("calls", 0) + 1
            s["trade"] = {"g": g, "entry": px, "stop": float(vw[b] * (1 - g * SL / 100)), "t1": float(p1), "t2": float(p2),
                          "st": st, "macd": bool(g * hist > 0), "time": f"{tt + timedelta(minutes=1):%H:%M}", "fall": e["fall"], "clue": e.get("clue")}
            ev.append(("call", g, s["trade"]))
    return ev


def clues(g, x, vw, b, old, peers):
    """Will VWAP give way? Four signs at the moment of the touch (1 Jan 2027: 258 touches, 61 days). Share that went 0.2%
    through before 0.2% back: 0 signs 24%, 1: 41%, 2: 51%, 3: 72% (4: only 12 cases, 42%). All touches: 47%."""
    return {"slope": bool(g * (vw[b] / vw[b - 15] - 1) * 100 > -0.01),              # VWAP itself no longer leaning against
            "peers": bool(peers) and all(p == g for p in peers),                  # the other two indices are already through
            "macd15": bool(g * ind15(bars15(old, x.iloc[:b + 1]))[0] > 0),
            "open": bool(g * (x.c.iloc[b] / x.o.iloc[0] - 1) > 0)}                # on the right side of today's open


def _live(s):
    return bool(s.get("trade")) and not s["trade"].get("closed")


def _manage(tr, h, l, c, t, old, x):
    g = tr["g"]
    hi, lo = (h, l) if g > 0 else (l, h)
    if g * (lo - tr["stop"]) <= 0:
        tr["closed"], tr["exit"] = "entry" if tr.get("t1_hit") else "stop", tr["stop"]
        return [("exit", tr, "sl")]
    if g * (hi - tr["t2"]) >= 0:
        tr["closed"], tr["exit"], tr["t1_hit"] = "target", tr["t2"], True
        return [("exit", tr, "t2")]
    out = []
    if not tr.get("t1_hit") and g * (hi - tr["t1"]) >= 0:
        tr["t1_hit"], tr["stop"] = True, tr["entry"]
        out.append(("exit", tr, "t1"))
    if t.time() >= dtime(15, 9):
        tr["closed"], tr["exit"] = "time", float(c)
        return out + [("exit", tr, "time")]
    if len(x) % 15 == 0:
        ok = g * ind15(bars15(old, x))[0] > 0
        if tr["macd"] and not ok:
            tr["closed"], tr["exit"] = "macd", float(c)
            return out + [("exit", tr, "macd")]
        tr["macd"] = tr["macd"] or bool(ok)
    return out


# ------------------------------------------------------------------ messages (levels shown on the INDEX, not the future)
def text(name, e, basis, opt=""):
    n = lambda p: p - basis
    if e[0] == "ready":
        _, g, px, vw, f = e
        return (f"👀 TAIYAAR RAHO — {name} (VWAP PAAR · TEST)\nBhaav VWAP ke paas: {fmt(round(n(px)))}, VWAP {fmt(round(n(vw)))}\n"
                f"5 min mein OI {abs(f):.1f}% gira. VWAP ke {'upar' if g > 0 else 'neeche'} tika to {'CALL' if g > 0 else 'PUT'} aayega\n"
                "Abhi kuch mat kharido")
    if e[0] == "call":
        g, t = e[1], e[2]
        why = (f"VWAP {'upar' if g > 0 else 'neeche'} paar, 3 min tika · OI 5 min mein {abs(t['fall']):.1f}% gira · "
               f"Target 1 = {'15-min Supertrend' if t['st'] else '0.2%'} · 15-min MACD {'saath' if t['macd'] else 'abhi ulta'} · 3:10 tak bahar")
        if t.get("clue"):
            why = f"VWAP tutne ke ishaare {sum(t['clue'].values())}/4 · " + why
        return call_card("CE" if g > 0 else "PE", f"{name} (VWAP PAAR · TEST, aaj ke liye)", n(t["entry"]), n(t["stop"]), n(t["t1"]),
                         n(t["t2"]), why, name) + opt
    t, why = e[1], e[2]
    nm = f"{name} (VWAP PAAR) {'CE' if t['g'] > 0 else 'PE'}"
    r = t["g"] * (t.get("exit", t["entry"]) / t["entry"] - 1) * 100
    return {"sl": f"🛑 EXIT {nm} — " + ("entry pe wapas, bacha hua aadha band karo" if t.get("t1_hit") else f"SL {fmt(round(n(t['stop'])))} hit"),
            "t1": f"✅ EXIT {nm} — Target 1 hit @ {fmt(round(n(t['t1'])))}\nAadha book karo, SL ab entry {fmt(round(n(t['entry'])))}",
            "t2": f"✅ EXIT {nm} — Target 2 hit @ {fmt(round(n(t['t2'])))}\nPoora book karo",
            "macd": f"⏰ EXIT {nm} — 15-min MACD palat gaya, bahar niklo ({r:+.2f}%)",
            "time": f"⏰ EXIT {nm} — 3:10, bahar niklo ({r:+.2f}%)"}[why]


# ------------------------------------------------------------------ live
def _candles(j):
    x = pd.DataFrame([r[:7] for r in (j.get("candles") or []) if len(r) >= 7], columns=["t", "o", "h", "l", "c", "v", "oi"])
    x["t"] = pd.to_datetime(x.t, unit="s", utc=True).dt.tz_convert(IST).dt.tz_localize(None)
    x = x.drop_duplicates("t", keep="last").sort_values("t")                     # FYERS sometimes returns the day twice
    return x[(x.t.dt.time >= dtime(9, 15)) & (x.t.dt.time < dtime(15, 30))].reset_index(drop=True)


def _hist(d, sym, res, a, b, cont):
    return d._get("history", {"symbol": sym, "resolution": res, "date_format": 1, "cont_flag": cont, "oi_flag": 1,
                              "range_from": f"{a:%Y-%m-%d}", "range_to": f"{b:%Y-%m-%d}"})


def _future(name, today):
    from fyers_api import master
    m = master(NAMES[name][0])
    f = m[(m.und == name) & m.ticker.astype(str).str.endswith("FUT")].copy()
    f["exp"] = pd.to_datetime(pd.to_numeric(f.expiry, errors="coerce"), unit="s", utc=True).dt.tz_convert(IST).dt.date
    return str(f[f.exp >= today].sort_values("exp").iloc[0].ticker)


def _spot(d, name):
    """Index price now, to turn the future's levels into index levels."""
    from fyers_api import IDX
    q = d._get("quotes", {"symbols": IDX[NAMES[name][1]]})
    return float(q["d"][0]["v"]["lp"])


def _option(d, name, g, spot, today):
    try:
        u, st = {"UnderlyingScrip": NAMES[name][1], "UnderlyingSeg": "IDX_I"}, NAMES[name][2]
        exp = sorted(e for e in d._post("/optionchain/expirylist", u) if e[:10] >= str(today))[0]
        oc = {float(k): v for k, v in (d._post("/optionchain", {**u, "Expiry": exp}).get("oc") or {}).items()}
        k, sd = round(spot / st) * st, "ce" if g > 0 else "pe"
        p = float((oc.get(float(k), {}).get(sd) or {}).get("last_price") or 0)
        return (f"\n🎫 Option: {k} {sd.upper()} ({exp[8:10]}-{exp[5:7]}) · ₹{p:,.1f}"
                + ("\n⚠️ Aaj expiry: premium poora zero ho sakta hai" if exp[:10] == str(today) else "")) if p else "", {"k": k, "exp": exp[:10], "p0": p}
    except Exception as e:
        print("vwap_fast option:", type(e).__name__)
        return "", None


def _load(today):
    for p in (os.path.join(CACHE, FILE), os.path.join(STATE, FILE)):
        try:
            s = json.load(open(p))
            if s.get("day") == str(today):
                return s
        except Exception:
            pass
    return {"day": str(today)}


def main():
    import cross15
    from fyers_api import Fyers
    today, born = datetime.now(IST).date(), max(os.path.getmtime(MINE), os.path.getmtime(cross15.__file__))
    S, d, sym, old, old5 = _load(today), None, {}, {}, {}
    print("vwap_fast started", flush=True)
    while True:
        now = datetime.now(IST)
        if now.time() >= dtime(15, 12) or max(os.path.getmtime(MINE), os.path.getmtime(cross15.__file__)) != born:       # day over / new code pulled: loop.sh restarts it
            print("vwap_fast stop", flush=True)
            return
        if now.time() >= dtime(9, 29):
            if d is None or not d.ok:
                d = Fyers()
            for name in NAMES if d.ok else ():
                try:
                    if name not in sym:
                        sym[name] = _future(name, today)
                        o = _candles(_hist(d, sym[name], "5", today - timedelta(days=28), today - timedelta(days=1), 1))
                        old5[name] = o[o.t.dt.date < today].reset_index(drop=True)
                        old[name] = cross15.bars(old5[name], 15)
                    x = _candles(_hist(d, sym[name], "1", today, today, 0))
                    x = x[(x.t.dt.date == today) & (x.t <= now.replace(tzinfo=None) - timedelta(minutes=1))].reset_index(drop=True)
                    try:
                        cross15.run(d, name, sym[name], x, old5[name], now, lambda: _spot(d, name))
                    except Exception as e:
                        print("cross15", name, type(e).__name__, d._clean(str(e))[:90], flush=True)
                    s = S.setdefault(name, {})
                    s["side"] = 1 if len(x) and x.c.iloc[-1] > ((x.h + x.l + x.c) / 3 * x.v).sum() / max(x.v.sum(), 1) else -1
                    for e in step(s, x, old[name], now, None, [S[m]["side"] for m in NAMES if m != name and "side" in S.get(m, {})]):
                        if e[0] in ("ready", "touch"):           # watched silently (Pavan, 1 Jan: no TAIYAAR messages, only calls)
                            S.setdefault("log", []).append([f"{now:%H:%M:%S}", name, e[0], e[1], e[2] if e[0] == "touch" else ""])
                            continue
                        if e[0] == "exit":
                            basis, opt = e[1].get("basis", 0), ""
                        else:
                            spot = _spot(d, name)
                            basis, opt = float(x.c.iloc[-1]) - spot, ""
                            if e[0] == "call":
                                e[2]["basis"] = basis
                                opt, e[2]["opt"] = _option(d, name, e[1], spot, today)
                        telegram(text(name, e, basis, opt))
                        S.setdefault("log", []).append([f"{now:%H:%M:%S}", name, e[0], e[1] if e[0] != "exit" else e[2]])
                        if e[0] == "call":
                            S.setdefault("trades", []).append(dict(e[2], name=name))
                        elif e[0] == "exit":
                            for z in S.get("trades", []):
                                if z["name"] == name and z["time"] == e[1]["time"]:
                                    z.update(e[1])
                except Exception as e:
                    print("vwap_fast", name, type(e).__name__, d._clean(str(e))[:90], flush=True)
            json.dump(S, open(os.path.join(CACHE, FILE), "w"), indent=1, default=str)
        time.sleep(max(60 - datetime.now(IST).second + 4, 5))                    # just after the next minute closes


if __name__ == "__main__":
    sys.exit(main())
