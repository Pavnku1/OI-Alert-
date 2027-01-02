"""GAMMA (TEST): expiry-day last-half-hour alert for NIFTY / BANKNIFTY / SENSEX. Rewritten 1 Jan 2027 with Pavan.

Started by watchdog.sh at ~14:05 IST (GitHub's own schedule came at 8 PM, so the old version never spoke in market hours).
Once a minute, only if an index expires TODAY:
  record : spot, premium and OI of +-8 strikes until 15:30 -> research/data/live_<index>_<day>.csv.gz (real prices for later tests)
  CALL   : 14:57 (till 15:02), ONE per index. Side = future above / below its VWAP AND 15-min MACD the same way.
           Strike = first one at least 0.1% away from the index value AT 2:45, no price limit (changed 2 Jan 2027).
  EXIT   : half at 3x (sell order placed in advance), the rest at 15:20. No SL: the whole premium can go.
Basis: 31 Dec 2026 SENSEX real prices (82100 CE Rs 4.35 at 14:57 -> 36.1 at 15:17) and 26 expiries Oct-Dec 2026 on 1-min index
data with CALCULATED premiums: this rule, 18 calls: 3x 67% / 5x 39% / 10x 17% if options are cheap, 28 / 11 / 6% if they are dear.
Waiting for a 10/20/60-min break or a fast 3-min move before entry was worse every time. Most end near zero. Tiny fixed size.
"""
import json
import os
import time
from datetime import datetime, time as dtime, timedelta

import pandas as pd

from common import IST, STATE, Dhan, fmt, telegram

IDX = {"NIFTY": {"dhan": 13, "step": 50}, "BANKNIFTY": {"dhan": 25, "step": 100}, "SENSEX": {"dhan": 51, "step": 100}}
PICK, START, LAST, OUT, END = dtime(14, 45), dtime(14, 57), dtime(15, 2), dtime(15, 20), dtime(15, 30)
FAR, FLOOR, X = 0.001, 0.3, 3
REC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "research", "data")
BOOK = os.path.join(STATE, "gamma_log.json")


def chain(d, cfg, expiry):
    j = d._post("/optionchain", {"UnderlyingScrip": cfg["dhan"], "UnderlyingSeg": "IDX_I", "Expiry": expiry})
    rows = []
    for k, v in (j.get("oc") or {}).items():
        ce, pe = v.get("ce") or {}, v.get("pe") or {}
        rows.append({"k": float(k), "ce_oi": int(ce.get("oi") or 0), "pe_oi": int(pe.get("oi") or 0),
                     "ce_ltp": float(ce.get("last_price") or 0), "pe_ltp": float(pe.get("last_price") or 0)})
    return float(j.get("last_price") or 0), pd.DataFrame(rows).set_index("k").sort_index()


def todays_expiries(d):
    """({index: today}, number of indices that could not be checked)"""
    today, out, bad = datetime.now(IST).date().isoformat(), {}, 0
    for name, cfg in IDX.items():
        try:
            exps = d._post("/optionchain/expirylist", {"UnderlyingScrip": cfg["dhan"], "UnderlyingSeg": "IDX_I"})
            if any(str(e)[:10] == today for e in exps):
                out[name] = today
        except Exception as e:
            bad += 1
            print(name, "expirylist error", d._clean(str(e))[:120])
    return out, bad


def side_of(x, now):
    """x: 5-min candles of the near future (t,o,h,l,c,v), several days. +1 / -1, or 0 when VWAP and 15-min MACD disagree."""
    x = x[x.t + pd.Timedelta(minutes=5) <= now]
    day = x[x.t.dt.date == now.date()]
    if len(day) < 30:
        return 0
    vw = ((day.h + day.l + day.c) / 3 * day.v).sum() / max(day.v.sum(), 1)
    c = x.groupby([x.t.dt.date, (x.t.dt.hour * 60 + x.t.dt.minute - 555) // 15]).c.agg(["last", "count"])
    if c["count"].iloc[-1] < 3:                              # running 15-min candle is not closed yet
        c = c.iloc[:-1]
    c = c["last"]
    m = c.ewm(span=12, adjust=False).mean() - c.ewm(span=26, adjust=False).mean()
    h = float((m - m.ewm(span=9, adjust=False).mean()).iloc[-1])
    up = float(day.c.iloc[-1]) > vw
    return 1 if up and h > 0 else -1 if not up and h < 0 else 0


def strikes(ch, ref):
    """{1: CE strike, -1: PE strike}: first ones at least 0.1% away from the index value ref."""
    return {g: next(iter(sorted((k for k in ch.index if g * (k - ref) >= ref * FAR), key=lambda k: g * k)), None) for g in (1, -1)}


def pick(ch, spot, g, fixed=None):
    """Strike fixed from the 2:45 index value (Pavan, 2 Jan 2027), whatever it costs; chosen again from the index now if the index
    has already crossed it. One strike nearer if it is already dead. -> (strike, premium, nearer strike or None, its premium) or None."""
    col = "ce_ltp" if g > 0 else "pe_ltp"
    k = (fixed or {}).get(g)
    if k is None or k not in ch.index or g * (k - spot) <= 0:
        k = strikes(ch, spot)[g]
    if k is None:
        return None
    p, near = float(ch.loc[k, col]), sorted((q for q in ch.index if 0 < g * (q - spot) < g * (k - spot)), key=lambda q: g * q)
    near = (near[-1], float(ch.loc[near[-1], col])) if near else (None, None)
    if p >= FLOOR:
        return k, p, *near
    return (*near, None, None) if near[0] and near[1] >= FLOOR else None


def call_text(name, t):
    return (f"💥 {'🟢 CALL LO' if t['side'] == 'CE' else '🔴 PUT LO'} — {name} {fmt(t['k'])} {t['side']} (GAMMA · TEST, aaj expiry)\n"
            f"Premium: ₹{t['p0']:.2f} · ₹{t['p0'] * 1.25:.2f} se upar mat kharido\n"
            + (f"Paas wala strike: {fmt(t['k1'])} {t['side']} ₹{t['p1']:.1f} (mehnga, par zero hone ka khatra kam)\n" if t.get("k1") else "")
            + f"Turant aadhe ka SELL order lagao: ₹{t['p0'] * X:.1f} ({X}x)\n"
            "Baaki 3:20 tak, phir sab bahar\n"
            "⚠️ SL nahi hai: poora paisa zero ho sakta hai. Chhoti, fixed rakam\n(Not financial advice)")


def track(name, t, p, now):
    """Messages for an open call, p = premium now."""
    nm, out = f"{name} {fmt(t['k'])} {t['side']} (GAMMA)", []
    t["max"], t["last"] = max(t["max"], p), p
    if not t.get("hit") and p >= X * t["p0"]:
        t["hit"] = f"{now:%H:%M}"
        out.append(f"✅ {nm} — {X}x ho gaya: ₹{p:.1f}\nAadha book karo, baaki 3:20 tak")
    if not t.get("closed") and now.time() >= OUT:
        t["closed"], t["exit"] = f"{now:%H:%M}", p
        out.append(f"⏰ EXIT {nm} — 3:20, sab bahar\nPremium ₹{t['p0']:.2f} → ₹{p:.2f} · sabse upar ₹{t['max']:.1f} ({t['max'] / t['p0']:.1f}x)")
    return out


def record(rows, name, spot, ch, now):
    step = IDX[name]["step"]
    atm = round(spot / step) * step
    part = ch[(ch.index >= atm - 8 * step) & (ch.index <= atm + 8 * step)].reset_index()
    part.insert(0, "spot", spot)
    part.insert(0, "t", now.strftime("%H:%M:%S"))
    rows.setdefault(name, []).append(part)


def save(rows, trades, day):
    os.makedirs(REC_DIR, exist_ok=True)
    for name, parts in rows.items():
        pd.concat(parts).to_csv(os.path.join(REC_DIR, f"live_{name}_{day}.csv.gz"), index=False, compression="gzip")
    try:
        b = json.load(open(BOOK))
    except Exception:
        b = []
    b = [t for t in b if t["day"] != str(day)] + [dict(t, day=str(day), name=n) for n, t in trades.items()]
    json.dump(b, open(BOOK, "w"), indent=1, default=str)


def future(d, name, today):
    import vwap_fast as K
    return K._candles(K._hist(d, K._future(name, today), "5", today - timedelta(days=12), today, 1))


def main():
    while datetime.now(IST).time() < dtime(14, 0):
        time.sleep(60)
    if datetime.now(IST).time() >= dtime(15, 25):
        return print("der ho gayi, aaj nahi")
    for _ in range(4):
        d = Dhan()
        exp, bad = todays_expiries(d) if d.ok else ({}, 3)
        if not bad:
            break
        time.sleep(45)
    if bad and not exp:
        raise SystemExit("expiry check nahi hua")            # run fails -> watchdog starts it again
    if not exp:
        return print("aaj kisi index ki expiry nahi")
    print("expiry today:", exp, flush=True)
    rows, trades, done, fixed, today = {}, {}, set(), {}, datetime.now(IST).date()
    while True:
        now = datetime.now(IST).replace(tzinfo=None)
        if now.time() >= END:
            break
        for name in exp:
            try:
                spot, ch = chain(d, IDX[name], exp[name])
                record(rows, name, spot, ch, now)
                if name not in fixed and now.time() >= PICK:
                    fixed[name] = strikes(ch, spot)
                    print(name, "2:45", spot, fixed[name], flush=True)
                t = trades.get(name)
                if t:
                    p = float(ch.loc[t["k"], t["side"].lower() + "_ltp"])
                    for m in track(name, t, p, now):
                        telegram(m)
                elif name not in done and now.time() >= START:
                    if now.time() > LAST:
                        done.add(name)
                        telegram(f"💥 GAMMA — {name}: aaj SKIP\n3:02 tak VWAP aur MACD ek side nahi hue")
                        continue
                    g = side_of(future(d, name, today), now)
                    q = pick(ch, spot, g, fixed.get(name)) if g else None
                    if q:
                        trades[name] = t = {"side": "CE" if g > 0 else "PE", "k": q[0], "p0": q[1], "max": q[1], "last": q[1], "k1": q[2], "p1": q[3],
                                            "spot": spot, "time": f"{now:%H:%M}"}
                        telegram(call_text(name, t))
            except Exception as e:
                print(name, type(e).__name__, d._clean(str(e))[:120], flush=True)
        time.sleep(max(5, 60 - datetime.now().second))
    save(rows, trades, today)


if __name__ == "__main__":
    main()
