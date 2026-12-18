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


def run_live(now, data, W, st, msgs, dhan, split_days, today):
    """Same list at ~3:25 PM from live data. Futures-OI is not available intraday, so the OI check uses
    Dhan's live option chain vs yesterday's bhavcopy: call writers leaving near price and/or put writing below."""
    c = st.setdefault("chart", {})
    if c.get("sent") or not (dtime(15, 20) <= now.time() <= dtime(15, 29)):
        return
    c["sent"] = True
    picks = []
    for s in W:
        if s not in data:
            continue
        td, pv = split_days(data[s], today)
        if len(td) < 30 or pv.empty:
            continue
        C, H, L, O = td.c.iloc[-1], td.h.max(), td.l.min(), td.o.iloc[0]
        pos = (C - L) / max(H - L, 1e-9)
        if pos < 0.75 or C <= pv.c.iloc[-1]:
            continue
        d = _yahoo(s, "1y", "1d")
        time.sleep(0.3)
        if d is None or len(d) < 60:
            continue
        d = d[d.t.dt.date < today].reset_index(drop=True)
        p = d.iloc[-1]
        hh50, hh250 = d.iloc[-50:].h.max(), d.h.max()
        volx = td.v.sum() / max(d.v.iloc[-20:].mean() * 0.95, 1)
        if not (C > hh50 and volx >= 1.5):
            continue
        gap = L > p.h
        y_ce, y_pe = W[s]["ce"], W[s]["pe"]
        ce_dn = pe_up = None
        live = dhan.chain(s, W[s]["expiry"]) if dhan is not None and dhan.ok else None
        if live:
            lo, hi = C * 0.95, C * 1.05
            yce = y_ce[(y_ce.StrkPric >= C) & (y_ce.StrkPric <= hi)].set_index("StrkPric").OpnIntrst
            ype = y_pe[(y_pe.StrkPric <= C) & (y_pe.StrkPric >= lo)].set_index("StrkPric").OpnIntrst
            ce_now = sum(live.get(k, (0, 0))[0] for k in yce.index); pe_now = sum(live.get(k, (0, 0))[1] for k in ype.index)
            ce_dn = (ce_now / max(yce.sum(), 1) - 1) * 100
            pe_up = (pe_now / max(ype.sum(), 1) - 1) * 100
        oi_ok = (ce_dn is not None and ce_dn < 0 and pe_up > 0)
        if not (gap or oi_ok):
            continue
        nxt = [k for k in W[s]["ce_walls"] if k > C]
        score = (2 if gap else 0) + (1 if oi_ok else 0) + min(volx, 4) / 4
        picks.append((score, s, C, hh50, hh250, volx, ce_dn, pe_up, gap, nxt[0] if nxt else None,
                      candle_words(O, H, L, C, p.o, p.h, p.l, p.c)))
    picks.sort(key=lambda r: -r[0])
    if not picks:
        msgs.append("📈 CHART + OI BREAKOUT (3:25) — aaj koi saaf breakout nahi mila.")
        return
    lines = [f"📈 CHART + OI BREAKOUT LIST — {today:%d %b}, 3:25 PM"]
    for _, s, C, hh50, hh250, volx, ce_dn, pe_up, gap, n, cw in picks[:MAX_LIST]:
        lvl, lv = ("52-week high", hh250) if C > hh250 else ("50-din high", hh50)
        oi = (f"Call OI {ce_dn:+.0f}% (writers hat rahe) · Put OI {pe_up:+.0f}%" if ce_dn is not None else "Live OI nahi mila")
        lines.append(f"\n• {s} — {fmt(C)}\n  {lvl} {fmt(lv)} toda · volume {volx:.1f}x\n  Candle: {cw}\n  OI: {oi}\n"
                     f"  Next CE wall: {fmt(n) if n else 'Nahi'} · SL: {fmt(lv)} ke neeche close")
    lines.append("\nGap-up breakout sabse majboot (backtest: 70% 5 din mein upar). Carry sirf chhoti quantity mein.\n"
                 "Breakdown wale stock backtest mein zyada tar wapas uthe, isliye PE list nahi.\nYe financial advice nahi hai.")
    msgs.append("\n".join(lines))


if __name__ == "__main__":
    now = datetime.now(IST).replace(tzinfo=None)
    pass   # evening run replaced by run_live() at 3:25 PM inside bot.py (Pavan's choice, 18 Dec)
