import sys, os, datetime as dt
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from fyers_api import Fyers
from common import IST
d = Fyers(); sym = "NSE:RELIANCE27JANFUT"; now = dt.datetime.now(IST)
for path, params in (("depth", {"symbol": sym, "ont_flag": "1"}), ("depth", {"symbol": sym}), ("depth/", {"symbol": sym, "ont_flag": 1}),
                     ("history", {"symbol": sym, "resolution": "5", "date_format": 1, "range_from": (now - dt.timedelta(days=4)).strftime("%Y-%m-%d"),
                                  "range_to": now.strftime("%Y-%m-%d"), "cont_flag": 1, "oi_flag": 1}),
                     ("history", {"symbol": sym, "resolution": "D", "date_format": 1, "range_from": (now - dt.timedelta(days=6)).strftime("%Y-%m-%d"),
                                  "range_to": now.strftime("%Y-%m-%d"), "cont_flag": 1, "oi_flag": 1})):
    try:
        j = d._get(path, params)
        if path == "history":
            c = j.get("candles") or []; print(path, params["resolution"], len(c), c[:1], c[-2:])
        else:
            b = (j.get("d") or {}); b = b.get(sym, b); print(path, sorted(b.keys())[:40], {k: b.get(k) for k in ("oi", "pdoi", "oipercent", "chp")})
    except Exception as e:
        print(path, params.get("resolution", ""), "ERR", str(e)[:150])
print("fut_oi RELIANCE:", d.fut_oi("RELIANCE", now.date()), "CUMMINSIND:", d.fut_oi("CUMMINSIND", now.date()))
