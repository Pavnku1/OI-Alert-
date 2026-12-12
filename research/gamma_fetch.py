"""Fetch 1-min expired option data (Dhan /charts/rollingoption) for NIFTY and SENSEX weekly options,
ATM-3..ATM+3, CALL+PUT, for the last ~12 months. Keeps only expiry-week days near expiry to stay small.
Writes research/data/<INDEX>.csv.gz and research/data/sample_<INDEX>.json (first raw response, for debugging)."""
import json, os, sys, time, gzip
from datetime import date, timedelta
import pandas as pd, requests
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from common import Dhan

d = Dhan()
assert d.ok, "Dhan secrets missing"
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
os.makedirs(OUT, exist_ok=True)
IDX = {"NIFTY": ("13", "NSE_FNO"), "SENSEX": ("51", "BSE_FNO")}
STRIKES = ["ATM"] + [f"ATM+{i}" for i in range(1, 4)] + [f"ATM-{i}" for i in range(1, 4)]
FIELDS = ["open", "high", "low", "close", "oi", "spot", "strike", "volume"]
end = date.today()
start = end - timedelta(days=int(os.environ.get("DAYS", "370")))
log = []

def call(body):
    for i in range(4):
        r = requests.post(d.BASE + "/charts/rollingoption", json=body, timeout=60,
                          headers={"access-token": d.tok, "client-id": d.cid, "Content-Type": "application/json"})
        if r.status_code == 429:
            time.sleep(5 * (i + 1)); continue
        return r
    return r

def series(js):
    """find dicts that have a 'timestamp' list anywhere in the response"""
    out = []
    def walk(x, path):
        if isinstance(x, dict):
            if "timestamp" in x and isinstance(x["timestamp"], list):
                out.append((path, x))
            for k, v in x.items():
                walk(v, path + [k])
    walk(js, [])
    return out

for name, (sid, seg) in IDX.items():
    rows, sample_saved = [], False
    for strike in STRIKES:
        for opt in ("CALL", "PUT"):
            a = start
            while a < end:
                b = min(a + timedelta(days=29), end)
                body = {"exchangeSegment": seg, "interval": "1", "securityId": int(sid), "instrument": "OPTIDX",
                        "expiryFlag": "WEEK", "expiryCode": 1, "strike": strike, "drvOptionType": opt,
                        "requiredData": FIELDS, "fromDate": str(a), "toDate": str(b)}
                r = call(body)
                if r.status_code != 200:
                    log.append(f"{name} {strike} {opt} {a}: HTTP {r.status_code} {d._clean(r.text[:200])}")
                    a = b + timedelta(days=1); time.sleep(0.4); continue
                js = r.json()
                if not sample_saved:
                    json.dump(js, open(os.path.join(OUT, f"sample_{name}.json"), "w"))
                    sample_saved = True
                for path, s in series(js):
                    n = len(s["timestamp"])
                    df = pd.DataFrame({k: s[k] for k in s if isinstance(s[k], list) and len(s[k]) == n})
                    df["rel"] = strike; df["opt"] = opt; df["path"] = "/".join(path)
                    rows.append(df)
                a = b + timedelta(days=1)
                time.sleep(0.4)
        print(name, strike, "done", sum(len(x) for x in rows), flush=True)
    if rows:
        D = pd.concat(rows, ignore_index=True)
        D["t"] = pd.to_datetime(D.timestamp, unit="s", utc=True).dt.tz_convert("Asia/Kolkata").dt.tz_localize(None)
        D.drop(columns=["timestamp"]).to_csv(os.path.join(OUT, f"{name}.csv.gz"), index=False, compression="gzip")
        print(name, "rows", len(D))
open(os.path.join(OUT, "fetch_log.txt"), "w").write("\n".join(log[-300:]) or "ok")
print("errors:", len(log))
