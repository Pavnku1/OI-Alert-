"""Watch Pavan's OWN open positions (read-only, from Dhan GET /v2/positions) and warn when the live OI turns
against them, e.g. a new call wall forms just above price while he holds a CE (Biocon: 420 CE wall -> new 410 wall).

Bullish holding (long CE, short PE, long future):
  WALL BAN RAHI   a call strike ahead of price (0-4% above) adds fresh OI: >= +20% vs yesterday's close AND
                  the added OI is >= 10% of the biggest call OI nearby  -> book profit / tighten SL
  WALL PAAS AAYI  the nearest big call wall (>= 40% of max) is now closer than when we first saw the position
  SUPPORT HATA    the put wall just below price loses >= 20% OI (put writers leaving)
Bearish holding (long PE, short CE, short future): exact mirror.
Each warning is sent once per strike, and again only if that OI grows another 20%.
"""
import os
import re

import pandas as pd
import requests

from common import WALL_FRAC, fmt

IDX_IDS = {"NIFTY": (13, "IDX_I"), "BANKNIFTY": (25, "IDX_I"), "FINNIFTY": (27, "IDX_I"),
           "MIDCPNIFTY": (442, "IDX_I"), "SENSEX": (51, "IDX_I")}
AHEAD = 0.04
FRESH = 0.20
MIN_SHARE = 0.10
UNWIND = 0.20


def dhan_positions(d):
    r = requests.get(d.BASE + "/positions", timeout=20,
                     headers={"access-token": d.tok, "client-id": d.cid, "Accept": "application/json"})
    if r.status_code != 200:
        raise RuntimeError(d._clean(f"Dhan positions HTTP {r.status_code} {r.text[:120]}"))
    j = r.json()
    return j if isinstance(j, list) else j.get("data", [])


def ind_positions():
    """INDmoney / INDstocks open derivative positions (read-only). Token in secret INDSTOCKS_TOKEN (expires 7 AM daily)."""
    tok = "".join((os.environ.get("INDSTOCKS_TOKEN") or "").split())
    if not tok:
        return []
    out = []
    for product in ("intraday", "margin"):
        r = requests.get("https://api.indstocks.com/portfolio/positions", timeout=20,
                         params={"segment": "derivative", "product": product},
                         headers={"Authorization": tok, "Accept": "application/json"})
        if r.status_code != 200:
            raise RuntimeError(f"INDstocks positions HTTP {r.status_code} {r.text[:120].replace(tok, '***')}")
        for p in (r.json().get("data") or []):
            opt = str(p.get("drv_option_type") or "").upper()
            sym = str(p.get("symbol") or "").upper()
            m = re.match(r"[A-Z&]+", sym.replace("-", ""))
            out.append({
                "exchangeSegment": "BSE_FNO" if str(p.get("exchange", "")).upper() == "BSE" else "NSE_FNO",
                "tradingSymbol": (m.group(0) if m else sym) + "-" + sym,
                "netQty": p.get("net_qty") or 0,
                "drvOptionType": "CALL" if opt in ("CE", "CALL") else "PUT" if opt in ("PE", "PUT") else "NA",
                "drvStrikePrice": p.get("drv_strike_price") or 0,
                "drvExpiryDate": str(p.get("drv_expiry_date") or "")[:10],
                "buyAvg": p.get("buy_avg") or p.get("avg_price") or 0,
                "sellAvg": p.get("sell_avg") or p.get("avg_price") or 0,
                "multiplier": 0,
                "src": "INDmoney",
            })
    return out


def positions(d):
    out = []
    for name, fn in (("INDmoney", ind_positions), ("Dhan", lambda: dhan_positions(d) if d.ok and not getattr(d, "fyers", False) else [])):
        try:
            out += fn()
        except Exception as e:
            print(name, "positions error", str(e)[:150])
    return out


def describe(p):
    """-> dict(key, und, label, bull, expiry) or None for things we can't watch (equity, MCX...)."""
    seg = p.get("exchangeSegment", "")
    if seg not in ("NSE_FNO", "BSE_FNO") or int(p.get("netQty") or 0) == 0:
        return None
    sym = str(p.get("tradingSymbol", ""))
    und = re.split(r"[-\s]", sym)[0].upper()
    opt = p.get("drvOptionType", "NA")
    qty = int(p["netQty"])
    long_ = qty > 0
    if opt == "CALL":
        bull, kind = long_, "CE"
    elif opt == "PUT":
        bull, kind = not long_, "PE"
    else:
        bull, kind = long_, "FUT"
    strike = float(p.get("drvStrikePrice") or 0)
    label = f"{und} {fmt(strike)} {kind}" if kind != "FUT" else f"{und} FUT"
    lot = int(p.get("multiplier") or 0)
    size = f"{abs(qty) // lot} lot" if lot > 1 and abs(qty) % lot == 0 else f"{abs(qty)} qty"
    label += f" ({'BUY' if long_ else 'SELL'} {size})" + (" · INDmoney" if p.get("src") == "INDmoney" else "")
    exp = str(p.get("drvExpiryDate", ""))[:11]
    try:
        exp = pd.to_datetime(exp, dayfirst=not exp[:4].isdigit()).strftime("%Y-%m-%d")
    except Exception:
        exp = ""
    return {"key": f"{sym}|{qty > 0}", "und": und, "label": label, "bull": bull, "expiry": exp if exp[:2] == "20" else None,
            "avg": float(p.get("buyAvg") if long_ else p.get("sellAvg") or 0)}


def chain(d, und, expiry, skip_near_days=0):
    if und in IDX_IDS:
        sid, seg = IDX_IDS[und]
    else:
        sid, seg = d.eq_id(und), "NSE_FNO"
        if not sid:
            return None, None
    if not expiry:
        exps = sorted(d._post("/optionchain/expirylist", {"UnderlyingScrip": int(sid), "UnderlyingSeg": seg}))
        expiry = exps[0]
        if skip_near_days and len(exps) > 1:
            import datetime as _dt
            if (_dt.date.fromisoformat(exps[0][:10]) - _dt.date.today()).days < skip_near_days:
                expiry = exps[1]          # expiry week: rollover distorts OI -> read the next series
    j = d._post("/optionchain", {"UnderlyingScrip": int(sid), "UnderlyingSeg": seg, "Expiry": expiry})
    rows = []
    for k, v in (j.get("oc") or {}).items():
        ce, pe = v.get("ce") or {}, v.get("pe") or {}
        rows.append({"k": float(k), "ce": int(ce.get("oi") or 0), "ce0": int(ce.get("previous_oi") or 0),
                     "pe": int(pe.get("oi") or 0), "pe0": int(pe.get("previous_oi") or 0)})
    if not rows:
        return None, None
    return float(j.get("last_price") or 0), pd.DataFrame(rows).set_index("k").sort_index()


def lakh(x):
    return f"{x / 1e5:.1f}L" if abs(x) >= 1e5 else f"{x / 1e3:.0f}K"


def run(d, st, msgs):
    if not d.ok:          # OI comes from Dhan's live option chain
        return
    S = st.setdefault("mypos", {"seen": {}, "warned": {}})
    try:
        plist = [x for x in (describe(p) for p in positions(d)) if x]
    except Exception as e:  # noqa
        print("positions error", repr(e)[:150])
        return
    live = {p["key"]: p for p in plist}
    for k in list(S["seen"]):                       # closed since last look
        if k not in live:
            msgs.append(f"✅ POSITION BAND — {S['seen'][k]['label']}\nIs pe OI nazar band")
            del S["seen"][k]
    for key, p in live.items():
        try:
            spot, ch = chain(d, p["und"], p["expiry"])
        except Exception as e:
            print(p["und"], "chain error", d._clean(str(e))[:120])
            continue
        if ch is None or not spot:
            continue
        bull = p["bull"]
        side, opp = ("ce", "pe") if bull else ("pe", "ce")
        SIDE, OPP = side.upper(), opp.upper()
        near = ch[(ch.index > spot * (1 - AHEAD)) & (ch.index < spot * (1 + AHEAD))]
        ahead = near[near.index > spot] if bull else near[near.index < spot]
        behind = near[near.index <= spot] if bull else near[near.index >= spot]
        mx = max(1, near[side].max())
        walls = ahead[ahead[side] >= WALL_FRAC * mx].index.tolist()
        wall = (min(walls) if bull else max(walls)) if walls else None
        supp = behind[behind[opp + "0"] >= WALL_FRAC * max(1, near[opp + "0"].max())].index.tolist()   # by yesterday's OI
        sup = (max(supp) if bull else min(supp)) if supp else None
        first = key not in S["seen"]
        if first:
            S["seen"][key] = {"label": p["label"], "wall0": wall}
            msgs.append(f"📌 POSITION MILI — {p['label']}" + (f" @ ₹{p['avg']:.2f}" if p["avg"] else "") + "\n"
                        f"Live OI nazar shuru · {p['und']} {fmt(spot)}\n"
                        f"{'Upar' if bull else 'Neeche'} ki wall: {fmt(wall) + ' ' + SIDE if wall else 'koi nahi'} · "
                        f"{'Neeche' if bull else 'Upar'} support: {fmt(sup) + ' ' + OPP if sup else 'koi nahi'}")
        W = S["warned"].setdefault(key, {})
        # 1) fresh wall forming ahead of price
        for k, r in (ahead.iterrows() if bull else ahead.iloc[::-1].iterrows()):
            cur, prev = r[side], r[side + "0"]
            add = cur - prev
            if prev > 0 and add >= FRESH * prev and add >= MIN_SHARE * mx:
                tag = f"W{k}"
                if cur >= W.get(tag, 0) * 1.2:
                    W[tag] = cur
                    dist = abs(k - spot) / spot * 100
                    msgs.append(f"⚠️ WALL BAN RAHI — {p['label']} (aapki position)\n"
                                f"Nayi wall: {fmt(k)} {SIDE} · OI +{lakh(add)} ({add / prev * 100:+.0f}% aaj)\n"
                                f"{p['und']} {fmt(spot)} · wall sirf {dist:.1f}% door\n"
                                f"👉 Profit book karo ya SL tight karo")
                break                                   # nearest strike only
        # 2) nearest big wall moved closer than when we first saw the position (420 -> 410)
        w0 = S["seen"][key].get("wall0")
        if wall is not None and w0 is not None and ((bull and wall < w0) or (not bull and wall > w0)):
            tag = f"M{wall}"
            if tag not in W:
                W[tag] = 1
                msgs.append(f"⚠️ WALL PAAS AAYI — {p['label']}\n"
                            f"{SIDE} wall {fmt(w0)} → {fmt(wall)} · {p['und']} {fmt(spot)}\n"
                            f"👉 Target ab {fmt(wall)} maano, wahan profit book karo")
            S["seen"][key]["wall0"] = wall
        # 3) support behind price disappearing (writers on the other side leaving)
        if sup is not None:
            r = near.loc[sup]
            cur, prev = r[opp], r[opp + "0"]
            if prev > 0 and cur <= (1 - UNWIND) * prev:
                tag = f"U{sup}"
                if tag not in W:
                    W[tag] = 1
                    msgs.append(f"⚠️ SUPPORT HAT RAHA — {p['label']}\n"
                                f"{fmt(sup)} {OPP} OI {(cur / prev - 1) * 100:+.0f}% ({OPP} writers bhaag rahe)\n"
                                f"👉 SL tight karo")
