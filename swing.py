"""3:10 PM SWING scan on Telegram (same rules as the emailed '3:20 Swing Scan', backtested 2015-2026 on Nifty-50 names).
BUY: market filter ON (Nifty > 200-SMA and > close 20 days ago) AND price > highest close of prior 20 days AND
price > 200-SMA AND 50-EMA > 200-SMA AND volume so far >= 1.7x 20-day avg AND close in top 40% of day's range.
Levels: stop -5%, breakeven at +5% (stop -> entry), target +10%, time exit 60 trading days.
Also tracks every open swing pick (state/swing.json) and reports target / stop / breakeven hits."""
import time
from datetime import time as dtime
from common import _yahoo, fmt, load, save, bhavcopy

UNIVERSE = ("RELIANCE TCS HDFCBANK ICICIBANK INFY HINDUNILVR ITC SBIN BHARTIARTL KOTAKBANK LT AXISBANK ASIANPAINT MARUTI "
            "SUNPHARMA TITAN ULTRACEMCO BAJFINANCE NESTLEIND WIPRO HCLTECH POWERGRID NTPC ONGC TATASTEEL JSWSTEEL M&M "
            "ADANIPORTS COALINDIA GRASIM TECHM INDUSINDBK DRREDDY CIPLA EICHERMOT BRITANNIA HEROMOTOCO BAJAJ-AUTO DIVISLAB "
            "APOLLOHOSP TMPV HINDALCO BPCL SBILIFE HDFCLIFE TATACONSUM BAJAJFINSV SHRIRAMFIN TRENT BEL").split()


def run(now, st, msgs):
    sw = st.setdefault("swing", {})
    if sw.get("sent") or not (dtime(15, 8) <= now.time() <= dtime(15, 25)):
        return
    sw["sent"] = True
    book = load("swing.json", {"open": [], "closed": []})
    today = now.date()
    n = _yahoo("^NSEI", "2y", "1d")
    mkt_on, ntxt = False, "Nifty data nahi mila"
    if n is not None and len(n) > 210:
        c = n.c
        sma200 = c.iloc[-201:-1].mean()
        mkt_on = c.iloc[-1] > sma200 and c.iloc[-1] > c.iloc[-21]
        ntxt = (f"Nifty {fmt(c.iloc[-1])} | 200 DMA {fmt(sma200)} | 20 din {(c.iloc[-1]/c.iloc[-21]-1)*100:+.1f}% | "
                f"filter {'ON ✅' if mkt_on else 'OFF ❌'}")
    buys, warns, px, lvls = [], [], {}, {}
    # 25 Dec: scan ALL F&O stocks (NSE bhavcopy STO list), same as the emailed scan; fall back to the Nifty-50 list
    try:
        _, bh = bhavcopy(today)
        univ = sorted(bh[bh.FinInstrmTp == "STO"].TckrSymb.unique()) or UNIVERSE
    except Exception:
        univ = UNIVERSE
    for s in univ:
        d = _yahoo(s, "2y", "1d")
        time.sleep(0.1)
        if d is None or len(d) < 210 or d.t.iloc[-1].date() != today:
            continue
        x, prev = d.iloc[-1], d.iloc[:-1]
        px[s] = (x.h, x.l, x.c)
        sma200 = prev.c.iloc[-200:].mean()
        ema50 = prev.c.ewm(span=50).mean().iloc[-1]
        volx = x.v / max(prev.v.iloc[-20:].mean(), 1)
        pos = (x.c - x.l) / max(x.h - x.l, 1e-9)
        if x.c > prev.c.iloc[-20:].max() and x.c > sma200 and ema50 > sma200 and volx >= 1.7 and pos >= 0.6:
            buys.append((volx, s, x.c))
            lvls[s] = prev.c.iloc[-20:].max()
        if x.c < prev.c.iloc[-20:].min() and x.c < sma200 and ema50 < sma200 and volx >= 1.7 and pos <= 0.4:
            warns.append((volx, s, x.c, prev.c.iloc[-20:].min()))
    # ---- update open swing picks
    upd, keep = [], []
    for t in book["open"]:
        if t["sym"] not in px:
            keep.append(t); continue
        h, l, c = px[t["sym"]]
        t["days"] = t.get("days", 0) + 1
        if h >= t["target"]:
            upd.append(f"🎯 {t['sym']} — TARGET {fmt(t['target'])} hit (+10%), entry {fmt(t['entry'])} ({t['date']})")
            book["closed"].append(dict(t, result="target")); continue
        if l <= t["stop"]:
            r = "breakeven pe bahar (0%)" if t.get("be") else f"STOP {fmt(t['stop'])} hit (−5%)"
            upd.append(f"🛑 {t['sym']} — {r}, entry {fmt(t['entry'])} ({t['date']})")
            book["closed"].append(dict(t, result="be" if t.get("be") else "stop")); continue
        if not t.get("be") and h >= t["entry"] * 1.05:
            t["be"], t["stop"] = True, t["entry"]
            upd.append(f"🔒 {t['sym']} — +5% chhua: ab SL = entry {fmt(t['entry'])} (no-loss trade)")
        if t["days"] >= 60:
            upd.append(f"⏰ {t['sym']} — 60 din poore, {fmt(c)} pe bahar ({(c/t['entry']-1)*100:+.1f}%)")
            book["closed"].append(dict(t, result="time")); continue
        keep.append(t)
    book["open"] = keep
    lines = [f"📊 SWING SCAN (3:10 PM) — {len(univ)} F&O stocks · 1 se 60 din ke liye", ntxt]
    buys.sort(reverse=True)
    if mkt_on and buys:
        lines.append("\n🟢 BUY (breakout):")
        for vx, s, c in buys[:5]:
            big = s in UNIVERSE
            lines.append(f"• {s}{'' if big else ' (mid-cap: size chhota rakho)'} — {fmt(c)} · volume {vx:.1f}x\n  SL {fmt(c*0.95)} (−5%) · +5% pe SL entry pe · Target {fmt(c*1.10)} (+10%)\n"
                         f"  ₹10k mein {int(10000 // c)} share")
            if not any(t["sym"] == s for t in book["open"]):
                book["open"].append({"sym": s, "date": str(today), "entry": round(float(c), 2), "stop": round(float(c) * 0.95, 2),
                                     "target": round(float(c) * 1.10, 2), "level": round(float(lvls[s]), 2)})
    elif not mkt_on:
        lines.append("\nMarket filter OFF — aaj koi naya BUY nahi.")
    else:
        lines.append("\nAaj koi BUY setup nahi — intezaar bhi ek trade hai.")
    if warns:
        lines.append("\n⚠️ Breakdown warning (naya BUY mat lo, short signal NAHI):")
        for vx, s, c, lo in sorted(warns, reverse=True)[:5]:
            lines.append(f"• {s} — {fmt(c)} · 20-din low {fmt(lo)} toda · volume {vx:.1f}x")
    if upd:
        lines.append("\n📌 Purane swing trades:")
        lines += upd
    if book["open"]:
        lines.append("\nKhule swing trades: " + ", ".join(f"{t['sym']} ({fmt(t['entry'])}{', SL=entry' if t.get('be') else ''})"
                                                       for t in book["open"]))
    lines.append("\nBacktest: 10 mein ~4 target, ~6 stop — phir bhi plus (jeet haar se dugni). Stop-loss zaroori.\nYe financial advice nahi hai.")
    save("swing.json", book)
    msgs.append("\n".join(lines))


def _rsi(c, n=14):
    d = c.diff(); u = d.clip(lower=0).ewm(alpha=1 / n).mean(); v = (-d.clip(upper=0)).ewm(alpha=1 / n).mean()
    return 100 - 100 / (1 + u / v)


def retest_check(now, data, msgs, split_days, today):
    """RETEST ALERT, two steps (backtest 10y, 632 retests of the swing breakouts):
    1) 📍 touch: price comes back to the breakout level (within 10 trading days) -> heads-up only.
    2) ⭐ 3:12-3:20 PM confirm (same day): close above level + green candle + RSI(14) > 60 -> entry.
       That combination reached +3% in ~73% of cases (75% with MACD rising) vs 21% when the close was below the level."""
    if not (dtime(9, 30) <= now.time() <= dtime(15, 22)):
        return
    book = load("swing.json", {"open": [], "closed": []})
    changed = False
    confirm_time = dtime(15, 12) <= now.time() <= dtime(15, 22)
    for t in book["open"]:
        lvl = t.get("level")
        if not lvl or t["date"] == str(today):
            continue
        if (today - __import__("datetime").date.fromisoformat(t["date"])).days > 14:
            continue
        df = data.get(t["sym"])
        if df is None:
            continue
        td, _ = split_days(df, today)
        if td.empty:
            continue
        O, C, L = float(td.o.iloc[0]), float(td.c.iloc[-1]), float(td.l.min())
        touched = L <= lvl * 1.005 and L >= lvl * 0.98
        if touched and t.get("retest_alert") != str(today) and not t.get("retest_done"):
            t["retest_alert"] = str(today); changed = True
            msgs.append(f"📍 RETEST ALERT — {t['sym']}\n"
                        f"Breakout {t['date'][5:]} (entry {fmt(t['entry'])}) ke baad wapas level {fmt(lvl)} pe aaya. Price abhi {fmt(C)}.\n"
                        f"Abhi entry nahi — 3:15 PM tak dekho: level ke upar GREEN candle me band ho, tab ⭐ confirm alert aayega.\n"
                        f"Level {fmt(lvl * 0.98)} (−2%) ke neeche gaya to breakout fail.")
        if confirm_time and t.get("retest_alert") == str(today) and t.get("confirm_sent") != str(today):
            t["confirm_sent"] = str(today); changed = True
            dd = _yahoo(t["sym"], "1y", "1d")
            rsi = mh_up = None
            if dd is not None and len(dd) > 60:
                c = dd.c.copy()
                if dd.t.iloc[-1].date() == today:
                    c.iloc[-1] = C
                rsi = float(_rsi(c).iloc[-1])
                m = c.ewm(span=12).mean() - c.ewm(span=26).mean(); h = m - m.ewm(span=9).mean()
                mh_up = bool(h.iloc[-1] > h.iloc[-2])
            ok = C > lvl and C > O and rsi is not None and rsi > 60
            if ok:
                t["retest_done"] = True
                msgs.append(f"⭐ RETEST ALERT — ENTRY: {t['sym']}\n"
                            f"Level {fmt(lvl)} ke upar green candle ✅ · RSI {rsi:.0f} ✅ · MACD {'badh raha ✅' if mh_up else 'flat'}\n"
                            f"Entry ~{fmt(C)} · SL {fmt(lvl * 0.98)} (level −2%) · Target {fmt(C * 1.03)} (+3%)\n"
                            f"Backtest: aise setup me ~{75 if mh_up else 73}% baar +3% aaya. 2-3 din me na chale to bahar.\nYe financial advice nahi hai.")
            else:
                why = [] 
                if C <= lvl: why.append("close level ke neeche")
                if C <= O: why.append("red candle")
                if rsi is not None and rsi <= 60: why.append(f"RSI {rsi:.0f}")
                msgs.append(f"❌ RETEST ALERT — {t['sym']}: aaj entry nahi ({', '.join(why) or 'data nahi'}). Kal phir dekhenge.")
    if changed:
        save("swing.json", book)
