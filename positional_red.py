"""POSITIONAL PUT (TEST) - big red candle on very high volume, daily chart (Pavan, 30 Dec 2026). Checked once, 3:16-3:29.

Today's candle: red, body >= 80% of the day's range, body > 1.5x the average body of the last 20 days,
volume > 3x the last 10 days. SL +3%, target -3%, exit after 3 trading days.
Backtest (-3% first / +3% first / avg fall): 2024-25 43/28 0.46% (218), 2026 47/27 0.66% (164);
any day 28/32 and 32/31. Hammer, engulfing, doji, stars etc. showed no edge over the market.
"""
from datetime import time as dtime

import pandas as pd

from common import bhavcopy, call_card, candles, load, save

MAX_PICKS = 5


def signal(df, day):
    x = df[(df.t.dt.time >= dtime(9, 15)) & (df.t.dt.time <= dtime(15, 29))]
    g = x.groupby(x.t.dt.date)
    b = pd.DataFrame({"o": g.o.first(), "h": g.h.max(), "l": g.l.min(), "c": g.c.last(), "v": g.v.sum()})
    if len(b) < 25 or b.index[-1] != day:
        return None
    body = (b.c - b.o).abs()
    o, h, l, c, v = b.iloc[-1]
    vbase, bbase = b.v.iloc[-11:-1].mean(), body.iloc[-21:-1].mean()
    if h <= l or vbase <= 0 or c >= o:
        return None
    if body.iloc[-1] >= 0.8 * (h - l) and body.iloc[-1] > 1.5 * bbase and v > 3 * vbase:
        return {"px": float(c), "volx": float(v / vbase), "chg": (c / b.c.iloc[-2] - 1) * 100}
    return None


def run(now, st, msgs):
    done = st.setdefault("posred", {})
    if done.get("sent") or not (dtime(15, 16) <= now.time() <= dtime(15, 29)):
        return
    done["sent"] = True
    today = now.date()
    _, bh = bhavcopy(today)
    data = candles(sorted(bh[bh.FinInstrmTp == "STO"].TckrSymb.unique()), rng="3mo", interval="60m")
    picks = []
    for s, df in data.items():
        try:
            r = signal(df, today)
        except Exception:
            continue
        if r:
            picks.append((r["volx"], s, r))
    print(f"posred: {len(data)} stocks, {len(picks)} signals")
    picks.sort(key=lambda p: -p[0])
    book = load("swing.json", {"open": [], "closed": []})
    for _, s, r in picks[:MAX_PICKS]:
        if any(x["sym"] == s and x.get("side") == "PE" for x in book["open"]):
            continue
        px = r["px"]
        msgs.append(call_card("PE", f"{s} (POSITIONAL · TEST, 2-3 din, next month expiry)", px, px * 1.03, px * 0.97, None,
                              f"Bada laal candle, volume {r['volx']:.1f}x · 3 din baad bahar", f"{s} share"))
        book["open"].append({"sym": s, "side": "PE", "date": str(today), "entry": round(px, 2), "stop": round(px * 1.03, 2),
                             "target": round(px * 0.97, 2), "level": round(px, 2), "source": "positional red",
                             "max_days": 3, "volx": round(r["volx"], 2), "chg": round(r["chg"], 2)})
    save("swing.json", book)
