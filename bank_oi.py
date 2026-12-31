"""BANK NIFTY 'NAYA PAISA' (TEST, 31 Dec 2026): a move between the OI walls, which index_oi.py cannot see.

Future's 5-min close beyond the last hour's high / low AND the future's OI up more than 0.5% in 30 minutes
(fresh positions behind the move, not just stops). Same direction again only after an hour.
5 Oct - 30 Dec 2026, 32 signals on 23 days: SL 0.3% / target 0.6% -> 62% up, avg +0.20% (Oct +0.05, Nov +0.31, Dec +0.11);
target 0.3% -> 78% reached or up, avg +0.15%. The same break WITHOUT new OI: 148 signals, avg -0.03%.
Falling OI (short covering) gave nothing. NIFTY, SENSEX, FINNIFTY, MIDCPNIFTY: weak, so BANKNIFTY only.
About 60 variants were looked at, so live results may well be lower.
"""
from datetime import date, datetime, time as dtime, timedelta

import numpy as np
import pandas as pd

from common import IST, call_card, fmt

SL, T1, T2, OI_UP = 0.3, 0.3, 0.6, 0.5
NAME = "BANKNIFTY"


def fut(d, now):
    """Today's closed 5-min candles of the near BANKNIFTY future with OI."""
    from fyers_api import master
    m = master("NSE_FO")
    f = m[(m.und == NAME) & (m.ticker.astype(str).str.endswith("FUT"))].copy()
    f["exp"] = pd.to_datetime(pd.to_numeric(f.expiry, errors="coerce"), unit="s", utc=True).dt.tz_convert(IST).dt.date
    f = f[f.exp >= now.date()].sort_values("exp")
    j = d._get("history", {"symbol": str(f.iloc[0].ticker), "resolution": "5", "date_format": 1, "cont_flag": 0, "oi_flag": 1,
                           "range_from": f"{now:%Y-%m-%d}", "range_to": f"{now:%Y-%m-%d}"})
    c = [x[:7] for x in (j.get("candles") or []) if len(x) >= 7]
    x = pd.DataFrame(c, columns=["t", "o", "h", "l", "c", "v", "oi"])
    x["t"] = pd.to_datetime(x.t, unit="s", utc=True).dt.tz_convert(IST).dt.tz_localize(None)
    x = x.drop_duplicates("t", keep="last").sort_values("t")
    end = now.replace(tzinfo=None) - timedelta(minutes=5)
    return x[(x.t.dt.date == now.date()) & (x.t.dt.time < dtime(15, 30)) & (x.t <= end)].reset_index(drop=True)


def signals(x):
    """[(row, +1 / -1, OI change %)] of the whole day so far."""
    out, last = [], {1: -99, -1: -99}
    h, l, c, oi = x.h.values, x.l.values, x.c.values, x.oi.values
    for i in range(12, len(x)):
        if x.t[i].time() > dtime(14, 30):
            break
        for g in (1, -1):
            brk = c[i] > h[i - 12:i].max() if g > 0 else c[i] < l[i - 12:i].min()
            if not brk or i - last[g] < 12:
                continue
            last[g] = i
            up = (oi[i] / oi[i - 6] - 1) * 100 if oi[i - 6] > 0 else 0
            if up > OI_UP:
                out.append((i, g, up))
    return out


def option(d, bh, today, px, side):
    """Card line with the ATM strike of the running expiry and its live premium."""
    try:
        o = bh[(bh.FinInstrmTp == "IDO") & (bh.TckrSymb == NAME) & (bh.OptnTp == side)]
        exps = sorted({str(e)[:10] for e in o.XpryDt.dropna()})
        exp = next(e for e in exps if np.busday_count(today, date.fromisoformat(e)) > 1)
        k = round(px / 100) * 100
        j = d._post("/optionchain", {"UnderlyingScrip": 25, "UnderlyingSeg": "IDX_I", "Expiry": exp})
        p = next(float((v.get(side.lower()) or {}).get("last_price") or 0) for s, v in j["oc"].items() if float(s) == k)
        lot = int(o.NewBrdLotQty.iloc[0])
        return (f"\n🎫 Option: {k} {side} ({exp[8:10]}-{exp[5:7]}) · ₹{p:,.0f} · 1 lot ({lot}) ≈ ₹{p * lot:,.0f}" if p else ""), \
            {"k": k, "exp": exp, "p0": p}
    except Exception as e:
        print("bank_oi option:", type(e).__name__)
        return "", None


def manage(tr, ix, now, msgs):
    """ix: today's closed 5-min candles of the index."""
    g = 1 if tr["side"] == "CE" else -1
    nm = f"{NAME} (NAYA PAISA) {tr['side']}"          # not 'EXIT NAME CE': common.keep() mutes that shape (stocks)
    for b in ix[ix.t > datetime.fromisoformat(tr["seen"])].itertuples():
        tr["seen"] = str(b.t)
        hi, lo = (b.h, b.l) if g > 0 else (b.l, b.h)
        if g * (lo - tr["stop"]) <= 0:
            tr["closed"] = "stop"
            msgs.append(f"🛑 EXIT {nm} — SL {fmt(tr['stop'])} hit" + (" (aadha pehle hi book)" if tr.get("t1_hit") else ""))
            return
        if g * (hi - tr["t2"]) >= 0:
            tr["closed"] = "target"
            msgs.append(f"✅ EXIT {nm} — Target 2 hit @ {fmt(tr['t2'])}\nPoora book karo")
            return
        if not tr.get("t1_hit") and g * (hi - tr["t1"]) >= 0:
            tr["t1_hit"] = True
            msgs.append(f"✅ EXIT {nm} — Target 1 hit @ {fmt(tr['t1'])}\nAadha book karo")
    if now.time() >= dtime(15, 10):
        tr["closed"] = "time"
        c = float(ix.c.iloc[-1])
        msgs.append(f"⏰ EXIT {nm} — 3:10, bahar niklo @ {fmt(c)} ({g * (c / tr['entry'] - 1) * 100:+.2f}%)")


def run(now, data, bh, st, msgs, dhan):
    s = st.setdefault("bnoi", {"sent": [], "trades": []})
    ix = data.get("^NSEBANK")
    if ix is None:
        return
    ix = ix[ix.t.dt.date == now.date()]
    if ix.empty:
        return
    for tr in s["trades"]:
        if not tr.get("closed"):
            manage(tr, ix, now, msgs)
    if not (dtime(10, 19) <= now.time() <= dtime(14, 42)) or not getattr(dhan, "ok", False) or not getattr(dhan, "fyers", False):
        return
    x = fut(dhan, now)
    for i, g, up in signals(x):
        key = f"{x.t[i]:%H:%M}|{g}"
        if key in s["sent"] or i < len(x) - 3:              # only a break of the last 15 minutes
            continue
        s["sent"].append(key)
        side = "CE" if g > 0 else "PE"
        if any(t["side"] == side and not t.get("closed") for t in s["trades"]):
            continue
        px, last = float(ix.c.iloc[-1]), float(x.c.iloc[-1])
        if g * (last / x.c[i] - 1) * 100 > 0.15:            # half the first target already gone
            continue
        lv = lambda p: round(px * (1 + g * p / 100), 1)
        otxt, orec = option(dhan, bh, now.date(), px, side)
        msgs.append(call_card(side, f"{NAME} (NAYA PAISA · TEST, aaj ke liye)", px, lv(-SL), lv(T1), lv(T2),
                              f"1 ghante ka {'high' if g > 0 else 'low'} toda, future OI 30 min mein +{up:.1f}% · 3:10 tak bahar",
                              NAME) + otxt)
        s["trades"].append({"side": side, "entry": px, "stop": lv(-SL), "t1": lv(T1), "t2": lv(T2), "seen": str(ix.t.iloc[-1]),
                            "time": f"{now:%H:%M}", "oi": round(up, 2), "opt": orec})
