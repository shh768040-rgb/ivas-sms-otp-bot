import hmac
import hashlib
import os
import time
import json
import logging
import threading
from flask import Flask, request, abort, jsonify
import requests

# ---------- Config ----------
IVAS_SECRET   = os.environ.get("IVAS_WEBHOOK_SECRET", "").encode()
TG_TOKEN      = os.environ.get("TG_TOKEN", "")
TG_CHAT       = os.environ.get("TG_CHAT", "")
LOG_LEVEL     = os.environ.get("LOG_LEVEL", "INFO").upper()

logging.basicConfig(
    level=LOG_LEVEL,
    format="%(asctime)s [%(levelname)s] %(message)s"
)
log = logging.getLogger("ivas-tg")

app = Flask(__name__)

# In-memory dedupe (fine for free tier; resets on restart)
_seen_ids = set()
_seen_lock = threading.Lock()

# ---------- Helpers ----------
def verify_signature(raw: bytes, ts: str, sig: str) -> bool:
    """Verify iVAS HMAC-SHA256 signature."""
    if not IVAS_SECRET:
        log.error("IVAS_WEBHOOK_SECRET not set!")
        return False
    if not ts or not sig:
        return False
    try:
        ts_int = int(ts)
    except ValueError:
        return False
    if abs(time.time() - ts_int) > 300:  # 5-minute window
        log.warning("Timestamp too old/new: %s", ts)
        return False
    expected = "sha256=" + hmac.new(
        IVAS_SECRET, ts.encode() + b"." + raw, hashlib.sha256
    ).hexdigest()
    return hmac.compare_digest(expected, sig)


def format_message(data: dict) -> str:
    """Build a readable Telegram message from a message.received payload."""
    return (
        f"📩 {data.get('number', '?')}  ({data.get('range_name', '?')})\n"
        f"From: {data.get('source', '?')}\n"
        f"{data.get('message', '')}\n"
        f"{data.get('received_at', '')[11:19]} UTC · "
        f"{data.get('rate', '?')} {data.get('currency', '')}"
    )


def format_event(event_name: str, data: dict) -> str:
    """Format any event type for Telegram."""
    if event_name == "message.received":
        return format_message(data)

    if event_name in ("number.assigned", "number.removed"):
        verb = "➕ Number assigned" if event_name == "number.assigned" else "➖ Number removed"
        return (
            f"{verb}\n"
            f"Number: {data.get('number')}\n"
            f"Range: {data.get('range_name')}\n"
            f"At: {data.get('at')}"
        )

    if event_name == "earnings.daily":
        earnings = ", ".join(f"{v} {k}" for k, v in data.get("earnings", {}).items())
        return (
            f"💰 Daily earnings — {data.get('date')}\n"
            f"Messages: {data.get('messages')} "
            f"(A2P: {data.get('a2p_messages')}, P2P: {data.get('p2p_messages')})\n"
            f"Earnings: {earnings}"
        )

    # Fallback
    return f"📬 {event_name}\n{json.dumps(data, indent=2)[:1500]}"


def send_telegram(text: str) -> bool:
    if not TG_TOKEN or not TG_CHAT:
        log.error("TG_TOKEN or TG_CHAT not set!")
        return False
    try:
        r = requests.post(
            f"https://api.telegram.org/bot{TG_TOKEN}/sendMessage",
            data={"chat_id": TG_CHAT, "text": text},
            timeout=10,
        )
        if not r.ok:
            log.error("Telegram error %s: %s", r.status_code, r.text[:300])
            return False
        return r.json().get("ok", False)
    except Exception as e:
        log.exception("Telegram send failed: %s", e)
        return False


def process_event(event: dict):
    """Do the slow work AFTER we've already replied 200 to iVAS."""
    name = event.get("event", "")
    data = event.get("data", {})
    text = format_event(name, data)
    ok = send_telegram(text)
    log.info("Forwarded %s -> Telegram ok=%s", name, ok)


# ---------- Routes ----------
@app.get("/")
def index():
    return jsonify(
        status="ok",
        service="ivas-telegram-webhook",
        secret_configured=bool(IVAS_SECRET),
        telegram_configured=bool(TG_TOKEN and TG_CHAT),
    )


@app.get("/health")
def health():
    return "ok", 200


@app.post("/ivas-webhook")
def ivas_webhook():
    raw = request.get_data()               # raw body, not request.json
    ts  = request.headers.get("X-IVAS-Timestamp", "")
    sig = request.headers.get("X-IVAS-Signature", "")

    if not verify_signature(raw, ts, sig):
        log.warning("Signature check failed")
        abort(401)

    try:
        event = json.loads(raw)
    except json.JSONDecodeError:
        abort(400)

    event_id = event.get("id") or request.headers.get("X-IVAS-Delivery", "")

    # Dedupe
    with _seen_lock:
        if event_id and event_id in _seen_ids:
            log.info("Duplicate event %s, ignoring", event_id)
            return "", 200
        if event_id:
            _seen_ids.add(event_id)
            # Prevent unbounded growth
            if len(_seen_ids) > 10000:
                _seen_ids.clear()

    # Reply first, then forward in a background thread
    threading.Thread(target=process_event, args=(event,), daemon=True).start()
    return "", 200


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port)