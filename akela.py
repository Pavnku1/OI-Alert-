"""AKELA GIRA (TEST, 2 Jan 2027) - PUT on a share that falls ALONE while the market is fine.

After 3:15, at most 2 a day (biggest gap first). Daily chart: opened 1%+ below yesterday's close | below the lowest low of the
  last 20 days | in the bottom quarter of today's range | below its 200-EMA | NIFTY ABOVE its own 20-EMA.
Target 5%, SL 3% on the share, out after 5 trading days (or the day before the current expiry).
2018 - 2026: 245 signals on 174 days, 53% up, avg +1.23% on the share, every one of 9 years positive (worst +0.7%); any share on any
such day: -0.2%. Real ATM premiums 2025-26, 64 trades: avg +19%, median +4%, half lose, +11% without the two best.
The usual breakdown puts (20/55-day low, NIFTY falling, 4H Supertrend / MACD) were about zero or negative.
Picked out of some thousands of combinations, so expect less live.
"""
from datetime import time as dtime

from common import bhavcopy, call_card, candles, load, save
from leader_tf import series
import opt_pick

SRC, TGT, SL, DAYS, MAXN, GAP = "akela gira", 5.0, 3.0, 5, 2, -0.01


def check(d):
    """d: daily candles, the last one is today's. Gap (fraction) when today is a signal, else None."""
    if len(d) < 260:
        return None
    x, pc, lo = d.iloc[-1], d.c.iloc[-2], d.l.iloc[-21:-1].min()
    gap = x.o / pc - 1
    ok = gap <= GAP and x.c < lo and x.h > x.l and (x.c - x.l) / (x.h - x.l) <= 0.25 \
        and x.c < d.c.ewm(span=200, adjust=False).mean().iloc[-1]
    return float(gap) if ok else None


def run(now, st, msgs, dhan=None):
    s_ = st.setdefault("akela", {})
    if not dtime(15, 15) <= now.time() <= dtime(15, 29) or s_.get("done") or len(s_.get("sent", [])) >= MAXN:
        return
    today = now.date()
    n = candles(["^NSEI"], rng="1y", interval="1d").get("^NSEI")
    if n is None or n.t.iloc[-1].date() != today:
        return
    if n.c.iloc[-1] <= n.c.ewm(span=20, adjust=False).mean().iloc[-1]:
        print("akela: NIFTY 20-EMA ke neeche, aaj nahi")
        return                                              # looked at again on the next scan
    if "gap" not in s_:                                     # the gap is fixed at 9:15: later scans load only these shares
        _, bh = bhavcopy(today)
        o = bh[bh.FinInstrmTp == "STO"]
        univ = sorted(o.TckrSymb.unique())
        day = candles(univ, rng="5d", interval="1d")
        if len(day) < 0.8 * len(univ):
            return
        s_["gap"] = [s for s, d in day.items() if len(d) > 1 and d.t.iloc[-1].date() == today and d.o.iloc[-1] / d.c.iloc[-2] - 1 <= GAP]
        s_["exp"] = sorted({str(x)[:10] for x in o.XpryDt.dropna()})
        print("akela: gap-down", s_["gap"])
    if not s_["gap"]:
        s_["done"] = True
        return
    book = load("swing.json", {"open": [], "closed": []})
    have = {t["sym"] for t in book["open"] if t.get("source") == SRC}
    hits = []
    for s, d in candles([s for s in s_["gap"] if s not in have], rng="5y", interval="1d").items():
        d = d[(d.v > 0) | (d.t.dt.date == today)]
        if d.t.iloc[-1].date() == today and (g := check(d)) is not None:
            hits.append((g, s, float(d.c.iloc[-1])))
    exp, dleft, last, eiso = series(s_["exp"], today)
    for g, s, px in sorted(hits)[:MAXN - len(s_.get("sent", []))]:
        late = f"\n⏳ Expiry mein sirf {dleft} din, option mein time kam" if dleft <= 6 else ""
        card = call_card("PE", f"{s} (AKELA GIRA · TEST, {exp})", px, px * (1 + SL / 100), px * (1 - TGT / 100), None,
                         f"Share akela gira: {abs(g) * 100:.1f}% gap-down, 20 din ka low toota, Nifty theek · {DAYS} din baad bahar{late}", f"{s} share")
        otxt, orec = opt_pick.pick(dhan, s, "PE", px, eiso, dleft, today) if eiso else ("", None)
        msgs.append(card + otxt)
        book["open"].append({"sym": s, "side": "PE", "date": str(today), "entry": round(px, 2), "stop": round(px * (1 + SL / 100), 2),
                             "target": round(px * (1 - TGT / 100), 2), "level": round(px, 2), "source": SRC, "max_days": DAYS,
                             "last": last, "dte": dleft, "nobe": True, "opt": orec})
        s_.setdefault("sent", []).append(s)
    if hits:
        save("swing.json", book)
