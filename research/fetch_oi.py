"""Check (1 Jan 2027): what a one-day 1-min history call returns."""
import os, pickle, sys
from datetime import date, timedelta
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import vwap_fast as K
from fyers_api import Fyers
d, t = Fyers(), date(2026, 12, 31)
for n in ("NIFTY", "SENSEX"):
    x = K._candles(K._hist(d, K._future(n, t), "1", t, t, 0))
    print("OK", n, len(x), "unique", x.t.nunique(), x.t.dt.date.value_counts().to_dict(), str(x.t.iloc[0]), str(x.t.iloc[1]), "sorted", x.t.is_monotonic_increasing)
    print("OK", x.head(3).values.tolist())
pickle.dump({}, open("opt5.pkl", "wb"))
