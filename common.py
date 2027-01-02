"""Shared helpers: time, NSE bhavcopy (OI walls + F&O universe), Yahoo candles, Dhan live OI, Telegram, state."""
import re
import io
import json
import os
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone, date
from urllib.parse import quote

import pandas as pd
import requests

IST = timezone(timedelta(hours=5, minutes=30))
UA = {"User-Agent": "Mozilla/5.0"}
ROOT = os.path.dirname(os.path.abspath(__file__))
STATE = os.path.join(ROOT, "state")
CACHE = os.path.join(ROOT, "cache")
os.makedirs(STATE, exist_ok=True)
os.makedirs(CACHE, exist_ok=True)

# --- the rulebook in numbers (see RULES.md) ---
WALL_FRAC = 0.40        # a strike is a "wall" if its OI >= 40% of the biggest OI on that side
RUNNER_ROOM = 5.0       # next wall >= 5% away (or none) -> RUNNER, hold half with trailing stop
SCALP_ROOM = 3.0        # next wall < 3% away -> TIGHT (not sent). (Was 5% on 14 Dec morning; back to 3% after review: 3 of 4 targets had 3-5% room)
MKT_FILTER = False      # trade only with Nifty direction (off by Pavan's choice)
MAX_CHG = 3.0           # 14 Dec review: skip if stock already moved >= 3% on the day at entry (chasing)
PAST_MIN, PAST_MAX = 0.8, 1.5   # 17 Dec review: price 0.8%..1.5% beyond the broken wall (0.8%+ hit target 58% vs 32%)
MAX_VOL = 3.0           # 17 Dec review: day volume > 3x normal = climax, 0 of 6 hit target -> skip (also for air pocket)
NEAR_PCT = 0.6          # "taiyaar raho" when price is within 0.6% of a wall
BREAK_VOL = 1.5         # break candle volume >= 1.5x normal 5-min volume
REL_STRENGTH = 0.8      # stock must beat (CE) / lag (PE) Nifty by >= 0.8%
DAY_VOL = 1.5          # today's volume must be >= 1.5x normal for this time of day
AIR_MOVE = 2.5         # AIR POCKET: stock >= 2.5% ahead/behind Nifty with no wall in the way
MAX_ENTRY = 2          # at most 2 new ENTRY alerts per 5-min run (best first)
MAX_NEAR = 3           # at most 3 TAIYAAR alerts per run
NEAR_VOL = 2.0         # TAIYAAR only when last-15-min volume >= 2x normal
OI_JUMP = 0.20          # live OI +20% at the strike just beyond price since entry -> "profit book"


def now_ist():
    return datetime.now(IST)


# ---------------------------------------------------------------- NSE bhavcopy
def bhavcopy(before=None, max_back=7):
    """Latest NSE F&O bhavcopy strictly before `before` (date). Returns (date, DataFrame)."""
    d = before or now_ist().date()
    for i in range(1, max_back + 1):
        day = d - timedelta(days=i)
        if day.weekday() >= 5:
            continue
        path = os.path.join(CACHE, f"bhav_{day:%Y%m%d}.csv")
        if os.path.exists(path):
            return day, pd.read_csv(path)
        url = f"https://archives.nseindia.com/content/fo/BhavCopy_NSE_FO_0_0_0_{day:%Y%m%d}_F_0000.csv.zip"
        try:
            r = requests.get(url, headers=UA, timeout=30)
            if r.status_code != 200:
                continue
            z = zipfile.ZipFile(io.BytesIO(r.content))
            df = pd.read_csv(z.open(z.namelist()[0]))
            df.to_csv(path, index=False)
            return day, df
        except Exception:
            continue
    raise RuntimeError("NSE bhavcopy not reachable")


def trading_days_between(a, b):
    n, d = 0, a
    while d < b:
        d += timedelta(days=1)
        if d.weekday() < 5:
            n += 1
    return n


def walls_from_bhav(bhav, today):
    """{symbol: {'expiry','ce':DataFrame,'pe':DataFrame,'ce_walls':[...],'pe_walls':[...],'lot':int}}"""
    o = bhav[bhav.FinInstrmTp == "STO"].copy()
    out = {}
    for s, g in o.groupby("TckrSymb"):
        exps = sorted(g.XpryDt.unique())
        exp = exps[0]
        if len(exps) > 1 and trading_days_between(today, date.fromisoformat(exp[:10])) <= 2:
            exp = exps[1]
        g = g[g.XpryDt == exp]
        ce = g[g.OptnTp == "CE"].sort_values("StrkPric")[["StrkPric", "OpnIntrst", "ChngInOpnIntrst"]]
        pe = g[g.OptnTp == "PE"].sort_values("StrkPric")[["StrkPric", "OpnIntrst", "ChngInOpnIntrst"]]
        if ce.empty or pe.empty:
            continue
        out[s] = {
            "expiry": exp,
            "ce": ce, "pe": pe,
            "ce_walls": ce[ce.OpnIntrst >= WALL_FRAC * ce.OpnIntrst.max()].StrkPric.tolist(),
            "pe_walls": pe[pe.OpnIntrst >= WALL_FRAC * pe.OpnIntrst.max()].StrkPric.tolist(),
            "lot": int(g.NewBrdLotQty.dropna().iloc[0]) if "NewBrdLotQty" in g and g.NewBrdLotQty.notna().any() else 0,
        }
    return out


# ---------------------------------------------------------------- Yahoo candles
def _yahoo(sym, rng, interval):
    t = sym if sym.startswith("^") else sym + ".NS"
    for host in ("query1", "query2"):
        try:
            r = requests.get(f"https://{host}.finance.yahoo.com/v8/finance/chart/{quote(t)}?range={rng}&interval={interval}",
                             headers=UA, timeout=20)
            if r.status_code != 200:
                continue
            res = r.json()["chart"]["result"][0]
            q = res["indicators"]["quote"][0]
            df = pd.DataFrame({"t": pd.to_datetime(res["timestamp"], unit="s", utc=True).tz_convert(IST).tz_localize(None),
                               "o": q["open"], "h": q["high"], "l": q["low"], "c": q["close"], "v": q["volume"]}).dropna()
            return df
        except Exception:
            time.sleep(0.3)
    return None


def candles(symbols, rng="5d", interval="5m", threads=8):
    out = {}

    def job(s):
        d = _yahoo(s, rng, interval)
        if d is not None and len(d):
            out[s] = d
    with ThreadPoolExecutor(threads) as ex:
        list(ex.map(job, symbols))
    return out


# ---------------------------------------------------------------- Dhan live OI (optional)
class DhanHQ:
    BASE = "https://api.dhan.co/v2"

    def __init__(self):
        # remove ALL whitespace / line breaks (tokens copied on phone/tab often break into two lines)
        self.cid = "".join((os.environ.get("DHAN_CLIENT_ID") or "").split())
        self.tok = "".join((os.environ.get("DHAN_ACCESS_TOKEN") or "").split())
        self.ok = bool(self.cid and self.tok)
        self._ids, self._last, self.err = None, 0.0, None

    def _post(self, path, body):
        wait = self._last + 3.2 - time.time()
        if wait > 0:
            time.sleep(wait)
        self._last = time.time()
        r = requests.post(self.BASE + path, json=body, timeout=20,
                          headers={"access-token": self.tok, "client-id": self.cid, "Content-Type": "application/json"})
        if r.status_code != 200:
            try:
                j = r.json()
                self.err = self._clean(f"HTTP {r.status_code} {j.get('errorCode') or j.get('status') or ''} {str(j.get('errorMessage') or j.get('remarks') or j.get('data') or '')[:120]}")
            except Exception:
                self.err = self._clean(f"HTTP {r.status_code} {r.text[:120]}")
            raise RuntimeError(self.err)
        return r.json().get("data", {})

    def _clean(self, text):
        """Never let a token or client ID reach a log or a Telegram message."""
        for secret in (self.tok, self.cid):
            if secret:
                text = text.replace(secret, "***")
        import re
        return re.sub(r"eyJ[\w\-\.=]+", "***", text)

    def eq_id(self, sym):
        if self._ids is None:
            path = os.path.join(CACHE, f"scrip_{now_ist():%Y%m%d}.csv")
            if not os.path.exists(path):
                r = requests.get("https://images.dhan.co/api-data/api-scrip-master.csv", timeout=60)
                open(path, "wb").write(r.content)
            m = pd.read_csv(path, low_memory=False)
            m = m[(m.SEM_EXM_EXCH_ID == "NSE") & (m.SEM_INSTRUMENT_NAME == "EQUITY")]
            if "SEM_SERIES" in m:
                m = m[m.SEM_SERIES == "EQ"]
            self._ids = dict(zip(m.SEM_TRADING_SYMBOL.str.upper(), m.SEM_SMST_SECURITY_ID.astype(int)))
        return self._ids.get(sym)

    def chain(self, sym, expiry):
        """{strike: (ce_oi, pe_oi)} live, or None."""
        if not self.ok:
            return None
        sid = self.eq_id(sym)
        if not sid:
            self.err = f"{sym} ka Dhan security ID nahi mila"
            return None
        for seg in ("NSE_FNO", "NSE_EQ"):
            try:
                d = self._post("/optionchain", {"UnderlyingScrip": int(sid), "UnderlyingSeg": seg, "Expiry": expiry[:10]})
                oc = d.get("oc") or {}
                if not oc:
                    self.err = f"{seg}: empty oc"
                if oc:
                    return {float(k): (int((v.get("ce") or {}).get("oi") or 0), int((v.get("pe") or {}).get("oi") or 0))
                            for k, v in oc.items()}
            except Exception as e:
                self.err = f"{seg}: {type(e).__name__}: {self._clean(str(e))[:150]}"
                continue
        return None


def Dhan():
    """Market-data source. 28 Dec 2026: Dhan Data API lapsed -> FYERS (free) when FYERS_APP_ID is set.
    Returns an object with the old Dhan interface (.ok, ._post, .eq_id, .chain, ._clean)."""
    if os.environ.get("FYERS_APP_ID"):
        from fyers_api import Fyers
        return Fyers()
    return DhanHQ()


# ---------------------------------------------------------------- SIMPLE mode (28 Dec, Pavan)
# "Alert nahi chahiye - bas call lo ya put lo, target, SL, aur index ke calls."
SIMPLE = True
DROP = ("👀 WATCH", "🎯 PAVAN SCORE", "💥 HERO-ZERO", "📌 POSITION", "✅ POSITION", "⚠️ WALL", "⚠️ SUPPORT",
        "🚆 RAILWAY WATCH shuru", "🌙", "🪙", "📊 Crypto", "📈 CHART")


# 31 Dec (Pavan ok): of the STOCK calls only LEADER 4H and KAMZOR 1H go to Telegram (index calls unchanged).
# 1 Jan: 15-min stock calls "(15M ·" came back; 2 Jan 2027 (Pavan): they and KAMZOR 1H PUT are recorded only again.
# The others keep running and are recorded in state/ for later review. Set MUTE_STOCK = False to get them back.
MUTE_STOCK = True
MUTED = ("(intraday", "(positional", "(POSITIONAL", "(swing,", "(retest,", "(KAMZOR 1H", "(15M ·", "Railway (")   # last three: 2 Jan 2027 (Pavan)
_STOCK_EXIT = re.compile(r"EXIT [A-Z0-9&\-]+ (CE|PE) ")     # index exits carry a strike between name and CE/PE


def keep(m):
    """SIMPLE mode: only trade calls (CALL LO / PUT LO) and their exits go to Telegram."""
    if not SIMPLE:
        return True
    first = m.lstrip().split("\n", 1)[0]
    if MUTE_STOCK and (any(k in first for k in MUTED) or "RETEST ALERT" in first or _STOCK_EXIT.search(first)):
        return False
    return not (first.startswith(DROP) or "HERO-ZERO" in first or "(paper)" in first or "PAVAN SCORE" in first)


def call_card(side, what, now_px, sl, t1, t2=None, hold=None, unit=""):
    """One format for every trade call. Levels are the UNDERLYING price (index / share / future), not the option."""
    ce = side == "CE"
    return (f"{'🟢 CALL LO' if ce else '🔴 PUT LO'} — {what}\n"
            f"Abhi{(' ' + unit) if unit else ''}: {fmt(now_px)}\n"
            f"SL: {fmt(sl)}\n"
            f"Target: {fmt(t1)}" + (f" → {fmt(t2)}" if t2 else "") + "\n"
            + (f"{hold}\n" if hold else "")
            + "(SL/Target = " + (unit or "index/share") + " ka daam, option ka nahi)")


# ---------------------------------------------------------------- Telegram
def telegram(text):
    tok = os.environ.get("TELEGRAM_BOT_TOKEN")
    chats = [c.strip() for c in (os.environ.get("TELEGRAM_CHAT_ID") or "").replace(";", ",").split(",") if c.strip()]
    if not (tok and chats):
        print("--- (no Telegram secrets; message below) ---\n" + text)
        return False
    for chat in chats:                        # TELEGRAM_CHAT_ID can hold several IDs: "123,456,-100789"
        for i in range(0, len(text), 3900):
            for k in range(3):                    # a failed send was lost silently before (31 Dec): try three times
                try:
                    r = requests.post(f"https://api.telegram.org/bot{tok}/sendMessage", timeout=20,
                                      data={"chat_id": chat, "text": text[i:i + 3900], "disable_web_page_preview": "true"})
                    if r.status_code == 200:
                        break
                    print("telegram HTTP", r.status_code)
                except Exception as e:
                    print("telegram error", type(e).__name__)      # never print the URL: it holds the token
                time.sleep(3 * (k + 1))
    return True


# ---------------------------------------------------------------- state
def load(name, default):
    p = os.path.join(STATE, name)
    try:
        return json.load(open(p))
    except Exception:
        return default


def save(name, obj):
    json.dump(obj, open(os.path.join(STATE, name), "w"), indent=1, default=str)


def fmt(x):
    if x is None:
        return "-"
    x = float(x)
    if x >= 100 and x.is_integer():
        return f"{x:,.0f}"
    return f"{x:,.0f}" if x >= 1000 else (f"{x:,.1f}" if x >= 100 else f"{x:,.2f}")
