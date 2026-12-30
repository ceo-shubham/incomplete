import httpx
from config import TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID, DISCORD_WEBHOOK_URL

def send_telegram_alert(message: str) -> bool:
    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID:
        return False
    try:
        url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
        payload = {
            "chat_id": TELEGRAM_CHAT_ID,
            "text": message,
            "parse_mode": "Markdown"
        }
        r = httpx.post(url, json=payload, timeout=8.0)
        return r.status_code == 200
    except Exception as e:
        print(f"[Notifications] Telegram send failed: {e}")
        return False

def send_discord_alert(message: str) -> bool:
    if not DISCORD_WEBHOOK_URL:
        return False
    try:
        payload = {"content": message}
        r = httpx.post(DISCORD_WEBHOOK_URL, json=payload, timeout=8.0)
        return r.status_code in (200, 204)
    except Exception as e:
        print(f"[Notifications] Discord send failed: {e}")
        return False

def send_alert(title: str, details: str):
    full_message = f"🚨 *[Zenstro Voice Engine]* *{title}*\n\n{details}"
    print(f"\n[ALERT] {title}: {details}\n")
    
    tg_ok = send_telegram_alert(full_message)
    dc_ok = send_discord_alert(full_message)
    return tg_ok or dc_ok

def alert_max_failed_attempts(phone: str, client_name: str, attempts: int):
    title = f"Call Failed 3 Times: {phone}"
    details = (
        f"👤 Client: *{client_name}*\n"
        f"📞 Phone: `{phone}`\n"
        f"❌ Status: *{attempts} failed attempts (No Answer / Busy)*\n"
        f"⚠️ Action Required: Manual follow-up needed or WhatsApp message."
    )
    send_alert(title, details)

def alert_high_interest_reply(phone: str, client_name: str, reply_text: str, summary: str):
    title = f"🔥 New Client Lead Captured: {phone}"
    details = (
        f"👤 Client: *{client_name}*\n"
        f"📞 Phone: `{phone}`\n"
        f"📝 Summary: _{summary}_\n"
        f"💬 Full Reply: \"{reply_text}\"\n"
        f"🚀 View details in Zenstro Local Engine DB."
    )
    send_alert(title, details)
