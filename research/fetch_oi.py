"""One-off (1 Jan 2027): 5-min price + OI of the continuous index futures as far back as FYERS gives (up to 3 years). Slow on purpose."""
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
for n in K.NAMES:
    s, parts, b = K._future(n, now.date()), [], now - timedelta(days=1)
    for _ in range(12):
        a = b - timedelta(days=89)
        try:
            q = K._candles(K._hist(d, s, "5", a, b, 1))
        except Exception as e:
            print("OK", n, f"{a:%Y-%m-%d}", d._clean(str(e))[:100])
            break
        if not len(q):
            print("OK", n, f"{a:%Y-%m-%d} empty")
            break
        parts.append(q)
        b = a - timedelta(days=1)
        time.sleep(5)                                       # leave room for the live bot
    if parts:
        res[n] = pd.concat(parts).drop_duplicates("t").sort_values("t").reset_index(drop=True)
        x = res[n]
        g = x.groupby(x.t.dt.to_period("Q"))
        print("OK", n, len(x), x.t.iloc[0], "days", x.t.dt.date.nunique(), {str(k): (round(v.oi.mean()), round(v.v.mean())) for k, v in g})
pickle.dump(res, open("opt5.pkl", "wb"))
