"""Intraday OI wall-break alert bot. Run every 5 minutes during market hours (GitHub Actions).

Alerts (Telegram):
  TAIYAAR  - price is within 0.6% of a big OI wall with rising volume (set your Dhan alert)
  ENTRY    - a 5-min candle CLOSED beyond a big call wall (CE) / put wall (PE) for the first time today,
             above/below VWAP, beating/lagging Nifty, with volume. Tagged RUNNER / SCALP / TIGHT by room to next wall.
  T1 / TARGET / EXIT - management of earlier alerts (T1 = book half, runner trails; exit when the break fails)
  OI SHIFT - (needs Dhan secrets) fresh writing at the strike just beyond price after entry -> book profit
  3:10     - square-off reminder
"""
import sys
from datetime import time as dtime, datetime

from common import (MAX_VOL, MKT_FILTER, MAX_CHG, PAST_MIN, PAST_MAX, IST, BREAK_VOL, NEAR_PCT, OI_JUMP, REL_STRENGTH, RUNNER_ROOM, SCALP_ROOM, MAX_ENTRY, MAX_NEAR, NEAR_VOL, DAY_VOL, AIR_MOVE,
                    Dhan, bhavcopy, candles, fmt, load, now_ist, save, telegram, walls_from_bhav)

NIFTY = "^NSEI"
INDEX_YAHOO = ["^NSEI", "^NSEBANK", "^BSESN", "NIFTY_FIN_SERVICE", "NIFTY_MID_SELECT"]


INDEX_TESTS = False      # TREND DIN + NAYA PAISA off since 2 Jan 2027 (Pavan): about 0% on unseen Jan-Sep 2026

def classify(room):
    if room is None or room >= RUNNER_ROOM:
        return "RUNNER"
    return "SCALP" if room >= SCALP_ROOM else "TIGHT"   # TIGHT entries are not sent


def card(side, s, breached, entry, target, nxt, sl):
    """The simple ENTRY message Pavan asked for."""
    ce = side == "CE"
    return (f"{'🟢' if ce else '🔴'} BUY {side} — {s}\n"
            f"Breached OI: {breached}\n"
            f"Entry: {'above' if ce else 'below'} {fmt(entry)}\n"
            f"Target: {fmt(target)}\n"
            f"Next OI wall: {fmt(nxt) if nxt else 'Nahi (runner, trail karo)'}\n"
            f"SL: {fmt(sl)}")


def confirm_pending(st, data, today, msgs, max_bars=6):
    """Send the BUY call only when a closed 5-min candle closes beyond the entry level.
    Pending expires after `max_bars` candles, or if price hits the SL / reaches half-way to target first."""
    keep = []
    for p in st.get("pending", []):
        tr = p["trade"]
        df = data.get(tr["sym"])
        if df is None:
            keep.append(p); continue
        td = df[df.t.dt.date == today]
        after = td[td.t > datetime.fromisoformat(tr["time"])]
        if after.empty:
            keep.append(p); continue
        ce = tr["side"] == "CE"
        lvl = tr["entry"]
        for i, (_, b) in enumerate(after.iterrows()):
            hit_sl = (b.l <= tr["stop"]) if ce else (b.h >= tr["stop"])
            too_far = (b.c >= lvl + (tr["t1"] - lvl) * 0.5) if ce else (b.c <= lvl - (lvl - tr["t1"]) * 0.5)
            if hit_sl or too_far or b.t.time() > dtime(14, 50):
                break                                            # fake breakout or already ran -> drop silently
            if (b.c > lvl) if ce else (b.c < lvl):
                if i < len(after) - 2:                           # confirmation is stale (missed scan) -> drop
                    break
                t = dict(tr, entry=round(float(b.c), 2), time=str(b.t), level=lvl, confirmed=True)
                st["trades"].append(t)
                from common import call_card
                msgs.append(call_card(tr["side"], f"{tr['sym']} ATM {tr['side']} (intraday)", float(b.c), tr["stop"],
                                      tr["t1"], tr.get("t2"), "3:10 tak bahar", f"{tr['sym']} share"))
                break
        else:
            if len(after) < max_bars:
                keep.append(p)                                   # still waiting for a close beyond the level
    st["pending"] = keep


def split_days(df, today):
    td = df[df.t.dt.date == today].reset_index(drop=True)
    pv = df[df.t.dt.date < today]
    return td, pv


def live_sensex(data, today):
    """Yahoo's SENSEX runs 15 minutes late (found 1 Jan 2027): today's candles come from FYERS when logged in."""
    try:
        import pandas as pd
        from fyers_api import Fyers
        f = Fyers()
        if not f.ok:
            print("SENSEX: no FYERS login, Yahoo price is 15 min late")
            return
        x = f.history("BSE:SENSEX-INDEX", 5, 0).drop_duplicates("t", keep="last").sort_values("t")
        x = x[(x.t.dt.date == today) & (x.t.dt.time >= dtime(9, 15)) & (x.t.dt.time < dtime(15, 30))]
        if x.empty:
            return
        old = data.get("^BSESN")
        if old is None:
            return
        old = old[old.t.dt.date < today]
        data["^BSESN"] = pd.concat([old, x[[c for c in old.columns if c in x.columns]]], ignore_index=True)
        print(f"SENSEX live {x.t.iloc[-1]:%H:%M} {x.c.iloc[-1]:.0f}")
    except Exception as e:
        print("live_sensex:", type(e).__name__, str(e)[:80])


def main(now=None, data=None, bhav=None, send=telegram, state_suffix=""):
    now = now or now_ist().replace(tzinfo=None)
    today = now.date()
    if now.weekday() >= 5 or not (dtime(9, 20) <= now.time() <= dtime(15, 28)):
        print("outside market hours")
        return []
    bday, bh = bhav if bhav is not None else bhavcopy(today)
    W = walls_from_bhav(bh, today)
    syms = sorted(W)
    live = data is None
    data = data or candles(syms + INDEX_YAHOO)
    if live:
        live_sensex(data, today)
    if NIFTY not in data or not (data[NIFTY].t.dt.date == today).any():
        print("no data for today (holiday?)")
        return []
    cutoff = now.replace(second=0, microsecond=0)
    for s in list(data):                       # keep only CLOSED 5-min candles
        d = data[s]
        data[s] = d[d.t + __import__("pandas").Timedelta(minutes=5) <= cutoff]

    nt, npv = split_days(data[NIFTY], today)
    nchg = (nt.c.iloc[-1] / npv.c.iloc[-1] - 1) * 100
    n_avg = nt.c.mean()                                   # index has no volume -> day's average price as VWAP
    # Market-direction filter (CE only when Nifty up & above VWAP, PE mirror) — switched OFF on Pavan's call (14 Dec)
    mkt_up = (nchg > 0 and nt.c.iloc[-1] > n_avg) if MKT_FILTER else True
    mkt_dn = (nchg < 0 and nt.c.iloc[-1] < n_avg) if MKT_FILTER else True

    sfile = f"day_{today}{state_suffix}.json"
    st = load(sfile, {"sent": [], "trades": [], "reminder": False})
    sent = set(st["sent"])
    msgs = []

    # ------------------------------------------------ manage earlier ENTRY alerts
    dhan = Dhan()
    for tr in st["trades"]:
        if tr.get("closed") or tr["sym"] not in data:
            continue
        td, _ = split_days(data[tr["sym"]], today)
        after = td[td.t > datetime.fromisoformat(tr["time"])]
        if after.empty:
            continue
        ce = tr["side"] == "CE"
        nm = f"{tr['sym']}{' (15M)' if tr.get('tg') else ''} {tr['side']}"      # "(15M)" exits pass common.keep(); others stay muted
        # only manage the trade once price actually crossed the entry level
        trig = after[after.h >= tr["entry"]] if ce else after[after.l <= tr["entry"]]
        if trig.empty:
            continue
        after = after[after.t >= trig.t.iloc[0]]
        hi, lo, last = after.h.max(), after.l.min(), after.c.iloc[-1]
        best = hi if ce else lo
        if not tr.get("t1_hit") and ((ce and best >= tr["t1"]) or (not ce and best <= tr["t1"])):
            tr["t1_hit"] = True
            msgs.append(f"✅ EXIT {nm} — Target hit @ {fmt(tr['t1'])}\n"
                        f"Aadha book karo. Baaki ka SL ab {fmt(tr['entry'])}")
        if tr.get("t2") and ((ce and best >= tr["t2"]) or (not ce and best <= tr["t2"])):
            walls = W[tr["sym"]]["ce_walls" if ce else "pe_walls"] if tr["sym"] in W else []
            nxt = [x for x in walls if (x > tr["t2"] * 1.004 if ce else x < tr["t2"] * 0.996)]
            n = (nxt[0] if ce else nxt[-1]) if nxt else None
            msgs.append(f"✅ EXIT {nm} — Next OI wall hit @ {fmt(tr['t2'])}\n"
                        + (f"Zyada book karo. Baaki: Target {fmt(n)} · SL {fmt(tr['t1'])}" if n
                           else f"Zyada book karo. Aage wall nahi, baaki trail · SL {fmt(tr['t1'])}"))
            tr["stop"] = tr["entry"] = tr["t1"]
            tr["t1_hit"], tr["kind"] = True, "RUNNER"
            tr["t1"], tr["t2"] = tr["t2"], (n * (0.997 if ce else 1.003) if n else None)
        # failure: candle close back beyond the wall / stop
        stop = tr["entry"] if tr.get("t1_hit") else tr["stop"]
        if tr.get("t1_hit") and tr["kind"] == "RUNNER" and len(after) >= 3:
            trail = after.l.iloc[-4:-1].min() if ce else after.h.iloc[-4:-1].max()
            stop = max(stop, trail) if ce else min(stop, trail)
        if (ce and last < stop) or (not ce and last > stop):
            tr["closed"] = "stop"
            msgs.append(f"🛑 EXIT {nm} — SL hit @ {fmt(last)}"
                        + (" (profit lock)" if tr.get("t1_hit") else ""))
            continue
        # live OI shift (needs Dhan)
        if dhan.ok and not tr.get("oi_warned"):
            ch = dhan.chain(tr["sym"], W[tr["sym"]]["expiry"]) if tr["sym"] in W else None
            if ch:
                ks = sorted(k for k in ch if (k > last if ce else k < last))
                if ks:
                    k = ks[0] if ce else ks[-1]
                    oi = ch[k][0] if ce else ch[k][1]
                    base = tr.setdefault("oi_base", {}).get(str(k))
                    if base is None:
                        tr["oi_base"][str(k)] = oi
                    elif base > 0 and oi >= base * (1 + OI_JUMP):
                        tr["oi_warned"] = True
                        msgs.append(f"⚠️ EXIT {nm} — Nayi OI wall ban rahi @ {fmt(last)}\n"
                                    f"{fmt(k)} {'CE' if ce else 'PE'} OI {(oi / base - 1) * 100:+.0f}%. Profit book karo")

    # ------------------------------------------------ new signals
    # 29 Dec: old stock OI-break entries switched off (lost money in backtest) -> stock_v2 (15-min MACD+Supertrend+OI)
    entries_allowed = False
    ent, near = [], []
    for s in syms:
        if s not in data:
            continue
        td, pv = split_days(data[s], today)
        if len(td) < 3 or pv.empty:
            continue
        avg5 = pv.v.mean() or 1
        pdc = pv.c.iloc[-1]
        C, bar = td.c.iloc[-1], td.iloc[-1]
        vwap = (td.c * td.v).sum() / max(1, td.v.sum())
        chg = (C / pdc - 1) * 100
        rel = chg - nchg
        earlier = td.c.iloc[:-1]
        vol_x = td.v.sum() / (avg5 * len(td))          # today's volume vs normal, same time of day
        hi_d, lo_d = td.h.max(), td.l.min()
        pos = (C - lo_d) / (hi_d - lo_d) if hi_d > lo_d else 0.5
        w = W[s]
        ce_w, pe_w = w["ce_walls"], w["pe_walls"]

        def oi_info(side, k):
            t = w["ce"] if side == "CE" else w["pe"]
            r = t[t.StrkPric == k]
            return (int(r.OpnIntrst.iloc[0]), int(r.ChngInOpnIntrst.iloc[0])) if len(r) else (0, 0)

        # ENTRY: CE
        for k in sorted(ce_w, reverse=True):
            key = f"E|{s}|CE|{k}"
            if key in sent or not entries_allowed or now.time() < dtime(9, 25):
                continue
            past = (C / k - 1) * 100
            if (pdc * 0.995 < k < C and C > vwap and rel >= REL_STRENGTH and pos >= 0.55 and DAY_VOL <= vol_x <= MAX_VOL
                    and mkt_up and chg < MAX_CHG and PAST_MIN <= past <= PAST_MAX):
                nxt = [x for x in ce_w if x > C * 1.002]
                n = nxt[0] if nxt else None
                room = (n / C - 1) * 100 if n else None
                kind = classify(room)
                if kind == "TIGHT":
                    continue
                entry = bar.h * 1.001
                stop = round(k * 0.99, 2) if kind == "RUNNER" else round(min(k * 0.993, vwap), 2)
                risk = entry - stop
                t1 = entry + (n - entry) / 2 if n else entry + 1.5 * risk
                t2 = n * 0.997 if n else None
                oi, oic = oi_info("CE", k)
                score = vol_x * abs(rel) * (2 if kind == "RUNNER" else 1)
                trade = ({"sym": s, "side": "CE", "wall": k, "kind": kind, "time": str(bar.t), "entry": round(entry, 2),
                                     "stop": stop, "t1": round(t1, 2), "t2": round(t2, 2) if t2 else None, "room": room})
                ent.append((score, key, trade, card("CE", s, f"{fmt(k)} CE ({oi/1e5:.1f}L)", entry, t1, n, stop)))
                break
        # ENTRY: PE
        for k in sorted(pe_w):
            key = f"E|{s}|PE|{k}"
            if key in sent or not entries_allowed or now.time() < dtime(9, 25):
                continue
            past = (1 - C / k) * 100
            if (C < k < pdc * 1.005 and C < vwap and rel <= -REL_STRENGTH and pos <= 0.45 and DAY_VOL <= vol_x <= MAX_VOL
                    and mkt_dn and chg > -MAX_CHG and PAST_MIN <= past <= PAST_MAX):
                nxt = [x for x in pe_w if x < C * 0.998]
                n = nxt[-1] if nxt else None
                room = (1 - n / C) * 100 if n else None
                kind = classify(room)
                if kind == "TIGHT":
                    continue
                entry = bar.l * 0.999
                stop = round(k * 1.01, 2) if kind == "RUNNER" else round(max(k * 1.007, vwap), 2)
                risk = stop - entry
                t1 = entry - (entry - n) / 2 if n else entry - 1.5 * risk
                t2 = n * 1.003 if n else None
                oi, oic = oi_info("PE", k)
                score = vol_x * abs(rel) * (2 if kind == "RUNNER" else 1)
                trade = ({"sym": s, "side": "PE", "wall": k, "kind": kind, "time": str(bar.t), "entry": round(entry, 2),
                                     "stop": stop, "t1": round(t1, 2), "t2": round(t2, 2) if t2 else None, "room": room})
                ent.append((score, key, trade, card("PE", s, f"{fmt(k)} PE ({oi/1e5:.1f}L)", entry, t1, n, stop)))
                break
        # AIR POCKET: no wall at all in the direction of a strong move (PI Industries 11 Dec type)
        for side in ("CE", "PE"):
            key = f"A|{s}|{side}"
            if key in sent or not entries_allowed or now.time() < dtime(9, 30):
                continue
            ce_ = side == "CE"
            walls_ahead = [x for x in (ce_w if ce_ else pe_w) if (x > C if ce_ else x < C)]
            strong = (rel >= AIR_MOVE and C > vwap and pos >= 0.7) if ce_ else (rel <= -AIR_MOVE and C < vwap and pos <= 0.3)
            if (walls_ahead or not strong or not (DAY_VOL <= vol_x <= MAX_VOL) or abs(chg) >= MAX_CHG
                    or not (mkt_up if ce_ else mkt_dn)):
                continue
            last3 = td.iloc[-3:]
            stop = round(max(vwap, last3.h.max()) if not ce_ else min(vwap, last3.l.min()), 2)
            entry = bar.h * 1.001 if ce_ else bar.l * 0.999
            risk = abs(entry - stop)
            t1 = entry + 1.5 * risk if ce_ else entry - 1.5 * risk
            trade = {"sym": s, "side": side, "wall": None, "kind": "RUNNER", "time": str(bar.t), "entry": round(entry, 2),
                     "stop": stop, "t1": round(t1, 2), "t2": None, "room": None}
            ent.append((vol_x * abs(rel) * 3, key, trade,
                        card(side, s, "Koi wall nahi (air pocket)", entry, t1, None, stop)))
        # TAIYAAR (near a wall, volume picking up)
        v3 = td.v.iloc[-3:].mean() / avg5
        if entries_allowed and v3 >= NEAR_VOL:
            up = [x for x in ce_w if x > C]
            if up and C > vwap and rel > 0 and mkt_up:
                k = up[0]
                d = (k / C - 1) * 100
                nxt = [x for x in ce_w if x > k * 1.002]
                room_after = (nxt[0] / k - 1) * 100 if nxt else None
                key = f"N|{s}|CE|{k}"
                if d <= NEAR_PCT and (room_after is None or room_after >= SCALP_ROOM) and key not in sent:
                    near.append((v3 * (room_after or 10), key, f"👀 WATCH CE — {s}\n"
                                f"OI wall: {fmt(k)} CE ({d:.1f}% door)\n"
                                f"Alert lagao: {fmt(k * 1.002)}\n"
                                f"Next OI wall: {fmt(nxt[0]) if nxt else 'Nahi'}"))
            dn = [x for x in pe_w if x < C]
            if dn and C < vwap and rel < 0 and mkt_dn:
                k = dn[-1]
                d = (1 - k / C) * 100
                nxt = [x for x in pe_w if x < k * 0.998]
                room_after = (1 - nxt[-1] / k) * 100 if nxt else None
                key = f"N|{s}|PE|{k}"
                if d <= NEAR_PCT and (room_after is None or room_after >= SCALP_ROOM) and key not in sent:
                    near.append((v3 * (room_after or 10), key, f"👀 WATCH PE — {s}\n"
                                f"OI wall: {fmt(k)} PE ({d:.1f}% neeche)\n"
                                f"Alert lagao: {fmt(k * 0.998)}\n"
                                f"Next OI wall: {fmt(nxt[-1]) if nxt else 'Nahi'}"))

    confirm_pending(st, data, today, msgs)
    open_now = {(t["sym"], t["side"]) for t in st["trades"] if not t.get("closed")}
    ent = [e for e in ent if (e[2]["sym"], e[2]["side"]) not in open_now]
    seen = set()                                   # one alert per stock+side per scan (AIR and ENTRY can both fire)
    ent = [e for e in sorted(ent, key=lambda x: -x[0]) if not ((e[2]["sym"], e[2]["side"]) in seen or seen.add((e[2]["sym"], e[2]["side"])))]
    # 18 Dec (Pavan): no BUY message at the signal. The signal is parked as PENDING and the BUY call goes out
    # only when a 5-min candle CLOSES beyond the entry level (backtest: same targets, SL 9 -> 5).
    pend = st.setdefault("pending", [])
    busy = {(p["trade"]["sym"], p["trade"]["side"]) for p in pend}
    for score, key, trade, m in sorted(ent, key=lambda x: -x[0])[:MAX_ENTRY]:
        sent.add(key)
        if (trade["sym"], trade["side"]) in busy:
            continue
        pend.append({"trade": trade, "breached": m.split("\n")[1].replace("Breached OI: ", ""),
                     "next": m.split("\n")[4].replace("Next OI wall: ", "")})
    for score, key, m in sorted(near, key=lambda x: -x[0])[:MAX_NEAR]:
        sent.add(key)
        msgs.append(m)

    try:
        import stock_v2
        _navg = float(((nt.h + nt.l + nt.c) / 3).mean())        # today's running average of NIFTY
        stock_v2.run(now, data, W, st, msgs, dhan, today, nchg, (float(nt.c.iloc[-1]) / _navg - 1) * 100)
    except Exception as e:
        print("stock_v2 error:", repr(e)[:200])

    # ------------------------------------------------ Pavan's own Dhan positions: live OI watch (read-only)
    try:
        import mypos
        mypos.run(dhan, st, msgs)
    except Exception as e:
        print("mypos error:", repr(e)[:200])

    # ------------------------------------------------ hero-zero chance on tracked stocks (3-10 days to expiry)
    try:
        import herozero
        herozero.run(now, W, st, msgs, dhan)
        herozero.scorecard(now, st, msgs, dhan)
    except Exception as e:
        print("herozero error:", repr(e)[:200])

    # ------------------------------------------------ NIFTY / SENSEX trend day: 15-min MACD + 1-hour break + OI-wall targets (TEST)
    try:
        import trend_day
        if INDEX_TESTS:
            trend_day.run(now, data, st, msgs, dhan)
    except Exception as e:
        print("trend_day error:", type(e).__name__, str(e)[:80])

    # ------------------------------------------------ BANKNIFTY move between walls, with fresh futures OI (31 Dec, TEST)
    try:
        import bank_oi
        if INDEX_TESTS:
            bank_oi.run(now, data, bh, st, msgs, dhan)
    except Exception as e:
        print("bank_oi error:", type(e).__name__, str(e)[:80])

    # ------------------------------------------------ index (NIFTY / BANKNIFTY / SENSEX)
    try:
        import index_oi
        index_oi.run(now, data, bh, today, st, msgs, dhan)
        try:
            import score, numpy as _np
            def _vol_avg(s, td):
                df = data.get(s); prev = df[df.t.dt.date < today]; tod = td.t.iloc[-1].time()
                days = [g for _, g in prev.groupby(prev.t.dt.date)][-5:]
                avg = _np.mean([g[g.t.dt.time <= tod].v.sum() for g in days]) if days else 0
                return float(td.v.sum() / avg) if avg > 0 else None
            _ndir = 1 if (nchg > 0 and nt.c.iloc[-1] > nt.c.mean()) else -1 if (nchg < 0 and nt.c.iloc[-1] < nt.c.mean()) else 0
            score.run_index(now, data, st, msgs, dhan, split_days, today)
            score.run_stocks(now, data, W, st, msgs, dhan, split_days, today, _ndir, _vol_avg)
        except Exception as e:
            print("score error:", repr(e)[:200])
    except Exception as e:
        print("index error:", repr(e)[:200])

    # ------------------------------------------------ BTST / STBT candidates (one message ~3:15)
    try:
        import btst
        btst.run(now, data, W, st, msgs, split_days, today, nchg)
    except Exception as e:
        print("btst error:", repr(e)[:200])
    try:
        import swing
        swing.retest_check(now, data, msgs, split_days, today)
        swing.run(now, st, msgs, dhan)
        try:
            import leader_tf                 # 31 Dec: LEADER 4H CALL + KAMZOR 1H PUT, replaces LEADER BREAKOUT (leader.py)
            leader_tf.run(now, st, msgs, dhan)
        except Exception as e:
            print("leader_tf error:", repr(e)[:200])
        try:
            import akela                     # 2 Jan 2027: PUT on a share that falls alone (TEST)
            akela.run(now, st, msgs, dhan)
        except Exception as e:
            print("akela error:", repr(e)[:200])
        try:
            import positional
            positional.run(now, st, msgs)
        except Exception as e:
            print("positional error:", repr(e)[:200])
        try:
            import positional4h
            positional4h.run(now, st, msgs)
        except Exception as e:
            print("positional4h error:", repr(e)[:200])
        try:                                 # 30 Dec: big red candle PUT switched off (10-year test: too weak). Set True to re-enable
            if False:
                import positional_red
                positional_red.run(now, st, msgs)
        except Exception as e:
            print("positional_red error:", repr(e)[:200])
        import railway
        railway.run(now, st, msgs)
    except Exception as e:
        print("swing error:", repr(e)[:200])
    try:
        import chartscan
        pass   # 26 Dec: chart+OI breakout list folded into the 3:10 TOP PICKS (gap-up breakout = 3 points)
    except Exception as e:
        print("chartscan error:", repr(e)[:200])

    if now.time() >= dtime(15, 10) and not st["reminder"]:
        st["reminder"] = True
        from common import MUTE_STOCK
        open_tr = [f"{t['sym']} {t['side']}" for t in st["trades"] if not t.get("closed") and (t.get("tg") or not MUTE_STOCK)]
        for t in st["trades"]:
            if t.get("tg") and not t.get("closed"):
                t["closed"] = "3:10"                        # no more exit messages after EXIT ALL
        open_tr += [f"{t['name']} {fmt(t['strike'])} {t['side']}" for t in st.get("index", {}).get("trades", []) if not t.get("closed")]
        if open_tr or not MUTE_STOCK:                       # muted stock calls: remind only about open index trades
            msgs.append("⏰ EXIT ALL — 3:10, saare intraday trade band karo" +
                        ("\n" + ", ".join(open_tr) if open_tr else ""))

    st["sent"] = sorted(sent)
    save(sfile, st)
    from common import keep
    for m in msgs:
        if keep(m):
            send(m)
    return msgs


if __name__ == "__main__":
    main()
