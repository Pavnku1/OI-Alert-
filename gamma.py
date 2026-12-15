"""GAMMA BLAST: expiry-day last-half-hour alert for NIFTY / SENSEX / BANKNIFTY.

Runs once a day from its own workflow at ~14:40 IST and loops every minute until 15:21.
Does nothing unless one of the indices expires TODAY (checked from Dhan's expiry list). Needs DHAN secrets.

Rules (Pavan, 12 Dec 2026):
  ONE message at 2:55 PM per expiring index: which option to buy, or SKIP.
  OI is noted at ~2:30; at 2:55 six checks score CE vs PE:
    price vs day average · last-10-min momentum · position in day range ·
    unwinding at the nearest wall · fresh writing on the other side · PCR change since 2:30
  Pick a side only if it scores >= 4/6 and beats the other side by >= 2; else SKIP.
  Strike: nearest OTM with premium ~0.01-0.06% of the index (NIFTY ~Rs 3-15).
  Plan in the same message: target 3x, SL -50%, exit everything by 3:20.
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


def snapshot(d, cfg, expiry):
    spot, ch = chain(d, cfg, expiry)
    near = ch[(ch.index > spot * (1 - BAND)) & (ch.index < spot * (1 + BAND))]
    return spot, ch, near


def decide(name, cfg, expiry, spot, ch, near, base, closes):
    """One decision at 2:55. base: OI per strike seen at ~2:30 (None -> no comparison)."""
    c = closes.astype(float)
    last, c10 = float(c.iloc[-1]), float(c.iloc[-11]) if len(c) > 11 else float(c.iloc[0])
    hi, lo = float(c.max()), float(c.min())
    avg = float(c.mean())                                    # day average (index has no volume)
    pos = (last - lo) / (hi - lo) if hi > lo else 0.5
    mom = (last / c10 - 1) * 100
    atm = round(spot / cfg["step"]) * cfg["step"]
    cw = sorted(near[near.ce_oi >= WALL_FRAC * near.ce_oi.max()].index)
    pw = sorted(near[near.pe_oi >= WALL_FRAC * near.pe_oi.max()].index)

    def chg(side, k):
        if base is None or f"{side}{k}" not in base or not base[f"{side}{k}"] or k not in near.index:
            return 0.0
        return (near.loc[k, f"{side.lower()}_oi"] / base[f"{side}{k}"] - 1) * 100

    ce_up = [k for k in cw if k >= spot - cfg["step"] / 2]
    pe_dn = [k for k in pw if k <= spot + cfg["step"] / 2]
    kc = ce_up[0] if ce_up else None                         # call wall just above / at price
    kp = pe_dn[-1] if pe_dn else None                        # put wall just below / at price
    pcr_now = near.pe_oi.sum() / max(1, near.ce_oi.sum())
    pcr_base = (sum(v for k, v in base.items() if k.startswith("PE")) / max(1, sum(v for k, v in base.items() if k.startswith("CE")))) if base else pcr_now

    sc = {"CE": 0, "PE": 0}
    why = {"CE": [], "PE": []}
    if last > avg: sc["CE"] += 1; why["CE"].append("price din ke avg se upar")
    else: sc["PE"] += 1; why["PE"].append("price din ke avg se neeche")
    if mom >= 0.05: sc["CE"] += 1; why["CE"].append(f"10 min mein {mom:+.2f}%")
    if mom <= -0.05: sc["PE"] += 1; why["PE"].append(f"10 min mein {mom:+.2f}%")
    if pos >= 0.7: sc["CE"] += 1; why["CE"].append("din ke high ke paas")
    if pos <= 0.3: sc["PE"] += 1; why["PE"].append("din ke low ke paas")
    if kc is not None and chg("CE", kc) <= -5: sc["CE"] += 1; why["CE"].append(f"{fmt(kc)} CE unwinding {chg('CE', kc):+.0f}%")
    if kp is not None and chg("PE", kp) <= -5: sc["PE"] += 1; why["PE"].append(f"{fmt(kp)} PE unwinding {chg('PE', kp):+.0f}%")
    if chg("PE", atm) >= 5 or (kp is not None and chg("PE", kp) >= 5): sc["CE"] += 1; why["CE"].append("neeche put writing")
    if chg("CE", atm) >= 5 or (kc is not None and chg("CE", kc) >= 5): sc["PE"] += 1; why["PE"].append("upar call writing")
    if pcr_now - pcr_base >= 0.1: sc["CE"] += 1; why["CE"].append(f"PCR {pcr_base:.2f}→{pcr_now:.2f}")
    if pcr_base - pcr_now >= 0.1: sc["PE"] += 1; why["PE"].append(f"PCR {pcr_base:.2f}→{pcr_now:.2f}")

    side = "CE" if sc["CE"] > sc["PE"] else "PE"
    other = "PE" if side == "CE" else "CE"
    head = f"💥 GAMMA BLAST — {name} (aaj expiry · 2:55)"
    if sc[side] < 4 or sc[side] - sc[other] < 2:
        return (f"{head}\nAaj setup saaf nahi — SKIP\n"
                f"CE {sc['CE']}/6 · PE {sc['PE']}/6 · {name} {fmt(last)}")
    up = side == "CE"
    strike, prem = pick_strike(ch, spot, side, cfg)
    if strike is None:
        return f"{head}\n{side} side strong ({sc[side]}/6) par sahi premium ka strike nahi mila — SKIP"
    wall = kc if up else kp
    nxt = [x for x in (cw if up else pw) if (x > spot if up else x < spot)]
    n = (nxt[0] if up else nxt[-1]) if nxt else None
    if n is not None and wall is not None and n == wall and len(nxt) > 1:
        n = nxt[1] if up else nxt[-2]
    if wall:
        lab = "Breached OI" if (wall < spot if up else wall > spot) else "Near OI wall"
        oi_line = f"{lab}: {fmt(wall)} {side}" + (f" ({chg(side, wall):+.0f}% since 2:30)" if base else "")
    else:
        oi_line = "Breached OI: Koi wall nahi"
    return (f"💥 GAMMA BLAST — {name} {fmt(strike)} {side} (aaj expiry · 2:55)\n"
            f"{oi_line}\n"
            f"Entry: abhi · Premium ~₹{prem:.1f}\n"
            f"Target: ₹{prem * 3:.1f} (3x) · Next OI wall: {fmt(n) if n else 'Nahi'}\n"
            f"SL: ₹{prem * 0.5:.1f} (−50%) · 3:20 tak sab exit\n"
            f"Score {side} {sc[side]}/6: " + ", ".join(why[side]))


REC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "research", "data")


def record(rows, name, spot, ch, now):
    """keep ATM +-6 strikes every minute: our own expiry-day dataset for back-testing."""
    step = IDX[name]["step"]
    atm = round(spot / step) * step
    part = ch[(ch.index >= atm - 6 * step) & (ch.index <= atm + 6 * step)].reset_index()
    part.insert(0, "spot", spot)
    part.insert(0, "t", now.strftime("%H:%M:%S"))
    rows.setdefault(name, []).append(part)


def save_records(rows, day):
    os.makedirs(REC_DIR, exist_ok=True)
    for name, parts in rows.items():
        if parts:
            pd.concat(parts).to_csv(os.path.join(REC_DIR, f"live_{name}_{day}.csv.gz"), index=False, compression="gzip")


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
    # GitHub sometimes fires the schedule hours early -> wait for 1:55 PM instead of burning the job time limit
    import time as _t
    while datetime.now(IST).time() < dtime(13, 55):
        _t.sleep(60)
    base = {n: None for n in exp}
    rows, sent = {}, False
    while True:
        now = datetime.now(IST).replace(tzinfo=None)
        if now.time() > dtime(15, 30):
            break
        for name in exp:
            cfg = IDX[name]
            try:
                spot, ch, near = snapshot(d, cfg, exp[name])
            except Exception as e:
                print(name, "chain error", d._clean(str(e))[:120])
                continue
            record(rows, name, spot, ch, now)
            if base[name] is None and now.time() >= dtime(14, 28):          # OI noted once at ~2:30
                base[name] = {**{f"CE{k}": int(v) for k, v in near.ce_oi.items()},
                              **{f"PE{k}": int(v) for k, v in near.pe_oi.items()}}
            if not sent and now.time() >= dtime(14, 55):                  # ONE decision message at 2:55
                try:
                    df = _yahoo(cfg["yahoo"], "1d", "1m")
                    closes = df[df.t.dt.date == now.date()].set_index("t").c
                    msg = decide(name, cfg, exp[name], spot, ch, near, base[name], closes)
                except Exception as e:
                    msg = f"💥 GAMMA BLAST — {name}: data nahi mila ({d._clean(str(e))[:80]}) — SKIP"
                print(msg)
                telegram(msg + "\n(Not financial advice)")
        if now.time() >= dtime(14, 55):
            sent = True
        time.sleep(max(5, 60 - datetime.now().second))
    save_records(rows, datetime.now(IST).date())


if __name__ == "__main__":
    main()
