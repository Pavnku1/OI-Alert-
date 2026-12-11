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

from common import (IST, BREAK_VOL, NEAR_PCT, OI_JUMP, REL_STRENGTH, RUNNER_ROOM, SCALP_ROOM, MAX_ENTRY, MAX_NEAR, NEAR_VOL, DAY_VOL, AIR_MOVE,
                    Dhan, bhavcopy, candles, fmt, load, now_ist, save, telegram, walls_from_bhav)

NIFTY = "^NSEI"


def classify(room):
    if room is None or room >= RUNNER_ROOM:
        return "RUNNER"
    return "SCALP" if room >= SCALP_ROOM else "TIGHT"   # TIGHT entries are not sent


def split_days(df, today):
    td = df[df.t.dt.date == today].reset_index(drop=True)
    pv = df[df.t.dt.date < today]
    return td, pv


def main(now=None, data=None, bhav=None, send=telegram, state_suffix=""):
    now = now or now_ist().replace(tzinfo=None)
    today = now.date()
    if now.weekday() >= 5 or not (dtime(9, 20) <= now.time() <= dtime(15, 25)):
        print("outside market hours")
        return []
    bday, bh = bhav if bhav is not None else bhavcopy(today)
    W = walls_from_bhav(bh, today)
    syms = sorted(W)
    data = data or candles(syms + [NIFTY])
    if NIFTY not in data or not (data[NIFTY].t.dt.date == today).any():
        print("no data for today (holiday?)")
        return []
    cutoff = now.replace(second=0, microsecond=0)
    for s in list(data):                       # keep only CLOSED 5-min candles
        d = data[s]
        data[s] = d[d.t + __import__("pandas").Timedelta(minutes=5) <= cutoff]

    nt, npv = split_days(data[NIFTY], today)
    nchg = (nt.c.iloc[-1] / npv.c.iloc[-1] - 1) * 100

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
        hi, lo, last = after.h.max(), after.l.min(), after.c.iloc[-1]
        best = hi if ce else lo
        if not tr.get("t1_hit") and ((ce and best >= tr["t1"]) or (not ce and best <= tr["t1"])):
            tr["t1_hit"] = True
            msgs.append(f"✅ T1 {tr['sym']} {tr['side']} @ {fmt(tr['t1'])}\n"
                        f"Aadha book karo. Baaki ka stop entry ({fmt(tr['entry'])}) pe."
                        + (" RUNNER: trail karo, pichli 15-min candle ke "
                           + ("low" if ce else "high") + " ke paar close pe bahar." if tr["kind"] == "RUNNER" else ""))
        if tr.get("t2") and ((ce and best >= tr["t2"]) or (not ce and best <= tr["t2"])):
            walls = W[tr["sym"]]["ce_walls" if ce else "pe_walls"] if tr["sym"] in W else []
            nxt = [x for x in walls if (x > tr["t2"] * 1.004 if ce else x < tr["t2"] * 0.996)]
            n = (nxt[0] if ce else nxt[-1]) if nxt else None
            msgs.append(f"🎯 {tr['sym']} {tr['side']} agli wall {fmt(tr['t2'])} pahunch gaya. Zyada hissa book karo; "
                        + (f"wall tooti to runner {fmt(n)} tak" if n else "aage koi wall nahi, runner trail karo")
                        + f". Stop ab {fmt(tr['t1'])}.")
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
            msgs.append(f"🛑 EXIT {tr['sym']} {tr['side']}: 5-min close {fmt(last)} "
                        f"{'neeche' if ce else 'upar'} stop {fmt(stop)}. Bahar nikal jao.")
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
                        msgs.append(f"⚠️ OI SHIFT {tr['sym']}: {fmt(k)} {'CE' if ce else 'PE'} pe naya OI "
                                    f"{(oi / base - 1) * 100:+.0f}% (writers deewar bana rahe). Profit book karo.")

    # ------------------------------------------------ new signals
    entries_allowed = now.time() <= dtime(14, 30)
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
            if pdc * 0.995 < k < C and C > vwap and rel >= REL_STRENGTH and pos >= 0.55 and vol_x >= DAY_VOL:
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
                ent.append((score, key, trade, f"🔼 ENTRY CE · {s} · {kind}\n"
                            f"{fmt(k)} CE wall tooti (OI {oi/1e5:.1f}L, kal {oic/1e5:+.1f}L) · LTP {fmt(C)} ({chg:+.1f}%, Nifty se {rel:+.1f}%)\n"
                            f"Volume {vol_x:.1f}x · VWAP {fmt(vwap)}\n"
                            f"Entry > {fmt(entry)} · Stop {fmt(stop)} · T1 {fmt(t1)} · "
                            + (f"T2 {fmt(t2)} (agli wall {fmt(n)}, {room:.1f}%)" if n else "agli wall nahi: runner, trail karo")
                            + (f"\nLot {w['lot']}" if w["lot"] else "")))
                break
        # ENTRY: PE
        for k in sorted(pe_w):
            key = f"E|{s}|PE|{k}"
            if key in sent or not entries_allowed or now.time() < dtime(9, 25):
                continue
            if C < k < pdc * 1.005 and C < vwap and rel <= -REL_STRENGTH and pos <= 0.45 and vol_x >= DAY_VOL:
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
                ent.append((score, key, trade, f"🔻 ENTRY PE · {s} · {kind}\n"
                            f"{fmt(k)} PE wall tooti (OI {oi/1e5:.1f}L, kal {oic/1e5:+.1f}L) · LTP {fmt(C)} ({chg:+.1f}%, Nifty se {rel:+.1f}%)\n"
                            f"Volume {vol_x:.1f}x · VWAP {fmt(vwap)}\n"
                            f"Entry < {fmt(entry)} · Stop {fmt(stop)} · T1 {fmt(t1)} · "
                            + (f"T2 {fmt(t2)} (agli wall {fmt(n)}, {room:.1f}%)" if n else "neeche wall nahi: runner, trail karo")
                            + (f"\nLot {w['lot']}" if w["lot"] else "")))
                break
        # AIR POCKET: no wall at all in the direction of a strong move (PI Industries 11 Dec type)
        for side in ("CE", "PE"):
            key = f"A|{s}|{side}"
            if key in sent or not entries_allowed or now.time() < dtime(9, 30):
                continue
            ce_ = side == "CE"
            walls_ahead = [x for x in (ce_w if ce_ else pe_w) if (x > C if ce_ else x < C)]
            strong = (rel >= AIR_MOVE and C > vwap and pos >= 0.7) if ce_ else (rel <= -AIR_MOVE and C < vwap and pos <= 0.3)
            if walls_ahead or not strong or vol_x < DAY_VOL:
                continue
            last3 = td.iloc[-3:]
            stop = round(max(vwap, last3.h.max()) if not ce_ else min(vwap, last3.l.min()), 2)
            entry = bar.h * 1.001 if ce_ else bar.l * 0.999
            risk = abs(entry - stop)
            t1 = entry + 1.5 * risk if ce_ else entry - 1.5 * risk
            trade = {"sym": s, "side": side, "wall": None, "kind": "RUNNER", "time": str(bar.t), "entry": round(entry, 2),
                     "stop": stop, "t1": round(t1, 2), "t2": None, "room": None}
            ent.append((vol_x * abs(rel) * 3, key, trade,
                        f"{'🚀' if ce_ else '🕳️'} AIR POCKET {side} · {s} · RUNNER\n"
                        f"{'Upar koi call wall nahi' if ce_ else 'Neeche koi put wall nahi'} · LTP {fmt(C)} ({chg:+.1f}%, Nifty se {rel:+.1f}%) · "
                        f"volume {vol_x:.1f}x · VWAP {fmt(vwap)}\n"
                        f"Entry {'>' if ce_ else '<'} {fmt(entry)} · Stop {fmt(stop)} · T1 {fmt(t1)} (aadha) · baaki trail, "
                        f"15-min candle {'low' if ce_ else 'high'} ke paar close pe bahar"
                        + (f"\nLot {w['lot']}" if w["lot"] else "")))
        # TAIYAAR (near a wall, volume picking up)
        v3 = td.v.iloc[-3:].mean() / avg5
        if entries_allowed and v3 >= NEAR_VOL:
            up = [x for x in ce_w if x > C]
            if up and C > vwap and rel > 0:
                k = up[0]
                d = (k / C - 1) * 100
                nxt = [x for x in ce_w if x > k * 1.002]
                room_after = (nxt[0] / k - 1) * 100 if nxt else None
                key = f"N|{s}|CE|{k}"
                if d <= NEAR_PCT and (room_after is None or room_after >= 3) and key not in sent:
                    near.append((v3 * (room_after or 10), key, f"👀 TAIYAAR CE · {s} {fmt(C)} · {fmt(k)} CE wall {d:.1f}% door · volume {v3:.1f}x\n"
                                f"Dhan alert: {fmt(k * 1.002)} · tootne ke baad agli wall "
                                + (f"{fmt(nxt[0])} ({room_after:.1f}%)" if nxt else "nahi")))
            dn = [x for x in pe_w if x < C]
            if dn and C < vwap and rel < 0:
                k = dn[-1]
                d = (1 - k / C) * 100
                nxt = [x for x in pe_w if x < k * 0.998]
                room_after = (1 - nxt[-1] / k) * 100 if nxt else None
                key = f"N|{s}|PE|{k}"
                if d <= NEAR_PCT and (room_after is None or room_after >= 3) and key not in sent:
                    near.append((v3 * (room_after or 10), key, f"👀 TAIYAAR PE · {s} {fmt(C)} · {fmt(k)} PE wall {d:.1f}% neeche · volume {v3:.1f}x\n"
                                f"Dhan alert: {fmt(k * 0.998)} · tootne ke baad agli wall "
                                + (f"{fmt(nxt[-1])} ({room_after:.1f}%)" if nxt else "nahi")))

    open_now = {(t["sym"], t["side"]) for t in st["trades"] if not t.get("closed")}
    ent = [e for e in ent if (e[2]["sym"], e[2]["side"]) not in open_now]
    for score, key, trade, m in sorted(ent, key=lambda x: -x[0])[:MAX_ENTRY]:
        sent.add(key)
        st["trades"].append(trade)
        msgs.append(m)
    for score, key, m in sorted(near, key=lambda x: -x[0])[:MAX_NEAR]:
        sent.add(key)
        msgs.append(m)

    if now.time() >= dtime(15, 10) and not st["reminder"]:
        st["reminder"] = True
        open_tr = [t for t in st["trades"] if not t.get("closed")]
        msgs.append("⏰ 3:10 - saare intraday trade band karo." +
                    (" Khule: " + ", ".join(f"{t['sym']} {t['side']}" for t in open_tr) if open_tr else ""))

    st["sent"] = sorted(sent)
    save(sfile, st)
    if msgs:
        head = f"Nifty {fmt(nt.c.iloc[-1])} ({nchg:+.2f}%) · {now:%H:%M} · OI: bhavcopy {bday:%d-%b}" + (" + Dhan live" if dhan.ok else "")
        send(head + "\n\n" + "\n\n".join(msgs) + "\n\n(Not financial advice)")
    return msgs


if __name__ == "__main__":
    main()
