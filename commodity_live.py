"""LIVE MCX alerts (Gold Mini, Silver Mini, Crude Mini) — same OI wall-break method as commodity.py.
Sends the simple card only for VALID setups (breakout/breakdown with room, or air pocket), once per wall per day,
then manages it: Target hit / SL hit, and EXIT ALL at 11:15 PM. State: state/mcx_<date>.json"""
from datetime import datetime, time as dtime
import pandas as pd
from common import IST, WALL_FRAC, Dhan, fmt, telegram, load, save
import commodity as C_

START, LAST_ENTRY, EXIT_ALL = dtime(9, 15), dtime(22, 45), dtime(23, 15)


def card(side, name, breached, entry, target, nxt, sl):
    from common import call_card
    return call_card(side, f"{name} (MCX)", entry, sl, target, nxt, "11:15 PM tak bahar", f"{name} future")


def _old_card(side, name, breached, entry, target, nxt, sl):
    ce = side == "CE"
    return (f"{'🟢' if ce else '🔴'} BUY {side} — {name} (MCX)\n"
            f"Breached OI: {breached}\n"
            f"Entry: {'above' if ce else 'below'} {fmt(entry)}\n"
            f"Target: {fmt(target)}\n"
            f"Next OI wall: {fmt(nxt) if nxt else 'Nahi (runner, trail karo)'}\n"
            f"SL: {fmt(sl)}")


def scan(d, m, sym, st, msgs, now):
    name = C_.COMMS[sym]
    oexp, fid, fsym = C_.contracts(m, sym)
    _, ch = C_.chain(d, fid, oexp)
    cd = C_.candles(d, fid)
    today = now.date()
    cd = cd[cd.t + __import__("pandas").Timedelta(minutes=5) <= now.replace(second=0, microsecond=0)]   # closed bars
    td, pv = cd[cd.t.dt.date == today], cd[cd.t.dt.date < today]
    if len(td) < 2 or pv.empty or ch.empty:
        return
    C, bar = float(td.c.iloc[-1]), td.iloc[-1]
    pdc = float(pv.c.iloc[-1])
    vwap = float((td.c * td.v).sum() / max(1, td.v.sum()))
    hi, lo = float(td.h.max()), float(td.l.min())
    pos = (C - lo) / (hi - lo) if hi > lo else 0.5
    chg = (C / pdc - 1) * 100
    cw = sorted(ch[ch.ce >= WALL_FRAC * ch.ce.max()].k.tolist())
    pw = sorted(ch[ch.pe >= WALL_FRAC * ch.pe.max()].k.tolist())
    oi = dict(zip(ch.k, zip(ch.ce, ch.pe)))

    # ---- manage open trades
    for tr in st["trades"]:
        if tr["sym"] != sym or tr.get("closed"):
            continue
        ce = tr["side"] == "CE"
        after = td[td.t > datetime.fromisoformat(tr["time"])]
        trig = after[after.h >= tr["entry"]] if ce else after[after.l <= tr["entry"]]
        if trig.empty:
            continue
        after = after[after.t >= trig.t.iloc[0]]
        best = after.h.max() if ce else after.l.min()
        if not tr.get("t1_hit") and ((ce and best >= tr["t1"]) or (not ce and best <= tr["t1"])):
            tr["t1_hit"] = True
            msgs.append(f"✅ EXIT {name} {tr['side']} — Target hit @ {fmt(tr['t1'])}\nAadha book karo. Baaki ka SL ab {fmt(tr['entry'])}")
        stop = tr["entry"] if tr.get("t1_hit") else tr["stop"]
        if (ce and C < stop) or (not ce and C > stop):
            tr["closed"] = "stop"
            msgs.append(f"🛑 EXIT {name} {tr['side']} — SL hit @ {fmt(C)}" + (" (profit lock)" if tr.get("t1_hit") else ""))

    if now.time() > LAST_ENTRY:
        return
    if any(t["sym"] == sym and not t.get("closed") for t in st["trades"]):
        return
    sent = st["sent"]
    sig = None
    broke_ce = [k for k in cw if pdc * 0.995 < k < C]
    broke_pe = [k for k in pw if C < k < pdc * 1.005]
    up, dn = [k for k in cw if k > C], [k for k in pw if k < C]
    if broke_ce and C > vwap and pos >= 0.55 and chg >= C_.MOVE:
        k = max(broke_ce); n = up[0] if up else None; stop = min(vwap, k)
        sig = ("CE", k, n, stop, f"{fmt(k)} CE ({oi[k][0]:,})")
    elif broke_pe and C < vwap and pos <= 0.45 and chg <= -C_.MOVE:
        k = min(broke_pe); n = dn[-1] if dn else None; stop = max(vwap, k)
        sig = ("PE", k, n, stop, f"{fmt(k)} PE ({oi[k][1]:,})")
    elif not up and chg >= C_.AIR and C > vwap:
        sig = ("CE", None, None, vwap, "Koi call wall nahi (air pocket)")
    elif not dn and chg <= -C_.AIR and C < vwap:
        sig = ("PE", None, None, vwap, "Koi put wall nahi (air pocket)")
    if not sig:
        return
    side, k, n, stop, breached = sig
    key = f"{sym}|{side}|{k}"
    if key in sent:
        return
    if C_.verdict(C, stop, n, chg, pos, side == "CE").startswith("\n⛔"):
        return                                            # tight room / bad risk-reward -> no alert (no 3% "late" rule for MCX)
    ce = side == "CE"
    entry = float(bar.h) * 1.0005 if ce else float(bar.l) * 0.9995
    risk = abs(entry - stop)
    t1 = (entry + (n - entry) / 2) if (ce and n) else (entry - (entry - n) / 2) if n else (entry + 1.5 * risk if ce else entry - 1.5 * risk)
    sent.append(key)
    st["trades"].append({"sym": sym, "side": side, "wall": k, "time": str(bar.t), "entry": round(entry, 2),
                         "stop": round(stop, 2), "t1": round(t1, 2)})
    msgs.append(card(side, name, breached, entry, t1, n, stop))


def main():
    now = datetime.now(IST).replace(tzinfo=None)
    if now.weekday() >= 5 or not (START <= now.time() <= dtime(23, 30)):
        print("MCX closed"); return
    d = Dhan()
    if not d.ok:
        print("no Dhan secrets"); return
    sfile = f"mcx_{now.date()}.json"
    st = load(sfile, {"sent": [], "trades": [], "exit_all": False})
    msgs = []
    m = C_.scrip_master()
    for sym in C_.COMMS:
        try:
            scan(d, m, sym, st, msgs, now)
        except Exception as e:
            print(sym, "error:", d._clean(repr(e))[:200])
    # 🎯 hourly PAVAN SCORE for MCX (5 PM - 11 PM)
    if dtime(17, 0) <= now.time() <= dtime(23, 0) and st.get("score_hr") != now.hour:
        st["score_hr"] = now.hour
        try:
            import score
            lines = [f"🎯 PAVAN SCORE — MCX ({now:%H:%M})"]
            for sym in C_.COMMS:
                oexp, fid, _ = C_.contracts(m, sym)
                _, ch = C_.chain(d, fid, oexp)
                cd = C_.candles(d, fid)
                cd = cd[cd.t + pd.Timedelta(minutes=5) <= now.replace(second=0, microsecond=0)]
                td, pv = cd[cd.t.dt.date == now.date()], cd[cd.t.dt.date < now.date()]
                if len(td) < 6 or pv.empty:
                    continue
                p = score.price_parts(td.reset_index(drop=True), pv)
                chi = ch.set_index("k") if ch is not None and len(ch) else None
                ce, _, _ = score.side_score(p, "CE", chi, 1.0)
                pe, _, _ = score.side_score(p, "PE", chi, 1.0)
                lines.append(f"{C_.COMMS[sym]} {fmt(p['C'])}: CE {ce} {score.label(ce)} · PE {pe} {score.label(pe)}")
            from common import SIMPLE as _S
            if len(lines) > 1 and not _S:
                msgs.append("\n".join(lines) + "\nYe financial advice nahi hai.")
        except Exception as e:
            print("mcx score error:", d._clean(repr(e))[:150])
    if now.time() >= EXIT_ALL and not st["exit_all"]:
        st["exit_all"] = True
        op = [f"{C_.COMMS[t['sym']]} {t['side']}" for t in st["trades"] if not t.get("closed")]
        if op:
            msgs.append("⏰ EXIT ALL MCX — 11:15 PM, saare commodity trade band karo\n" + ", ".join(op))
    save(sfile, st)
    for x in msgs:
        telegram(x)
    print(f"MCX: {len(msgs)} msgs")


if __name__ == "__main__":
    main()
