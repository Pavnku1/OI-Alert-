"""One-off (1 Jan 2027): one year of 5-min candles of the heavyweight shares and INDIA VIX, via FYERS. Slow: the live bot shares the limit."""
import os
import pickle
import sys
import time
from datetime import datetime, timedelta

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from common import IST
from fyers_api import Fyers
import vwap_fast as K

d = Fyers()
assert d.ok
now, res = datetime.now(IST), {}
SY = ["HDFCBANK", "ICICIBANK", "RELIANCE", "INFY", "BHARTIARTL", "LT", "ITC", "TCS", "AXISBANK", "SBIN", "KOTAKBANK", "M&M"]
for s in ["NSE:INDIAVIX-INDEX"] + [f"NSE:{x}-EQ" for x in SY]:
    parts, b = [], now - timedelta(days=1)
    for _ in range(4):
        a = b - timedelta(days=89)
        try:
            j = d._get("history", {"symbol": s, "resolution": "5", "date_format": 1, "cont_flag": 1,
                                   "range_from": f"{a:%Y-%m-%d}", "range_to": f"{b:%Y-%m-%d}"})
            q = pd.DataFrame([r[:6] for r in (j.get("candles") or [])], columns=["t", "o", "h", "l", "c", "v"])
            q["t"] = pd.to_datetime(q.t, unit="s", utc=True).dt.tz_convert(IST).dt.tz_localize(None)
            parts.append(q)
        except Exception as e:
            print("OK", s, f"{a:%Y-%m-%d}", d._clean(str(e))[:90])
        b = a - timedelta(days=1)
        time.sleep(7)
    if parts:
        res[s] = pd.concat(parts).drop_duplicates("t").sort_values("t").reset_index(drop=True)
        print("OK", s, len(res[s]), res[s].t.dt.date.nunique())
pickle.dump(res, open("opt5.pkl", "wb"))
