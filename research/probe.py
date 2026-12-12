import os, sys, json, requests
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from common import Dhan
d = Dhan(); out = []
base = {"exchangeSegment": "NSE_FNO", "interval": "1", "securityId": 13, "instrument": "OPTIDX", "expiryFlag": "MONTH",
        "expiryCode": 1, "strike": "ATM", "drvOptionType": "CALL", "requiredData": ["open", "high", "low", "close", "volume"],
        "fromDate": "2026-10-01", "toDate": "2026-10-20"}
variants = {
 "docs_month": {},
 "week": {"expiryFlag": "WEEK"},
 "week_allfields": {"expiryFlag": "WEEK", "requiredData": ["open","high","low","close","oi","spot","strike","volume"]},
 "week_atm1": {"expiryFlag": "WEEK", "strike": "ATM+1"},
 "sid_str": {"securityId": "13"},
 "interval_int": {"interval": 1},
 "short_range": {"fromDate": "2026-10-06", "toDate": "2026-10-08"},
 "old_2025": {"fromDate": "2025-12-01", "toDate": "2025-12-20"},
 "with_iv": {"requiredData": ["open","high","low","close","iv","volume","strike","oi","spot"]},
 "sensex": {"exchangeSegment": "BSE_FNO", "securityId": 51, "expiryFlag": "WEEK"},
}
for name, v in variants.items():
    body = {**base, **v}
    for hdrs in ({"access-token": d.tok, "client-id": d.cid}, {"access-token": d.tok}):
        r = requests.post(d.BASE + "/charts/rollingoption", json=body, timeout=60, headers={**hdrs, "Content-Type": "application/json", "Accept": "application/json"})
        txt = d._clean(r.text[:300])
        out.append(f"{name} | clientid={'client-id' in hdrs} | {r.status_code} | {txt}")
        if r.status_code == 200:
            json.dump(r.json(), open(os.path.join(os.path.dirname(__file__), "data", f"probe_{name}.json"), "w"))
            break
os.makedirs(os.path.join(os.path.dirname(__file__), "data"), exist_ok=True)
open(os.path.join(os.path.dirname(__file__), "data", "probe.txt"), "w").write("\n".join(out))
print("\n".join(out))
