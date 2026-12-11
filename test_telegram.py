"""Run from GitHub Actions (workflow 'Test Telegram'): checks Telegram + Dhan live option chain."""
from datetime import date
from common import telegram, Dhan, bhavcopy, walls_from_bhav

d = Dhan()
dhan_msg = "OFF (secrets nahi mile)"
if d.ok:
    try:
        bday, bh = bhavcopy(date.today())
        W = walls_from_bhav(bh, date.today())
        ch = d.chain("RELIANCE", W["RELIANCE"]["expiry"])
        dhan_msg = f"ON ✅ (RELIANCE chain: {len(ch)} strikes)" if ch else "token/Data API problem ❌ (chain khaali)"
    except Exception as e:
        dhan_msg = f"error ❌ {type(e).__name__}"
telegram(f"✅ OI Alert Bot connected.\nDhan live OI: {dhan_msg}\n(Not financial advice)")
