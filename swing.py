"""3:10 PM SWING scan on Telegram (same rules as the emailed '3:20 Swing Scan', backtested 2015-2026 on Nifty-50 names).
BUY: market filter ON (Nifty > 200-SMA and > close 20 days ago) AND price > highest close of prior 20 days AND
price > 200-SMA AND 50-EMA > 200-SMA AND volume so far >= 1.7x 20-day avg AND close in top 40% of day's range.
Levels: stop -5%, breakeven at +5% (stop -> entry), target +10%, time exit 60 trading days.
Also tracks every open swing pick (state/swing.json) and reports target / stop / breakeven hits."""
import time
import numpy as np
import pandas as pd
from datetime import time as dtime
from common import _yahoo, fmt, load, save, bhavcopy

UNIVERSE = ("RELIANCE TCS HDFCBANK ICICIBANK INFY HINDUNILVR ITC SBIN BHARTIARTL KOTAKBANK LT AXISBANK ASIANPAINT MARUTI "
            "SUNPHARMA TITAN ULTRACEMCO BAJFINANCE NESTLEIND WIPRO HCLTECH POWERGRID NTPC ONGC TATASTEEL JSWSTEEL M&M "
            "ADANIPORTS COALINDIA GRASIM TECHM INDUSINDBK DRREDDY CIPLA EICHERMOT BRITANNIA HEROMOTOCO BAJAJ-AUTO DIVISLAB "
            "APOLLOHOSP TMPV HINDALCO BPCL SBILIFE HDFCLIFE TATACONSUM BAJAJFINSV SHRIRAMFIN TRENT BEL").split()


def run(now, st, msgs, dhan=None):
    sw = st.setdefault("swing", {})
    if sw.get("sent") or not (dtime(15, 8) <= now.time() <= dtime(15, 25)):
        return
    sw["sent"] = True
    book = load("swing.json", {"open": [], "closed": []})
    today = now.date()
    n = _yahoo("^NSEI", "2y", "1d")
    mkt_on, ntxt, nifty_dn = False, "Nifty data nahi mila", False
    if n is not None and len(n) > 210:
        c = n.c
        sma200 = c.iloc[-201:-1].mean()
        mkt_on = c.iloc[-1] > sma200 and c.iloc[-1] > c.iloc[-21]
        e20 = c.ewm(span=20).mean().iloc[-1]
        # 26 Dec: 3-month backtest — BUY signals worked in Nov (Nifty +9%) and failed in Dec (Nifty -1.4%),
        # so a falling Nifty (below 20-EMA and lower than 20 days ago) takes 2 points off every TOP PICK
        nifty_dn = c.iloc[-1] < e20 and c.iloc[-1] < c.iloc[-21]
        ntxt = (f"Nifty {fmt(c.iloc[-1])} | 200 DMA {fmt(sma200)} | 20 din {(c.iloc[-1]/c.iloc[-21]-1)*100:+.1f}% | "
                f"filter {'ON ✅' if mkt_on else 'OFF ❌'} | rukh {'neeche 🔻 (TOP PICKS −2)' if nifty_dn else 'theek ✅'}")
    buys, warns, px, lvls = [], [], {}, {}
    import score as _score
    scores = []
    vortex = []                      # fresh Vortex bullish cross today (checked against live OI below)
    cand = {}                        # stock -> (signals, close, volx) for the combined TOP PICKS
    pe_cand = {}                     # stock -> (signals, close) for PE TOP PICKS (only when Nifty is falling)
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
        try:
            pc_, ph_, pl_ = d.c.shift(1), d.h.shift(1), d.l.shift(1)
            tr_ = pd.concat([d.h - d.l, (d.h - pc_).abs(), (d.l - pc_).abs()], axis=1).max(axis=1)
            vip = (d.h - pl_).abs().rolling(14).sum() / tr_.rolling(14).sum()
            vim = (d.l - ph_).abs().rolling(14).sum() / tr_.rolling(14).sum()
            if vip.iloc[-1] > vim.iloc[-1] and vip.iloc[-2] <= vim.iloc[-2] and float(_score._rsi(d.c).iloc[-1]) <= 70:
                vortex.append((s, float(x.c)))
        except Exception:
            pass
        try:
            sc_, why_ = _score.daily_score(d)
            if sc_ >= 75:
                scores.append((sc_, s, float(x.c), why_))
        except Exception:
            pass
        sma200 = prev.c.iloc[-200:].mean()
        ema50 = prev.c.ewm(span=50).mean().iloc[-1]
        volx = x.v / max(prev.v.iloc[-20:].mean(), 1)
        pos = (x.c - x.l) / max(x.h - x.l, 1e-9)
        sig = {}
        if x.c > prev.c.iloc[-20:].max() and x.c > sma200 and ema50 > sma200 and volx >= 1.7 and pos >= 0.6:
            buys.append((volx, s, x.c))
            lvls[s] = prev.c.iloc[-20:].max()
            sig["swing breakout"] = 1
        p1 = d.iloc[-2]
        if x.l > p1.h and x.c > prev.h.iloc[-50:].max() and volx >= 1.5 and pos >= 0.75:
            sig["gap-up breakout"] = 3
        rsi_now = float(_score._rsi(d.c).iloc[-1])
        # retest confirm: a swing-style breakout in the previous 10 sessions, today back at that level, close above, green, RSI > 60
        try:
            for j in range(len(d) - 11, len(d) - 1):
                pj = d.iloc[:j]
                lvl_j = pj.c.iloc[-20:].max(); xj = d.iloc[j]
                if xj.c > lvl_j and xj.v >= 1.7 * pj.v.iloc[-20:].mean():
                    if lvl_j * 0.98 <= x.l <= lvl_j * 1.005 and x.c > lvl_j and x.c > x.o and rsi_now > 60:
                        sig["retest confirm"] = 2; lvls.setdefault(s, lvl_j)
                    break
        except Exception:
            pass
        if any(v[0] == s for v in vortex):
            sig["vortex cross"] = 0           # points only if OI confirms (below)
        if any(v[1] == s for v in scores):
            sig["pavan score 75+"] = 1
        if sig:
            # 26 Dec confirmation modifiers (2026 test on signal days): ATR expanding +1 (54/41), lagging Nifty
            # (first turn) +1 (71/26), MFI > 80 -2 (37/56), Bollinger-squeeze breakout -2 (29/63)
            try:
                pc2 = d.c.shift(1)
                tr2 = pd.concat([d.h - d.l, (d.h - pc2).abs(), (d.l - pc2).abs()], axis=1).max(axis=1)
                atr = tr2.ewm(alpha=1 / 14).mean()
                if atr.iloc[-1] / atr.rolling(50).mean().iloc[-1] > 1.2:
                    sig["ATR badh raha"] = 1
                if n is not None and len(n) > 25:
                    nn = n.set_index(n.t.dt.date).c
                    nr = float(nn.iloc[-1] / nn.iloc[-21])
                    rs = float(d.c.iloc[-2] / d.c.iloc[-22]) / nr      # up to yesterday: was it lagging before today?
                    if rs < 0.97:
                        sig["pehla turn (Nifty se peeche tha)"] = 1
                tp = (d.h + d.l + d.c) / 3; mf = tp * d.v
                pmf = mf.where(tp > tp.shift(1), 0).rolling(14).sum(); nmf = mf.where(tp < tp.shift(1), 0).rolling(14).sum()
                mfi = float(100 - 100 / (1 + pmf.iloc[-1] / max(nmf.iloc[-1], 1e-9)))
                if mfi > 80:
                    sig["⚠️ MFI 80+ (overbought)"] = -2
                ma20 = d.c.rolling(20).mean(); sd20 = d.c.rolling(20).std(); bbw = 4 * sd20 / ma20
                if bbw.rolling(120).rank(pct=True).iloc[-1] < 0.2:
                    sig["⚠️ Bollinger squeeze"] = -2
            except Exception:
                pass
            cand[s] = (sig, float(x.c), volx)
        if nifty_dn:
            try:
                pe_c = _pe_signals(d, n)
                if pe_c:
                    pe_cand[s] = (pe_c, float(x.c))
            except Exception:
                pass
        if x.c < prev.c.iloc[-20:].min() and x.c < sma200 and ema50 < sma200 and volx >= 1.7 and pos <= 0.4:
            warns.append((volx, s, x.c, prev.c.iloc[-20:].min()))
    # ---- update open swing picks
    from common import MUTE_STOCK
    # muted stock calls get no exit lines either; trades opened up to 30 Dec were sent, so theirs still come
    loud = {(t["sym"], t.get("side", "CE")) for t in book["open"]
            if not MUTE_STOCK or t.get("source") in ("leader 4h", "leader daily", "akela gira")
            or (t.get("source") == "railway" and t["date"] <= "2027-01-01") or t["date"] <= "2026-12-30"}
    upd, keep = [], []
    n_closed = len(book["closed"])
    for t in book["open"]:
        if t["sym"] not in px:
            keep.append(t); continue
        if t["date"] == str(today):                     # added today (e.g. intraday sector pick): start tomorrow
            keep.append(t); continue
        h, l, c = px[t["sym"]]
        t["days"] = t.get("days", 0) + 1
        if t.get("side") == "PE":                       # put trade: stock must fall
            if l <= t["target"]:
                upd.append(f"🎯 {t['sym']} PE — TARGET {fmt(t['target'])} hit (stock {(t['target']/t['entry']-1)*100:+.0f}%), entry {fmt(t['entry'])} ({t['date']})")
                book["closed"].append(dict(t, result="target")); continue
            if h >= t["stop"]:
                r = "breakeven pe bahar (0%)" if t.get("be") else f"STOP {fmt(t['stop'])} hit (stock {(t['stop']/t['entry']-1)*100:+.0f}%)"
                upd.append(f"🛑 {t['sym']} PE — {r}, entry {fmt(t['entry'])} ({t['date']})")
                book["closed"].append(dict(t, result="be" if t.get("be") else "stop")); continue
            if not t.get("be") and l <= t["entry"] * 0.95:
                t["be"], t["stop"] = True, t["entry"]
                upd.append(f"✅ {t['sym']} PE — −5% aa gaya, SL ab entry {fmt(t['entry'])} pe")
            if t["days"] >= t.get("max_days", 20) or str(today) >= (t.get("last") or "9999"):
                upd.append(f"⏳ {t['sym']} PE — {t['days']} din pure, bahar niklo ({fmt(c)})")
                book["closed"].append(dict(t, result="time")); continue
            keep.append(t); continue
        if h >= t["target"]:
            upd.append(f"🎯 {t['sym']} — TARGET {fmt(t['target'])} hit ({(t['target']/t['entry']-1)*100:+.0f}%), entry {fmt(t['entry'])} ({t['date']})")
            book["closed"].append(dict(t, result="target")); continue
        if l <= t["stop"]:
            r = "breakeven pe bahar (0%)" if t.get("be") else f"STOP {fmt(t['stop'])} hit ({(t['stop']/t['entry']-1)*100:+.0f}%)"
            upd.append(f"🛑 {t['sym']} — {r}, entry {fmt(t['entry'])} ({t['date']})")
            book["closed"].append(dict(t, result="be" if t.get("be") else "stop")); continue
        if not t.get("be") and not t.get("nobe") and h >= t["entry"] * 1.05:
            t["be"], t["stop"] = True, t["entry"]
            upd.append(f"🔒 {t['sym']} — +5% chhua: ab SL = entry {fmt(t['entry'])} (no-loss trade)")
        if t["days"] >= t.get("max_days", 60) or str(today) >= (t.get("last") or "9999"):
            upd.append(f"⏰ {t['sym']} — {t['days']} din poore, {fmt(c)} pe bahar ({(c/t['entry']-1)*100:+.1f}%)")
            book["closed"].append(dict(t, result="time")); continue
        keep.append(t)
    import opt_pick
    for t in book["closed"][n_closed:]:                 # option premium at the exit, next to the share result
        x_ = opt_pick.close(dhan, t)
        nm = f" {t['sym']}{' PE' if t.get('side') == 'PE' else ''} — "
        for i, u in enumerate(upd):
            if x_ and nm in u and u[0] in "🎯🛑⏳⏰" and "\n" not in u:
                upd[i] = u + x_
                break
    book["open"] = keep
    lines = [f"📊 SWING SCAN (3:10 PM) — {len(univ)} F&O stocks · 1 se 60 din ke liye", ntxt]
    # 🏆 TOP PICKS — every signal scored together (points = how well it tested on 2026 F&O data):
    #   gap-up breakout 3 (55% / 36%) · Vortex cross + put writing + PCR 0.8+ 3 (58% / 37%)
    #   put writing >10% + PCR 0.8+ 2 (51% / 43%) · retest confirm 2 · swing breakout 1 · Pavan score 75+ 1
    #   modifiers: ATR expanding +1 · first turn after lagging Nifty +1 · MFI > 80 -2 · Bollinger squeeze -2
    #   · Nifty falling (below 20-EMA and below 20 days ago) -2 (26 Dec, 3-month backtest)
    oi = {}
    if dhan is not None and getattr(dhan, "ok", False) and cand:
        import mypos
        order = sorted(cand, key=lambda k: -sum(cand[k][0].values()))[:30]
        for s_ in order:
            try:
                _, ch = mypos.chain(dhan, s_, None, skip_near_days=6)
                if ch is None or not len(ch):
                    continue
                c_ = cand[s_][1]
                near = ch[(ch.index > c_ * 0.95) & (ch.index < c_ * 1.05)]
                pe_chg = (near.pe.sum() / near.pe0.sum() - 1) * 100 if near.pe0.sum() > 0 else 0
                oi[s_] = (pe_chg, ch.pe.sum() / max(ch.ce.sum(), 1))
            except Exception:
                continue
    picks, cut = [], []
    for s_, (sig, c_, vx_) in cand.items():
        sig = dict(sig)
        if s_ in oi and oi[s_][0] > 10 and oi[s_][1] > 0.8:
            sig["put writing + PCR 0.8+"] = 2
            if "vortex cross" in sig:
                sig["vortex cross"] = 1        # vortex+OI combo = 1 + 2 = 3 points
        if nifty_dn:
            sig["⚠️ Nifty ka rukh neeche"] = -2
        pts = sum(sig.values())
        if pts >= 3:
            picks.append((pts, s_, c_, sig))
        elif nifty_dn and pts + 2 >= 3:
            cut.append((pts + 2, s_, c_))     # would have been a pick: still logged for testing
    picks.sort(key=lambda r: -r[0])
    lines.append("\n🏆 TOP PICKS (saare signal milake, 3+ points):" if picks else "\n🏆 TOP PICKS: aaj koi stock 3+ points pe nahi — intezaar bhi ek trade hai.")
    for pts, s_, c_, sig in picks[:6]:
        lvl = lvls.get(s_)
        sl = lvl * 0.98 if lvl and "retest confirm" in sig else c_ * 0.95
        o = oi.get(s_)
        lines.append(f"• {s_}{'' if s_ in UNIVERSE else ' (mid-cap)'} — {fmt(c_)} · {pts} points\n"
                     f"  {' + '.join(k for k, v in sig.items() if v > 0)}"
                     + (f" · {', '.join(k for k, v in sig.items() if v < 0)}" if any(v < 0 for v in sig.values()) else "")
                     + (f" · put OI {o[0]:+.0f}%, PCR {o[1]:.2f}" if o else "")
                     + f"\n  SL {fmt(sl)} · Target +5% {fmt(c_ * 1.05)} / +10% {fmt(c_ * 1.10)}")
        if not any(t["sym"] == s_ and t.get("side") != "PE" for t in book["open"]):
            book["open"].append({"sym": s_, "date": str(today), "entry": round(c_, 2), "stop": round(sl, 2),
                                 "target": round(c_ * 1.10, 2), "level": round(float(lvl), 2) if lvl else round(c_, 2),
                                 "source": "top picks", "points": pts})
    if cut:
        cut.sort(key=lambda r: -r[0])
        lines.append("\n🔻 Nifty neeche hone se TOP PICKS se bahar (sirf test ke liye, entry nahi): "
                     + ", ".join(f"{s_} {fmt(c_)} ({p_} pts)" for p_, s_, c_ in cut[:6]))
        for p_, s_, c_ in cut[:6]:
            if not any(t["sym"] == s_ and t.get("side") != "PE" for t in book["open"]):
                book["open"].append({"sym": s_, "date": str(today), "entry": round(c_, 2), "stop": round(c_ * 0.95, 2),
                                     "target": round(c_ * 1.10, 2), "level": round(c_, 2),
                                     "source": "top picks (nifty neeche)", "points": p_ - 2})
    if not mkt_on and picks:
        lines.append("  ⚠️ Market filter OFF (Nifty kamzor) — quantity aadhi rakho.")
    # 🔻 PE TOP PICKS — only when Nifty is falling. 2026 F&O test (Nifty-down days, -5% before +5% in 20 days):
    #   random short 54/42 · 3+ points 64/32 (top 6 a day 61/35) · 4+ points 69/27
    #   slow SELL signal (MACD below zero / EMA 9-20 down / Aroon down) 2 · was stronger than Nifty +1
    #   call writing >10% + PCR < 0.7 +1 · Bollinger squeeze +1 · ATR expanding -2 · already -3% today -2 · was weaker than Nifty -1
    #   (Donchian / Keltner / gap-down breakdowns tested WORSE than random on falling days: 42-47% — not used)
    pe_picks = []
    if nifty_dn:
        pe_oi = {}
        if dhan is not None and getattr(dhan, "ok", False) and pe_cand:
            import mypos
            for s_ in sorted(pe_cand, key=lambda k: -sum(pe_cand[k][0].values()))[:20]:
                try:
                    _, ch = mypos.chain(dhan, s_, None, skip_near_days=6)
                    if ch is None or not len(ch):
                        continue
                    c_ = pe_cand[s_][1]
                    near = ch[(ch.index > c_ * 0.95) & (ch.index < c_ * 1.05)]
                    ce_chg = (near.ce.sum() / near.ce0.sum() - 1) * 100 if near.ce0.sum() > 0 else 0
                    pe_oi[s_] = (ce_chg, ch.pe.sum() / max(ch.ce.sum(), 1))
                except Exception:
                    continue
        pe_picks = []
        for s_, (sig, c_) in pe_cand.items():
            sig = dict(sig)
            o = pe_oi.get(s_)
            if o and o[0] > 10 and o[1] < 0.7:
                sig["call writing + PCR 0.7 se kam"] = 1
            p_ = sum(sig.values())
            if p_ >= 3:
                pe_picks.append((p_, s_, c_, sig))
        pe_picks.sort(key=lambda r: -r[0])
        lines.append("\n🔻 PE TOP PICKS (Nifty neeche, 3+ points):" if pe_picks else "\n🔻 PE TOP PICKS: aaj koi stock 3+ points pe nahi.")
        for p_, s_, c_, sig in pe_picks[:6]:
            o = pe_oi.get(s_)
            lines.append(f"• {s_} — {fmt(c_)} · {p_} points\n"
                         f"  {' + '.join(k for k, v in sig.items() if v > 0)}"
                         + (f" · {', '.join(k for k, v in sig.items() if v < 0)}" if any(v < 0 for v in sig.values()) else "")
                         + (f" · call OI {o[0]:+.0f}%, PCR {o[1]:.2f}" if o else "")
                         + f"\n  SL {fmt(c_ * 1.05)} (stock +5%) · Target −5% {fmt(c_ * 0.95)} / −10% {fmt(c_ * 0.90)}")
            if not any(t["sym"] == s_ and t.get("side") == "PE" for t in book["open"]):
                book["open"].append({"sym": s_, "side": "PE", "date": str(today), "entry": round(c_, 2),
                                     "stop": round(c_ * 1.05, 2), "target": round(c_ * 0.90, 2), "level": round(c_, 2),
                                     "source": "pe top picks", "points": p_})
        if pe_picks:
            lines.append("  Backtest: 3+ points 10 mein ~6 baar −5% pehle aaya. Put ka time decay tez hai — next month expiry lo.")
    if warns:
        lines.append("\n⚠️ Breakdown warning (naya BUY mat lo, short signal NAHI):")
        for vx, s, c, lo in sorted(warns, reverse=True)[:5]:
            lines.append(f"• {s} — {fmt(c)} · 20-din low {fmt(lo)} toda · volume {vx:.1f}x")
    if upd:
        lines.append("\n📌 Purane swing trades:")
        lines += upd
    if book["open"]:
        lines.append("\nKhule swing trades: " + ", ".join(f"{t['sym']}{' PE' if t.get('side') == 'PE' else ''} ({fmt(t['entry'])}{', SL=entry' if t.get('be') else ''})"
                                                       for t in book["open"]))
    lines.append("\nBacktest: 10 mein ~4 target, ~6 stop — phir bhi plus (jeet haar se dugni). Stop-loss zaroori.\nYe financial advice nahi hai.")
    save("swing.json", book)
    from common import SIMPLE, call_card
    if not SIMPLE:
        msgs.append("\n".join(lines))
        return
    # SIMPLE: only the trades to take (CALL LO / PUT LO) + exits of open swing trades
    for pts, s_, c_, sig in picks[:6]:
        lvl = lvls.get(s_)
        sl = lvl * 0.98 if lvl and "retest confirm" in sig else c_ * 0.95
        msgs.append(call_card("CE", f"{s_} (swing, next month expiry)", c_, sl, c_ * 1.05, c_ * 1.10,
                              "Kal tak entry · 5% pe SL entry pe le aao", f"{s_} share"))
    for p_, s_, c_, sig in (pe_picks[:6] if nifty_dn else []):
        msgs.append(call_card("PE", f"{s_} (swing, next month expiry)", c_, c_ * 1.05, c_ * 0.95, c_ * 0.90,
                              "Kal tak entry · −5% pe SL entry pe le aao", f"{s_} share"))
    upd = [u for u in upd if (u.split()[1], "PE" if u.split()[2:3] == ["PE"] else "CE") in loud]
    if upd:
        msgs.append("📌 SWING TRADES UPDATE\n" + "\n".join(upd))


def _pe_signals(d, n):
    """PE TOP PICKS points for one stock (daily candles, today last). Needs a fresh slow SELL signal today."""
    c, h, l = d.c, d.h, d.l
    cr = lambda a, b: bool(a.iloc[-1] < b.iloc[-1] and a.iloc[-2] >= b.iloc[-2])
    m = c.ewm(span=12).mean() - c.ewm(span=26).mean()
    au = h.rolling(26).apply(lambda z: np.argmax(z), raw=True)
    ad = l.rolling(26).apply(lambda z: np.argmin(z), raw=True)
    slow = [k for k, ok in (("MACD zero ke neeche", cr(m, m * 0)),
                            ("EMA 9/20 neeche", cr(c.ewm(span=9).mean(), c.ewm(span=20).mean())),
                            ("Aroon down cross", cr(au, ad))) if ok]
    if not slow:
        return {}
    sig = {" / ".join(slow): 2}
    pc = c.shift(1)
    tr = pd.concat([h - l, (h - pc).abs(), (l - pc).abs()], axis=1).max(axis=1)
    atr = tr.ewm(alpha=1 / 14).mean()
    if atr.iloc[-1] / atr.iloc[-21] > 1.2:
        sig["⚠️ ATR tez badh raha"] = -2
    if c.iloc[-1] / c.iloc[-2] - 1 < -0.03:
        sig["⚠️ aaj hi 3%+ gir chuka (late)"] = -2
    if n is not None and len(n) > 25:
        nn = n.set_index(n.t.dt.date).c
        rs = float(c.iloc[-2] / c.iloc[-22]) / float(nn.iloc[-2] / nn.iloc[-22])
        if rs > 1.03:
            sig["pehla turn neeche (Nifty se aage tha)"] = 1
        elif rs < 0.97:
            sig["⚠️ pehle se kamzor"] = -1
    ma, sd = c.rolling(20).mean(), c.rolling(20).std()
    if (4 * sd / ma).rolling(120).rank(pct=True).iloc[-1] < 0.2:
        sig["Bollinger squeeze"] = 1
    return sig


def _rsi(c, n=14):
    d = c.diff(); u = d.clip(lower=0).ewm(alpha=1 / n).mean(); v = (-d.clip(upper=0)).ewm(alpha=1 / n).mean()
    return 100 - 100 / (1 + u / v)


def retest_check(now, data, msgs, split_days, today):
    """RETEST ALERT, two steps (backtest 10y, 632 retests of the swing breakouts):
    1) 📍 touch: price comes back to the breakout level (within 10 trading days) -> heads-up only.
    2) ⭐ 3:12-3:20 PM confirm (same day): close above level + green candle + RSI(14) > 60 -> entry.
       That combination reached +3% in ~73% of cases (75% with MACD rising) vs 21% when the close was below the level."""
    if not (dtime(9, 30) <= now.time() <= dtime(15, 27)):
        return
    book = load("swing.json", {"open": [], "closed": []})
    changed = False
    confirm_time = dtime(15, 15) <= now.time() <= dtime(15, 27)
    for t in book["open"]:
        if t.get("side") == "PE" or t.get("source") in ("sector pick", "positional", "positional 4h", "swing 5%", "leader", "leader 4h", "weak 1h", "leader daily"):
            continue
        lvl = t.get("level")
        if not lvl or t["date"] == str(today):
            continue
        if (today - __import__("datetime").date.fromisoformat(t["date"])).days > t.get("window", 14):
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
            # 25 Dec (Pavan): no heads-up message; only the "abhi lo" alert near the close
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
                from common import SIMPLE, call_card
                if SIMPLE:
                    msgs.append(call_card("CE", f"{t['sym']} (retest, 2-3 din, next month expiry)", C, lvl * 0.98, C * 1.03,
                                          None, "3 din mein na chale to bahar", f"{t['sym']} share"))
                    continue
                msgs.append(f"⭐ RETEST ALERT — ABHI LO: {t['sym']}\n"
                            f"Level {fmt(lvl)} ke upar green candle ✅ · RSI {rsi:.0f} ✅ · MACD {'badh raha ✅' if mh_up else 'flat'}\n"
                            f"Entry ~{fmt(C)} · SL {fmt(lvl * 0.98)} (level −2%) · Target {fmt(C * 1.03)} (+3%)\n"
                            f"Backtest: aise setup me ~{75 if mh_up else 73}% baar +3% aaya. 2-3 din me na chale to bahar.\nYe financial advice nahi hai.")
    if changed:
        save("swing.json", book)
