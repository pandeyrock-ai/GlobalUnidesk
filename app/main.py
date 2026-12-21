"""FastAPI webhook server for the WhatsApp Cloud API."""
import logging

from fastapi import BackgroundTasks, FastAPI, HTTPException, Query, Request
from fastapi.responses import PlainTextResponse

from . import agent, config, store, whatsapp

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("wa-agent")
app = FastAPI(title="WhatsApp AI Agent")
store.init_db()
if not config.WHATSAPP_TOKEN:
    log.warning("WHATSAPP_TOKEN is empty: the bot can receive messages but cannot reply. See README, 'Permanent access token'.")


@app.get("/health")
def health():
    return {"ok": True}


@app.get("/webhook")
def verify(mode: str = Query(None, alias="hub.mode"), token: str = Query(None, alias="hub.verify_token"),
           challenge: str = Query(None, alias="hub.challenge")):
    if mode == "subscribe" and token and token == config.WHATSAPP_VERIFY_TOKEN:
        return PlainTextResponse(challenge or "")
    raise HTTPException(status_code=403, detail="verification failed")


async def handle(msg: dict) -> None:
    user, text = msg["from"], msg["text"]
    try:
        await whatsapp.mark_read(msg["id"])
        # Owner commands: "resume <number>" hands a chat back to the bot.
        if config.OWNER_WHATSAPP_NUMBER and user == config.OWNER_WHATSAPP_NUMBER:
            parts = text.strip().split()
            if len(parts) == 2 and parts[0].lower() == "resume":
                store.clear_handoff(parts[1].lstrip("+"))
                await whatsapp.send_text(user, f"✅ Bot resumed for +{parts[1].lstrip('+')}")
                return
        if store.in_handoff(user):
            store.add_message(user, "user", text)  # keep history; a human is handling it
            return
        # The WhatsApp profile name is often a nickname, so it is passed as a hint, not saved as the lead's name.
        reply = await agent.respond(user, text, profile_name=msg.get("name"))
        await whatsapp.send_text(user, reply)
    except Exception:
        log.exception("failed to handle message from %s", user)


@app.post("/webhook")
async def receive(request: Request, background: BackgroundTasks):
    body = await request.body()
    if not whatsapp.verify_signature(body, request.headers.get("X-Hub-Signature-256")):
        raise HTTPException(status_code=401, detail="bad signature")
    for msg in whatsapp.extract_messages(await request.json()):
        if not store.seen_before(msg["id"]):
            background.add_task(handle, msg)
    return {"ok": True}  # respond fast so Meta doesn't retry
