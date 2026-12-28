"""FYERS daily login through Telegram (SEBI rule: 2FA once every trading day; refresh tokens are disabled).

Flow (all automatic except the login itself):
  1. From 8:30 IST on a weekday, if there is no valid token for today, the bot sends a Telegram message
     with the FYERS login link.
  2. Pavan opens it, logs in to FYERS himself (PIN / OTP - his own 2FA) and sends the page address he lands on
     (it contains auth_code=...) back to the bot in Telegram. Sending /login asks for a fresh link.
  3. tick() picks that message up, swaps the auth_code for an access token (valid till 6:30 AM next day),
     and stores it ENCRYPTED in state/fyers_auth.json (key = derived from the FYERS app secret, a GitHub secret).

Secrets: FYERS_APP_ID (e.g. ABCD1234-100), FYERS_SECRET (app secret), FYERS_REDIRECT (redirect URL set in the app).
Run: python fyers_auth.py tick   (from the always-running crypto loop, every 5 minutes)
"""
import base64
import hashlib
import os
import re
import secrets
import sys
import time
from datetime import datetime, timedelta
from urllib.parse import quote

import requests

from common import IST, load, save, telegram

API = "https://api-t1.fyers.in/api/v3"
DEFAULT_REDIRECT = "https://trade.fyers.in/api-login/redirect-uri/index.html"
FILE = "fyers_auth.json"


def _env(k):
    return "".join((os.environ.get(k) or "").split())


def _fernet():
    from cryptography.fernet import Fernet
    key = hashlib.sha256(("oi-bot|" + _env("FYERS_SECRET")).encode()).digest()
    return Fernet(base64.urlsafe_b64encode(key))


def _clean(text):
    for s in (_env("FYERS_SECRET"), _env("FYERS_APP_ID")):
        if s:
            text = text.replace(s, "***")
    return re.sub(r"eyJ[\w\-\.=]+", "***", text)


def token():
    """Today's access token, or None. Valid from the login until 6:30 AM the next day."""
    if not (_env("FYERS_APP_ID") and _env("FYERS_SECRET")):
        return None
    st = load(FILE, {})
    now = datetime.now(IST)
    if not st.get("enc") or not st.get("at"):
        return None
    at = datetime.fromisoformat(st["at"])
    cutoff = now.replace(hour=6, minute=30, second=0, microsecond=0)       # tokens die at 6:30 AM
    if now < cutoff:
        cutoff -= timedelta(days=1)
    if at < cutoff:
        return None
    try:
        return _fernet().decrypt(st["enc"].encode()).decode()
    except Exception:
        return None


def login_link(st):
    state = secrets.token_hex(6)
    st["state"] = state
    redirect = _env("FYERS_REDIRECT") or DEFAULT_REDIRECT
    return (f"{API}/generate-authcode?client_id={quote(_env('FYERS_APP_ID'))}"
            f"&redirect_uri={quote(redirect, safe='')}&response_type=code&state={state}")


def send_link(st, why=""):
    link = login_link(st)
    st["link_sent"] = datetime.now(IST).isoformat(timespec="seconds")
    telegram("🔑 FYERS LOGIN (roz ek baar)" + (f" — {why}" if why else "") + "\n"
             "1. Ye link kholo aur FYERS mein login karo (PIN/OTP):\n" + link + "\n"
             "2. Login ke baad jis page pe pahuncho, uska POORA address copy karke yahin bhej do "
             "(usme auth_code=... hota hai).\n"
             "Naya link chahiye to /login bhejo.")


def exchange(code):
    app, sec = _env("FYERS_APP_ID"), _env("FYERS_SECRET")
    r = requests.post(f"{API}/validate-authcode", timeout=30,
                      json={"grant_type": "authorization_code",
                            "appIdHash": hashlib.sha256(f"{app}:{sec}".encode()).hexdigest(), "code": code})
    j = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
    if j.get("s") != "ok" or not j.get("access_token"):
        raise RuntimeError(_clean(f"HTTP {r.status_code} {j.get('code')} {j.get('message') or r.text[:120]}"))
    return j["access_token"]


def _updates(st, wait):
    tok = os.environ.get("TELEGRAM_BOT_TOKEN")
    if not tok:
        return []
    try:
        r = requests.get(f"https://api.telegram.org/bot{tok}/getUpdates", timeout=wait + 15,
                         params={"offset": st.get("tg_offset", 0), "timeout": wait, "allowed_updates": '["message"]'})
        res = r.json().get("result", [])
    except Exception:
        return []
    if res:
        st["tg_offset"] = res[-1]["update_id"] + 1
    chats = {c.strip() for c in (os.environ.get("TELEGRAM_CHAT_ID") or "").replace(";", ",").split(",") if c.strip()}
    out = []
    for u in res:
        m = u.get("message") or {}
        if str((m.get("chat") or {}).get("id")) in chats:      # only Pavan's own chat(s)
            out.append(m.get("text") or "")
    return out


def tick(budget=None):
    """Poll Telegram for a login reply until ~20 s before the next 5-minute slot. Sends the link once a day."""
    if not (_env("FYERS_APP_ID") and _env("FYERS_SECRET")):
        return
    now = datetime.now(IST)
    st = load(FILE, {})
    have = token() is not None
    in_window = now.weekday() < 5 and (8 * 60 + 30) <= now.hour * 60 + now.minute <= (15 * 60)
    if not have and in_window and str(st.get("link_sent", ""))[:10] != str(now.date()):
        send_link(st)
        save(FILE, st)
    if budget is None:
        budget = 300 - (time.time() % 300) - 25
    end = time.time() + max(5, budget)
    while time.time() < end:
        texts = _updates(st, int(min(40, max(1, end - time.time()))))
        for t in texts:
            if t.strip().lower().startswith("/login"):
                send_link(st, "naya link")
                continue
            m = re.search(r"auth_code=([^&\s]+)", t) or re.fullmatch(r"\s*(eyJ[\w\-\.=]+)\s*", t)
            if not m:
                continue
            try:
                at = exchange(m.group(1))
                st["enc"] = _fernet().encrypt(at.encode()).decode()
                st["at"] = datetime.now(IST).isoformat(timespec="seconds")
                telegram("✅ FYERS login ho gaya — aaj ka live data chalu (kal subah 6:30 tak).")
            except Exception as e:
                telegram("❌ FYERS login fail: " + _clean(str(e))[:150] + "\n/login bhejke dobara try karo.")
        save(FILE, st)
        if token() is not None and not texts:
            break
    save(FILE, st)


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "link":
        s = load(FILE, {}); send_link(s, "manual"); save(FILE, s)
    else:
        tick()
