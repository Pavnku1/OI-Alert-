"""Smoke test (1 Jan 2027): every FYERS call that vwap_fast.py makes, without sending anything."""
import os, pickle, sys
from datetime import date, datetime, timedelta
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import vwap_fast as K
from fyers_api import Fyers
K.telegram = lambda t: print("MSG", t)
d, today = Fyers(), date(2026, 12, 31)
assert d.ok
for n in K.NAMES:
    s = K._future(n, today)
    o = K._candles(K._hist(d, s, "15", today - timedelta(days=20), today - timedelta(days=1), 1))
    x = K._candles(K._hist(d, s, "1", today, today, 0))
    sp = K._spot(d, n)
    st, ev = {}, []
    for i in range(45, len(x)):
        ev += [(str(x.t[i])[11:16], K.text(n, e, 0).split("\n")[0]) for e in K.step(st, x.iloc[:i + 1], o, None)]
    print("OK", n, s, "15m", len(o), "1m", len(x), str(x.t.iloc[-1]), "spot", sp, "opt", K._option(d, n, 1, sp, datetime.now().date()))
    for e in ev:
        print("  ", *e)
pickle.dump({}, open("opt5.pkl", "wb"))
