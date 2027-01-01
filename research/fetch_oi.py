"""Smoke test (1 Jan 2027): cross15 on live FYERS data, nothing is sent or saved."""
import os, pickle, sys
from datetime import datetime, timedelta
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pandas as pd
import cross15 as C, vwap_fast as K
from common import IST
from fyers_api import Fyers
d, now = Fyers(), datetime.now(IST)
today = now.date()
C.save = lambda s: None
for n in K.NAMES:
    s = K._future(n, today)
    o = K._candles(K._hist(d, s, "5", today - timedelta(days=28), today - timedelta(days=1), 1))
    o = o[o.t.dt.date < today].reset_index(drop=True)
    x = K._candles(K._hist(d, s, "1", today, today, 0))
    x = x[(x.t.dt.date == today) & (x.t <= now.replace(tzinfo=None) - timedelta(minutes=1))].reset_index(drop=True)
    C.run(d, n, s, x, o, now, lambda: K._spot(d, n), send=lambda t: print("OK MSG", t.replace("\n", " | ")))
    w = x.iloc[:(len(x) // 15) * 15]
    q = pd.concat([C.bars(o, 15), C.bars(w, 15)], ignore_index=True)
    m = q.c.ewm(span=12, adjust=False).mean() - q.c.ewm(span=26, adjust=False).mean()
    h = (m - m.ewm(span=9, adjust=False).mean()).round(1).tolist()
    sd, L, a = C.supertrend(q.h.values, q.l.values, q.c.values)
    vw = ((w.h + w.l + w.c) / 3 * w.v).sum() / w.v.sum()
    sp = K._spot(d, n)
    b = float(x.c.iloc[-1]) - sp
    print("OK", n, str(q.t.iloc[-1])[11:16], "spot", round(sp), "vwap", round(vw - b), "ST", "hara" if sd[-1] > 0 else "lal", round(L[-1] - b), "MACD hist", h[-8:], "atr", round(a[-1]), C.option(d, n, 1, sp, today))
pickle.dump({}, open("opt5.pkl", "wb"))
