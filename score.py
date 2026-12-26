"""PAVAN SCORE — one 0-100 number for CE and for PE, built only from rules our own data supported.
Intraday (index / F&O stocks / MCX), from 5-min candles + live Dhan option chain (OI vs yesterday):
  Trend 20   : price > VWAP (8), > prev close (6), upper part of day range (6)
  Momentum 15: 5-min RSI 55-75 (8, overheated >80 gets 2), last 3 closes rising (4), MACD hist rising (3)
  OI 30      : put writing just below price (15) + call writers leaving just above (15)  [PE = mirror]
  Room 15    : distance to next big call wall (>= room_ok -> full)
  Volume 10  : stocks only; 1.5-3x normal = 10, >3x (climax) = 0          [index/MCX: neutral 5]
  Market 10  : Nifty in the same direction 10, flat 5, against 0          [indices themselves: neutral 5]
>= 75 strong, 60-74 ok, < 60 skip.  Weights are a starting point; every score is logged to state/score_log.json
so we can check after 2-3 weeks which score bands actually made money and retune."""
from datetime import time as dtime
import numpy as np
import pandas as pd
from common import fmt, load, save, WALL_FRAC

INDEX = {"NIFTY": ("^NSEI", 0.25), "BANKNIFTY": ("^NSEBANK", 0.35), "SENSEX": ("^BSESN", 0.25),
         "FINNIFTY": ("NIFTY_FIN_SERVICE", 0.30), "MIDCPNIFTY": ("NIFTY_MID_SELECT", 0.35)}   # room_ok %


def _rsi(c, n=14):
    d = c.diff(); u = d.clip(lower=0).ewm(alpha=1 / n).mean(); v = (-d.clip(upper=0)).ewm(alpha=1 / n).mean()
    return 100 - 100 / (1 + u / v)


def price_parts(td, pv):
    """Side-independent price facts from today's 5-min candles."""
    C, pdc = float(td.c.iloc[-1]), float(pv.c.iloc[-1])
    v = td.v if td.v.sum() > 0 else None
    vwap = float((td.c * td.v).sum() / td.v.sum()) if v is not None else float(((td.h + td.l + td.c) / 3).mean())
    hi, lo = float(td.h.max()), float(td.l.min())
    pos = (C - lo) / (hi - lo) if hi > lo else 0.5
    allc = pd.concat([pv.c.tail(60), td.c])
    rsi = float(_rsi(allc).iloc[-1])
    m = allc.ewm(span=12).mean() - allc.ewm(span=26).mean(); h = m - m.ewm(span=9).mean()
    return dict(C=C, pdc=pdc, vwap=vwap, pos=pos, rsi=rsi, up3=bool((td.c.diff().tail(3) > 0).all()),
                dn3=bool((td.c.diff().tail(3) < 0).all()), mh_up=bool(h.iloc[-1] > h.iloc[-2]))


def side_score(p, side, ch=None, room_ok=3.0, volx=None, mkt=None):
    ce = side == "CE"; s = 0; why = []
    C = p["C"]
    # trend 20
    if (C > p["vwap"]) if ce else (C < p["vwap"]): s += 8; why.append("VWAP")
    if (C > p["pdc"]) if ce else (C < p["pdc"]): s += 6
    if (p["pos"] >= 0.6) if ce else (p["pos"] <= 0.4): s += 6
    # momentum 15
    r = p["rsi"] if ce else 100 - p["rsi"]
    s += 8 if 55 <= r <= 75 else 4 if 75 < r <= 80 else 2 if r > 80 else 0
    if p["up3"] if ce else p["dn3"]: s += 4
    if p["mh_up"] if ce else not p["mh_up"]: s += 3
    # OI 30 + room 15
    room = None
    if ch is not None and len(ch):
        k = ch.index
        below = ch[(k < C) & (k >= C * 0.98)]; above = ch[(k > C) & (k <= C * 1.02)]
        def chg(df, col):
            prev = df[col + "0"].sum()
            return (df[col].sum() / prev - 1) * 100 if prev > 0 else 0.0
        support = chg(below, "pe") if ce else chg(above, "ce")      # writing on the supporting side (want +)
        lid = chg(above, "ce") if ce else chg(below, "pe")          # writing on the blocking side (want -)
        s += int(np.clip(support / 2, 0, 15)); s += int(np.clip(-lid / 2, 0, 15))
        if support > 10: why.append(f"{'put' if ce else 'call'} writing")
        if lid < -10: why.append(f"{'call' if ce else 'put'} writers hat rahe")
        col = "ce" if ce else "pe"
        walls = ch[ch[col] >= WALL_FRAC * ch[col].max()].index
        nxt = [w for w in walls if (w > C if ce else w < C)]
        if nxt:
            n = min(nxt) if ce else max(nxt)
            room = abs(n / C - 1) * 100
            s += int(np.clip(room / room_ok * 15, 0, 15))
        else:
            s += 15; room = 99.0
    else:
        s += 22                                                     # no chain: neutral-ish
    # volume 10
    if volx is None: s += 5
    elif 1.5 <= volx <= 3: s += 10; why.append(f"vol {volx:.1f}x")
    elif volx > 3: s += 0
    else: s += 3
    # market 10
    s += 5 if mkt is None else (10 if mkt > 0 else 5 if mkt == 0 else 0)
    return min(int(s), 100), why, room


def label(x):
    return "🟢 STRONG" if x >= 75 else "🟡 ok" if x >= 60 else "⚪ skip"


def _log(entry):
    lg = load("score_log.json", [])
    lg.append(entry); save("score_log.json", lg[-5000:])


def run_index(now, data, st, msgs, dhan, split_days, today):
    sc = st.setdefault("score", {})
    slot = (now.hour * 60 + now.minute) // 30
    if not (dtime(9, 45) <= now.time() <= dtime(15, 15)) or sc.get("idx_slot") == slot or dhan is None or not dhan.ok:
        return
    sc["idx_slot"] = slot
    import mypos
    lines = [f"🎯 PAVAN SCORE — INDEX ({now:%H:%M})"]
    for name, (ysym, room_ok) in INDEX.items():
        df = data.get(ysym)
        if df is None: continue
        td, pv = split_days(df, today)
        if len(td) < 6 or pv.empty: continue
        p = price_parts(td, pv)
        try:
            _, ch = mypos.chain(dhan, name, None, skip_near_days=3 if name in ("FINNIFTY", "MIDCPNIFTY") else 0)
        except Exception:
            ch = None
        ce, w1, r1 = side_score(p, "CE", ch, room_ok)
        pe, w2, r2 = side_score(p, "PE", ch, room_ok)
        best = "CE" if ce >= pe else "PE"
        lines.append(f"{name} {fmt(p['C'])}: CE {ce} {label(ce)} · PE {pe} {label(pe)}"
                     + (f"\n  → {best} side: {', '.join(w1 if best == 'CE' else w2) or '-'}" if max(ce, pe) >= 60 else ""))
        _log({"t": str(now)[:16], "sym": name, "C": p["C"], "ce": ce, "pe": pe})
    if len(lines) > 1:
        lines.append("75+ = strong · 60-74 = ok · 60 se kam = mat lo. Ye financial advice nahi hai.")
        msgs.append("\n".join(lines))


STOCK_SLOTS = [dtime(10, 0), dtime(11, 30), dtime(13, 0), dtime(14, 30)]


def run_stocks(now, data, W, st, msgs, dhan, split_days, today, nifty_dir, vol_avg):
    sc = st.setdefault("score", {})
    due = [t for t in STOCK_SLOTS if t <= now.time() <= dtime(t.hour, t.minute + 14)]
    if not due or sc.get("stk_slot") == str(due[0]):
        return
    sc["stk_slot"] = str(due[0])
    import mypos
    cand = []
    for s in W:
        df = data.get(s)
        if df is None: continue
        td, pv = split_days(df, today)
        if len(td) < 6 or pv.empty: continue
        p = price_parts(td, pv)
        volx = vol_avg(s, td)
        for side in ("CE", "PE"):
            pre, _, _ = side_score(p, side, None, 3.0, volx, nifty_dir if side == "CE" else -nifty_dir)
            cand.append((pre, s, side, p, volx))
    cand.sort(key=lambda x: -x[0])
    out = {"CE": [], "PE": []}
    seen = set()
    for pre, s, side, p, volx in cand:
        if len(out[side]) >= 3 or (s, side) in seen or pre < 60: continue
        if sum(1 for c in seen) >= 14: break
        seen.add((s, side))
        try:
            _, ch = mypos.chain(dhan, s, W[s].get("expiry")) if dhan is not None and dhan.ok else (None, None)
        except Exception:
            ch = None
        sc_, why, room = side_score(p, side, ch, 3.0, volx, nifty_dir if side == "CE" else -nifty_dir)
        _log({"t": str(now)[:16], "sym": s, "side": side, "C": p["C"], "score": sc_})
        if sc_ >= 70:
            out[side].append((sc_, s, p["C"], why, room))
    lines = [f"🎯 PAVAN SCORE — STOCKS ({now:%H:%M})"]
    for side in ("CE", "PE"):
        for sc_, s, C, why, room in sorted(out[side], reverse=True):
            lines.append(f"{'🟢' if side == 'CE' else '🔴'} {s} {side} — score {sc_} · {fmt(C)}"
                         + (f" · room {room:.1f}%" if room and room < 90 else " · aage wall nahi") + f"\n  {', '.join(why) or '-'}")
    if len(lines) == 1:
        lines.append("Abhi koi stock 70+ score pe nahi.")
    lines.append("Ye financial advice nahi hai.")
    msgs.append("\n".join(lines))


def daily_score(d):
    """1-5 day swing score from daily candles (today = last row). Backtested parts: 20-day-high close break,
    RSI 60-75, green close in upper range, 1.5-3x volume, gap-up, above 20-EMA, 50-EMA > 200-SMA."""
    x, p, prev = d.iloc[-1], d.iloc[-2], d.iloc[:-1]
    s, why = 0, []
    if x.c > prev.c.iloc[-20:].max(): s += 20; why.append("20-din high close toda")
    r = float(_rsi(d.c).iloc[-1])
    if 60 <= r <= 75: s += 15; why.append(f"RSI {r:.0f}")
    elif r > 75: s += 5
    pos = (x.c - x.l) / max(x.h - x.l, 1e-9)
    if x.c > x.o and pos >= 0.6: s += 15; why.append("green, high ke paas close")
    vx = x.v / max(prev.v.iloc[-20:].mean(), 1)
    if 1.5 <= vx <= 3: s += 10; why.append(f"vol {vx:.1f}x")
    if x.l > p.h: s += 15; why.append("gap-up")
    if x.c > d.c.ewm(span=20).mean().iloc[-1]: s += 15
    if d.c.ewm(span=50).mean().iloc[-1] > d.c.rolling(200).mean().iloc[-1]: s += 10
    return min(s, 100), why
