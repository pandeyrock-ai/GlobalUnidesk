# WhatsApp AI Agent

Answers customers on WhatsApp from your business knowledge, saves and scores leads, books calls through Cal.com, and passes the chat to you when a person is needed.

## 1. Run locally
```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
cp .env.example .env          # fill in the keys
.venv/bin/python -m pytest -q # offline tests
.venv/bin/python cli.py       # chat in the terminal (needs OPENROUTER_API_KEY only)
```

## 2. Connect WhatsApp (Meta test number)
1. developers.facebook.com → My Apps → Create app → type **Business** → add the **WhatsApp** product.
2. WhatsApp → API Setup: copy the **Phone number ID** and **temporary access token** into `.env`. Add your own mobile under "To" as a test recipient.
3. App settings → Basic: copy the **App secret** to `WHATSAPP_APP_SECRET`.
4. Choose any random `WHATSAPP_VERIFY_TOKEN`.
5. Start the server and a tunnel:
   ```bash
   .venv/bin/uvicorn app.main:app --port 8000
   cloudflared tunnel --url http://localhost:8000   # or: ngrok http 8000
   ```
6. WhatsApp → Configuration → Webhook: callback URL `https://<tunnel>/webhook`, the same verify token → Verify → subscribe to **messages**.
7. Message the test number from your phone.

## 3. Go live (VPS)
Easiest: run `deploy/install.sh` (one command; works next to an existing nginx/Apache/Caddy website and sets up HTTPS for the bot subdomain):
```bash
curl -fsSL https://raw.githubusercontent.com/<user>/whatsapp-ai-agent/main/deploy/install.sh | sudo bash -s bot.yourdomain.com https://github.com/<user>/whatsapp-ai-agent.git
```
For a fresh server with no website, `deploy/setup.sh` also works. Update the Meta webhook URL to `https://bot.yourdomain.com/webhook`.

## Permanent access token
The token on WhatsApp → API Setup expires after about 24 hours. For a bot that keeps working, use a System User token, which does not expire:
1. Open business.facebook.com/settings → Users → **System users** → **Add**. Give it a name and the **Admin** role.
2. Select the system user → **Assign assets**: your **App** (full control) and your **WhatsApp account** (full control).
3. Click **Generate new token** → pick your app → expiry **Never** → tick `whatsapp_business_messaging` and `whatsapp_business_management` → Generate, and copy the token.
4. On the server, put it in `/opt/whatsapp-ai-agent/.env` as `WHATSAPP_TOKEN=EAA...`, then run `sudo systemctl restart whatsapp-agent`.

If the token stops working, the bot logs `Meta rejected WHATSAPP_TOKEN` (see `journalctl -u whatsapp-agent`).

## Handoff
When the bot hands off, you get an alert on `OWNER_WHATSAPP_NUMBER` and the bot stops replying to that customer. Send `resume <number>` from your number to give the chat back to the bot.

## Files
- `knowledge/business.md`: everything the bot knows. Edit it, and changes apply on the next message.
- `app/agent.py`: prompt rules and tools · `app/main.py`: webhook · `app/whatsapp.py` · `app/calcom.py` · `app/store.py` (SQLite in `data/`)
