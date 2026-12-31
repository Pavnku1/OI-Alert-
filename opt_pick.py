"""Which strike to take, and what its premium did (Pavan, 31 Dec 2026).

Tested on real NSE closing premiums, Jul 2024 - Dec 2026, current expiry, average return per trade after costs:
  LEADER 4H (88):               2.5% ITM +9%  | ATM +7% | 2.5% OTM +3%  | 5% OTM -1%  | 10% OTM -7%
  LEADER DAILY, 11+ days (167): 2.5% ITM +11% | ATM +9% | 2.5% OTM +7%  | 5% OTM +2%  | 10% OTM -14%
  LEADER DAILY, under 11 days:  every strike loses (ITM -3%, ATM -12%, 5% OTM -37%)
  KAMZOR 1H PUT (513):          every strike loses (2.5% ITM -4%, ATM -7%, 5% OTM -25%)
So: the strike at the money or the first one in the money; the cheaper one is ~2.5% out, never the target strike.
"""
from datetime import date

import numpy as np
from math import erf, exp, log, sqrt

from common import bhavcopy

MIN_VOL = 20            # contracts traded yesterday


def _n(x):
    return 0.5 * (1 + erf(x / sqrt(2)))


def bs(s, k, t, v, side):
    d = (log(s / k) + v * v * t / 2) / (v * sqrt(t))
    c = s * _n(d) - k * _n(d - v * sqrt(t))
    return c if side == "CE" else c - s + k


def _iv(p, s, k, t, side):
    lo, hi = 0.05, 2.5
    if not bs(s, k, t, lo, side) < p < bs(s, k, t, hi, side):
        return None
    for _ in range(50):
        m = (lo + hi) / 2
        lo, hi = (m, hi) if bs(s, k, t, m, side) < p else (lo, m)
    return lo


def live(dhan, sym, expiry, side):
    """{strike: live premium} from the broker, {} when there is no login or data."""
    try:
        if dhan is None or not getattr(dhan, "ok", False):
            return {}
        sid = dhan.eq_id(sym)
        j = dhan._post("/optionchain", {"UnderlyingScrip": sid, "UnderlyingSeg": "NSE_FNO", "Expiry": expiry[:10]})
        out = {float(k): float((v.get(side.lower()) or {}).get("last_price") or 0) for k, v in (j.get("oc") or {}).items()}
        return {k: p for k, p in out.items() if p > 0}
    except Exception as e:
        print("opt_pick live:", type(e).__name__)
        return {}


def choose(rows, px, side):
    """(main strike, cheaper strike or None). rows: strikes that traded yesterday."""
    g = 1 if side == "CE" else -1
    away = {float(k): g * (k / px - 1) * 100 for k in rows}          # + = out of the money
    itm = [k for k, a in away.items() if -3.5 <= a <= 0.3]
    main = max(itm, key=lambda k: away[k]) if itm else min((k for k, a in away.items() if abs(a) <= 3), key=lambda k: abs(away[k]), default=None)
    otm = [k for k, a in away.items() if 1.5 <= a <= 4 and k != main]
    return main, (min(otm, key=lambda k: abs(away[k] - 2.5)) if otm else None)


def pick(dhan, sym, side, px, expiry, dleft, today):
    """(text for the card, record for the book); ('', None) when nothing suitable traded."""
    try:
        d0, bh = bhavcopy(today)
        b = bh[(bh.FinInstrmTp == "STO") & (bh.TckrSymb == sym) & (bh.OptnTp == side)
               & (bh.XpryDt.astype(str).str[:10] == expiry[:10]) & (bh.TtlTradgVol >= MIN_VOL)]
        if not len(b):
            return "\n🎫 Option: is expiry mein kal kaam nahi hua, mat lena", None
        b = b.drop_duplicates("StrkPric").set_index("StrkPric")
        main, cheap = choose(b.index, px, side)
        if main is None:
            return "", None
        L, lot = live(dhan, sym, expiry, side), int(b.NewBrdLotQty.iloc[0])
        exp_d = date.fromisoformat(expiry[:10])

        def prem(k):
            if k in L:
                return L[k], "live"
            t0, t1 = (max(int(np.busday_count(x, exp_d)), 1) / 252 for x in (d0, today))
            v = _iv(float(b.ClsPric[k]), float(b.UndrlygPric[k]), k, t0, side) or 0.35
            return round(bs(px, k, t1, v, side), 2), "andaza"

        p, src = prem(main)
        tag = "" if src == "live" else "lagbhag "
        txt = f"\n🎫 Option: {main:g} {side} · {tag}₹{p:,.1f} · 1 lot ({lot}) ≈ ₹{p * lot:,.0f}"
        if cheap is not None and side == "CE" and dleft >= 11:
            q = prem(cheap)[0]
            txt += f"\n   Sasta: {cheap:g} {side} · {tag}₹{q:,.1f} · 1 lot ≈ ₹{q * lot:,.0f} (zyada risk)"
        return txt, {"k": main, "exp": expiry[:10], "p0": p, "src0": src, "lot": lot}
    except Exception as e:
        print("opt_pick:", repr(e)[:150])
        return "", None


def close(dhan, t):
    """Fill in the premium when a trade ends (seen at the 3:10 scan). Text for the exit line."""
    o = t.get("opt")
    if not o or not o.get("p0"):
        return ""
    p = live(dhan, t["sym"], o["exp"], t.get("side", "CE")).get(float(o["k"]))
    if not p:
        return ""
    o["p1"], o["ret"] = p, round((p / o["p0"] - 1) * 100, 1)
    return f"\n   {o['k']:g} {t.get('side', 'CE')}: {o['p0']:,.1f} → {p:,.1f} ({o['ret']:+.0f}%, 3:10 ka bhaav)"
