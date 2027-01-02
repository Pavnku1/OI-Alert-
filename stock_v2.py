"""STOCK CALLS v2 (29 Dec 2026, Pavan) — replaces the old stock intraday OI-break calls (those lost money).

Rule (15-min candles - Pavan 29 Dec 10:50: "bas 15 min ke chart me MACD crossover ho"):
  1. ENTRY ON THE MACD (12,26,9) CROSS candle = the last CLOSED 15-min candle of today (9:15-2:15 candles) - "buyers wahin aate hain" (Pavan, 29 Dec). Supertrend is only logged.
     60-day test, CE with Nifty same way: 50% wins / +0.11%, and when Supertrend was still opposite 54% / +0.16%.
  2. Price on the right side of VWAP (CE above, PE below).
  3. Nifty direction: NOT a filter since 1 Jan 2027 (Pavan), only logged as "nulta".
  4. Target = LIVE resistance/support from the chain at the signal: nearest of the big OI wall and the strike where
     writers are adding OI today (Pavan 29 Dec: no fixed 1%/3%). Skip if it is under 0.5% away.
  4b. Future OI (FYERS depth): no CE on short buildup (price down + OI up), no PE on long buildup.
  5. Live OI at the signal (FYERS chain, strikes +-3%):
       CE: call unwinding (call OI below yesterday) OR put writing >= 10%
       PE: put unwinding OR call writing >= 10%
SL = 1% from entry. Target = the OI wall (wait for it). Exit by 3:10.
60-day test (Oct-Dec, 15-min): rule alone 53% wins / +0.09%; with Nifty same way 59% / +0.23%; with
same-day call unwinding 68% / +0.36% (that OI was end-of-day, so live numbers will be lower) -> TEST calls.
Every signal is logged to state/v2_log.json (sent or not) so the filters can be checked after 2 weeks.
"""
from datetime import datetime, time as dtime

import numpy as np
import pandas as pd

from common import call_card, fmt, load, save

MAX_LOOKUPS = 6                                             # FYERS chain lookups per scan (limit 50 calls/min)
# 30 Dec (Pavan): "best wala hi chahiye, din ke 5 ya 10". 60 days: volume of the cross candle was the best ranking
# (picked +0.18% per call vs +0.10% for random picks), so: 1 best call per 15-min candle, 2 per hour, 8 per day.
MAX_PER_CANDLE, MAX_PER_HOUR, MAX_PER_DAY = 1, 2, 8
MIN_VOLX = 2.0                                              # cross candle volume vs average of the previous 20 candles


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


def _chain(dhan, sym):
    if dhan is None or not getattr(dhan, "ok", False):
        return None
    try:
        import mypos
        _, ch = mypos.chain(dhan, sym, None, skip_near_days=2)
        return ch if ch is not None and len(ch) else None
    except Exception:
        return None


def _target(ch, e, bull):
    """Live resistance (CE) / support (PE) from the option chain at the signal:
    nearest of (a) the nearest big OI wall (>= 40% of the biggest within 6%) and (b) the strike where writers are
    adding the most OI today. Returns (strike, OI change % at that strike, why) or None."""
    if bull:
        x = ch[(ch.index > e * 1.002) & (ch.index <= e * 1.06)]
        oi, oi0 = x.ce, x.ce0
    else:
        x = ch[(ch.index < e * 0.998) & (ch.index >= e * 0.94)]
        oi, oi0 = x.pe, x.pe0
    if x.empty or oi.max() <= 0:
        return None
    walls = oi[oi >= 0.4 * oi.max()].index
    wall = (min(walls) if bull else max(walls)) if len(walls) else None
    add = (oi - oi0)
    wr = add.idxmax() if add.max() > 0 else None
    cands = [k for k in (wall, wr) if k is not None]
    k = min(cands) if bull else max(cands)
    chg = (oi[k] / oi0[k] - 1) * 100 if oi0[k] > 0 else None
    if chg is not None and chg > 300:
        chg = None                                           # tiny base -> % is meaningless
    why = "sabse badi wall" if k == wall and k != wr else "writers abhi yahan OI badha rahe" if k == wr and k != wall else "wall + writers dono"
    return float(k), (round(chg) if chg is not None else None), why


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


def _surge(df, today):
    """Volume of the last 15 minutes vs the same clock time on earlier days (for ordering the OI lookups)."""
    try:
        last = df[df.t.dt.date == today].tail(3)
        old = df[(df.t.dt.date < today) & df.t.dt.time.isin(set(last.t.dt.time))]
        base = old.groupby(old.t.dt.date).v.sum().mean()
        return float(last.v.sum() / base) if base > 0 else 0.0
    except Exception:
        return 0.0


def run(now, data, W, st, msgs, dhan, today, nchg, navg=None):
    if now.time() < dtime(9, 25) or now.time() > dtime(14, 40):
        return
    v2 = st.setdefault("v2", {"sent": [], "n": 0})
    log = load("v2_log.json", [])
    new = []
    looked = 0                                              # FYERS limit: at most MAX_LOOKUPS chain lookups per scan
    # 30 Dec: was A-Z, so RADICO's 9:30 signal never got its OI check -> biggest volume surge first
    for s in sorted(W, key=lambda k: -_surge(data[k], today) if data.get(k) is not None else 0):
        df = data.get(s)
        if df is None or len(df) < 120:
            continue
        b = _bars15(df, today, now)                          # 29 Dec 10:50 (Pavan): "bas 15 min ke chart me MACD crossover"
        if len(b) < 30 or b.t.iloc[-1].date() != today:
            continue
        i = len(b) - 1                                       # the last CLOSED 15-min candle, today only
        if b.n.iloc[i] < 3 or not (dtime(9, 15) <= b.t.iloc[i].time() <= dtime(14, 15)):
            continue
        c, h, l = b.c, b.h, b.l
        mac = c.ewm(span=12).mean() - c.ewm(span=26).mean()
        sig = mac.ewm(span=9).mean()
        d, line = _supertrend(h, l, c)
        up_x = mac[i] > sig[i] and mac[i - 1] <= sig[i - 1]
        dn_x = mac[i] < sig[i] and mac[i - 1] >= sig[i - 1]
        if not (up_x or dn_x):
            continue                                         # 29 Dec (Pavan): entry ON the MACD cross candle
        bull = bool(up_x)
        key = f"{s}|{'CE' if bull else 'PE'}|{b.t.iloc[i]:%H%M}"
        if key in v2["sent"] or f"{s}|{'CE' if bull else 'PE'}" in v2.setdefault("called", []):
            continue                                          # one call per stock+side per day
        v2["sent"].append(key)
        td = df[df.t.dt.date == today]
        vwap = float(((td.h + td.l + td.c) / 3 * td.v).sum() / max(td.v.sum(), 1))
        e = float(c[i])
        side = "CE" if bull else "PE"
        why = []
        if (e <= vwap) if bull else (e >= vwap):
            why.append("VWAP ulta")
        # 1 Jan 2027 (Pavan: "filter hata do"): Nifty's direction no longer blocks a call, it is only logged ("nulta")
        # CE against a red Nifty / PE against a Nifty above its own average of today -> compare both groups later.
        nulta = bool((nchg <= 0) if bull else ((navg if navg is not None else nchg) >= 0))
        base20 = float(b.v.iloc[max(0, i - 20):i].mean())
        volx = float(b.v.iloc[i] / base20) if base20 > 0 else 0.0
        if volx < MIN_VOLX:
            why.append("volume kam")
        oi = fut = tg = None
        wall = room = None
        age = (pd.Timestamp(now).tz_localize(None) - b.t.iloc[i]).total_seconds() / 60 - 15   # minutes since the candle closed
        if not why and looked >= MAX_LOOKUPS and age < 10:
            v2["sent"].remove(key)                           # 30 Dec: not dropped any more, checked in the next scan
            continue
        px = float(td.c.iloc[-1])
        if not why and age >= 5 and abs(px / e - 1) > 0.005 and (px > e) == bull:
            why.append("daam 0.5% nikal gaya")               # late check: do not chase
        if not why and looked >= MAX_LOOKUPS:
            why.append("is scan mein OI lookup ki seema")
        if not why:
            looked += 1
            ch = _chain(dhan, s)
            if ch is None:
                why.append("live OI nahi mila")
            else:
                n_ = ch[(ch.index > e * 0.97) & (ch.index < e * 1.03)]
                oi = (round((n_.ce.sum() / n_.ce0.sum() - 1) * 100, 1) if n_.ce0.sum() > 0 else 0.0,
                      round((n_.pe.sum() / n_.pe0.sum() - 1) * 100, 1) if n_.pe0.sum() > 0 else 0.0)
                if not ((oi[0] < 0 or oi[1] >= 10) if bull else (oi[1] < 0 or oi[0] >= 10)):
                    why.append("OI saath nahi")
                tg = _target(ch, e, bull)
                if tg is None:
                    why.append("resistance/support nahi mila")
                else:
                    wall = tg[0]; room = abs(wall / e - 1) * 100
                    if room < 0.5:
                        why.append(f"resistance sirf {room:.1f}% door")
                if hasattr(dhan, "fut_oi"):
                    fut = dhan.fut_oi(s, today)
                    if fut:
                        short_bu = fut[0] > 0 and fut[1] < 0          # price down + OI up
                        long_bu = fut[0] > 0 and fut[1] > 0
                        if bull and short_bu:
                            why.append("future mein short buildup")
                        if not bull and long_bu:
                            why.append("future mein long buildup")
        sl = e * 0.99 if bull else e * 1.01                  # 60-day test: fixed 1% SL did best at the MACD cross
        st_same = (d[i] > 0) == bull
        rec = {"date": str(today), "time": f"{b.t.iloc[i]:%H:%M}", "sym": s, "side": side, "entry": round(e, 2),
               "sl": round(sl, 2), "wall": wall, "room": round(room, 2) if room else None, "vwap": round(vwap, 2),
               "nifty": round(nchg, 2), "navg": round(navg, 2) if navg is not None else None, "oi_ce": oi[0] if oi else None, "oi_pe": oi[1] if oi else None,
               "fut_oi": fut[0] if fut else None, "fut_px": fut[1] if fut else None, "tgt_why": tg[2] if tg else None,
               "tgt_oi": tg[1] if tg else None,
               "st_same": bool(st_same), "volx": round(volx, 1), "nulta": nulta, "sent": not why, "skip": ", ".join(why)}
        log.append(rec)
        if not why:
            new.append((volx, s, side, e, sl, wall, oi, b.t.iloc[i], fut, tg, rec))
    new.sort(key=lambda r: -r[0])                            # biggest volume first
    cnt = v2.setdefault("by", {})                            # calls sent per candle and per hour
    for volx, s, side, e, sl, wall, oi, t, fut, tg, rec in new:
        ck, hk = f"c{t:%H%M}", f"h{t:%H}"
        full = ("din ki limit" if v2.get("n5", 0) >= MAX_PER_DAY else
                "is candle ki best call ja chuki" if cnt.get(ck, 0) >= MAX_PER_CANDLE else
                "ghante ki limit" if cnt.get(hk, 0) >= MAX_PER_HOUR else None)
        if full:
            rec["sent"], rec["skip"] = False, full
            continue
        cnt[ck] = cnt.get(ck, 0) + 1
        cnt[hk] = cnt.get(hk, 0) + 1
        v2["n5"] = v2.get("n5", 0) + 1
        v2.setdefault("called", []).append(f"{s}|{side}")
        ce = side == "CE"
        st.setdefault("trades", []).append({"sym": s, "side": side, "entry": round(e, 2), "stop": round(sl, 2),
                                            "t1": wall, "t2": None, "kind": "V2", "time": str(t + pd.Timedelta(minutes=10)),
                                            "level": round(e, 2), "confirmed": True, "tg": False})  # True = exits on Telegram too; off since 2 Jan 2027 (Pavan)
        msgs.append(call_card(side, f"{s} ATM {side} (15M · TEST)", e, sl, wall, None,
                              f"Target = {'resistance' if ce else 'support'} {fmt(wall)} ({tg[2]}"
                              + (f", OI aaj {tg[1]:+d}%" if tg[1] is not None else "") + ")\n"
                              f"Volume {volx:.1f}x · Entry MACD cross pe · target tak ruko · 3:10 tak bahar\n"
                              f"OI: call {oi[0]:+.0f}% · put {oi[1]:+.0f}%"
                              + (f" · future OI {fut[0]:+.1f}% (daam {fut[1]:+.1f}%)" if fut else "") + " · chhoti quantity"
                              + ("\n⚠️ Nifty ulta chal raha hai" if rec["nulta"] else ""),
                              f"{s} share"))
    save("v2_log.json", log[-3000:])
