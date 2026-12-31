"""TREND DIN (TEST, 31 Dec 2026) - Pavan's reading of an expiry day, for NIFTY and SENSEX:
  kis taraf : 15-min MACD on one side since the morning (75%+ of today's closed bars) and price on that side of the day's average
  kab       : 5-min close beyond the last hour's high / low (buyers / sellers really arrive), 10:15 - 2:45, first one of the day
  kahan tak : target 1 = next OI wall, target 2 = the wall after it. SL 0.3%, moved to entry after target 1. Out by 3:10.
5 Oct - 30 Dec 2026, one call per index per day: 90 calls, 67% up, avg +0.09% (halves +0.07 / +0.10), T1 reached 46%.
Expiry days only: 17 calls, 82% up, avg +0.16%. Same break with the MACD AGAINST it: about 0%.
Not useful in the test: volume surge on the break, the 15-min MACD cross alone (+0.02%), BANKNIFTY.
"""
from datetime import datetime, time as dtime

import pandas as pd

from common import WALL_FRAC, call_card, fmt
from index_oi import BAND, IDX

SL, NEED = 0.3, 0.75
NAMES = ("NIFTY", "SENSEX")


def hist15(df):
    """15-min MACD minus its signal line, for every closed 15-min bar."""
    d = df[(df.t.dt.time >= dtime(9, 15)) & (df.t.dt.time < dtime(15, 30))].set_index("t")
    c = d.c.resample("15min").last().dropna()
    n = d.c.resample("15min").count().reindex(c.index)
    if len(n) and n.iloc[-1] < 3:                            # the running bar is not closed yet
        c = c.iloc[:-1]
    m = c.ewm(span=12, adjust=False).mean() - c.ewm(span=26, adjust=False).mean()
    return m - m.ewm(span=9, adjust=False).mean()


def signals(df, today):
    """[(row in today's candles, +1/-1, MACD share, since when)] so far today."""
    x = df[(df.t.dt.date == today) & (df.t.dt.time < dtime(15, 30))].reset_index(drop=True)
    h = hist15(df)
    h = h[h.index.date == today]
    av = ((x.h + x.l + x.c) / 3).expanding().mean().values
    out, last = [], {1: -99, -1: -99}
    for i in range(12, len(x)):
        if x.t[i].time() > dtime(14, 45):
            break
        for g in (1, -1):
            brk = x.c[i] > x.h[i - 12:i].max() if g > 0 else x.c[i] < x.l[i - 12:i].min()
            if not brk or i - last[g] < 12:
                continue
            last[g] = i
            hh = h[h.index + pd.Timedelta(minutes=15) <= x.t[i] + pd.Timedelta(minutes=5)] * g
            if len(hh) < 4 or g * (x.c[i] - av[i]) <= 0:
                continue
            share = float((hh.iloc[1:] > 0).mean())
            fresh = share < 0.5 and hh.iloc[-1] > 0         # MACD turned only now (Pavan, 31 Dec): fine too; 50-75% = whipsaw, no
            if share < NEED and not fresh:
                continue
            bad = [k for k, v in enumerate(hh) if v <= 0]
            k = bad[-1] + 1 if bad else 0
            since = f"{hh.index[k] + pd.Timedelta(minutes=15):%H:%M}" if k < len(hh) else "abhi"
            out.append((i, g, share, since))
    return x, out


def chain(d, name, today):
    """Nearest expiry INCLUDING today's: (expiry, {strike: {ce: {oi, last_price}, pe: ...}}) or (None, {})."""
    try:
        u = {"UnderlyingScrip": IDX[name]["dhan"], "UnderlyingSeg": "IDX_I"}
        exps = d._post("/optionchain/expirylist", u)
        exp = sorted(e for e in exps if e[:10] >= str(today))[0]
        j = d._post("/optionchain", {**u, "Expiry": exp})
        return exp[:10], {float(k): v for k, v in (j.get("oc") or {}).items()}
    except Exception as e:
        print("trend_day chain:", type(e).__name__)
        return None, {}


def targets(oc, side, px):
    """Next two OI walls beyond the price (at least 0.12% away), each 0.02% before the wall."""
    g = 1 if side == "CE" else -1
    q = {k: float((v.get(side.lower()) or {}).get("oi") or 0) for k, v in oc.items() if abs(k / px - 1) < BAND}
    top = max(q.values(), default=0)
    w = sorted((k for k, o in q.items() if top and o >= WALL_FRAC * top and g * (k / px - 1) * 100 >= 0.12), key=lambda k: g * k)
    step = lambda k: k - g * px * 0.0002
    if not w:
        return px * (1 + g * 0.003), px * (1 + g * 0.006), []
    return step(w[0]), step(w[1]) if len(w) > 1 else step(w[0]) + g * px * 0.003, w[:2]


def manage(tr, x, now, msgs, df=None):
    g = 1 if tr["side"] == "CE" else -1
    nm = f"{tr['name']} (TREND DIN) {tr['side']}"
    for b in x[x.t > datetime.fromisoformat(tr["seen"])].itertuples():
        tr["seen"] = str(b.t)
        hi, lo = (b.h, b.l) if g > 0 else (b.l, b.h)
        if g * (lo - tr["stop"]) <= 0:
            tr["closed"] = "entry" if tr.get("t1_hit") else "stop"
            msgs.append(f"🛑 EXIT {nm} — " + (f"entry {fmt(tr['stop'])} pe wapas, bacha hua aadha bhi band karo" if tr.get("t1_hit")
                                             else f"SL {fmt(tr['stop'])} hit"))
            return
        if g * (hi - tr["t2"]) >= 0:
            tr["t1_hit"], tr["closed"] = True, "target"
            msgs.append(f"✅ EXIT {nm} — Target 2 hit @ {fmt(tr['t2'])}\nPoora book karo")
            return
        if not tr.get("t1_hit") and g * (hi - tr["t1"]) >= 0:
            tr["t1_hit"], tr["stop"] = True, tr["entry"]
            msgs.append(f"✅ EXIT {nm} — Target 1 (OI wall) hit @ {fmt(tr['t1'])}\nAadha book karo, SL ab entry {fmt(tr['entry'])}")
    if df is not None and now.time() < dtime(15, 10):       # 15-min MACD turned against the trade: buyers / sellers left
        h = hist15(df)
        h = h[h.index + pd.Timedelta(minutes=15) > datetime.fromisoformat(tr["born"])] if tr.get("born") else h.iloc[:0]
        if len(h) and g * h.iloc[-1] < 0:
            tr["closed"] = "macd"
            c = float(x.c.iloc[-1])
            tr["exit"] = c
            msgs.append(f"⏰ EXIT {nm} — 15-min MACD palat gaya, bahar niklo @ {fmt(c)} ({g * (c / tr['entry'] - 1) * 100:+.2f}%)")
            return
    if now.time() >= dtime(15, 10):
        tr["closed"] = "time"
        c = float(x.c.iloc[-1])
        msgs.append(f"⏰ EXIT {nm} — 3:10, bahar niklo @ {fmt(c)} ({g * (c / tr['entry'] - 1) * 100:+.2f}%)")


def run(now, data, st, msgs, dhan):
    s = st.setdefault("trend", {"sent": [], "trades": []})
    today = now.date()
    for name in NAMES:
        df = data.get(IDX[name]["yahoo"])
        if df is None or not (df.t.dt.date == today).any():
            continue
        x, sg = signals(df, today)
        tr = next((t for t in s["trades"] if t["name"] == name), None)
        if tr:                                               # one call per index per day
            if not tr.get("closed"):
                manage(tr, x, now, msgs, df)
            continue
        if now.time() > dtime(14, 58):
            continue
        for i, g, share, since in sg:
            if i < len(x) - 3 or f"{name}{i}{g}" in s["sent"]:
                continue
            s["sent"].append(f"{name}{i}{g}")
            px, side = float(x.c.iloc[-1]), "CE" if g > 0 else "PE"
            if g * (px / x.c[i] - 1) * 100 > 0.15:           # already ran
                continue
            exp, oc = chain(dhan, name, today) if getattr(dhan, "ok", False) else (None, {})
            t1, t2, w = targets(oc, side, px)
            stop = px * (1 - g * SL / 100)
            exday = exp == str(today)
            why = (f"15-min MACD {since} se {'green' if g > 0 else 'red'} {'(abhi palta)' if share < 0.5 else f'(din ka {share * 100:.0f}%)'} · ab 1 ghante ka "
                   f"{'high' if g > 0 else 'low'} toda" + (f" · rukawat: {' phir '.join(fmt(k) for k in w)} ka OI" if w else "")
                   + " · 3:10 tak bahar")
            c = call_card(side, f"{name} (TREND DIN · TEST{', AAJ EXPIRY' if exday else ''})", px, stop, t1, t2, why, name)
            k = round(px / (50 if name == "NIFTY" else 100)) * (50 if name == "NIFTY" else 100)
            p = float((oc.get(float(k), {}).get(side.lower()) or {}).get("last_price") or 0)
            if p:
                c += f"\n🎫 Option: {k} {side} ({exp[8:10]}-{exp[5:7]}) · ₹{p:,.1f}"
                if exday:
                    c += "\n⚠️ Aaj expiry: premium poora zero ho sakta hai"
            msgs.append(c)
            s["trades"].append({"name": name, "side": side, "entry": px, "stop": stop, "t1": t1, "t2": t2, "walls": w,
                                "seen": str(x.t.iloc[-1]), "born": str(x.t.iloc[-1] + pd.Timedelta(minutes=5)), "time": f"{now:%H:%M}", "macd": round(share, 2), "expiry_day": exday,
                                "opt": {"k": k, "exp": exp, "p0": p}})
            break
