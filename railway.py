"""🚆 RAILWAY WATCH (Jan, before the Union Budget ~1 Feb).
Study 2018-2026 (11 railway stocks): pre-budget run (26 Dec-31 Jan) came in 4 of 9 years, only when the sector was
already trending; budget day fell 7 of 9 years (avg -2.6%), February fell 8 of 9 years (avg -8.6%).
So: only take railway names that break out on their own chart in January, and EXIT before the budget."""
import time
from datetime import date, time as dtime
from common import _yahoo, fmt, load, save

RAIL = ["IRFC", "RVNL", "IRCON", "RAILTEL", "IRCTC", "TITAGARH", "TEXRAIL", "JWL", "RITES", "BEML", "CONCOR"]
START, LAST_ENTRY, EXIT_DAY = date(2027, 1, 1), date(2027, 1, 27), date(2027, 1, 29)   # budget 1 Feb 2027 (Mon)


def run(now, st, msgs):
    today = now.date()
    if not (START <= today <= EXIT_DAY):
        return
    rw = st.setdefault("railway", {})
    if today == START and not rw.get("intro"):
        rw["intro"] = True
        msgs.append("🚆 RAILWAY WATCH shuru (1–29 Jan)\n" + ", ".join(RAIL) +
                    "\nSirf apne chart pe breakout dene wale railway stock ka alert aayega (3:15 PM).\n"
                    "Budget (~1 Feb) se pehle 29 Jan ko bahar nikalne ki yaad aayegi — 9 mein se 8 saal budget ke baad gire.")
    if today == EXIT_DAY and dtime(9, 30) <= now.time() and not rw.get("exit"):
        rw["exit"] = True
        book = load("swing.json", {"open": [], "closed": []})
        mine = [t["sym"] for t in book["open"] if t.get("source") == "railway"]
        msgs.append("⏰ RAILWAY WATCH — BUDGET SE PEHLE BAHAR NIKLO\n"
                    + (("Khule railway trades: " + ", ".join(mine) + "\n") if mine else "")
                    + "Budget ke din 9 mein se 7 saal aur Feb mein 9 mein se 8 saal railway stocks gire (Feb avg −8.6%).\n"
                      "Options budget ke din bilkul hold mat karo.\nYe financial advice nahi hai.")
        return
    if today > LAST_ENTRY or rw.get("scan") == str(today) or not (dtime(15, 12) <= now.time() <= dtime(15, 25)):
        return
    rw["scan"] = str(today)
    book = load("swing.json", {"open": [], "closed": []})
    lines = []
    for s in RAIL:
        d = _yahoo(s, "1y", "1d")
        time.sleep(0.2)
        if d is None or len(d) < 60 or d.t.iloc[-1].date() != today:
            continue
        x, prev = d.iloc[-1], d.iloc[:-1]
        lvl = prev.c.iloc[-20:].max()
        hh50 = prev.h.iloc[-50:].max()
        volx = x.v / max(prev.v.iloc[-20:].mean(), 1)
        pos = (x.c - x.l) / max(x.h - x.l, 1e-9)
        if x.c > lvl and volx >= 1.5 and pos >= 0.6:
            tag = "50-din high bhi toda" if x.c > hh50 else "20-din high close toda"
            lines.append(f"• {s} — {fmt(x.c)} · {tag} · volume {volx:.1f}x\n"
                         f"  SL {fmt(min(lvl * 0.98, x.c * 0.95))} · Target +10% {fmt(x.c * 1.10)} · 29 Jan tak bahar")
            if not any(t["sym"] == s for t in book["open"]):
                book["open"].append({"sym": s, "date": str(today), "entry": round(float(x.c), 2),
                                     "stop": round(float(min(lvl * 0.98, x.c * 0.95)), 2), "target": round(float(x.c) * 1.10, 2),
                                     "level": round(float(lvl), 2), "source": "railway"})
    if lines:
        save("swing.json", book)
        from common import SIMPLE
        if SIMPLE:
            msgs.append("🟢 CALL LO — Railway (budget se pehle, 29 Jan tak bahar)\n" + "\n".join(lines)
                        + "\n(SL/Target = share ka daam, option ka nahi)")
            return
        msgs.append("🚆 RAILWAY WATCH — BREAKOUT (3:15 PM)\n" + "\n".join(lines) +
                    "\nRetest aaya to ⭐ RETEST ALERT bhi aayega.\nBudget se pehle tezi 9 mein se sirf 4 saal aayi — chhoti quantity.\nYe financial advice nahi hai.")
