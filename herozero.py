"""HERO-ZERO chance alert (stock options, monthly expiry).

Only for stocks the bot is ALREADY tracking today (its ENTRY / WATCH alerts + Pavan's open positions).
Window: 4 to 10 trading days before the stock's monthly expiry (brokers block fresh stock-option buys near expiry).
Trigger (Dhan live option chain, vs yesterday's close OI):
  CE side: price at/above a big call wall (>= 40% of max CE OI), that wall's CE OI down >= 10% (writers leaving),
           put OI at/just below the wall up >= 10% (support being written), next call wall >= 3% away (or none)
  PE side: exact mirror
Suggested strike: first OTM strike past price whose premium is 0.15%-1% of the stock price (cheap, can multiply).
One alert per stock per day. Backtest note: such options mostly go to zero; ~1 in 10 do 5x. Tiny fixed size only.
"""
from datetime import date

import pandas as pd

from common import WALL_FRAC, fmt, load, save, _yahoo

LEAVE = 0.10
SUPPORT = 0.10
ROOM = 3.0


MAX_OTM, BOTH_SIDE, MAX_VOLX = 6.0, 30.0, 3.0   # 22 Dec review


def trading_days_left(today, expiry):
    n, d = 0, today
    while d < expiry:
        d += pd.Timedelta(days=1)
        if d.weekday() < 5:
            n += 1
    return n


def chain(d, sym, expiry):
    sid = d.eq_id(sym)
    if not sid:
        return None, None
    j = d._post("/optionchain", {"UnderlyingScrip": int(sid), "UnderlyingSeg": "NSE_FNO", "Expiry": expiry})
    rows = []
    for k, v in (j.get("oc") or {}).items():
        ce, pe = v.get("ce") or {}, v.get("pe") or {}
        rows.append({"k": float(k), "ce": int(ce.get("oi") or 0), "ce0": int(ce.get("previous_oi") or 0),
                     "pe": int(pe.get("oi") or 0), "pe0": int(pe.get("previous_oi") or 0),
                     "ce_ltp": float(ce.get("last_price") or 0), "pe_ltp": float(pe.get("last_price") or 0)})
    if not rows:
        return None, None
    return float(j.get("last_price") or 0), pd.DataFrame(rows).set_index("k").sort_index()


def tracked(st):
    out = set()
    for t in st.get("trades", []):
        out.add((t["sym"], t["side"]))
    for key in st.get("sent", []):
        p = key.split("|")
        if len(p) >= 3 and p[0] in ("E", "N", "A"):
            out.add((p[1], p[2]))
    for v in st.get("mypos", {}).get("seen", {}).values():
        lab = v.get("label", "").split()
        if len(lab) >= 3 and lab[2] in ("CE", "PE"):
            out.add((lab[0], lab[2]))
    return out


def run(now, W, st, msgs, dhan):
    if not dhan.ok:
        return
    hz = st.setdefault("herozero", [])
    today = now.date()
    for sym, side in sorted(tracked(st)):
        if sym not in W or f"{sym}|{today}" in hz:
            continue
        exp = W[sym]["expiry"][:10]
        left = trading_days_left(pd.Timestamp(today), pd.Timestamp(exp))
        if not (4 <= left <= 10):
            continue
        try:
            spot, ch = chain(dhan, sym, exp)
        except Exception as e:
            print("herozero", sym, dhan._clean(str(e))[:100])
            continue
        if ch is None or not spot:
            continue
        near = ch[(ch.index > spot * 0.85) & (ch.index < spot * 1.15)]
        up = side == "CE"
        col, opp = ("ce", "pe") if up else ("pe", "ce")
        mx = max(1, near[col + "0"].max())
        walls = near[near[col + "0"] >= WALL_FRAC * mx].index        # walls as of yesterday
        # the wall price is breaking (at/just past it, within 1%)
        if up:
            cand = [k for k in walls if spot * 0.99 <= k <= spot * 1.003]
        else:
            cand = [k for k in walls if spot * 0.997 <= k <= spot * 1.01]
        if not cand:
            continue
        k = max(cand) if up else min(cand)
        r = near.loc[k]
        if r[col + "0"] <= 0 or r[col] > (1 - LEAVE) * r[col + "0"]:
            continue                                                  # writers not leaving yet
        sup_strikes = [x for x in near.index if (k - spot * 0.02 <= x <= k if up else k <= x <= k + spot * 0.02)]
        s_now = near.loc[sup_strikes, opp].sum()
        s_prev = near.loc[sup_strikes, opp + "0"].sum()
        if s_prev <= 0 or s_now < (1 + SUPPORT) * s_prev:
            continue                                                  # no fresh support behind
        nxt = [x for x in walls if (x > k if up else x < k)]
        n = (min(nxt) if up else max(nxt)) if nxt else None
        if n is not None and abs(n / spot - 1) * 100 < ROOM:
            continue
        # cheapest sensible OTM strike
        ladder = [x for x in near.index if (x > spot if up else x < spot)]
        ladder = ladder if up else ladder[::-1]
        pick = None
        for x in ladder[:8]:
            prem = near.loc[x, col + "_ltp"]
            if spot * 0.0015 <= prem <= spot * 0.01:
                pick = (x, prem)
                break
        if not pick:
            continue
        x, prem = pick
        # 22 Dec filters (from the first 9 picks): strike not too far, no volume climax, no heavy writing on BOTH sides
        if abs(x / spot - 1) * 100 > MAX_OTM:
            continue
        band = near[(near.index > spot * 0.95) & (near.index < spot * 1.05)]
        def chg(c):
            prev = band[c + "0"].sum()
            return (band[c].sum() / prev - 1) * 100 if prev > 0 else 0
        if chg(col) > BOTH_SIDE and chg(opp) > BOTH_SIDE:
            continue
        try:
            dd = _yahoo(sym, "2mo", "1d")
            if dd is not None and len(dd) > 21 and dd.t.iloc[-1].date() == today:
                frac = max(0.1, min(1.0, ((now.hour - 9) * 60 + now.minute - 15) / 375))
                if dd.v.iloc[-1] / (dd.v.iloc[-21:-1].mean() * frac) > MAX_VOLX:
                    continue
        except Exception:
            pass
        hz.append(f"{sym}|{today}")
        book = load("herozero_book.json", {"open": [], "closed": []})
        book["open"].append({"sym": sym, "side": side, "strike": float(x), "expiry": exp, "entry": round(float(prem), 2),
                             "spot": round(float(spot), 2), "date": str(today), "max": round(float(prem), 2), "last": round(float(prem), 2)})
        save("herozero_book.json", book)
        msgs.append(f"💥 HERO-ZERO CHANCE — {sym} {fmt(x)} {side} ({exp[5:]})\n"
                    f"Writers hat rahe: {fmt(k)} {side} OI {(r[col] / r[col + '0'] - 1) * 100:+.0f}% · "
                    f"{'neeche' if up else 'upar'} {opp.upper()} writing {(s_now / s_prev - 1) * 100:+.0f}%\n"
                    f"{sym} {fmt(spot)} · Next OI wall: {fmt(n) if n else 'Nahi'}\n"
                    f"Premium ~₹{prem:.2f} · Target: 3x ₹{prem * 3:.2f} / 5x ₹{prem * 5:.2f}\n"
                    f"Chhoti raqam, poora doob sakta hai · Expiry se 2 din pehle bahar ({left} trading din baaki)")


def scorecard(now, st, msgs, dhan, every_min=30):
    """Track every hero-zero pick: refresh premium from Dhan every ~30 min (remember the highest seen),
    send one scorecard at ~3:20 PM, and stop tracking 2 trading days before expiry (the exit rule)."""
    if dhan is None or not dhan.ok:
        return
    book = load("herozero_book.json", {"open": [], "closed": []})
    if not book["open"]:
        return
    h = st.setdefault("hz_card", {})
    mins = now.hour * 60 + now.minute
    send = (not h.get("sent")) and mins >= 15 * 60 + 18
    if not send and mins - h.get("last_refresh", 0) < every_min:
        return
    h["last_refresh"] = mins
    today = now.date()
    for p in book["open"]:
        try:
            spot, ch = chain(dhan, p["sym"], p["expiry"])
            col = "ce_ltp" if p["side"] == "CE" else "pe_ltp"
            if ch is not None and p["strike"] in ch.index and ch.loc[p["strike"], col] > 0:
                p["last"] = round(float(ch.loc[p["strike"], col]), 2)
                p["max"] = max(p["max"], p["last"])
                p["spot_now"] = round(float(spot), 2)
                for mult, txt in ((5, "🚀 5x"), (3, "🎯 3x")):
                    if p["last"] >= mult * p["entry"] and not p.get(f"hit{mult}"):
                        p[f"hit{mult}"] = True
                        if mult == 3: p["hit5"] = p.get("hit5", False)
                        msgs.append(f"{txt} HERO-ZERO — {p['sym']} {fmt(p['strike'])} {p['side']}: ₹{p['entry']:.2f} → ₹{p['last']:.2f}\n"
                                    + ("Aadha book karo, baaki ka SL entry pe." if mult == 3 else "Zyada tar book karo — 5x bahut kam aata hai.")
                                    + "\nYe financial advice nahi hai.")
                        break
        except Exception as e:
            print("hz scorecard", p["sym"], dhan._clean(str(e))[:80])
    keep = []
    for p in book["open"]:
        if trading_days_left(pd.Timestamp(today), pd.Timestamp(p["expiry"])) <= 2:
            book["closed"].append(dict(p, closed=str(today)))
        else:
            keep.append(p)
    done_today = [p for p in book["closed"] if p.get("closed") == str(today)]
    book["open"] = keep
    save("herozero_book.json", book)
    if not send:
        return
    h["sent"] = True
    def line(p):
        m, mx = p["last"] / p["entry"], p["max"] / p["entry"]
        icon = "🚀" if mx >= 5 else "🎯" if mx >= 3 else "📈" if m >= 1 else "📉"
        return (f"{icon} {p['sym']} {fmt(p['strike'])} {p['side']} ({p['date'][5:]}) — entry ₹{p['entry']:.2f} → ab ₹{p['last']:.2f} "
                f"({m:.1f}x) · sabse upar ₹{p['max']:.2f} ({mx:.1f}x)")
    lines = ["💥 HERO-ZERO SCORECARD — 3:20 PM"]
    lines += [line(p) for p in sorted(keep, key=lambda q: -q["max"] / q["entry"])]
    if done_today:
        lines.append("\n⏰ Expiry paas (2 din) — inse bahar niklo:")
        lines += [line(p) for p in done_today]
    allp = keep + book["closed"]
    hit3 = sum(1 for p in allp if p["max"] >= 3 * p["entry"])
    lines.append(f"\nAb tak {len(allp)} pick · 3x chhua: {hit3} · 3x/5x aaye to wahan book karo.\nYe financial advice nahi hai.")
    msgs.append("\n".join(lines))
