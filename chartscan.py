"""Evening CHART + OI breakout list (runs once ~7 PM, after NSE bhavcopy is out).
Backtest on 2026 F&O data (5-day outlook after the breakout day):
  base: +3% touched in 5 days 44%, -3% touched 45%
  50-day-high breakout + volume 1.5x + close in top 25%            -> 49% / 42%  (chart alone: little edge)
  ... + futures OI DOWN that day (short covering)                  -> 54% / 37%, avg +0.9%
  ... gap-up breakout (day low above previous day high)            -> 55% / 26%, 70% closed higher in 5d, avg +1.5%
  Marubozu / engulfing / NR7 candles alone: no edge. Breakdowns: stocks BOUNCED on average (no PE list).
"""
import time
from datetime import date, datetime, timedelta, time as dtime
from common import IST, bhavcopy, walls_from_bhav, _yahoo, fmt, telegram, load, save

MAX_LIST = 6


def candle_words(o, h, l, c, po, ph, pl, pc):
    rng = max(h - l, 1e-9)
    body, uw = abs(c - o) / rng, (h - max(o, c)) / rng
    w = []
    if l > ph:
        w.append("gap-up breakout")
    if c > o and body >= 0.7 and uw < 0.1:
        w.append("bullish marubozu (majboot candle)")
    elif c > o and pc < po and c > po and o < pc:
        w.append("bullish engulfing")
    if uw >= 0.3:
        w.append("⚠️ lambi upar ki wick (upar selling)")
    return ", ".join(w) or "normal green candle"


def run(today):
    st = load("chartscan.json", {})
    if st.get("last") == str(today):
        return
    bd, bh = bhavcopy(today + timedelta(days=1))
    if bd != today:
        print("today's bhavcopy not out yet"); return
    W = walls_from_bhav(bh, today + timedelta(days=1))
    fut = bh[bh.FinInstrmTp == "STF"].groupby("TckrSymb").agg(oi=("OpnIntrst", "sum"), ch=("ChngInOpnIntrst", "sum"))
    picks = []
    for s in sorted(W):
        d = _yahoo(s, "1y", "1d")
        time.sleep(0.3)
        if d is not None:
            d = d[d.t.dt.date <= today].reset_index(drop=True)
        if d is None or len(d) < 60 or d.t.iloc[-1].date() != today:
            continue
        x, p = d.iloc[-1], d.iloc[-2]
        prior = d.iloc[-51:-1]
        hh50, hh250 = prior.h.max(), d.iloc[:-1].h.max()
        volx = x.v / max(d.v.iloc[-21:-1].mean(), 1)
        pos = (x.c - x.l) / max(x.h - x.l, 1e-9)
        if not (x.c > hh50 and volx >= 1.5 and pos >= 0.75):
            continue
        f = fut.loc[s] if s in fut.index else None
        oich = (f.ch / max(f.oi - f.ch, 1) * 100) if f is not None else 0
        gap = x.l > p.h
        if not (oich < 0 or gap):
            continue
        ce = W[s]["ce_walls"]
        nxt = [k for k in ce if k > x.c]
        n = nxt[0] if nxt else None
        score = (2 if gap else 0) + (1 if oich < 0 else 0) + min(volx, 4) / 4
        picks.append((score, s, x, hh50, hh250, volx, oich, gap, n, candle_words(x.o, x.h, x.l, x.c, p.o, p.h, p.l, p.c)))
    st["last"] = str(today)
    save("chartscan.json", st)
    picks.sort(key=lambda r: -r[0])
    if not picks:
        telegram("📈 CHART + OI BREAKOUT — aaj koi saaf breakout nahi mila.")
        return
    lines = [f"📈 CHART + OI BREAKOUT LIST ({today:%d %b}) — kal ke liye"]
    for _, s, x, hh50, hh250, volx, oich, gap, n, cw in picks[:MAX_LIST]:
        lvl, lv = ("52-week high", hh250) if x.c > hh250 else ("50-din high", hh50)
        oi = "short covering (Fut OI {:+.1f}%)".format(oich) if oich < 0 else "Fut OI {:+.1f}%".format(oich)
        lines.append(f"\n• {s} — close {fmt(x.c)}\n  {lvl} {fmt(lv)} toda · volume {volx:.1f}x\n"
                     f"  Candle: {cw}\n  OI: {oi}\n  Next CE wall: {fmt(n) if n else 'Nahi'} · SL: breakout level {fmt(lv)} ke neeche close")
    lines.append("\nKal subah breakout level ke upar tika rahe tabhi. Gap-up breakout sabse majboot (backtest 70% 5 din mein upar).\n"
                 "Breakdown wale stock backtest mein zyada tar wapas uthe, isliye PE list nahi.\nYe financial advice nahi hai.")
    telegram("\n".join(lines))


if __name__ == "__main__":
    now = datetime.now(IST).replace(tzinfo=None)
    if now.weekday() < 5 and now.time() >= dtime(18, 40):
        run(now.date())
