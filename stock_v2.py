"""STOCK CALLS v2 (29 Dec 2026, Pavan) — replaces the old stock intraday OI-break calls (those lost money).

Rule (15-min candles, from the 9:15 candle i.e. first check at 9:30):
  1. MACD (12,26,9) crosses, and within 3 candles Supertrend (10,3) flips the SAME way -> entry on the flip candle
     (Cummins 28 Dec: MACD 10:15, Supertrend 10:30, entry 4,230 -> 4,300 wall).
  2. Price on the right side of VWAP (CE above, PE below).
  3. Nifty moving the same way today (CE: Nifty up from yesterday's close, PE: down).
  4. Next OI wall >= 1% away (CE: call wall above, PE: put wall below) -> that wall is the target.
  5. Live OI at the signal (FYERS chain, strikes +-3%):
       CE: call unwinding (call OI below yesterday) OR put writing >= 10%
       PE: put unwinding OR call writing >= 10%
SL = Supertrend line. Target 1 = halfway to the wall (book half, SL to entry), Target 2 = the wall. Exit by 3:10.
60-day test (Oct-Dec, 15-min): rule alone 53% wins / +0.09%; with Nifty same way 59% / +0.23%; with
same-day call unwinding 68% / +0.36% (that OI was end-of-day, so live numbers will be lower) -> TEST calls.
Every signal is logged to state/v2_log.json (sent or not) so the filters can be checked after 2 weeks.
"""
from datetime import datetime, time as dtime

import numpy as np
import pandas as pd

from common import call_card, fmt, load, save

MAX_PER_SCAN, MAX_PER_DAY = 4, 12


def _bars15(df, today, now):
    """Closed 15-min candles (9:15, 9:30, ...) from 5-min candles, several days."""
    x = df.set_index("t").sort_index()
    g = x.resample("15min", origin="start_day", offset="15min")
    b = pd.DataFrame({"o": g.o.first(), "h": g.h.max(), "l": g.l.min(), "c": g.c.last(), "v": g.v.sum(),
                      "n": g.c.count()}).dropna(subset=["c"]).reset_index()
    b = b[(b.t.dt.time >= dtime(9, 15)) & (b.t.dt.time < dtime(15, 30))]
    b = b[b.t + pd.Timedelta(minutes=15) <= pd.Timestamp(now).replace(second=0, microsecond=0)]
    return b.reset_index(drop=True)


def _supertrend(h, l, c, n=10, m=3):
    pc = c.shift(1)
    tr = pd.concat([h - l, (h - pc).abs(), (l - pc).abs()], axis=1).max(axis=1)
    a = tr.ewm(alpha=1 / n).mean()
    hl = (h + l) / 2
    ub, lb = (hl + m * a).values, (hl - m * a).values
    fu, fl = ub.copy(), lb.copy()
    d = np.ones(len(c))
    cv = c.values
    for i in range(1, len(c)):
        fu[i] = ub[i] if (ub[i] < fu[i - 1] or cv[i - 1] > fu[i - 1]) else fu[i - 1]
        fl[i] = lb[i] if (lb[i] > fl[i - 1] or cv[i - 1] < fl[i - 1]) else fl[i - 1]
        d[i] = 1 if cv[i] > fu[i - 1] else -1 if cv[i] < fl[i - 1] else d[i - 1]
    return d, np.where(d > 0, fl, fu)


def _live_oi(dhan, sym, spot):
    """(call OI change %, put OI change %) vs yesterday for strikes within +-3%, or None."""
    if dhan is None or not getattr(dhan, "ok", False):
        return None
    try:
        import mypos
        _, ch = mypos.chain(dhan, sym, None, skip_near_days=2)
        n = ch[(ch.index > spot * 0.97) & (ch.index < spot * 1.03)]
        ce = (n.ce.sum() / n.ce0.sum() - 1) * 100 if n.ce0.sum() > 0 else 0.0
        pe = (n.pe.sum() / n.pe0.sum() - 1) * 100 if n.pe0.sum() > 0 else 0.0
        return round(ce, 1), round(pe, 1)
    except Exception:
        return None


def run(now, data, W, st, msgs, dhan, today, nchg):
    if now.time() < dtime(9, 30) or now.time() > dtime(14, 45):
        return
    v2 = st.setdefault("v2", {"sent": [], "n": 0})
    log = load("v2_log.json", [])
    new = []
    for s, w in W.items():
        df = data.get(s)
        if df is None or len(df) < 120:
            continue
        b = _bars15(df, today, now)
        if len(b) < 40 or b.t.iloc[-1].date() != today:
            continue
        i = len(b) - 1
        if b.n.iloc[i] < 3 or b.t.iloc[i].time() > dtime(14, 15):     # last 15-min candle must be complete
            continue
        c, h, l = b.c, b.h, b.l
        mac = c.ewm(span=12).mean() - c.ewm(span=26).mean()
        sig = mac.ewm(span=9).mean()
        d, line = _supertrend(h, l, c)
        if d[i] == d[i - 1]:
            continue                                         # Supertrend did not flip on the last closed candle
        bull = d[i] > 0
        cross = [(mac[j] > sig[j]) != (mac[j - 1] > sig[j - 1]) and ((mac[j] > sig[j]) == bull)
                 for j in range(max(1, i - 3), i + 1)]
        if not any(cross):
            continue
        key = f"{s}|{'CE' if bull else 'PE'}|{b.t.iloc[i]:%H%M}"
        if key in v2["sent"]:
            continue
        v2["sent"].append(key)
        td = df[df.t.dt.date == today]
        vwap = float(((td.h + td.l + td.c) / 3 * td.v).sum() / max(td.v.sum(), 1))
        e = float(c[i])
        side = "CE" if bull else "PE"
        walls = [k for k in w["ce_walls"] if k > e * 1.002] if bull else [k for k in w["pe_walls"] if k < e * 0.998]
        wall = (min(walls) if bull else max(walls)) if walls else None
        room = abs(wall / e - 1) * 100 if wall else None
        why = []
        if (e <= vwap) if bull else (e >= vwap):
            why.append("VWAP ulta")
        if (nchg <= 0) if bull else (nchg >= 0):
            why.append("Nifty ulta")
        if room is None or room < 1.0:
            why.append("agli wall 1% se paas" if wall else "agli wall nahi")
        oi = None
        if not why:
            oi = _live_oi(dhan, s, e)
            if oi is None:
                why.append("live OI nahi mila")
            else:
                ok = (oi[0] < 0 or oi[1] >= 10) if bull else (oi[1] < 0 or oi[0] >= 10)
                if not ok:
                    why.append("OI saath nahi")
        sl = float(line[i])
        rec = {"date": str(today), "time": f"{b.t.iloc[i]:%H:%M}", "sym": s, "side": side, "entry": round(e, 2),
               "sl": round(sl, 2), "wall": wall, "room": round(room, 2) if room else None, "vwap": round(vwap, 2),
               "nifty": round(nchg, 2), "oi_ce": oi[0] if oi else None, "oi_pe": oi[1] if oi else None,
               "sent": not why, "skip": ", ".join(why)}
        log.append(rec)
        if not why:
            new.append((room, s, side, e, sl, wall, oi, b.t.iloc[i]))
    new.sort(key=lambda r: -r[0])
    for room, s, side, e, sl, wall, oi, t in new[:MAX_PER_SCAN]:
        if v2["n"] >= MAX_PER_DAY:
            break
        v2["n"] += 1
        ce = side == "CE"
        t1 = e + (wall - e) / 2
        st.setdefault("trades", []).append({"sym": s, "side": side, "entry": round(e, 2), "stop": round(sl, 2),
                                            "t1": round(t1, 2), "t2": wall, "kind": "V2", "time": str(t + pd.Timedelta(minutes=10)),
                                            "level": round(e, 2), "confirmed": True})
        msgs.append(call_card(side, f"{s} ATM {side} (intraday · TEST)", e, sl, t1, wall,
                              f"OI: call {oi[0]:+.0f}% · put {oi[1]:+.0f}% · chhoti quantity · 3:10 tak bahar",
                              f"{s} share"))
    save("v2_log.json", log[-3000:])
