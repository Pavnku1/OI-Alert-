"""Crypto PAPER-trading agent (no real money, no exchange account). BTC & ETH USDT perpetuals, OKX public data.

Strategy (picked on Dec24-Dec25 data, checked on Dec25-Dec26 out-of-sample):
  daily UTC candles · LONG when close > 30-day high AND close > EMA200 · SHORT when close < 30-day low AND close < EMA200
  stop-loss 2 x ATR(14) (checked on hourly highs/lows) · exit on daily close below 15-day low (long) / above 15-day high (short)
  risk 2% of paper equity per trade · leverage cap 3x · fees+slippage 0.07%/side · funding ~0.03%/day
Runs every 4 hours from GitHub Actions; state in state/crypto.json; every action goes to Telegram.
"""
import json
import os
from datetime import datetime, timezone

import numpy as np
import pandas as pd
import requests

from common import STATE, IST, SIMPLE
from common import telegram as _tg


def telegram(text):
    if SIMPLE:
        print(text); return
    _tg(text)

INST = {"BTC": "BTC-USDT-SWAP", "ETH": "ETH-USDT-SWAP"}
EMA, ATRK, RISK, MAXLEV = 200, 2.0, 0.02, 3.0
COST, FUND_DAY = 0.0007, 0.0003
START_EQ = 2000.0
# two paper books run side by side: slow daily trend (few trades) and 4-hour trend (more trades, bigger swings)
BOOKS = {
    "DAILY": {"bar": "1Dutc", "N": 30, "X": 15, "file": "crypto.json", "unit": "din", "tag": ""},
    # 20 Dec: Pavan switched the 4-hour book to 2-hour candles (4H record kept in state/crypto_4h.json)
    "2H":    {"bar": "2H", "N": 20, "X": 10, "file": "crypto_2h.json", "unit": "candle (2h)", "tag": " [2H]", "hours": 2},
}


def candles(inst, bar, limit=300):
    out, after = [], None
    while len(out) < limit:
        p = {"instId": inst, "bar": bar, "limit": 100}
        if after:
            p["after"] = after
        r = requests.get("https://www.okx.com/api/v5/market/history-candles", params=p, timeout=20).json()["data"]
        if not r:
            break
        out += r
        after = r[-1][0]
    d = pd.DataFrame(out, columns=["ts", "o", "h", "l", "c", "v", "vc", "vq", "conf"]).astype(float)
    d["t"] = pd.to_datetime(d.ts, unit="ms", utc=True)
    d = d.sort_values("t").drop_duplicates("t")
    return d[d.conf == 1][["t", "o", "h", "l", "c", "v"]].reset_index(drop=True)   # closed candles only


def indicators(d, N, X):
    d = d.copy()
    d["ema"] = d.c.ewm(span=EMA, adjust=False).mean()
    tr = np.maximum(d.h - d.l, np.maximum((d.h - d.c.shift()).abs(), (d.l - d.c.shift()).abs()))
    d["atr"] = tr.rolling(14).mean()
    d["hiN"], d["loN"] = d.h.shift(1).rolling(N).max(), d.l.shift(1).rolling(N).min()
    d["hiX"], d["loX"] = d.h.shift(1).rolling(X).max(), d.l.shift(1).rolling(X).min()
    return d


def inr(x):
    return f"₹{x:,.0f}"


def px(x):
    return f"{x:,.1f}" if x < 1000 else f"{x:,.0f}"


def close_pos(st, k, price, why, when, tag=""):
    p = st["pos"].pop(k)
    pnl = p["qty"] * (price - p["e"]) * p["side"] - p["qty"] * price * COST
    st["eq"] += pnl
    st["trades"].append({"k": k, "side": p["side"], "e": p["e"], "x": price, "t0": p["t"], "t1": when, "pnl": round(pnl, 2), "why": why})
    telegram(f"{'✅' if pnl > 0 else '🛑'} EXIT {k} {'LONG' if p['side'] == 1 else 'SHORT'} (paper){tag} — {why} @ {px(price)}\n"
             f"P&L: {'+' if pnl >= 0 else ''}{inr(pnl)} · Paper balance: {inr(st['eq'])}")


def run_book(name, b):
    N, X, tag = b["N"], b["X"], b["tag"]
    SFILE = os.path.join(STATE, b["file"])
    st = json.load(open(SFILE)) if os.path.exists(SFILE) else {"eq": START_EQ, "pos": {}, "trades": [], "last_day": {}, "fund_day": None}
    now = datetime.now(timezone.utc)
    first_run = not st["last_day"]
    for k, inst in INST.items():
        d = indicators(candles(inst, b["bar"], 300), N, X)
        h = candles(inst, "1H", 12)
        last = d.iloc[-1]
        day = str(last.t)
        p = st["pos"].get(k)
        # 1) stop-loss check on hourly bars since entry/last check
        if p:
            since = pd.Timestamp(p.get("checked", p["t"]))
            hh = h[h.t > since]
            for _, bar_ in hh.iterrows():
                if (p["side"] == 1 and bar_.l <= p["sl"]) or (p["side"] == -1 and bar_.h >= p["sl"]):
                    close_pos(st, k, p["sl"], "SL hit", str(bar_.t), tag)
                    p = None
                    break
            if p and len(hh):
                p["checked"] = str(hh.t.iloc[-1])
        # 2) once per new daily candle: trailing exit, then new entry
        if st["last_day"].get(k) != day:
            st["last_day"][k] = day
            if p:
                if (p["side"] == 1 and last.c < last.loX) or (p["side"] == -1 and last.c > last.hiX):
                    close_pos(st, k, float(last.c), f"{X}-{b['unit']} ka {'low' if p['side'] == 1 else 'high'} toota (trend khatam)", str(last.t), tag)
                    p = None
            if not p and not first_run and not np.isnan(last.atr):
                s = 1 if (last.c > last.hiN and last.c > last.ema) else -1 if (last.c < last.loN and last.c < last.ema) else 0
                if s:
                    e = float(last.c)
                    sl = e - ATRK * float(last.atr) * s
                    qty = min(st["eq"] * RISK / abs(e - sl), st["eq"] * MAXLEV / e)
                    st["eq"] -= qty * e * COST
                    st["pos"][k] = {"side": s, "e": e, "sl": sl, "qty": qty, "t": str(last.t), "checked": str(last.t + (pd.Timedelta(days=1) if b["bar"] == "1Dutc" else pd.Timedelta(hours=b.get("hours", 4))))}
                    lev = qty * e / st["eq"]
                    telegram(f"{'🟢 BUY' if s == 1 else '🔴 SELL'} {k} {'LONG' if s == 1 else 'SHORT'} (paper){tag} — @ {px(e)}\n"
                             f"Kyun: {N}-{b['unit']} ka {'high' if s == 1 else 'low'} toota, 200-{b['unit']} avg ke {'upar' if s == 1 else 'neeche'}\n"
                             f"SL: {px(sl)} · Target: koi fixed nahi, {X}-{b['unit']} {'low' if s == 1 else 'high'} pe exit\n"
                             f"Size: {inr(qty * e)} ({lev:.1f}x) · Risk: {inr(st['eq'] * RISK)}")
    # 3) funding once a day on open positions
    today = str(now.date())
    if st.get("fund_day") != today:
        for k, p in st["pos"].items():
            st["eq"] -= p["qty"] * p["e"] * FUND_DAY
        st["fund_day"] = today
    if first_run:
        lines = []
        for k, inst in INST.items():
            d = indicators(candles(inst, b["bar"], 300), N, X); r = d.iloc[-1]
            trend = f"UPTREND (200-{b['unit']} avg ke upar)" if r.c > r.ema else f"DOWNTREND (200-{b['unit']} avg ke neeche)"
            lines.append(f"{k} {px(r.c)} · {trend}\n  LONG tab jab > {px(r.hiN)} · SHORT tab jab < {px(r.loN)}")
        when = "Daily candle (5:30 AM IST) pe faisla" if b["bar"] == "1Dutc" else f"Har {b.get('hours', 4)}-ghante candle pe faisla"
        telegram(f"🪙 Crypto PAPER agent{tag} shuru — balance ₹2,000 (nakli)\n" + "\n".join(lines) +
                 f"\n{when}, har 4 ghante SL check.\n(Paper trading · Not financial advice)")
    # 4) Sunday weekly summary (first run after 5:30 AM IST on Sunday)
    ist = datetime.now(IST)
    wk = ist.strftime("%G-W%V")
    if ist.weekday() == 6 and st.get("summary_week") != wk:
        st["summary_week"] = wk
        tr = st["trades"]
        wins = sum(1 for t in tr if t["pnl"] > 0)
        open_txt = ", ".join(f"{k} {'LONG' if p['side'] == 1 else 'SHORT'} @ {px(p['e'])} (SL {px(p['sl'])})" for k, p in st["pos"].items()) or "koi nahi"
        telegram(f"📊 Crypto paper{tag} — hafte ka hisaab\nBalance: {inr(st['eq'])} (shuru ₹2,000, {(st['eq'] / START_EQ - 1) * 100:+.1f}%)\n"
                 f"Trades: {len(tr)} · Jeete: {wins}\nKhuli position: {open_txt}")
    json.dump(st, open(SFILE, "w"), indent=1, default=str)


def main():
    for name, b in BOOKS.items():
        try:
            run_book(name, b)
        except Exception as e:
            print(name, "error", repr(e)[:200])


if __name__ == "__main__":
    main()
