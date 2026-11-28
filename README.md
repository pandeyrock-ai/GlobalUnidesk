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
Copy the project to `/opt/whatsapp-ai-agent` with a filled `.env`, point a domain at the server, then run `sudo bash deploy/setup.sh your.domain.com`. Update the Meta webhook URL to `https://your.domain.com/webhook`. Use a **permanent System User token** (Business Settings → System users) instead of the 24-hour token.

## Handoff
When the bot hands off, you get an alert on `OWNER_WHATSAPP_NUMBER` and the bot stops replying to that customer. Send `resume <number>` from your number to give the chat back to the bot.

## Files
- `knowledge/business.md`: everything the bot knows. Edit it, and changes apply on the next message.
- `app/agent.py`: prompt rules and tools · `app/main.py`: webhook · `app/whatsapp.py` · `app/calcom.py` · `app/store.py` (SQLite in `data/`)
