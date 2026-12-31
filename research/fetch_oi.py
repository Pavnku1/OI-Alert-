"""One-off (31 Dec 2026): 1-min price + OI of today's expiring SENSEX options and the SENSEX future, via FYERS."""
import os
import pickle
import sys
from datetime import datetime, timedelta

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from common import IST
from fyers_api import Fyers, master

d = Fyers()
assert d.ok, "no FYERS login"
now = datetime.now(IST)


def hist(sym, res, days):
    j = d._get("history", {"symbol": sym, "resolution": res, "date_format": 1, "cont_flag": 0, "oi_flag": 1,
                           "range_from": f"{now - timedelta(days=days):%Y-%m-%d}", "range_to": f"{now:%Y-%m-%d}"})
    df = pd.DataFrame(j.get("candles") or [])
    if len(df):
        df.columns = ["t", "o", "h", "l", "c", "v", "oi"][:df.shape[1]]
        df["t"] = pd.to_datetime(df.t, unit="s", utc=True).dt.tz_convert(IST).dt.tz_localize(None)
    return df


out = {}
m = master("BSE_FO").copy()
m["exp"] = pd.to_datetime(pd.to_numeric(m.expiry, errors="coerce"), unit="s", utc=True).dt.tz_convert(IST).dt.date
x = m[m.und == "SENSEX"]
print("expiries", sorted({str(e) for e in x.exp if str(e) != "NaT"})[:6])
o = x[(x.exp == now.date()) & x.ticker.astype(str).str.contains("CE$|PE$")]
st = o.ticker.astype(str).str.extract(r"(\d{5})(CE|PE)$")
o = o.assign(k=st[0].astype(float), ot=st[1])
o = o[(o.k % 100 == 0) & (o.k >= 81300) & (o.k <= 82500)]
for r in o.itertuples():
    try:
        out[(r.ot, r.k)] = hist(str(r.ticker), "1", 0)
    except Exception as e:
        print(r.ticker, d._clean(str(e))[:80])
f = x[x.ticker.astype(str).str.endswith("FUT") & (x.exp >= now.date())].sort_values("exp")
for i in range(min(2, len(f))):
    out[("FUT", i)] = hist(str(f.iloc[i].ticker), "1", 0)
for nm, s in (("IDX", "BSE:SENSEX-INDEX"),):
    try:
        out[(nm, 0)] = hist(s, "1", 0)
    except Exception as e:
        print(s, d._clean(str(e))[:80])
pickle.dump(out, open("opt5.pkl", "wb"))
print("done", len(out), {str(k): len(v) for k, v in out.items()})
