"""One-off research (1 Jan 2027, Pavan): ~2% OTM option candles of the 20 most traded option stocks, 28 Dec - 1 Jan."""
import os, pickle, sys
from datetime import date
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pandas as pd
import vwap_fast as K
from common import IST, bhavcopy
from fyers_api import Fyers, master
DAYS = [date(2026, 12, 28), date(2026, 12, 29), date(2026, 12, 30), date(2026, 12, 31), date(2027, 1, 1)]
B = {D: bhavcopy(D) for D in DAYS}
b0 = B[DAYS[0]][1]                                           # chosen on the day BEFORE the week starts
s0 = b0[b0.FinInstrmTp == "STO"].copy()
s0["prem"] = s0.TtlTradgVol * s0.ClsPric
top = list(s0.groupby("TckrSymb").prem.sum().sort_values(ascending=False).head(20).index)
print("top20", B[DAYS[0]][0], top)
m = master("NSE_FO")
m = m[m.otype.isin(["CE", "PE"]) & m.und.isin(top)].copy()
m["exp"] = pd.to_datetime(pd.to_numeric(m.expiry, errors="coerce"), unit="s", utc=True).dt.tz_convert(IST).dt.date
m = m[m.exp == date(2027, 1, 25)]
m["strike"] = m.strike.astype(float)
plan = []
for D in DAYS:
    x = B[D][1]
    sp = x[x.FinInstrmTp == "STO"].groupby("TckrSymb").UndrlygPric.first()
    for s in top:
        for o, f in (("CE", 1.02), ("PE", 0.98)):
            g = m[(m.und == s) & (m.otype == o)]
            r = g.iloc[(g.strike - sp[s] * f).abs().argmin()]
            plan.append((str(D), s, o, float(r.strike), float(sp[s]), str(r.ticker)))
d, out = Fyers(), {}
need = sorted({p[5] for p in plan})
print("login", d.ok, "contracts", len(need))
for k in need:
    try:
        out[k] = K._candles(K._hist(d, k, "5", date(2026, 12, 15), date(2027, 1, 1), 0))
    except Exception as e:
        print(k, repr(e)[:120])
print("got", len(out))
pickle.dump({"c": out, "plan": plan}, open("opt5.pkl", "wb"))
