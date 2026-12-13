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
        dhan_msg = f"ON ✅ (RELIANCE chain: {len(ch)} strikes)" if ch else f"❌ Dhan bola: {d.err}"
    except Exception as e:
        dhan_msg = f"❌ {type(e).__name__}: {d._clean(str(e))[:150]}"
import os, mypos
ind_msg = "secret nahi"
if os.environ.get("INDSTOCKS_TOKEN"):
    try:
        ind_msg = f"ON ✅ ({len(mypos.ind_positions())} open F&O positions)"
    except Exception as e:
        ind_msg = f"❌ {str(e)[:120]}"
telegram(f"INDmoney positions: {ind_msg}\n" + f"Client ID length {len(d.cid)}, token length {len(d.tok)}\n✅ OI Alert Bot connected.\nDhan live OI: {dhan_msg}\n(Not financial advice)")
