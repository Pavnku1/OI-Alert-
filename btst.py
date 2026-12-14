"""BTST / STBT candidates — ONE message at ~3:15 PM.
Rules come from the 2026 study (234 F&O stocks, ~48,600 stock-days, gap = next open vs today's close):
  BTST-1  close in top 10% of day range AND day +1.5% or more      -> 58% opened up, avg +0.23%
  BTST-2  fell 3%+ today (or made a 20-day low) but closed in upper part of range -> 56-64% up, avg +0.3-0.6%,
          11-15% chance of a 2%+ gap up
  STBT    up 3%+ today but faded and closed in lower half of range  -> 64% opened down, avg -0.37%
  NOT used: breakdown closing at day low (opens UP 57% of the time -> do not carry puts on breakdowns).
Overnight gaps are mostly decided by the global cue (80% of 2%+ gap-ups came on Nifty gap-up days)."""
from datetime import time as dtime
from common import fmt, _yahoo

MAX_EACH = 3


def run(now, data, W, st, msgs, split_days, today, nchg):
    b = st.setdefault("btst", {})
    if b.get("sent") or not (dtime(15, 14) <= now.time() <= dtime(15, 25)):
        return
    hi_cl, recover, fade = [], [], []
    for s in W:
        if s not in data:
            continue
        td, pv = split_days(data[s], today)
        if len(td) < 30 or pv.empty:
            continue
        pdc, C = pv.c.iloc[-1], td.c.iloc[-1]
        hi, lo = td.h.max(), td.l.min()
        if hi <= lo:
            continue
        chg = (C / pdc - 1) * 100
        pos = (C - lo) / (hi - lo)
        if pos >= 0.9 and chg >= 1.5:
            hi_cl.append((chg - nchg, s, C, chg, pos, "Day ke high pe band"))
        elif chg <= -3 and pos > 0.5:
            recover.append((pos - chg / 10, s, C, chg, pos, f"{chg:.1f}% gira, par niche se recover karke band"))
        elif chg >= 3 and pos < 0.5:
            fade.append((chg * (1 - pos), s, C, chg, pos, f"{chg:+.1f}% chadha, par upar se fisal ke band"))
        elif chg < 0 and pos > 0.6:
            recover.append((None, s, C, chg, pos, None))       # check 20-day low below
    # 20-day low touched today but closed in upper part (only fetch daily data for these few)
    out = []
    for r in recover:
        if r[0] is not None:
            out.append(r)
            continue
        _, s, C, chg, pos, _ = r
        d = _yahoo(s, "2mo", "1d")
        if d is None or len(d) < 22:
            continue
        prev = d[d.t.dt.date < today].tail(20)
        if len(prev) >= 15 and data[s][data[s].t.dt.date == today].l.min() < prev.l.min():
            out.append((pos + 1, s, C, chg, pos, "20 din ka low banaya, phir recover karke band"))
    recover = out

    def line(r, side):
        _, s, C, chg, pos, why = r
        w = W.get(s, {})
        walls = w.get("ce_walls" if side == "CE" else "pe_walls", [])
        nxt = [x for x in walls if (x > C if side == "CE" else x < C)]
        n = (nxt[0] if side == "CE" else nxt[-1]) if nxt else None
        return (f"• {s} — {fmt(C)} ({chg:+.1f}%)\n  {why}\n"
                f"  Next {side} wall: {fmt(n) if n else 'Nahi'}")

    parts = []
    if hi_cl or recover:
        parts.append("🌙 BTST (CE / long carry)")
        parts += [line(r, "CE") for r in sorted(recover, key=lambda x: -x[0])[:MAX_EACH]]
        parts += [line(r, "CE") for r in sorted(hi_cl, key=lambda x: -x[0])[:MAX_EACH]]
    if fade:
        parts.append("🌙 STBT (PE / short carry)")
        parts += [line(r, "PE") for r in sorted(fade, key=lambda x: -x[0])[:MAX_EACH]]
    b["sent"] = True
    if not parts:
        msgs.append("🌙 BTST/STBT — aaj koi setup nahi. Overnight kuch carry mat karo.")
        return
    msgs.append("\n".join(parts) + "\n\n"
                "Rules: chhoti quantity · kal 9:15–9:30 mein bahar · 3:20 pe GIFT Nifty 0.3%+ ulta ho to skip\n"
                "Breakdown wale put overnight mat rakho.\nYe financial advice nahi hai.")
