"""One-off (31 Dec 2026): 5-min price + OI of the index futures (90 days) and today's near-ATM index options, via FYERS."""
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


def hist(sym, a, b, cont):
    j = d._get("history", {"symbol": sym, "resolution": "5", "date_format": 1, "range_from": f"{a:%Y-%m-%d}",
                           "range_to": f"{b:%Y-%m-%d}", "cont_flag": cont, "oi_flag": 1})
    c = j.get("candles") or []
    df = pd.DataFrame(c)
    if len(df):
        df.columns = ["t", "o", "h", "l", "c", "v", "oi"][:df.shape[1]]
        df["t"] = pd.to_datetime(df.t, unit="s", utc=True).dt.tz_convert(IST).dt.tz_localize(None)
    return df


out = {}
for ex, names in (("NSE_FO", ["NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY"]), ("BSE_FO", ["SENSEX"])):
    try:
        m = master(ex)
    except Exception as e:
        print(ex, type(e).__name__)
        continue
    m = m.copy()
    m["exp"] = pd.to_datetime(pd.to_numeric(m.expiry, errors="coerce"), unit="s", utc=True).dt.tz_convert(IST).dt.date
    for n in names:
        x = m[(m.und == n) & (m.exp >= now.date())]
        f = x[x.ticker.astype(str).str.endswith("FUT")].sort_values("exp")
        for i in range(min(2, len(f))):
            s = str(f.iloc[i].ticker)
            for cont in ((1, 0) if i == 0 else (0,)):
                try:
                    out[(n, "FUT", i, cont)] = hist(s, now - timedelta(days=90), now, cont)
                    q = out[(n, "FUT", i, cont)]
                    print(n, s, cont, len(q), list(q.columns), str(q.t.iloc[0]) if len(q) else "")
                except Exception as e:
                    print(n, s, cont, d._clean(str(e))[:120])
        if n in ("NIFTY", "BANKNIFTY"):
            o = x[x.ticker.astype(str).str.contains("CE$|PE$")]
            o = o[o.exp > now.date()]
            o = o[o.exp == o.exp.min()]
            spot = float(out[(n, "FUT", 0, 0)].c.iloc[-1])
            st = o.ticker.astype(str).str.extract(r"(\d{5})(CE|PE)$")
            o = o.assign(k=st[0].astype(float), ot=st[1])
            step = 100
            o = o[(o.k % step == 0) & ((o.k - spot).abs() < (450 if n == "NIFTY" else 900))]
            for r in o.itertuples():
                try:
                    out[(n, r.ot, r.k)] = hist(str(r.ticker), now - timedelta(days=8), now, 0)
                except Exception as e:
                    print(r.ticker, d._clean(str(e))[:80])
pickle.dump(out, open("opt5.pkl", "wb"))
print("done", len(out))
