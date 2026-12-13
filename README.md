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
Sirf expiry ke din (NIFTY Tue, SENSEX Thu, BANKNIFTY monthly), **2:55 PM pe EK message**: kaunsa option lena hai ya SKIP.
2:30 ka OI yaad rakhta hai; 2:55 pe 6 check: din ke avg se upar/neeche, 10 min momentum, din ke range mein position,
paas wali wall pe unwinding, doosri side fresh writing, PCR badlav. Side tabhi jab 4/6+ aur doosri side se 2 zyada.
Strike: sabse paas OTM, premium ~0.01–0.06% of index (NIFTY ~₹3–15). Plan: 3x target, −50% SL, 3:20 tak exit.
Dhan token zaroori.

## 🪙 Crypto PAPER agent (nakli paisa, koi exchange account nahi)
BTC/ETH perpetual, OKX public data, har 4 ghante. Daily candle: 30-din high/low breakout + 200-din avg ki disha,
SL 2×ATR, exit 15-din low/high pe, risk 2%/trade, max 3x. Backtest: Dec24–25 +1%, Dec25–26 +37%, max girawat ~7–12%.
Saath mein [4H] book: 4-ghante candle, 20/10 breakout (zyada trade ~2/hafta, girawat ~40% tak ho sakti hai).
Har entry/exit Telegram pe, Sunday ko hafte ka hisaab. State: state/crypto.json, state/crypto_4h.json

## 📌 Meri positions pe live OI (Dhan se, sirf padhna)
Har 5 minute INDmoney (secret INDSTOCKS_TOKEN, roz 7 AM ke baad naya) aur Dhan se open positions padhta hai (koi order nahi). OI Dhan ke live option chain se. Har open F&O position ke underlying ka live option chain:
- ⚠️ WALL BAN RAHI: price ke aage (4% tak) kisi strike pe aaj +20% fresh OI, aur wo badi OI ka 10%+ ho → profit book / SL tight
- ⚠️ WALL PAAS AAYI: sabse paas wali badi wall pehle se kareeb aa gayi (jaise 420 → 410)
- ⚠️ SUPPORT HAT RAHA: peeche ki badi wall ka OI −20% (writers bhaag rahe)
- 📌 POSITION MILI / ✅ POSITION BAND jab position khule/band ho

## 💥 HERO-ZERO chance (stock options)
Sirf un stocks pe jinpe bot pehle se nazar rakh raha hai (ENTRY/WATCH alert + aapki positions), monthly expiry se
4–10 trading din pehle. Dhan live chain: price badi call wall pe/paar, us wall ka OI −10%+ (writers bhaag rahe),
peeche put writing +10%+, agli wall 3%+ door. Suggest: pehla OTM strike jiska premium price ka 0.15–1% ho.
Target 3x/5x, expiry se 2 din pehle bahar. PE ulta. Backtest: aise option zyaadatar zero, ~10 mein 1 5x.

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
