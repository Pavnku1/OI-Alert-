"""POSITIONAL CALL 4H (TEST) - Pavan, 30 Dec 2026. CE only, checked twice a day (after 1:15 and after 3:15).

4-hour candles = 9:15-1:15 and 1:15-close. On the candle that just closed:
  MACD(12,26,9) crosses up, RSI(14) 55-70, volume > 1.5x the last 10 same-slot candles,
  stock up more than 3.75% over the last 10 candles (5 days), Nifty's own 4H candle up more than 0.3%.
SL -3%, target +3%, exit after 3 trading days.
Backtest (+3% first / -3% first / avg): 2026 48/24 +0.66% (67 trades), 2024-25 54/22 +0.94% (156, not used to
find the rule); any candle 31/31 -0.07%. The PE mirror did not hold up on 2024-25, so there is no PE side.
"""
from datetime import time as dtime

import pandas as pd

from common import bhavcopy, call_card, candles, load, save

MAX_PICKS = 5


def bars4h(df):
    x = df[(df.t.dt.time >= dtime(9, 15)) & (df.t.dt.time <= dtime(15, 29))].copy()
    x["d"], x["blk"] = x.t.dt.date, (x.t.dt.time >= dtime(13, 15)).astype(int)
    return x.groupby(["d", "blk"]).agg(h=("h", "max"), l=("l", "min"), c=("c", "last"), v=("v", "sum")).reset_index()


def nifty_move(ndf, day, blk):
    b = bars4h(ndf)
    if len(b) < 2 or b.d.iloc[-1] != day or b.blk.iloc[-1] != blk:
        return None
    return (b.c.iloc[-1] / b.c.iloc[-2] - 1) * 100


def signal(df, day, blk):
    """dict(px, m5, rsi, volx) if the last 4H candle (day, blk) is a signal, else None."""
    b = bars4h(df)
    if len(b) < 100 or b.d.iloc[-1] != day or b.blk.iloc[-1] != blk:
        return None
    c = b.c
    mac = c.ewm(span=12).mean() - c.ewm(span=26).mean()
    sig = mac.ewm(span=9).mean()
    if not (mac.iloc[-1] > sig.iloc[-1] and mac.iloc[-2] <= sig.iloc[-2]):
        return None
    d = c.diff()
    rsi = (100 - 100 / (1 + d.clip(lower=0).ewm(alpha=1 / 14).mean() / (-d.clip(upper=0)).ewm(alpha=1 / 14).mean())).iloc[-1]
    base = b.v[b.blk == blk].iloc[-11:-1].mean()
    volx = b.v.iloc[-1] / base if base > 0 else 0
    m5 = (c.iloc[-1] / c.iloc[-11] - 1) * 100
    if 55 <= rsi <= 70 and volx > 1.5 and m5 > 3.75:
        return {"px": float(c.iloc[-1]), "m5": m5, "rsi": rsi, "volx": volx}
    return None


def run(now, st, msgs):
    t = now.time()
    blk = 0 if dtime(13, 16) <= t <= dtime(13, 50) else 1 if dtime(15, 16) <= t <= dtime(15, 29) else None
    done = st.setdefault("pos4h", {})
    if blk is None or done.get(str(blk)):
        return
    done[str(blk)] = True
    today = now.date()
    cut = lambda df: df if blk else df[~((df.t.dt.date == today) & (df.t.dt.time >= dtime(13, 15)))]
    n = candles(["^NSEI"], rng="6mo", interval="60m").get("^NSEI")
    mv = nifty_move(cut(n), today, blk) if n is not None else None
    print(f"pos4h slot {blk}: Nifty 4H candle {mv}")
    if mv is None or mv <= 0.3:
        return
    _, bh = bhavcopy(today)
    data = candles(sorted(bh[bh.FinInstrmTp == "STO"].TckrSymb.unique()), rng="6mo", interval="60m")
    picks = []
    for s, df in data.items():
        try:
            r = signal(cut(df), today, blk)
        except Exception:
            continue
        if r:
            picks.append((r["volx"], s, r))
    print(f"pos4h slot {blk}: {len(data)} stocks, {len(picks)} signals")
    picks.sort(key=lambda p: -p[0])
    book = load("swing.json", {"open": [], "closed": []})
    for _, s, r in picks[:MAX_PICKS]:
        if any(x["sym"] == s and x.get("side") != "PE" for x in book["open"]):
            continue
        px = r["px"]
        msgs.append(call_card("CE", f"{s} (POSITIONAL 4H · TEST, 2-3 din, next month expiry)", px, px * 0.97, px * 1.03,
                              None, "3 din baad bahar", f"{s} share"))
        book["open"].append({"sym": s, "date": str(today), "entry": round(px, 2), "stop": round(px * 0.97, 2),
                             "target": round(px * 1.03, 2), "level": round(px, 2), "source": "positional 4h",
                             "max_days": 3, "rsi": round(r["rsi"], 1), "volx": round(r["volx"], 2),
                             "m5": round(r["m5"], 1), "nifty4h": round(mv, 2)})
    save("swing.json", book)
