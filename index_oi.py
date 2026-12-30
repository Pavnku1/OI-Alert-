"""Index OI wall-break alerts: NIFTY, BANKNIFTY, FINNIFTY, MIDCPNIFTY, SENSEX. Called from bot.main every 5 minutes.

OI walls: Dhan live option chain (nearest expiry) when DHAN secrets are set; otherwise yesterday's NSE bhavcopy
(NSE indices only - SENSEX needs Dhan). Price: Yahoo 5-min index candles.
VWAP: Dhan index-futures 5-min candles when available, else the day's average price (index has no volume).

CE entry: a call wall between yesterday's close and LTP, 5-min close above it + buffer, price above VWAP,
          and (live) that strike's CE OI not rising since our first look today. Room to next call wall >= MIN_ROOM.
PE entry: mirror. Same simple Telegram card as stocks. One open trade per index.
"""
from datetime import datetime, time as dtime, timedelta, date

import pandas as pd
import requests

from common import IST, WALL_FRAC, Dhan, fmt, load, save

IDX = {
    "NIFTY":     {"yahoo": "^NSEI",    "dhan": 13, "step": 50,  "buf": 10, "min_room": 60,  "sl": 30,  "fut": "NIFTY"},
    "BANKNIFTY": {"yahoo": "^NSEBANK", "dhan": 25, "step": 100, "buf": 25, "min_room": 150, "sl": 80,  "fut": "BANKNIFTY"},
    "SENSEX":    {"yahoo": "^BSESN",   "dhan": 51, "step": 100, "buf": 30, "min_room": 200, "sl": 100, "fut": None},
    # 27 Dec: monthly-expiry indices. Levels scaled from NIFTY by price (FINNIFTY ~28,300, MIDCPNIFTY ~14,200).
    # skip_days: don't use an expiry this close (last-week rollover makes near-series OI walls unreliable).
    "FINNIFTY":   {"yahoo": "NIFTY_FIN_SERVICE", "dhan": 27,  "step": 50, "buf": 12, "min_room": 70, "sl": 35,
                   "fut": "FINNIFTY", "skip_days": 3},
    "MIDCPNIFTY": {"yahoo": "NIFTY_MID_SELECT",  "dhan": 442, "step": 25, "buf": 6,  "min_room": 35, "sl": 18,
                   "fut": "MIDCPNIFTY", "skip_days": 3},
}


def _pick_exp(exps, today, skip_days=0):
    """Nearest expiry, skipping expiry day itself and (if skip_days) any expiry fewer than skip_days days away."""
    exps = sorted(e for e in exps if e[:10] >= str(today))
    lim = str(date.fromisoformat(str(today)[:10]) + timedelta(days=skip_days)) if skip_days else str(today)
    ok = [e for e in exps if e[:10] > lim] if skip_days else [e for e in exps if e[:10] != str(today)]
    return (ok or exps)[0]
REF_DAY = True      # 30 Dec: a wall counts as broken from the DAY's high/low too, not only from yesterday's close
BAND = 0.03          # only strikes within 3% of spot count


def walls_bhav(bh, name, today):
    o = bh[(bh.FinInstrmTp == "IDO") & (bh.TckrSymb == name)]
    if o.empty:
        return None
    exp = _pick_exp(o.XpryDt.unique(), today, IDX[name].get("skip_days", 0))      # no expiry-day (0 DTE) buys
    o = o[o.XpryDt == exp]
    ce = o[o.OptnTp == "CE"].groupby("StrkPric").OpnIntrst.sum()
    pe = o[o.OptnTp == "PE"].groupby("StrkPric").OpnIntrst.sum()
    return {"expiry": exp, "ce": ce, "pe": pe, "live": False}


def walls_dhan(d, cfg):
    try:
        exps = d._post("/optionchain/expirylist", {"UnderlyingScrip": cfg["dhan"], "UnderlyingSeg": "IDX_I"})
        exp = _pick_exp(exps, datetime.now(IST).date().isoformat(), cfg.get("skip_days", 0))
        j = d._post("/optionchain", {"UnderlyingScrip": cfg["dhan"], "UnderlyingSeg": "IDX_I", "Expiry": exp})
        ce, pe = {}, {}
        for k, v in (j.get("oc") or {}).items():
            ce[float(k)] = int((v.get("ce") or {}).get("oi") or 0)
            pe[float(k)] = int((v.get("pe") or {}).get("oi") or 0)
        if not ce:
            return None
        return {"expiry": exp, "ce": pd.Series(ce).sort_index(), "pe": pd.Series(pe).sort_index(), "live": True}
    except Exception:
        return None


def fut_vwap(d, name, today):
    """VWAP from the near index future's 5-min candles (Dhan). None if unavailable."""
    if not d.ok:
        return None
    if getattr(d, "fyers", False):
        return d.fut_vwap(name, today)
    try:
        import os
        from common import CACHE
        p = os.path.join(CACHE, f"scrip_{datetime.now(IST):%Y%m%d}.csv")
        if not os.path.exists(p):
            open(p, "wb").write(requests.get("https://images.dhan.co/api-data/api-scrip-master.csv", timeout=90).content)
        m = pd.read_csv(p, low_memory=False)
        f = m[(m.SEM_EXM_EXCH_ID == "NSE") & (m.SEM_INSTRUMENT_NAME == "FUTIDX") &
              (m.SEM_TRADING_SYMBOL.str.split("-").str[0] == name) & (m.SEM_EXPIRY_DATE.str[:10] >= str(today))]
        sid = int(f.sort_values("SEM_EXPIRY_DATE").iloc[0].SEM_SMST_SECURITY_ID)
        r = requests.post(d.BASE + "/charts/intraday", timeout=30,
                          headers={"access-token": d.tok, "client-id": d.cid, "Content-Type": "application/json"},
                          json={"securityId": str(sid), "exchangeSegment": "NSE_FNO", "instrument": "FUTIDX", "interval": "5",
                                "oi": False, "fromDate": f"{today} 09:15:00", "toDate": f"{today} 15:30:00"})
        j = r.json()
        c, v = pd.Series(j["close"]), pd.Series(j["volume"])
        return float((c * v).sum() / v.sum()) if v.sum() > 0 else None
    except Exception:
        return None


def card(side, name, strike, expiry, breached, entry, target, nxt, sl):
    ce = side == "CE"
    return (f"{'🟢' if ce else '🔴'} BUY {side} — {name} {fmt(strike)} {side} ({expiry[5:]})\n"
            f"Breached OI: {breached}\n"
            f"Entry: {'above' if ce else 'below'} {fmt(entry)}\n"
            f"Target: {fmt(target)}\n"
            f"Next OI wall: {fmt(nxt) if nxt else 'Nahi (runner, trail karo)'}\n"
            f"SL: {fmt(sl)}")


def run(now, data, bh, today, st, msgs, dhan=None):
    """data: dict yahoo-symbol -> 5-min DataFrame (closed candles only). st: shared day state (mutated)."""
    dhan = dhan or Dhan()
    ix = st.setdefault("index", {"sent": [], "trades": [], "oi0": {}})
    sent = set(ix["sent"])
    for name, cfg in IDX.items():
        df = data.get(cfg["yahoo"])
        if df is None:
            continue
        td = df[df.t.dt.date == today]
        pv = df[df.t.dt.date < today]
        if len(td) < 3 or pv.empty:
            continue
        C, bar, pdc = float(td.c.iloc[-1]), td.iloc[-1], float(pv.c.iloc[-1])
        W = walls_dhan(dhan, cfg) if dhan.ok else None
        if W is None and bh is not None and name != "SENSEX":
            W = walls_bhav(bh, name, today)
        if W is None:
            continue
        vwap = fut_vwap(dhan, cfg["fut"], today) if (dhan.ok and cfg["fut"]) else None
        if vwap is not None and getattr(dhan, "fyers", False):
            # 30 Dec: the future trades 100+ points above the index, so compare the future with ITS OWN VWAP
            vwap = C - (dhan.fut_last - vwap) if getattr(dhan, "fut_last", None) else None
        if vwap is None:
            vwap = float(((td.h + td.l + td.c) / 3).mean())
        ce, pe = W["ce"], W["pe"]
        ce, pe = ce[(ce.index > C * (1 - BAND)) & (ce.index < C * (1 + BAND))], pe[(pe.index > C * (1 - BAND)) & (pe.index < C * (1 + BAND))]
        if ce.empty or pe.empty:
            continue
        cw = sorted(ce[ce >= WALL_FRAC * ce.max()].index)
        pw = sorted(pe[pe >= WALL_FRAC * pe.max()].index)
        # first live OI we saw today per strike, to tell writing from unwinding
        oi0 = ix["oi0"].setdefault(name, {})
        if W["live"]:
            for k in cw:
                oi0.setdefault(f"CE{k}", int(ce[k]))
            for k in pw:
                oi0.setdefault(f"PE{k}", int(pe[k]))

        # ---- confirm pending signal: a closed 5-min candle beyond the entry level -> BUY call now
        keep = []
        for p in ix.get("pending", []):
            if p["name"] != name:
                keep.append(p); continue
            up_ = p["side"] == "CE"
            aft = td[td.t > datetime.fromisoformat(p["time"])]
            done = False
            for i, (_, b) in enumerate(aft.iterrows()):
                if ((b.l <= p["stop"]) if up_ else (b.h >= p["stop"])) or b.t.time() > dtime(14, 50) or \
                   ((b.c >= p["entry"] + (p["t1"] - p["entry"]) * 0.5) if up_ else (b.c <= p["entry"] - (p["entry"] - p["t1"]) * 0.5)):
                    done = True; break
                if (b.c > p["entry"]) if up_ else (b.c < p["entry"]):
                    done = True
                    if i >= len(aft) - 2 and not any(t["name"] == name and not t.get("closed") for t in ix["trades"]):
                        ix["trades"].append({"name": name, "side": p["side"], "strike": p["strike"], "time": str(b.t),
                                             "entry": round(float(b.c), 2), "stop": p["stop"], "t1": p["t1"], "next": p["next"]})
                        from common import call_card
                        m = call_card(p["side"], f"{name} {fmt(p['strike'])} {p['side']} ({p['expiry'][8:10]}-{p['expiry'][5:7]} expiry)",
                                      float(b.c), p["stop"], p["t1"], p["next"], "Target 1 pe aadha becho, SL entry pe le aao",
                                      name)
                        if name == "NIFTY" and up_:
                            try:
                                import sector_pick
                                m += sector_pick.run(now, data, today, str(b.t))
                            except Exception:
                                pass
                        msgs.append(m)
                    break
            if not done and len(aft) < 6:
                keep.append(p)
        ix["pending"] = keep

        # ---- manage open trade
        for tr in ix["trades"]:
            if tr["name"] != name or tr.get("closed"):
                continue
            after = td[td.t > datetime.fromisoformat(tr["time"])]
            if after.empty:
                continue
            up = tr["side"] == "CE"
            best = after.h.max() if up else after.l.min()
            last = float(after.c.iloc[-1])
            if not tr.get("t1_hit") and ((up and best >= tr["t1"]) or (not up and best <= tr["t1"])):
                tr["t1_hit"] = True
                tr["stop"] = tr["entry"]
                msgs.append(f"✅ EXIT {name} {fmt(tr['strike'])} {tr['side']} — Target hit @ {fmt(tr['t1'])}\n"
                            f"Aadha book karo. Baaki ka SL ab {fmt(tr['entry'])}")
            if tr.get("next") and ((up and best >= tr["next"]) or (not up and best <= tr["next"])):
                tr["closed"] = "target"
                msgs.append(f"✅ EXIT {name} {fmt(tr['strike'])} {tr['side']} — Next OI wall hit @ {fmt(tr['next'])}\nPoora book karo")
                continue
            if (up and last < tr["stop"]) or (not up and last > tr["stop"]):
                tr["closed"] = "stop"
                msgs.append(f"🛑 EXIT {name} {fmt(tr['strike'])} {tr['side']} — SL hit @ {fmt(last)}"
                            + (" (profit lock)" if tr.get("t1_hit") else ""))
                continue
            # live: fresh writing at the next strike ahead -> book
            if W["live"] and not tr.get("oi_warned"):
                ks = [k for k in (cw if up else pw) if (k > last if up else k < last)]
                if ks:
                    k = ks[0] if up else ks[-1]
                    base = oi0.get(f"{tr['side']}{k}")
                    cur = int((ce if up else pe).get(k, 0))
                    if base and cur >= base * 1.2 and k != tr.get("next"):
                        tr["oi_warned"] = True
                        msgs.append(f"⚠️ EXIT {name} {fmt(tr['strike'])} {tr['side']} — Nayi OI wall ban rahi @ {fmt(last)}\n"
                                    f"{fmt(k)} {tr['side']} OI {(cur / base - 1) * 100:+.0f}%. Profit book karo")

        # ---- new entry
        if now.time() < dtime(9, 25) or now.time() > dtime(14, 45):
            continue
        if any(t["name"] == name and not t.get("closed") for t in ix["trades"]):
            continue
        for side in ("CE", "PE"):
            up = side == "CE"
            if up:
                ref = min(pdc * 0.998, float(td.l.min())) if REF_DAY else pdc * 0.998
                broken = [k for k in cw if ref < k and k + cfg["buf"] < C]
                ok = broken and C > vwap
            else:
                ref = max(pdc * 1.002, float(td.h.max())) if REF_DAY else pdc * 1.002
                broken = [k for k in pw if k < ref and k - cfg["buf"] > C]
                ok = broken and C < vwap
            if not ok:
                if broken and abs(C - (max(broken) if up else min(broken))) <= cfg["min_room"]:
                    ix.setdefault("skip", []).append(f"{now:%H:%M} {name} {side} {max(broken) if up else min(broken)}: VWAP ulta ({C:.0f} vs {vwap:.0f})")
                continue
            k = max(broken) if up else min(broken)
            key = f"{name}|{side}|{k}"
            if key in sent:
                continue
            if W["live"]:
                base = oi0.get(f"{side}{k}")
                cur = int((ce if up else pe).get(k, 0))
                # 29 Dec: on expiry / rollover days OI rises at EVERY strike of the next series, which blocked all
                # entries. Compare the broken strike with the average growth of the other walls on that side.
                ser = ce if up else pe
                pairs = [(oi0[f"{side}{x}"], int(ser.get(x, 0))) for x in (cw if up else pw)
                         if x != k and oi0.get(f"{side}{x}")]
                drift = (sum(c_ for _, c_ in pairs) / sum(b_ for b_, _ in pairs)) if pairs and sum(b_ for b_, _ in pairs) else 1.0
                if base and cur > base * 1.05 * max(1.0, drift):   # writers adding MORE than everywhere else: no entry
                    ix.setdefault("skip", []).append(f"{now:%H:%M} {name} {side} {k}: writers +{(cur/base-1)*100:.0f}% (baaki {(drift-1)*100:+.0f}%)")
                    continue
            if abs(C - k) > cfg["min_room"]:              # wall broke long ago / gap: late, don't chase
                ix.setdefault("skip", []).append(f"{now:%H:%M} {name} {side} {k}: late ({abs(C-k):.0f} door)")
                continue
            nxt = [x for x in (cw if up else pw) if (x > C if up else x < C)]
            n = (nxt[0] if up else nxt[-1]) if nxt else None
            entry = float(bar.h if up else bar.l) + (2 if up else -2)
            sl = k - cfg["sl"] if up else k + cfg["sl"]
            risk = abs(entry - sl)
            room = abs(n - entry) if n else None
            if room is not None and (room < cfg["min_room"] or room < risk):   # too little room, or reward < risk
                ix.setdefault("skip", []).append(f"{now:%H:%M} {name} {side} {k}: jagah kam (room {room:.0f}, risk {risk:.0f})")
                continue
            t1 = (entry + (n - entry) / 2) if (up and n) else (entry - (entry - n) / 2) if n else (entry + 1.5 * risk if up else entry - 1.5 * risk)
            strike = round(C / cfg["step"]) * cfg["step"]
            oi_txt = f"{fmt(k)} {side} ({(ce if up else pe)[k] / 1e5:.1f}L{', live' if W['live'] else ''})"
            sent.add(key)
            # 18 Dec: park as pending; BUY call only after a 5-min close beyond the entry level
            ix.setdefault("pending", []).append({"name": name, "side": side, "strike": strike, "time": str(bar.t),
                                                 "entry": round(entry, 2), "stop": round(sl, 2), "t1": round(t1, 2), "next": n,
                                                 "expiry": W["expiry"], "oi_txt": oi_txt})
            break
    ix["skip"] = ix.get("skip", [])[-60:]
    ix["sent"] = sorted(sent)
