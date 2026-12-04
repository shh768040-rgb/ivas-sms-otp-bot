# iVAS → Telegram Webhook (Render.com)

## Deploy
1. Push this repo to GitHub.
2. On Render: New → Web Service → connect repo.
3. Runtime: Python 3.11+
4. Build: `pip install -r requirements.txt`
5. Start: `gunicorn app:app --bind 0.0.0.0:$PORT --workers 1 --threads 4 --timeout 30`
6. Set env vars (see below).

## Env vars
- `IVAS_WEBHOOK_SECRET` — from iVAS Webhooks page
- `TG_TOKEN` — from @BotFather
- `TG_CHAT` — your chat id (or -100... for group)
- `LOG_LEVEL` — INFO (default)

## iVAS setup
1. Webhook URL: `https://<your-app>.onrender.com/ivas-webhook`
2. Tick only `message.received` first.
3. Paste signing secret into `IVAS_WEBHOOK_SECRET`.
4. Press **Send test event** — check Telegram.
5. Toggle **Active**.

## Health
- `GET /` — config status
- `GET /health` — for uptime pingers