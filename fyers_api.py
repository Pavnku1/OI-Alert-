"""FYERS data adapter that looks like the old Dhan object (same .ok / ._post / .eq_id / .chain / ._clean),
so the rest of the bot works unchanged. Free FYERS Standard plan limits: 5/s, 50/min, 5,000/day -> we wait
1.42 s between calls (<= 42/min).

Dhan-style calls it understands:
  _post("/optionchain/expirylist", {"UnderlyingScrip": id, "UnderlyingSeg": seg}) -> ["YYYY-MM-DD", ...]
  _post("/optionchain", {"UnderlyingScrip": id, "UnderlyingSeg": seg, "Expiry": "YYYY-MM-DD"})
        -> {"last_price": spot, "oc": {"25300.000000": {"ce": {"oi", "previous_oi", "last_price"}, "pe": {...}}}}
Extra (used by index_oi / commodity): fut_vwap(name, today), history(symbol, minutes, days), mcx_contract(sym).
"""
import os
import re
import time
from datetime import datetime, timedelta

import pandas as pd
import requests

import fyers_auth
from common import CACHE, IST

DATA = "https://api-t1.fyers.in/data"
IDX = {13: "NSE:NIFTY50-INDEX", 25: "NSE:NIFTYBANK-INDEX", 27: "NSE:FINNIFTY-INDEX",
       442: "NSE:MIDCPNIFTY-INDEX", 51: "BSE:SENSEX-INDEX"}
REG = {}                 # int id -> FYERS symbol (shared by every Fyers object in this process)
_LAST = [0.0]
COLS = ["fytoken", "name", "itype", "lot", "tick", "isin", "session", "upd", "expiry", "ticker", "exch", "seg",
        "scrip", "und", "und_scrip", "strike", "otype", "und_token"]


def register(symbol):
    for k, v in REG.items():
        if v == symbol:
            return k
    k = 900000 + len(REG)
    REG[k] = symbol
    return k


def master(name):
    """FYERS public symbol master (NSE_CM, NSE_FO, MCX_COM, BSE_CM), cached once a day."""
    p = os.path.join(CACHE, f"fyers_{name}_{datetime.now(IST):%Y%m%d}.csv")
    if not os.path.exists(p):
        r = requests.get(f"https://public.fyers.in/sym_details/{name}.csv", timeout=90)
        r.raise_for_status()
        open(p, "wb").write(r.content)
    m = pd.read_csv(p, header=None, low_memory=False)
    m = m.iloc[:, :len(COLS)]
    m.columns = COLS[:m.shape[1]]
    return m


class Fyers:
    fyers = True
    BASE = None

    def __init__(self):
        self.cid = "".join((os.environ.get("FYERS_APP_ID") or "").split())
        self.tok = fyers_auth.token() or ""
        self.ok = bool(self.cid and self.tok)
        self.err = None if self.ok else "FYERS login nahi hua (Telegram pe link bheja jaata hai 8:30 baje)"
        self._exp = {}
        self._eq = None

    # ------------------------------------------------------------ plumbing
    def _clean(self, text):
        for s in (self.tok, self.cid):
            if s:
                text = text.replace(s, "***")
        return re.sub(r"eyJ[\w\-\.=]+", "***", str(text))

    def _get(self, path, params):
        wait = _LAST[0] + 1.42 - time.time()
        if wait > 0:
            time.sleep(wait)
        _LAST[0] = time.time()
        r = requests.get(f"{DATA}/{path}", params=params, timeout=25,
                         headers={"Authorization": f"{self.cid}:{self.tok}"})
        if r.status_code == 429:                            # 50 calls/min used up (bot.py + commodity_live share it): one retry
            time.sleep(20)
            _LAST[0] = time.time()
            r = requests.get(f"{DATA}/{path}", params=params, timeout=25,
                             headers={"Authorization": f"{self.cid}:{self.tok}"})
        try:
            j = r.json()
        except Exception:
            j = {}
        if r.status_code != 200 or j.get("s") != "ok":
            self.err = self._clean(f"FYERS HTTP {r.status_code} {j.get('code')} {str(j.get('message') or r.text)[:120]}")
            raise RuntimeError(self.err)
        return j

    def eq_id(self, sym):
        if self._eq is None:
            try:
                m = master("NSE_CM")
                self._eq = set(m.ticker.astype(str))
            except Exception:
                self._eq = set()
        s = f"NSE:{sym}-EQ"
        if self._eq and s not in self._eq:
            return None
        return register(s)

    def _sym(self, sid, seg):
        sid = int(sid)
        if seg == "IDX_I" and sid in IDX:
            return IDX[sid]
        return REG.get(sid)

    # ------------------------------------------------------------ option chain (Dhan-shaped)
    def _expiries(self, sym):
        if sym not in self._exp:
            j = self._get("options-chain-v3", {"symbol": sym, "strikecount": 1})
            ex = {}
            for e in (j.get("data") or {}).get("expiryData") or []:
                d, mth, y = str(e["date"]).split("-")
                ex[f"{y}-{mth}-{d}"] = str(e["expiry"])
            self._exp[sym] = ex
        return self._exp[sym]

    def _post(self, path, body):
        sym = self._sym(body.get("UnderlyingScrip"), body.get("UnderlyingSeg"))
        if not sym:
            raise RuntimeError(f"FYERS symbol nahi mila: {body.get('UnderlyingScrip')}")
        if path == "/optionchain/expirylist":
            return sorted(self._expiries(sym))
        if path == "/optionchain":
            exps = self._expiries(sym)
            exp = str(body.get("Expiry") or "")[:10]
            ts = exps.get(exp)
            if ts is None:
                raise RuntimeError(f"{sym}: expiry {exp} FYERS list mein nahi")
            j = self._get("options-chain-v3", {"symbol": sym, "strikecount": 50, "timestamp": ts})
            rows = (j.get("data") or {}).get("optionsChain") or []
            spot, oc = 0.0, {}
            for r in rows:
                k = float(r.get("strike_price") or -1)
                if k < 0:
                    spot = float(r.get("ltp") or r.get("fp") or 0)
                    continue
                side = "ce" if r.get("option_type") == "CE" else "pe" if r.get("option_type") == "PE" else None
                if not side:
                    continue
                oc.setdefault(f"{k:.6f}", {})[side] = {"oi": int(r.get("oi") or 0),
                                                        "previous_oi": int(r.get("prev_oi") or 0),
                                                        "last_price": float(r.get("ltp") or 0)}
            return {"last_price": spot, "oc": oc}
        raise RuntimeError(f"FYERS adapter: {path} support nahi")

    def chain(self, sym, expiry):
        """{strike: (ce_oi, pe_oi)} live, or None (same as the old Dhan.chain)."""
        if not self.ok:
            return None
        sid = self.eq_id(sym)
        if not sid:
            self.err = f"{sym} ka FYERS symbol nahi mila"
            return None
        try:
            j = self._post("/optionchain", {"UnderlyingScrip": sid, "UnderlyingSeg": "NSE_FNO", "Expiry": expiry[:10]})
            oc = j.get("oc") or {}
            return {float(k): (int((v.get("ce") or {}).get("oi") or 0), int((v.get("pe") or {}).get("oi") or 0))
                    for k, v in oc.items()} or None
        except Exception as e:
            self.err = self._clean(str(e))[:150]
            return None

    # ------------------------------------------------------------ candles
    def history(self, symbol, minutes=5, days=1):
        now = datetime.now(IST)
        j = self._get("history", {"symbol": symbol, "resolution": str(minutes), "date_format": 1,
                                  "range_from": (now - timedelta(days=days)).strftime("%Y-%m-%d"),
                                  "range_to": now.strftime("%Y-%m-%d"), "cont_flag": 1})
        c = j.get("candles") or []
        if not c:
            return pd.DataFrame(columns=["t", "o", "h", "l", "c", "v"])
        df = pd.DataFrame(c, columns=["t", "o", "h", "l", "c", "v"])
        df["t"] = pd.to_datetime(df.t, unit="s", utc=True).dt.tz_convert(IST).dt.tz_localize(None)
        return df

    def fut_oi(self, name, today):
        """(future OI change % vs yesterday, future price change %) for the near future of a stock/index, or None.
        Uses FYERS daily history with oi_flag=1 (depth API has no OI)."""
        try:
            m = master("NSE_FO")
            f = m[(m.und == name) & (m.ticker.astype(str).str.endswith("FUT"))].copy()
            f["exp"] = pd.to_datetime(pd.to_numeric(f.expiry, errors="coerce"), unit="s", utc=True).dt.tz_convert(IST).dt.date
            f = f[f.exp >= today].sort_values("exp")
            if len(f) > 1 and (f.iloc[0].exp - today).days <= 2:
                f = f.iloc[1:]
            sym = str(f.iloc[0].ticker)
            now = datetime.now(IST)                      # daily candles with oi_flag: [t, o, h, l, c, v, OI]
            j = self._get("history", {"symbol": sym, "resolution": "D", "date_format": 1, "cont_flag": 1, "oi_flag": 1,
                                      "range_from": (now - timedelta(days=7)).strftime("%Y-%m-%d"),
                                      "range_to": now.strftime("%Y-%m-%d")})
            c = [x for x in (j.get("candles") or []) if len(x) >= 7]
            if len(c) < 2 or not c[-2][6]:
                return None
            return round((c[-1][6] / c[-2][6] - 1) * 100, 1), round((c[-1][4] / c[-2][4] - 1) * 100, 2)
        except Exception:
            return None

    def fut_vwap(self, name, today):
        """VWAP of the near index future today, or None. Its last price is left in self.fut_last."""
        self.fut_last = None
        try:
            m = master("NSE_FO")
            f = m[(m.und == name) & (m.ticker.astype(str).str.endswith("FUT"))].copy()
            f["exp"] = pd.to_datetime(pd.to_numeric(f.expiry, errors="coerce"), unit="s", utc=True).dt.tz_convert(IST).dt.date
            f = f[f.exp >= today].sort_values("exp")
            df = self.history(str(f.iloc[0].ticker), 5, 0)
            df = df[df.t.dt.date == today]
            if not len(df) or df.v.sum() <= 0:
                return None
            self.fut_last = float(df.c.iloc[-1])
            return float((df.c * df.v).sum() / df.v.sum())
        except Exception:
            return None


def mcx_contract(sym):
    """(option_expiry 'YYYY-MM-DD', registered future id, future ticker) for an MCX commodity like GOLDM."""
    m = master("MCX_COM")
    today = datetime.now(IST).date()
    r = m[m.und == sym].copy()
    r["exp"] = pd.to_datetime(pd.to_numeric(r.expiry, errors="coerce"), unit="s", utc=True).dt.tz_convert(IST).dt.date
    o = r[r.otype.isin(["CE", "PE"]) & (r.exp >= today)].sort_values("exp")
    first = o.iloc[0]
    fut = r[(r.scrip.astype(str) == str(first.und_scrip)) & r.ticker.astype(str).str.endswith("FUT")]
    if fut.empty:
        fut = r[r.ticker.astype(str).str.endswith("FUT") & (r.exp >= first.exp)].sort_values("exp")
    ft = str(fut.iloc[0].ticker)
    return str(first.exp), register(ft), ft
