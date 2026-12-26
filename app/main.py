"""FastAPI webhook server for the WhatsApp Cloud API."""
import asyncio
import logging
import time
from collections import defaultdict

from fastapi import BackgroundTasks, FastAPI, HTTPException, Query, Request
from fastapi.responses import PlainTextResponse

from . import agent, config, handoff, replies, store, whatsapp

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("wa-agent")
app = FastAPI(title="WhatsApp AI Agent")
locks: defaultdict[str, asyncio.Lock] = defaultdict(asyncio.Lock)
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


async def answer(user: str, msg: dict) -> None:
    """Replies to a customer: fixed replies first, then the AI."""
    text, lang = msg["text"], replies.language(msg["text"])
    button = msg.get("button")
    if button == "human" or replies.wants_human(text):
        store.add_message(user, "user", text)
        await handoff.start(user, "asked for a counsellor")
        reply, buttons = handoff.customer_text(lang), None
    elif button and (saved := replies.quick_reply(button, lang)):
        store.add_message(user, "user", text)
        reply, buttons = saved, None
    elif replies.is_greeting(text) and time.time() - (store.last_message_ts(user) or 0) > handoff.DAY:
        store.add_message(user, "user", text)
        reply, buttons = replies.greeting(lang), replies.buttons(lang)
    else:
        # The WhatsApp profile name is often a nickname, so it is passed as a hint, not saved as the lead's name.
        try:
            reply = await agent.respond(user, text, profile_name=msg.get("name"))
        except Exception:
            log.exception("AI reply failed for %s", user)
            if not store.in_handoff(user):
                await handoff.start(user, "the bot had an error, so the customer got no answer")
            reply = replies.message("error", lang) + "\n\n" + handoff.customer_text(lang)
            store.add_message(user, "assistant", reply)
        await handoff.send(user, reply)
        return
    store.add_message(user, "assistant", reply)
    await handoff.send(user, reply, buttons=buttons)


async def handle(msg: dict) -> None:
    user, text = msg["from"], msg["text"]
    async with locks[user]:  # one at a time per person, so a second message sees the handoff the first one started
        try:
            try:
                await whatsapp.mark_read(msg["id"])
            except Exception as e:
                log.warning("could not mark a message as read: %s", e)
            if user == config.OWNER_WHATSAPP_NUMBER and await handoff.staff_message(user, text, msg.get("quoted")):
                return
            if handoff.active(user):
                await handoff.customer_message(user, text)
                return
            await answer(user, msg)
        except Exception:
            log.exception("failed to handle message from %s", user)


@app.post("/webhook")
async def receive(request: Request, background: BackgroundTasks):
    body = await request.body()
    if not whatsapp.verify_signature(body, request.headers.get("X-Hub-Signature-256")):
        raise HTTPException(status_code=401, detail="bad signature")
    payload = await request.json()
    for msg in whatsapp.extract_messages(payload):
        if not store.seen_before(msg["id"]):
            background.add_task(handle, msg)
    for echo in whatsapp.extract_echoes(payload):
        if not store.seen_before(echo["id"]):
            handoff.staff_replied(echo["to"], echo["text"])
    for msg_id, error in whatsapp.extract_failures(payload):
        if not store.seen_before(f"failed:{msg_id}"):
            background.add_task(handoff.status_failed, msg_id, error)
    return {"ok": True}  # respond fast so Meta doesn't retry
