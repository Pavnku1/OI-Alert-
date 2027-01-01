"""15M CROSS -> SUPERTREND (TEST, 1 Jan 2027) - Pavan's pattern for NIFTY, BANKNIFTY, SENSEX. Called every minute by vwap_fast.py.

Entry : 15-min MACD crosses its signal line on a candle that closes by 12:45, while price is still on the wrong side of the
        future's VWAP, at most 0.6 ATR away from it, and the opposite 15-min Supertrend stands beyond VWAP.
Target: that Supertrend (it moves; the level of the last closed 15-min candle counts). SL 0.4%. Out by 3:10 next trading day.
Card shows whether the 5-min Supertrend has already turned: VWAP broke 79% of the time then, 43% otherwise.
Year 2026 (244 days, FYERS futures): 38 crosses, VWAP broken 87%, Supertrend reached 74% (76 / 71 in the two halves),
avg +0.24% on the index; with the 5-min Supertrend 17 crosses, 82%. After 12:45: 43%, avg -0.07%.
Conditions were picked on this same year, so expect less live. Index move, not option premium. Paper first.
"""
import json
import os
from datetime import datetime, time as dtime, timedelta

import numpy as np
import pandas as pd

from common import STATE, call_card, fmt, telegram

FILE, SL, LAST, NEAR = "cross15.json", 0.4, dtime(12, 45), 0.6


def supertrend(h, l, c):
    pc = np.r_[c[0], c[:-1]]
    a = pd.Series(np.maximum(h - l, np.maximum(abs(h - pc), abs(l - pc)))).ewm(alpha=0.1, adjust=False).mean().values
    up, lo, s, L = (h + l) / 2 + 3 * a, (h + l) / 2 - 3 * a, np.ones(len(c)), np.zeros(len(c))
    for i in range(1, len(c)):
        up[i] = min(up[i], up[i - 1]) if c[i - 1] <= up[i - 1] else up[i]
        lo[i] = max(lo[i], lo[i - 1]) if c[i - 1] >= lo[i - 1] else lo[i]
        s[i] = 1 if c[i] > up[i - 1] else -1 if c[i] < lo[i - 1] else s[i - 1]
        L[i] = lo[i] if s[i] > 0 else up[i]
    return s, L, a


def bars(x, n):
    """Closed n-minute candles (t = start, h, l, c) of whole days; the running candle at the end is left out."""
    k = x.t.dt.normalize() + pd.to_timedelta(9 * 60 + 15 + ((x.t.dt.hour * 60 + x.t.dt.minute - 555) // n) * n, unit="min")
    return x.groupby(k.values).agg(h=("h", "max"), l=("l", "min"), c=("c", "last")).rename_axis("t").reset_index()


def cross(q15, q5, vwap):
    """Is the last closed 15-min candle an entry? -> dict or None."""
    c = q15.c
    m = c.ewm(span=12, adjust=False).mean() - c.ewm(span=26, adjust=False).mean()
    hh = (m - m.ewm(span=9, adjust=False).mean()).values
    g = 1 if hh[-1] > 0 >= hh[-2] else -1 if hh[-1] < 0 <= hh[-2] else 0
    if not g or (q15.t.iloc[-1] + timedelta(minutes=15)).time() > LAST:
        return None
    s, L, a = supertrend(q15.h.values, q15.l.values, c.values)
    e = float(c.iloc[-1])
    dv, ds, atr = g * (vwap / e - 1) * 100, g * (L[-1] / e - 1) * 100, a[-1] / e * 100
    if g * s[-1] > 0 or dv <= 0.03 or ds <= dv or dv / atr > NEAR:
        return None
    s5 = supertrend(q5.h.values, q5.l.values, q5.c.values)[0][-1]
    return {"g": g, "entry": e, "vwap": float(vwap), "st": float(L[-1]), "s5": bool(g * s5 > 0)}


def manage(tr, b, line, side):
    """One candle b (t,o,h,l,c) against an open trade. line / side: 15-min Supertrend of the last closed candle. -> reason or None"""
    g, e = tr["g"], tr["entry"]
    hi, lo = (b.h, b.l) if g > 0 else (b.l, b.h)
    stop = e * (1 - g * SL / 100)
    if g * (lo - stop) <= 0:
        tr["exit"] = float(b.o if g * (b.o - stop) < 0 else stop)
        return "sl"
    if g * side < 0:
        tr["st"] = float(line)
        if g * (hi - line) >= 0:
            tr["exit"] = float(b.o if g * (b.o - line) > 0 else line)
            return "target"
    elif side and g * side > 0:                              # turned in our favour on the candle that just closed
        tr["exit"] = float(b.o)
        return "target"
    if str(b.t.date()) != tr["day"] and b.t.time() >= dtime(15, 9):
        tr["exit"] = float(b.c)
        return "time"
    return None


def exit_text(name, tr, why):
    r = tr["g"] * (tr["exit"] / tr["entry"] - 1) * 100
    nm, lv = f"{name} (15M CROSS) {'CE' if tr['g'] > 0 else 'PE'}", fmt(round(tr["exit"] - tr.get("basis", 0)))
    return {"sl": f"🛑 EXIT {nm} — SL hit @ {lv} ({r:+.2f}%)",
            "target": f"✅ EXIT {nm} — Supertrend chhua @ {lv} ({r:+.2f}%)\nPoora book karo",
            "time": f"⏰ EXIT {nm} — doosra din 3:10, bahar niklo @ {lv} ({r:+.2f}%)"}[why]


def card(name, tr, opt=""):
    n = lambda p: round(p - tr.get("basis", 0))
    g, ce = tr["g"], tr["g"] > 0
    why = (f"15-min MACD cross · VWAP {fmt(n(tr['vwap']))} paas hai · 5-min Supertrend "
           + (f"{'hara' if ce else 'lal'} ✔ (mazboot)" if tr["s5"] else "abhi saath nahi (kam mazboot)")
           + " · target = 15-min Supertrend, wo hilta rahega · kal 3:10 tak")
    return call_card("CE" if ce else "PE", f"{name} (15M CROSS → SUPERTREND · TEST)", n(tr["entry"]),
                     n(tr["entry"] * (1 - g * SL / 100)), n(tr["st"]), None, why, name) + opt


def load():
    try:
        return json.load(open(os.path.join(STATE, FILE)))
    except Exception:
        return {"open": {}, "closed": [], "seen": {}}


def save(s):
    json.dump(s, open(os.path.join(STATE, FILE), "w"), indent=1, default=str)      # written only when something happened


def option(d, name, g, spot, today):
    """ATM strike of the nearest expiry after today (the trade may run into tomorrow)."""
    from vwap_fast import NAMES
    try:
        u, st = {"UnderlyingScrip": NAMES[name][1], "UnderlyingSeg": "IDX_I"}, NAMES[name][2]
        exp = sorted(e for e in d._post("/optionchain/expirylist", u) if e[:10] > str(today))[0]
        oc = {float(k): v for k, v in (d._post("/optionchain", {**u, "Expiry": exp}).get("oc") or {}).items()}
        k, sd = round(spot / st) * st, "ce" if g > 0 else "pe"
        p = float((oc.get(float(k), {}).get(sd) or {}).get("last_price") or 0)
        return (f"\n🎫 Option: {k} {sd.upper()} ({exp[8:10]}-{exp[5:7]}) · ₹{p:,.1f}" if p else ""), {"k": k, "exp": exp[:10], "p0": p}
    except Exception as e:
        print("cross15 option:", type(e).__name__)
        return "", None


def run(d, name, sym, x, old5, now, spot_fn, send=telegram):
    """x: today's closed 1-min candles of the future; old5: earlier days' 5-min candles."""
    if len(x) < 15:
        return
    S, dirty, today = load(), False, x.t.iloc[-1].date()
    whole = lambda n: x.iloc[:(len(x) // n) * n]
    q15 = pd.concat([bars(old5, 15), bars(whole(15), 15)], ignore_index=True)
    tr = S["open"].get(name)
    if tr:
        if tr.get("sym") != sym:                             # contract rolled over: move the levels to the new future
            basis = float(x.c.iloc[-1]) - spot_fn()
            tr["entry"], tr["basis"], tr["sym"], dirty = tr["entry"] - tr["basis"] + basis, basis, sym, True
        s, L, _ = supertrend(q15.h.values, q15.l.values, q15.c.values)
        for b in x[x.t > pd.Timestamp(tr["seen"])].itertuples():
            k = int((q15.t + timedelta(minutes=15) <= b.t).sum()) - 1
            tr["seen"] = str(b.t)
            why = manage(tr, b, L[k], s[k])
            if why:
                tr["why"], tr["out"] = why, str(b.t)
                S["closed"].append(dict(tr, name=name))
                del S["open"][name]
                send(exit_text(name, tr, why))
                dirty = True
                break
    k = len(x) // 15
    key = f"{today} {k}"
    if k and S["seen"].get(name) != key and name not in S["open"] and q15.t.iloc[-1].time() < LAST:
        late = len(x) - k * 15
        if late <= 4:
            w = whole(15)
            tp = (w.h + w.l + w.c) / 3
            q5 = pd.concat([old5[["t", "h", "l", "c"]], bars(w, 5)], ignore_index=True)
            t = cross(q15, q5, float((tp * w.v).sum() / max(w.v.sum(), 1)))
            S["seen"][name] = key
            if t and abs(x.c.iloc[-1] / t["entry"] - 1) * 100 <= 0.12:
                spot = spot_fn()
                basis = float(x.c.iloc[-1]) - spot
                opt, rec = option(d, name, t["g"], spot, today)
                t.update(day=str(today), time=f"{now:%H:%M}", sym=sym, basis=basis, seen=str(x.t.iloc[-1]), opt=rec)
                S["open"][name] = t
                send(card(name, t, opt))
                dirty = True
    if dirty:
        save(S)
