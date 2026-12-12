"""GAMMA BLAST: expiry-day last-half-hour alert for NIFTY / SENSEX / BANKNIFTY.

Runs once a day from its own workflow at ~14:40 IST and loops every minute until 15:21.
Does nothing unless one of the indices expires TODAY (checked from Dhan's expiry list). Needs DHAN secrets.

Rules (Pavan, 12 Dec 2026):
  window   entries 14:45-15:15, everything closed by 15:20
  trigger  two 1-minute closes beyond a big OI wall (>= 40% of max OI within +-1.5% of spot),
           that strike's OI down >= 10% since we started watching (writers covering),
           and fresh writing on the other side (nearest opposite strike OI up >= 10%)
  room     next wall far enough (NIFTY 40, BANKNIFTY 100, SENSEX 120 points)
  strike   nearest OTM whose premium is about 0.01%-0.06% of the index (NIFTY ~3-15)
  exit     premium 3x: book half · 5x: book rest · -50%: SL · no move in 10 min: exit · 15:20: exit all
  one trade per index per expiry
"""
import os
import time
from datetime import datetime, time as dtime

import pandas as pd

from common import IST, WALL_FRAC, Dhan, fmt, telegram, _yahoo

IDX = {
    "NIFTY":     {"dhan": 13, "yahoo": "^NSEI",    "step": 50,  "buf": 5,  "room": 40},
    "BANKNIFTY": {"dhan": 25, "yahoo": "^NSEBANK", "step": 100, "buf": 15, "room": 100},
    "SENSEX":    {"dhan": 51, "yahoo": "^BSESN",   "step": 100, "buf": 15, "room": 120},
}
BAND = 0.015
UNWIND = 0.90      # broken strike OI <= 90% of baseline
WRITE = 1.10       # opposite strike OI >= 110% of baseline


def chain(d, cfg, expiry):
    j = d._post("/optionchain", {"UnderlyingScrip": cfg["dhan"], "UnderlyingSeg": "IDX_I", "Expiry": expiry})
    rows = []
    for k, v in (j.get("oc") or {}).items():
        ce, pe = v.get("ce") or {}, v.get("pe") or {}
        rows.append({"k": float(k), "ce_oi": int(ce.get("oi") or 0), "pe_oi": int(pe.get("oi") or 0),
                     "ce_ltp": float(ce.get("last_price") or 0), "pe_ltp": float(pe.get("last_price") or 0)})
    return float(j.get("last_price") or 0), pd.DataFrame(rows).set_index("k").sort_index()


def todays_expiries(d):
    today = datetime.now(IST).date().isoformat()
    out = {}
    for name, cfg in IDX.items():
        try:
            exps = d._post("/optionchain/expirylist", {"UnderlyingScrip": cfg["dhan"], "UnderlyingSeg": "IDX_I"})
            if any(str(e)[:10] == today for e in exps):
                out[name] = today
        except Exception as e:
            print(name, "expirylist error", d._clean(str(e))[:120])
    return out


def pick_strike(ch, spot, side, cfg):
    lo, hi = spot * 0.0001, spot * 0.0006
    ks = [k for k in ch.index if (k >= spot if side == "CE" else k <= spot)]
    ks = ks if side == "CE" else ks[::-1]
    for k in ks[:4]:
        p = ch.loc[k, "ce_ltp" if side == "CE" else "pe_ltp"]
        if lo <= p <= hi:
            return k, p
    return None, None


def step(now, name, cfg, expiry, d, S, send, closes):
    """One check for one index. closes: today's 1-minute index closes (Series)."""
    spot, ch = chain(d, cfg, expiry)
    if ch.empty or not spot:
        return
    near = ch[(ch.index > spot * (1 - BAND)) & (ch.index < spot * (1 + BAND))]
    base = S.setdefault("base", {})
    for k, r in near.iterrows():                       # baseline = first OI we see this afternoon
        base.setdefault(f"CE{k}", r.ce_oi)
        base.setdefault(f"PE{k}", r.pe_oi)
    tr = S.get("trade")

    # ---- manage the open trade
    if tr and not tr.get("closed"):
        col = "ce_ltp" if tr["side"] == "CE" else "pe_ltp"
        p = float(ch.loc[tr["strike"], col]) if tr["strike"] in ch.index else 0
        x = p / tr["prem"] if tr["prem"] else 0
        label = f"{name} {fmt(tr['strike'])} {tr['side']}"
        mins = (now - tr["t"]).total_seconds() / 60
        if now.time() >= dtime(15, 20):
            tr["closed"] = 1
            send(f"⏰ EXIT {label} — 3:20, poora band karo @ ₹{p:.1f} ({x:.1f}x)")
        elif x >= 5:
            tr["closed"] = 1
            send(f"✅ EXIT {label} — Target 2 hit (5x) @ ₹{p:.1f}\nPoora book karo")
        elif x >= 3 and not tr.get("t1"):
            tr["t1"] = 1
            send(f"✅ EXIT {label} — Target hit (3x) @ ₹{p:.1f}\nAadha book karo. Baaki 5x ya 3:20 tak")
        elif tr.get("t1") and x <= 1.5:
            tr["closed"] = 1
            send(f"🛑 EXIT {label} — SL hit (profit lock 1.5x) @ ₹{p:.1f}")
        elif x <= 0.5 and not tr.get("t1"):
            tr["closed"] = 1
            send(f"🛑 EXIT {label} — SL hit (−50%) @ ₹{p:.1f}")
        elif mins >= 10 and x < 1.2 and not tr.get("t1"):
            tr["closed"] = 1
            send(f"🛑 EXIT {label} — 10 min mein chaal nahi @ ₹{p:.1f}")
        return

    if tr or not (dtime(14, 45) <= now.time() <= dtime(15, 15)) or len(closes) < 3:
        return
    c1, c2 = float(closes.iloc[-1]), float(closes.iloc[-2])
    cw = sorted(near[near.ce_oi >= WALL_FRAC * near.ce_oi.max()].index)
    pw = sorted(near[near.pe_oi >= WALL_FRAC * near.pe_oi.max()].index)
    for side in ("CE", "PE"):
        up = side == "CE"
        walls = cw if up else pw
        # wall crossed by the last two 1-min closes (and not yet crossed 5 minutes ago)
        prev = float(closes.iloc[-6]) if len(closes) >= 6 else float(closes.iloc[0])
        if up:
            hit = [k for k in walls if min(c1, c2) > k + cfg["buf"] and prev <= k]
        else:
            hit = [k for k in walls if max(c1, c2) < k - cfg["buf"] and prev >= k]
        if not hit:
            continue
        k = max(hit) if up else min(hit)
        oi_now = near.loc[k, "ce_oi" if up else "pe_oi"]
        b = base.get(f"{side}{k}") or oi_now
        if oi_now > b * UNWIND:                      # writers not covering yet
            continue
        # fresh writing on the other side, at the broken strike or one step behind it (puts for a CE move)
        oside = "pe" if up else "ce"
        cand = [x for x in (k, k - cfg["step"] if up else k + cfg["step"]) if x in near.index]
        grew = [near.loc[x, f"{oside}_oi"] / (base.get(f"{oside.upper()}{x}") or near.loc[x, f"{oside}_oi"]) for x in cand]
        if not grew or max(grew) < WRITE:
            continue
        nxt = [x for x in walls if (x > c1 if up else x < c1)]
        n = (nxt[0] if up else nxt[-1]) if nxt else None
        if n is not None and abs(n - c1) < cfg["room"]:
            continue
        strike, prem = pick_strike(ch, spot, side, cfg)
        if strike is None:
            continue
        S["trade"] = {"side": side, "strike": strike, "prem": prem, "t": now}
        send(f"💥 GAMMA BLAST — {name} {fmt(strike)} {side} (aaj expiry)\n"
             f"Breached OI: {fmt(k)} {side} (OI {(oi_now / b - 1) * 100:+.0f}%)\n"
             f"Entry: {'above' if up else 'below'} {fmt(c1)} · Premium ~₹{prem:.1f}\n"
             f"Target: ₹{prem * 3:.1f} (3x) · Next OI wall: {fmt(n) if n else 'Nahi'}\n"
             f"SL: ₹{prem * 0.5:.1f} / 10 min mein chaal nahi / 3:20 exit")
        return


def main():
    d = Dhan()
    if not d.ok:
        print("Dhan secrets nahi - gamma blast band")
        return
    exp = todays_expiries(d)
    if not exp:
        print("aaj kisi index ki expiry nahi")
        return
    print("expiry today:", exp)
    telegram("💥 Gamma watch ON — aaj expiry: " + ", ".join(exp) + " · 2:45–3:15 alert, 3:20 exit")
    state = {n: {} for n in exp}
    while True:
        now = datetime.now(IST).replace(tzinfo=None)
        if now.time() > dtime(15, 21):
            break
        if now.time() >= dtime(14, 30):
            for name in exp:
                cfg = IDX[name]
                try:
                    df = _yahoo(cfg["yahoo"], "1d", "1m")
                    closes = df[df.t.dt.date == now.date()].set_index("t").c if df is not None else pd.Series(dtype=float)
                    step(now, name, cfg, exp[name], d, state[name], telegram, closes)
                except Exception as e:
                    print(name, "error", d._clean(str(e))[:150])
        time.sleep(max(5, 60 - datetime.now().second))


if __name__ == "__main__":
    main()
