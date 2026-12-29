import sys, os, json, datetime as dt
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from fyers_api import Fyers, master
from common import IST
d = Fyers(); print("ok", d.ok)
m = master("NSE_FO"); import pandas as pd
f = m[(m.und == "RELIANCE") & m.ticker.astype(str).str.endswith("FUT")]
print(f[["ticker", "expiry"]].head(3).to_string())
for sym in list(f.ticker.astype(str))[:2] + ["NSE:RELIANCE-EQ"]:
    for path, params in (("depth", {"symbol": sym, "ont_flag": 1}), ("quotes", {"symbols": sym})):
        try:
            j = d._get(path, params)
            body = j.get("d")
            if isinstance(body, dict): body = body.get(sym, body)
            if isinstance(body, list): body = body[0]
            if isinstance(body, dict) and "v" in body and isinstance(body["v"], dict): body = body["v"]
            print(path, sym, sorted(body.keys()) if isinstance(body, dict) else type(body),
                  {k: body.get(k) for k in ("oi", "pdoi", "oipercent", "chp", "ltp", "open_interest", "prev_open_interest") if isinstance(body, dict) and k in body})
        except Exception as e:
            print(path, sym, "ERR", str(e)[:150])
print("fut_oi:", d.fut_oi("RELIANCE", dt.datetime.now(IST).date()))
