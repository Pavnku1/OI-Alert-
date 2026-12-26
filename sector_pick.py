"""SECTOR PICK (2-3 din): when a NIFTY CE call is confirmed, find the sector index that is leading Nifty today
and give its strongest stocks (above VWAP, top 3 by today's move vs Nifty).

60-day test (29 Sep - 24 Dec 2026, 29 Nifty CE signals): those stocks hit +3% before -3% within 3 days 70%
of the time (-3% first 17%), avg 3-day close +2.96% (all F&O stocks: 40% / 31%, +0.61%).
PE side was tested too and did NOT work (stocks barely fall with Nifty) - CE only.
Stock -> sector map (state/sector_map.json) = the sector index each stock's 5-min moves track most closely."""
import json
import os
from datetime import datetime

import pandas as pd

from common import STATE, _yahoo, fmt, load, save

SEC = {"Pvt Bank": "NIFTY_PVT_BANK", "PSU Bank": "^CNXPSUBANK", "Finance/NBFC": "NIFTY_FIN_SERVICE", "IT": "^CNXIT",
       "Auto": "^CNXAUTO", "Pharma/Health": "NIFTY_HEALTHCARE", "FMCG": "^CNXFMCG", "Metal": "^CNXMETAL",
       "Realty": "^CNXREALTY", "Energy/Power": "^CNXENERGY", "Oil&Gas": "NIFTY_OIL_AND_GAS",
       "Cons. Durable": "NIFTY_CONSR_DURBL", "Chemicals": "NIFTY_CHEMICALS", "Capital Mkt": "NIFTY_CAPITAL_MKT",
       "Defence": "NIFTY_IND_DEFENCE", "Media": "^CNXMEDIA"}


def _chg(df, today, t):
    """% change from yesterday's close to the bar at/just before t; also today's bars up to t."""
    pv = df[df.t.dt.date < today]
    td = df[(df.t.dt.date == today) & (df.t <= t)]
    if pv.empty or td.empty:
        return None, td
    return (float(td.c.iloc[-1]) / float(pv.c.iloc[-1]) - 1) * 100, td


def run(now, data, today, signal_time):
    """Returns the text block to add to the NIFTY CE card ('' if nothing) and logs picks to the swing book."""
    try:
        mp = json.load(open(os.path.join(STATE, "sector_map.json")))
    except Exception:
        return ""
    t = pd.Timestamp(signal_time)
    nf = data.get("^NSEI")
    n_chg, _ = _chg(nf, today, t) if nf is not None else (None, None)
    if n_chg is None:
        return ""
    lead = []
    for name, y in SEC.items():
        df = _yahoo(y, "5d", "5m")
        if df is None:
            continue
        c, _ = _chg(df, today, t)
        if c is not None:
            lead.append((c - n_chg, name))
    if not lead:
        return ""
    lead.sort(reverse=True)
    rel, sector = lead[0]
    if rel <= 0:
        return ""
    cands = []
    for s, sec in mp.items():
        if sec != sector:
            continue
        df = data.get(s)
        if df is None:
            df = _yahoo(s, "5d", "5m")
        if df is None:
            continue
        c, td = _chg(df, today, t)
        if c is None or td.v.sum() <= 0:
            continue
        vwap = float(((td.h + td.l + td.c) / 3 * td.v).sum() / td.v.sum())
        px = float(td.c.iloc[-1])
        if px > vwap:
            cands.append((c - n_chg, s, px))
    cands.sort(reverse=True)
    picks = cands[:3]
    if not picks:
        return ""
    book = load("swing.json", {"open": [], "closed": []})
    for r, s, px in picks:
        if not any(x["sym"] == s and x.get("side") != "PE" for x in book["open"]):
            book["open"].append({"sym": s, "date": str(today), "entry": round(px, 2), "stop": round(px * 0.97, 2),
                                 "target": round(px * 1.03, 2), "level": round(px, 2), "source": "sector pick",
                                 "max_days": 3, "sector": sector})
    save("swing.json", book)
    lines = [f"\n🏭 SECTOR PICK (2-3 din): aaj Nifty ko {sector} chala raha hai (Nifty se {rel:+.1f}%)"]
    for r, s, px in picks:
        lines.append(f"• {s} {fmt(px)} (Nifty se {r:+.1f}%, VWAP ke upar) · SL {fmt(px * 0.97)} · Target {fmt(px * 1.03)}")
    lines.append("  Test: 10 mein ~7 baar 3 din mein +3% pehle aaya (60 din, 29 signal). 3 din baad bahar.")
    return "\n".join(lines)
