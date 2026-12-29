"""One-off: 5-min candles (21-28 Dec 2026) for ATM stock options listed in research/opt_jobs.json, via FYERS."""
import json, pickle, sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from fyers_api import Fyers
d = Fyers()
assert d.ok, "no FYERS login"
jobs = json.load(open("research/opt_jobs.json"))
out, bad = {}, 0
for i, (s, k, ot, sym) in enumerate(jobs):
    try:
        df = d.history(sym, 5, 9)
        out[sym] = df
    except Exception as e:
        bad += 1
        if bad < 5: print(sym, str(e)[:100])
        if "limit" in str(e).lower(): break
    if i % 200 == 0: print(i, len(out), flush=True)
pickle.dump(out, open("opt5.pkl", "wb"))
print("done", len(out), "bad", bad)
