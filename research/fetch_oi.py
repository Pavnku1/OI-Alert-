"""One-off research (2 Jan 2027, Pavan): 1-min candles of index options ~0.6% OTM at each day's open, 15 Dec - 1 Jan."""
import os, pickle, sys
from datetime import date
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pandas as pd
import vwap_fast as K
from common import IST
from fyers_api import Fyers, master
A, B = date(2026, 12, 15), date(2027, 1, 1)
d, out, plan, bad = Fyers(), {}, [], 0
print("login", d.ok)
def idx(sym):
    return K._candles({"candles": [r + [0] * (7 - len(r)) for r in K._hist(d, sym, "1", A, B, 1)["candles"]]})
for u, ex, sym, off in (("NIFTY", "NSE_FO", "NSE:NIFTY50-INDEX", 150), ("SENSEX", "BSE_FO", "BSE:SENSEX-INDEX", 480),
                        ("BANKNIFTY", "NSE_FO", "NSE:NIFTYBANK-INDEX", 370)):
    try:
        x = idx(sym)
    except Exception as e:
        print(u, repr(e)[:200]); continue
    out[u] = x
    m = master(ex)
    m = m[(m.und == u) & m.otype.isin(["CE", "PE"])].copy()
    m["exp"] = pd.to_datetime(pd.to_numeric(m.expiry, errors="coerce"), unit="s", utc=True).dt.tz_convert(IST).dt.date
    m["strike"] = m.strike.astype(float)
    E = sorted(e for e in m.exp.unique() if date(2027, 1, 2) <= e <= date(2027, 1, 31))
    use = [E[-1]] if u == "BANKNIFTY" else sorted({E[0], E[-1]})
    print(u, "expiries", E, "use", use, "days", x.t.dt.date.nunique())
    for D, g in x.groupby(x.t.dt.date):
        sp = float(g.o.iloc[0])
        for e in use:
            for o, q in (("CE", 1), ("PE", -1)):
                h = m[(m.exp == e) & (m.otype == o)]
                r = h.iloc[(h.strike - (sp + q * off)).abs().argmin()]
                plan.append((str(D), u, o, float(r.strike), sp, str(r.ticker), str(e)))
need = list(dict.fromkeys(p[5] for p in plan))
print("contracts", len(need))
for s in need[:130]:
    try:
        out[s] = K._candles(K._hist(d, s, "1", A, B, 0))
    except Exception as e:
        bad += 1
        if bad < 6: print(s, repr(e)[:140])
        if bad > 15: break
print("got", len(out), "bad", bad)
pickle.dump({"c": out, "plan": plan}, open("opt5.pkl", "wb"))
