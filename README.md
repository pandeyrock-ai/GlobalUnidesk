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

### Update a running bot
On the server, as root (backs up first, and puts the old version back if the new one does not start):
```bash
cd /opt/whatsapp-ai-agent && git -c safe.directory='*' fetch origin <branch> && git -c safe.directory='*' show FETCH_HEAD:deploy/update.sh > /root/update-bot.sh
bash /root/update-bot.sh <branch>
```

## Permanent access token
The token on WhatsApp → API Setup expires after about 24 hours. For a bot that keeps working, use a System User token, which does not expire:
1. Open business.facebook.com/settings → Users → **System users** → **Add**. Give it a name and the **Admin** role.
2. Select the system user → **Assign assets**: your **App** (full control) and your **WhatsApp account** (full control).
3. Click **Generate new token** → pick your app → expiry **Never** → tick `whatsapp_business_messaging` and `whatsapp_business_management` → Generate, and copy the token.
4. On the server, put it in `/opt/whatsapp-ai-agent/.env` as `WHATSAPP_TOKEN=EAA...`, then run `sudo systemctl restart whatsapp-agent`.

If the token stops working, the bot logs `Meta rejected WHATSAPP_TOKEN` (see `journalctl -u whatsapp-agent`).

## Fixed replies
`knowledge/messages.json` holds the greeting, away message, handoff messages and quick replies in English and Hindi. Changes apply on the next message. A plain "hi" gets the greeting with three buttons and does not use the AI. Button titles can have at most 20 characters.

## Handoff
A chat goes to a person when the customer asks for one, taps "Talk to a counsellor", the AI decides it can't answer, or the AI fails. The bot then stops answering that customer and passes their messages to `OWNER_WHATSAPP_NUMBER`. From that number:
- swipe-reply to an alert: your text goes to the customer from the business number
- swipe-reply `/address`, `/hours`, `/fees` and so on: sends a saved reply (`quick` lists them)
- swipe-reply `done`, or send `resume <number>`: the bot takes the chat back (this also happens after 24 quiet hours once you have replied)
- `reply <number> <text>`, `list` (open chats and messages used this month), `help`

**Send any message to the bot each morning.** WhatsApp only delivers normal messages to a number that wrote in the last 24 hours, so without it alerts fail. Failed alerts are kept and sent when you next write. To get them by email as well, set `RESEND_API_KEY`, `ALERT_EMAIL_TO` and `ALERT_EMAIL_FROM`.

The same 24-hour rule applies to customers: after that, call them. The bot never sends templates. Meta gives 1,000 free replies per number a month, then charges per message; the bot warns you at 800.

## Files
- `knowledge/business.md`: everything the bot knows. Edit it, and changes apply on the next message.
- `knowledge/messages.json`: fixed replies · `app/replies.py` · `app/handoff.py` · `app/office.py` (office hours)
- `app/agent.py`: prompt rules and tools · `app/main.py`: webhook · `app/whatsapp.py` · `app/calcom.py` · `app/store.py` (SQLite in `data/`)
