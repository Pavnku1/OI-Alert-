"""MCX mini commodities (Gold Mini, Silver Mini, Crude Mini): same OI wall-break method, data from Dhan.
Run: python commodity.py   (needs DHAN_CLIENT_ID / DHAN_ACCESS_TOKEN; sends one Telegram status message)

Per commodity:
  walls   = strikes with live OI >= 40% of the biggest CE (or PE) OI on the near option expiry
  BREAKOUT  (CE): a call wall between yesterday's close and LTP, price > VWAP, upper half of day range, up >= 0.3%
  BREAKDOWN (PE): mirror with put walls
  TAIYAAR : price within 0.4% of the next wall
  AIR POCKET: strong move and no wall at all in that direction
"""
import os
from datetime import datetime, timedelta, date

import pandas as pd
import requests

from common import IST, CACHE, WALL_FRAC, Dhan, fmt, telegram

COMMS = {"GOLDM": "Gold Mini", "SILVERM": "Silver Mini", "CRUDEOILM": "Crude Mini"}
MOVE = 0.3          # commodity must be up/down >= 0.3% from yesterday (no Nifty to compare with)
NEAR = 0.4          # TAIYAAR distance %
AIR = 1.2           # AIR POCKET: >= 1.2% move with no wall ahead


def scrip_master():
    if os.environ.get("FYERS_APP_ID"):
        return None                       # FYERS: contracts() reads the FYERS MCX master itself
    path = os.path.join(CACHE, f"scrip_{datetime.now(IST):%Y%m%d}.csv")
    if not os.path.exists(path):
        open(path, "wb").write(requests.get("https://images.dhan.co/api-data/api-scrip-master.csv", timeout=90).content)
    m = pd.read_csv(path, low_memory=False)
    return m[m.SEM_EXM_EXCH_ID == "MCX"]


def contracts(m, sym):
    """(option_expiry, future_id, future_symbol): options run on the first future expiring after them."""
    if m is None:
        import fyers_api
        return fyers_api.mcx_contract(sym)
    today = datetime.now(IST).date().isoformat()
    r = m[m.SEM_TRADING_SYMBOL.str.split("-").str[0] == sym]
    f = r[(r.SEM_INSTRUMENT_NAME == "FUTCOM") & (r.SEM_EXPIRY_DATE.str[:10] >= today)].sort_values("SEM_EXPIRY_DATE")
    o = r[(r.SEM_INSTRUMENT_NAME == "OPTFUT") & (r.SEM_EXPIRY_DATE.str[:10] >= today)]
    oexp = sorted(o.SEM_EXPIRY_DATE.str[:10].unique())[0]
    fut = f[f.SEM_EXPIRY_DATE.str[:10] >= oexp].iloc[0]
    return oexp, int(fut.SEM_SMST_SECURITY_ID), fut.SEM_TRADING_SYMBOL


def chain(d, fid, oexp):
    j = d._post("/optionchain", {"UnderlyingScrip": fid, "UnderlyingSeg": "MCX_COMM", "Expiry": oexp})
    rows = []
    for k, v in (j.get("oc") or {}).items():
        ce, pe = v.get("ce") or {}, v.get("pe") or {}
        rows.append({"k": float(k), "ce": int(ce.get("oi") or 0), "ce0": int(ce.get("previous_oi") or 0),
                     "pe": int(pe.get("oi") or 0), "pe0": int(pe.get("previous_oi") or 0)})
    return float(j.get("last_price") or 0), pd.DataFrame(rows).sort_values("k")


def candles(d, fid):
    if getattr(d, "fyers", False):
        import fyers_api
        return d.history(fyers_api.REG[int(fid)], 5, 6)
    now = datetime.now(IST)
    # /charts/intraday is not wrapped in "data": call directly
    r = requests.post(d.BASE + "/charts/intraday", timeout=30,
                      headers={"access-token": d.tok, "client-id": d.cid, "Content-Type": "application/json"},
                      json={"securityId": str(fid), "exchangeSegment": "MCX_COMM", "instrument": "FUTCOM",
                            "interval": "5", "oi": False,
                            "fromDate": (now - timedelta(days=6)).strftime("%Y-%m-%d 09:00:00"),
                            "toDate": now.strftime("%Y-%m-%d 23:59:00")})
    if r.status_code != 200:
        raise RuntimeError(d._clean(f"candles HTTP {r.status_code} {r.text[:120]}"))
    j = r.json()
    df = pd.DataFrame({"t": pd.to_datetime(j["timestamp"], unit="s", utc=True).tz_convert(IST).tz_localize(None),
                       "o": j["open"], "h": j["high"], "l": j["low"], "c": j["close"], "v": j["volume"]})
    return df


TIGHT = 1.0        # next wall < 1% away -> no entry
LATE = 3.0         # already moved >= 3% and sitting near the day's extreme -> don't chase


def verdict(C, stop, n, chg, pos, ce):
    risk = abs(C - stop) / C * 100
    room = abs(n - C) / C * 100 if n else None
    if room is not None and room < TIGHT:
        return f"\n⛔ ENTRY nahi: agli wall sirf {room:.1f}% door. Uske tootne ka wait karo."
    if room is not None and risk > room:
        return f"\n⛔ ENTRY nahi: stop {risk:.1f}% door, target {room:.1f}%. Risk-reward ulta."
    if abs(chg) >= LATE and (pos >= 0.85 if ce else pos <= 0.15):
        return f"\n⚠️ Late: aaj pehle hi {chg:+.1f}% chal chuka, din ke {'high' if ce else 'low'} ke paas. Chase mat karo, retest ka wait."
    return f"\n✅ Valid · {'RUNNER' if room is None or room >= 2 else 'SCALP'}"


def analyse(d, m, sym):
    oexp, fid, fsym = contracts(m, sym)
    ltp_chain, ch = chain(d, fid, oexp)
    cd = candles(d, fid)
    today = datetime.now(IST).date()
    td, pv = cd[cd.t.dt.date == today], cd[cd.t.dt.date < today]
    if td.empty or pv.empty:
        return f"{COMMS[sym]}: aaj ka data nahi"
    C = float(td.c.iloc[-1])
    pdc = float(pv.c.iloc[-1])
    vwap = float((td.c * td.v).sum() / max(1, td.v.sum()))
    hi, lo = float(td.h.max()), float(td.l.min())
    pos = (C - lo) / (hi - lo) if hi > lo else 0.5
    chg = (C / pdc - 1) * 100
    cw = ch[ch.ce >= WALL_FRAC * ch.ce.max()].k.tolist()
    pw = ch[ch.pe >= WALL_FRAC * ch.pe.max()].k.tolist()
    ch["dce"], ch["dpe"] = ch.ce - ch.ce0, ch.pe - ch.pe0
    up = [k for k in cw if k > C]
    dn = [k for k in pw if k < C]
    lines = [f"{'🥇' if 'GOLD' in sym else '🥈' if 'SILVER' in sym else '🛢️'} {COMMS[sym]} ({fsym}, options {oexp[5:]})",
             f"LTP {fmt(C)} ({chg:+.2f}%) · VWAP {fmt(vwap)} · din {fmt(lo)}–{fmt(hi)}",
             f"Call walls upar: {', '.join(fmt(k) for k in up[:3]) or 'koi nahi'} · Put walls neeche: {', '.join(fmt(k) for k in dn[-3:][::-1]) or 'koi nahi'}"]
    near = ch[(ch.k > C * 0.97) & (ch.k < C * 1.03)]
    if len(near):
      wc, wp = near.loc[near.dce.idxmax()], near.loc[near.dpe.idxmax()]
      uc = near.loc[near.dce.idxmin()]
      up_ = near.loc[near.dpe.idxmin()]
      lines.append(f"Aaj sabse zyada call writing {fmt(wc.k)} ({int(wc.dce):+,}) · put writing {fmt(wp.k)} ({int(wp.dpe):+,})"
                   + (f" · call unwinding {fmt(uc.k)} ({int(uc.dce):+,})" if uc.dce < 0 else " · call unwinding nahi")
                   + (f" · put unwinding {fmt(up_.k)} ({int(up_.dpe):+,})" if up_.dpe < 0 else ""))
    sig = "Signal: abhi koi setup nahi"
    broke_ce = [k for k in cw if pdc * 0.995 < k < C]
    broke_pe = [k for k in pw if C < k < pdc * 1.005]
    if broke_ce and C > vwap and pos >= 0.55 and chg >= MOVE:
        k = max(broke_ce)
        n = up[0] if up else None
        room = (n / C - 1) * 100 if n else None
        stop = min(vwap, k)
        sig = (f"🔼 BREAKOUT CE: {fmt(k)} call wall tooti · agli wall " + (f"{fmt(n)} ({room:.1f}%)" if n else "nahi → RUNNER")
               + f" · stop 5-min close < {fmt(stop)}" + verdict(C, stop, n, chg, pos, True))
    elif broke_pe and C < vwap and pos <= 0.45 and chg <= -MOVE:
        k = min(broke_pe)
        n = dn[-1] if dn else None
        room = (1 - n / C) * 100 if n else None
        stop = max(vwap, k)
        sig = (f"🔻 BREAKDOWN PE: {fmt(k)} put wall tooti · agli wall " + (f"{fmt(n)} ({room:.1f}%)" if n else "nahi → RUNNER")
               + f" · stop 5-min close > {fmt(stop)}" + verdict(C, stop, n, chg, pos, False))
    elif not up and chg >= AIR and C > vwap:
        sig = "🚀 AIR POCKET CE: upar koi call wall nahi"
    elif not dn and chg <= -AIR and C < vwap:
        sig = "🕳️ AIR POCKET PE: neeche koi put wall nahi"
    elif up and (up[0] / C - 1) * 100 <= NEAR:
        sig = f"👀 TAIYAAR CE: {fmt(up[0])} call wall {(up[0] / C - 1) * 100:.2f}% door"
    elif dn and (1 - dn[-1] / C) * 100 <= NEAR:
        sig = f"👀 TAIYAAR PE: {fmt(dn[-1])} put wall {(1 - dn[-1] / C) * 100:.2f}% neeche"
    lines.append(sig)
    return "\n".join(lines)


def main():
    d = Dhan()
    if not d.ok:
        telegram("Commodity test: Dhan secrets nahi mile.")
        return
    m = scrip_master()
    out = []
    for sym in COMMS:
        try:
            out.append(analyse(d, m, sym))
        except Exception as e:
            out.append(f"{COMMS[sym]}: ❌ {type(e).__name__}: {d._clean(str(e))[:150]}")
    msg = f"MCX OI test · {datetime.now(IST):%d-%b %H:%M}\n\n" + "\n\n".join(out) + "\n\n(Test run · Not financial advice)"
    print(msg)
    telegram(msg)


if __name__ == "__main__":
    main()
