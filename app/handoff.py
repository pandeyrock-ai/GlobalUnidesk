"""Human handoff: alert staff, pass messages both ways, and give the chat back to the bot.

Staff work from OWNER_WHATSAPP_NUMBER. Meta only delivers normal messages to a number that wrote to the bot in the
last 24 hours, so an alert can fail. Failed alerts are kept, sent again when staff next write, and emailed if set up.
"""
import logging
import re
import time

import httpx

from . import config, office, replies, store, whatsapp

log = logging.getLogger("wa-agent")
DAY = 24 * 3600
AWAY_EVERY = 12 * 3600
FREE_MESSAGES = 1000  # Meta: free service messages per number per month since 1 October 2026
HELP = ("Staff commands:\n• Swipe-reply to an alert: your text goes to that customer\n"
        "• Swipe-reply /address, /hours, /fees...: sends a saved reply\n• Swipe-reply 'done': the bot takes the chat back\n"
        "• reply <number> <text>\n• resume <number>\n• list: open chats\n• quick: all saved replies")


async def send(to: str, text: str, kind: str = "bot", user: str | None = None, buttons=None) -> None:
    ids = await whatsapp.send_text(to, text, buttons=buttons) or []
    for i in ids:
        store.add_sent(i, kind, user or to, text if kind != "bot" else "")
    total, warn_at = store.sent_this_month(), FREE_MESSAGES * 8 // 10
    if total - len(ids) < warn_at <= total:  # true once a month
        await alert(None, f"ℹ️ The bot has sent {warn_at} of this month's {FREE_MESSAGES} free WhatsApp messages. "
                          "After that Meta charges per message.")


async def email_backup(text: str) -> bool:
    if not (config.RESEND_API_KEY and config.ALERT_EMAIL_TO and config.ALERT_EMAIL_FROM):
        return False
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            r = await client.post("https://api.resend.com/emails", headers={"Authorization": f"Bearer {config.RESEND_API_KEY}"},
                                  json={"from": config.ALERT_EMAIL_FROM, "to": [config.ALERT_EMAIL_TO],
                                        "subject": "WhatsApp customer is waiting for a counsellor", "text": text})
            r.raise_for_status()
        return True
    except Exception:
        log.exception("handoff email backup failed")
        return False


async def alert_failed(user: str | None, text: str) -> None:
    if user:
        if store.get_state(user).get("alerted") == 0:
            return  # already emailed; the rest is sent when staff next write
        store.set_state(user, alerted=0)
    emailed = await email_backup(text)
    log.error("staff alert not delivered on WhatsApp (customer %s, emailed: %s)", user, emailed)


async def alert(user: str | None, text: str, send_owner=None) -> bool:
    """Tells staff on WhatsApp. Never raises: a failed alert must not stop the customer's reply."""
    try:
        if send_owner:
            await send_owner(text)
        elif config.OWNER_WHATSAPP_NUMBER:
            await send(config.OWNER_WHATSAPP_NUMBER, text, kind="alert", user=user or "")
        else:
            raise RuntimeError("OWNER_WHATSAPP_NUMBER is not set")
        return True
    except Exception as e:
        log.error("staff alert could not be sent: %s", e)
        await alert_failed(user, text)
        return False


def summary(user: str, reason: str) -> str:
    lead = store.get_lead(user) or {}
    lines = [f"🔔 Handoff needed\nCustomer: +{user} ({lead.get('name') or 'name not given'})"]
    for key in ("interest", "timeline", "score"):
        if lead.get(key):
            lines.append(f"{key.capitalize()}: {lead[key]}")
    lines.append(f"Reason: {reason}")
    last = [m["content"] for m in store.history(user, 6) if m["role"] == "user"][-3:]
    if last:
        lines.append("Last messages:\n" + "\n".join(f"“{t[:300]}”" for t in last))
    lines.append("Swipe-reply to this message to answer them. Swipe-reply 'done' to give the chat back to the bot.")
    return "\n".join(lines)


async def start(user: str, reason: str, send_owner=None) -> None:
    store.set_handoff(user, reason)
    # The customer is told about closed hours in the handoff reply, so the away message waits.
    store.set_state(user, alerted=1, replied_ts=None, away_ts=None if office.is_open() else time.time())
    await alert(user, summary(user, reason), send_owner)


def customer_text(lang: str) -> str:
    return replies.message("handoff_open" if office.is_open() else "handoff_closed", lang)


def active(user: str) -> bool:
    """True while a person has the chat. A chat staff answered goes back to the bot after 24 quiet hours."""
    if not store.in_handoff(user):
        return False
    replied = store.get_state(user).get("replied_ts")
    if replied and time.time() - max(replied, store.last_message_ts(user) or 0) > DAY:
        store.clear_handoff(user)
        return False
    return True


async def customer_message(user: str, text: str) -> None:
    """A customer writes while a person has the chat: pass it to staff, and say so if the office is closed."""
    store.add_message(user, "user", text)
    await alert(user, f"💬 +{user}: {text[:3500]}")
    if not office.is_open() and time.time() - (store.get_state(user).get("away_ts") or 0) > AWAY_EVERY:
        store.set_state(user, away_ts=time.time())
        await send(user, replies.message("away", replies.language(text)))


async def _relay(owner: str, user: str, text: str) -> None:
    last = store.last_user_ts(user)
    if not last:  # only people who wrote to us first; this is not an outreach tool
        await send(owner, f"Not sent: +{user} has never written to this number.")
        return
    if time.time() - last > DAY:
        await send(owner, f"Not sent: +{user} last wrote more than 24 hours ago, and WhatsApp blocks normal replies after that. "
                          "Please call them.")
        return
    if text.startswith("/"):
        history = " ".join(m["content"] for m in store.history(user, 6) if m["role"] == "user")
        saved = replies.quick_reply(text[1:].strip().lower(), replies.language(history))
        if not saved:
            await send(owner, f"Not sent: there is no saved reply called {text}. Send 'quick' to see them.")
            return
        text = saved
    try:
        await send(user, text, kind="relay")
    except Exception as e:
        log.error("staff reply to %s failed: %s", user, e)
        await send(owner, f"⚠️ Your reply to +{user} was not sent. Please call them.")
        return
    staff_replied(user, text)


def staff_replied(user: str, text: str) -> None:
    if not store.in_handoff(user):
        store.set_handoff(user, "staff wrote to the customer")
    store.set_state(user, replied_ts=time.time(), alerted=1)
    store.add_message(user, "assistant", text)


def _open_chats() -> str:
    rows = store.open_handoffs()
    lines = [f"+{r['user']} ({r['name'] or 'name not given'}): {'answered' if r['replied_ts'] else 'WAITING'}. {r['reason']}" for r in rows]
    head = f"{len(rows)} open chat(s)" if rows else "No open chats."
    return "\n".join([head, *lines[:20], f"Messages sent this month: {store.sent_this_month()} of {FREE_MESSAGES} free."])


async def staff_message(owner: str, text: str, quoted: str | None) -> bool:
    """Handles staff commands and replies. Returns False for ordinary text, so staff can still test the bot."""
    # Any message from staff reopens Meta's 24-hour window, so alerts that failed can go out now.
    for user, reason in store.undelivered():
        store.set_state(user, alerted=1)
        await alert(user, summary(user, reason))
    text, target = text.strip(), store.alert_user(quoted) if quoted else None
    word = text.lower()
    if target:
        if word in ("done", "resume"):
            store.clear_handoff(target)
            await send(owner, f"✅ Bot resumed for +{target}")
        else:
            await _relay(owner, target, text)
        return True
    if m := re.fullmatch(r"resume \+?(\d{8,15})", word):
        store.clear_handoff(m[1])
        await send(owner, f"✅ Bot resumed for +{m[1]}")
    elif m := re.fullmatch(r"reply \+?(\d{8,15})\s+(.+)", text, re.I | re.S):
        await _relay(owner, m[1], m[2])
    elif word == "list":
        await send(owner, _open_chats())
    elif word == "quick":
        await send(owner, "Saved replies: " + ", ".join("/" + k for k in replies.load()["quick_replies"]))
    elif word == "help" or re.match(r"(reply|resume)\b", word):
        await send(owner, HELP)
    else:
        return False
    return True


async def status_failed(msg_id: str, error: str) -> None:
    """Meta accepts a message first and can report later that it was not delivered."""
    row = store.get_sent(msg_id)
    if not row:
        return
    log.error("WhatsApp did not deliver a %s message: %s", row["kind"], error)
    if row["kind"] == "alert":
        await alert_failed(row["user"] or None, row["text"])
    elif row["kind"] == "relay":
        await alert(None, f"⚠️ WhatsApp did not deliver your reply to +{row['user']}. Please call them.")
