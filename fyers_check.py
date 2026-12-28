"""One-off check after a FYERS login: index chain, near future VWAP, a stock chain, MCX chain -> Telegram."""
from datetime import datetime

import commodity as C_
import mypos
from common import IST, Dhan, telegram
import index_oi

d = Dhan()
out = [f"🔧 FYERS data check {datetime.now(IST):%H:%M} — source: {'FYERS' if getattr(d, 'fyers', False) else 'Dhan'} · login {'✅' if d.ok else '❌'}"]
if d.ok:
    for name in ("NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY"):
        try:
            spot, ch = mypos.chain(d, name, None)
            k = ch.ce.idxmax(); p = ch.pe.idxmax()
            out.append(f"{name}: spot {spot:,.0f} · {len(ch)} strikes · CE wall {k:,.0f} ({ch.ce.max()/1e5:.1f}L) · PE wall {p:,.0f} ({ch.pe.max()/1e5:.1f}L)")
        except Exception as e:
            out.append(f"{name}: ❌ {d._clean(str(e))[:120]}")
    try:
        v = index_oi.fut_vwap(d, "NIFTY", datetime.now(IST).date())
        out.append(f"NIFTY fut VWAP: {v:,.1f}" if v else "NIFTY fut VWAP: (aaj ka data nahi / market band)")
    except Exception as e:
        out.append(f"fut VWAP ❌ {d._clean(str(e))[:120]}")
    try:
        spot, ch = mypos.chain(d, "RELIANCE", None)
        out.append(f"RELIANCE: spot {spot:,.1f} · {len(ch)} strikes ✅")
    except Exception as e:
        out.append(f"RELIANCE ❌ {d._clean(str(e))[:120]}")
    m = C_.scrip_master()
    for sym in C_.COMMS:
        try:
            oexp, fid, fsym = C_.contracts(m, sym)
            spot, ch = C_.chain(d, fid, oexp)
            cd = C_.candles(d, fid)
            out.append(f"{sym}: {fsym} opt {oexp} · {len(ch)} strikes · candles {len(cd)} ✅")
        except Exception as e:
            out.append(f"{sym} ❌ {d._clean(str(e))[:120]}")
else:
    out.append(d.err or "")
print("\n".join(out))
telegram("\n".join(out))
