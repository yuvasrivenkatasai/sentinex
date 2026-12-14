"""Telegram alerts via the Bot API (plain HTTPS, uses `requests`).

Setup: talk to @BotFather -> /newbot -> copy the token -> set it as TELEGRAM_BOT_TOKEN
(environment variable, or edit config.py). Users then link their own chat from the dashboard.
"""
import threading
import requests
import config

API = "https://api.telegram.org/bot{token}/{method}"
_me = {}


def configured():
    return bool(config.TELEGRAM_BOT_TOKEN)


def _call(method, **kw):
    files = kw.pop("files", None)
    r = requests.post(API.format(token=config.TELEGRAM_BOT_TOKEN, method=method),
                      data=kw, files=files, timeout=15)
    data = r.json()
    if not data.get("ok"):
        raise RuntimeError(data.get("description", "Telegram error"))
    return data["result"]


def bot_username():
    if "u" not in _me and configured():
        try:
            _me["u"] = _call("getMe")["username"]
        except Exception as e:
            print("[SENTINEX] Telegram getMe failed:", e)
            return None
    return _me.get("u")


def find_chat_for_code(code):
    """User pressed Start with `/start <code>` in the bot -> return that chat id (or None)."""
    updates = _call("getUpdates", limit=100)
    for u in reversed(updates):
        m = u.get("message") or {}
        if (m.get("text") or "").strip() == f"/start {code}":
            return str(m["chat"]["id"])
    return None


def send_message(chat_id, text):
    return _call("sendMessage", chat_id=chat_id, text=text, parse_mode="HTML", disable_web_page_preview="true")


def send_alert(chat_id, caption, jpeg=None):
    """Photo + caption when a snapshot exists, otherwise plain text."""
    if jpeg:
        return _call("sendPhoto", chat_id=chat_id, caption=caption, parse_mode="HTML",
                     files={"photo": ("alert.jpg", jpeg, "image/jpeg")})
    return send_message(chat_id, caption)


def send_async(chat_id, caption, jpeg=None):
    """Fire-and-forget so the ESP32 never waits on Telegram."""
    def run():
        try:
            send_alert(chat_id, caption, jpeg)
        except Exception as e:
            print("[SENTINEX] Telegram send failed:", e)
    threading.Thread(target=run, daemon=True).start()
