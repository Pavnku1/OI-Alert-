"""One-off research (1 Jan 2027, Pavan): option contract candles - NIFTY, SENSEX, 5 top gainers, 5 top losers, MARUTI."""
import os, pickle, sys
from datetime import date
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pandas as pd
import vwap_fast as K
from common import IST
from fyers_api import Fyers, master
T = date(2027, 1, 1)
P = {"PATANJALI": 254.0, "CUPID": 198.15, "EICHERMOT": 8485.9, "FORCEMOT": 27190.6, "CROMPTON": 213.2, "DELHIVERY": 464.0,
     "SWIGGY": 202.0, "BHEL": 443.2, "PETRONET": 337.0, "SBILIFE": 1724.8, "MARUTI": 12878.0}
d, out, info = Fyers(), {}, []
print("login", d.ok)
def opts(ex, und):
    m = master(ex)
    m = m[(m.und == und) & m.otype.isin(["CE", "PE"])].copy()
    m["exp"] = pd.to_datetime(pd.to_numeric(m.expiry, errors="coerce"), unit="s", utc=True).dt.tz_convert(IST).dt.date
    m["strike"] = m.strike.astype(float)
    return m[m.exp >= T]
def get(und, g, want):
    for o, k in want:
        h = g[g.otype == o]
        r = h.iloc[(h.strike - k).abs().argmin()]
        s = str(r.ticker)
        if s in out:
            continue
        try:
            out[s] = K._candles(K._hist(d, s, "5", date(2026, 12, 15), T, 0))
            info.append((und, o, float(r.strike), str(r.exp), s, len(out[s])))
        except Exception as e:
            print(s, repr(e)[:120])
for s, p in P.items():
    g = opts("NSE_FO", s)
    g = g[g.exp == g.exp.min()]
    w = [("CE", p), ("PE", p), ("CE", p * 1.02), ("PE", p * .98), ("CE", p * 1.05), ("PE", p * .95)]
    if s == "MARUTI":
        w.append(("PE", 12900))
    get(s, g, w)
for s, ex, step in (("NIFTY", "NSE_FO", 100), ("SENSEX", "BSE_FO", 300)):
    try:
        sym = "NSE:NIFTY50-INDEX" if s == "NIFTY" else "BSE:SENSEX-INDEX"
        x = K._candles({"candles": [r + [0] * (7 - len(r)) for r in K._hist(d, sym, "5", date(2026, 12, 15), T, 1)["candles"]]})
        out[s] = x
        g = opts(ex, s)
        for e in sorted(g.exp.unique())[:2]:                # this week's and next expiry
            for day in (date(2026, 12, 30), date(2026, 12, 31), T):
                p = float(x[x.t.dt.date < day].c.iloc[-1])
                get(s, g[g.exp == e], [(o, p + q * n * step) for o, q in (("CE", 1), ("PE", -1)) for n in (0, 1, 2)])
    except Exception as e:
        print(s, repr(e)[:200])
for i in info:
    print(*i)
pickle.dump({"c": out, "info": info}, open("opt5.pkl", "wb"))
