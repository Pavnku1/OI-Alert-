"""Run once from GitHub Actions (workflow 'Test Telegram') to check the bot can message you."""
from common import telegram, Dhan
ok = Dhan().ok
telegram("✅ OI Alert Bot connected.\nDhan live OI: " + ("ON" if ok else "OFF (sirf bhavcopy OI)") + "\n(Not financial advice)")
