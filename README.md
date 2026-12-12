# OI Alert Bot (Pavan)

Har 5 minute (9:20–3:25, Mon–Fri) saare F&O stocks scan karta hai aur Telegram pe alert bhejta hai.
Universe = NSE ki latest bhavcopy ke saare stock options (koi haath ki list nahi).

## Alerts

| Alert | Matlab |
|---|---|
| 👀 TAIYAAR | Price badi OI wall se 0.6% door, volume 2x+. Dhan pe price alert laga lo. |
| 🔼 / 🔻 ENTRY | Call wall (CE) / put wall (PE) kal ke close aur LTP ke beech tooti; VWAP sahi side; Nifty se 0.8%+ aage/peeche; day range ke upar/neeche wale hisse mein; volume 1.5x+. |
| 🕳️ / 🚀 AIR POCKET | Move ke direction mein koi wall hi nahi (PI Industries 11 Dec). Hamesha RUNNER. |
| ✅ T1 | Aadha book karo, stop entry pe. |
| 🎯 agli wall | Zyada hissa book; wall tooti to runner agli wall tak (wall-to-wall). |
| 🛑 EXIT | 5-min close stop ke paar. |
| ⚠️ OI SHIFT | (Dhan secrets ho to) price ke just aage wali strike pe OI 20%+ badha → profit book (Pidilite rule). |
| ⏰ 3:10 | Saare intraday trade band. |

**RUNNER** = agli wall 5%+ door ya koi wall nahi → aadha T1 pe, baaki trail (15-min structure).
**SCALP** = agli wall 3–5% → T1 aur agli wall pe book.
Agli wall 3% se kam → ENTRY alert nahi aata.

Ek run mein max 2 ENTRY aur 3 TAIYAAR (sabse strong pehle). Ek stock + side pe ek hi khula trade.


## Index (NIFTY, BANKNIFTY, SENSEX)
OI walls Dhan live chain se aati hain (token na ho to kal ki bhavcopy se; SENSEX sirf Dhan se).
ENTRY tab: wall tooti + VWAP sahi side + live OI us strike pe badh na raha ho + agli wall tak kam se kam
60 (Nifty) / 150 (BankNifty) / 200 (Sensex) point aur reward >= risk. Expiry ke din agla expiry suggest hota hai.
Ek index pe ek hi khula trade.

## 💥 Gamma blast (expiry ke din, alag workflow)
14:38 IST pe chalta hai; agar aaj NIFTY/BANKNIFTY/SENSEX ki expiry nahi to turant band. Expiry ho to har 1 minute
(Dhan live OI + premium): 2:45–3:15 entry, 3:20 sab exit. Trigger: 2 one-minute close badi OI wall ke paar,
us strike ka OI −10% (writers bhaag rahe), doosri side fresh writing +10%, agli wall tak room
(NIFTY 40 / BANKNIFTY 100 / SENSEX 120 point). Strike: sabse paas ka OTM, premium ~0.01–0.06% of index (NIFTY ~₹3–15).
Exit: 3x aadha, 5x poora, −50% SL, 10 min mein chaal nahi to bahar, 3:20 exit. Dhan token ke bina nahi chalta.

## Saare numbers `common.py` ke upar hain
WALL_FRAC 0.40 · REL_STRENGTH 0.8 · DAY_VOL 1.5 · RUNNER_ROOM 5 · SCALP_ROOM 3 · AIR_MOVE 2.5 · OI_JUMP 0.20

## Secrets (repo → Settings → Secrets and variables → Actions)
`TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`, optional `DHAN_CLIENT_ID`, `DHAN_ACCESS_TOKEN`.
Tokens kabhi code ya chat mein mat daalna.

## Scorecard
Har din ke alerts `state/day_YYYY-MM-DD.json` mein save hote hain (weekly review ke liye).

## Limits
- GitHub ka 5-min schedule kabhi 5–10 min late chal sakta hai.
- Price data Yahoo se (thoda delay ho sakta hai). OI walls kal ki bhavcopy se; live OI sirf Dhan secrets ke saath.
- Personal use only. Doosron ko signal dene ke liye SEBI RA registration chahiye. Not financial advice.
