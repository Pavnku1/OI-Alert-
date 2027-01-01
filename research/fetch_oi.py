"""One-off research (1 Jan 2027, Pavan): 5-min candles of the ~2% OTM option contracts themselves (Jan expiry)."""
import os, pickle, sys, time
from datetime import date, timedelta
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pandas as pd
import vwap_fast as K
from common import bhavcopy, IST
from fyers_api import Fyers, master
EXP, END = date(2027, 1, 25), date(2027, 1, 1)
days, D = [], date(2026, 12, 24)
seen = {}
while D <= END:
    b, x = bhavcopy(D)                                       # last bhavcopy before D
    seen[str(b)] = x
    if D.weekday() < 5:
        days.append((D, str(b)))
    D += timedelta(days=1)
m = master("NSE_FO")
m = m[m.otype.isin(["CE", "PE"])].copy()
m["exp"] = pd.to_datetime(pd.to_numeric(m.expiry, errors="coerce"), unit="s", utc=True).dt.tz_convert(IST).dt.date
m = m[m.exp == EXP]
m["strike"] = m.strike.astype(float)
G = {k: g for k, g in m.groupby(["und", "otype"])}
need, plan = {}, []
for D, b in days:
    x = seen[b]
    x = x[x.FinInstrmTp.isin(["STO", "IDO"])]
    sp = x.groupby("TckrSymb").UndrlygPric.first()
    for s, p in sp.items():
        for o, f in (("CE", 1.02), ("PE", 0.98)):
            g = G.get((s, o))
            if g is None or not p > 0:
                continue
            r = g.iloc[(g.strike - p * f).abs().argmin()]
            need[str(r.ticker)] = need.get(str(r.ticker), 0) + 1
            plan.append((str(D), s, o, float(r.strike), float(p), str(r.ticker)))
ord_ = ["NSE:MARUTI27JAN12900PE"] + [k for k in sorted(need, key=lambda k: -need[k])]
print("contracts", len(ord_), "plan", len(plan))
d, out, bad, t0 = Fyers(), {}, 0, time.time()
print("login", d.ok)
for k in ord_[:1400]:
    if time.time() - t0 > 3500 or bad > 40:
        break
    try:
        out[k] = K._candles(K._hist(d, k, "5", date(2026, 12, 15), END, 0))
    except Exception as e:
        bad += 1
        if bad < 4:
            print(repr(e)[:150])
pickle.dump({"c": out, "plan": plan}, open("opt5.pkl", "wb"))
print("got", len(out), "bad", bad, round(time.time() - t0))
