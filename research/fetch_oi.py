"""One-off (1 Jan 2027): 1-min (60 days) and 30-second (as far back as given) candles of index futures and indices, via FYERS."""
import os
import pickle
import sys
import time
from datetime import datetime, timedelta

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from common import IST
from fyers_api import Fyers, master

d = Fyers()
assert d.ok, "no FYERS login"
now = datetime.now(IST)


def hist(sym, res, a, b, cont):
    j = d._get("history", {"symbol": sym, "resolution": res, "date_format": 1, "cont_flag": cont, "oi_flag": 1,
                           "range_from": f"{a:%Y-%m-%d}", "range_to": f"{b:%Y-%m-%d}"})
    df = pd.DataFrame(j.get("candles") or [])
    if len(df):
        df.columns = ["t", "o", "h", "l", "c", "v", "oi"][:df.shape[1]]
        df["t"] = pd.to_datetime(df.t, unit="s", utc=True).dt.tz_convert(IST).dt.tz_localize(None)
    return df


def many(sym, res, days, step, cont):
    out, b = [], now
    while b > now - timedelta(days=days):
        a = max(b - timedelta(days=step - 1), now - timedelta(days=days))
        try:
            q = hist(sym, res, a, b, cont)
            if len(q):
                out.append(q)
        except Exception as e:
            print(sym, res, f"{a:%m-%d}", d._clean(str(e))[:110])
            if res.endswith("S"):
                break
        b = a - timedelta(days=1)
        time.sleep(1.5)
    return pd.concat(out).drop_duplicates("t").sort_values("t").reset_index(drop=True) if out else pd.DataFrame()


res = {}
for ex, names in (("NSE_FO", ["NIFTY", "BANKNIFTY"]), ("BSE_FO", ["SENSEX"])):
    m = master(ex).copy()
    m["exp"] = pd.to_datetime(pd.to_numeric(m.expiry, errors="coerce"), unit="s", utc=True).dt.tz_convert(IST).dt.date
    for n in names:
        f = m[(m.und == n) & (m.exp >= now.date()) & m.ticker.astype(str).str.endswith("FUT")].sort_values("exp")
        s = str(f.iloc[0].ticker)
        ix = {"NIFTY": "NSE:NIFTY50-INDEX", "BANKNIFTY": "NSE:NIFTYBANK-INDEX", "SENSEX": "BSE:SENSEX-INDEX"}[n]
        res[(n, "FUT", "1")] = many(s, "1", 88, 30, 1)
        res[(n, "IDX", "1")] = many(ix, "1", 88, 30, 0)
        res[(n, "FUT", "30S")] = many(s, "30S", 28, 5, 0)
        res[(n, "IDX", "30S")] = many(ix, "30S", 28, 5, 0)
        for k in [k for k in res if k[0] == n]:
            q = res[k]
            print(k, len(q), f"{q.t.iloc[0]} {q.t.iloc[-1]} days {q.t.dt.date.nunique()} oi {'oi' in q}" if len(q) else "")
pickle.dump(res, open("opt5.pkl", "wb"))
print("done")
