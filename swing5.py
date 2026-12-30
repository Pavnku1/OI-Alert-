"""SWING 5% (TEST) - at most ONE call a day, 3:12-3:29 (Pavan, 30 Dec 2026). Buy CE, 2-3 days.

Share gapped up >= 2%, trades in the top 20% of today's range, is up less than 5% on the day, NIFTY above its 50-EMA.
Several candidates: the one closest to its day high. Target +5%, SL -2.5%, exit after 3 trading days.
Backtest CORRECTED 30 Dec: a third of the old signals were stocks locked at the upper circuit (not buyable). Without
circuit days and with turnover > 100 cr, one a day: 151 calls, 21% hit +5% first, avg +0.53% on the share;
2025 +0.08% (17), 2026 -0.16% (20), a loss in options after time decay and cost. Paper test only, NOT proven.
"""
from datetime import time as dtime

from common import bhavcopy, call_card, candles, load, save

GAP, POS, MAX_DAY, TGT, SL = 2.0, 0.8, 5.0, 5.0, 2.5


def signal(d):
    """d: daily candles, last row = today. Returns {px, gap, pos, chg} or None."""
    if d is None or len(d) < 60:
        return None
    o, h, l, c = (float(d[k].iloc[-1]) for k in "ohlc")
    pc = float(d.c.iloc[-2])
    if h <= l or pc <= 0:
        return None
    r = {"px": c, "gap": (o / pc - 1) * 100, "pos": (c - l) / (h - l), "chg": (c / pc - 1) * 100}
    return r if r["gap"] > GAP and r["pos"] > POS and r["chg"] < MAX_DAY else None


def nifty_ok(n):
    return bool(n.c.iloc[-1] > n.c.ewm(span=50).mean().iloc[-1])


def run(now, st, msgs):
    s5 = st.setdefault("swing5", {})
    if s5.get("sent") or not (dtime(15, 12) <= now.time() <= dtime(15, 29)):
        return
    today = now.date()
    _, bh = bhavcopy(today)
    univ = sorted(bh[bh.FinInstrmTp == "STO"].TckrSymb.unique())
    data = candles(univ + ["^NSEI"], rng="1y", interval="1d")
    n = data.get("^NSEI")
    if n is None or n.t.iloc[-1].date() != today:
        return                                              # no data: the next scan tries again
    s5["sent"] = True
    if not nifty_ok(n):
        s5["why"] = "nifty 50-EMA se neeche"
        print("swing5: nifty below 50-EMA, no call")
        return
    picks = []
    for s in univ:
        d = data.get(s)
        if d is None or d.t.iloc[-1].date() != today:
            continue
        r = signal(d)
        if r:
            picks.append((r["pos"], r["gap"], s, r))
    print(f"swing5: {len(data)} loaded, {len(picks)} candidates")
    s5["n"] = len(picks)
    book = load("swing.json", {"open": [], "closed": []})
    held = {t["sym"] for t in book["open"] if t.get("source") == "swing 5%"}
    for _, _, s, r in sorted(picks, key=lambda p: (-p[0], -p[1])):
        if s in held:
            continue
        px = r["px"]
        s5["sym"] = s
        msgs.append(call_card("CE", f"{s} (SWING 5% · TEST, 2-3 din, next month expiry)", px, px * (1 - SL / 100),
                              px * (1 + TGT / 100), None,
                              f"Gap-up {r['gap']:+.1f}%, din ke high ke paas · 3 din baad bahar · abhi sirf kaagaz pe", f"{s} share"))
        book["open"].append({"sym": s, "date": str(today), "entry": round(px, 2), "stop": round(px * (1 - SL / 100), 2),
                             "target": round(px * (1 + TGT / 100), 2), "level": round(px, 2), "source": "swing 5%",
                             "max_days": 3, "gap": round(r["gap"], 2)})
        save("swing.json", book)
        break
