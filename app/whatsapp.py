"""Meta WhatsApp Cloud API: signature check, payload parsing, sending."""
import hashlib
import hmac
import json
import logging

import httpx

from . import config

log = logging.getLogger("wa-agent")


def _check(r: httpx.Response) -> None:
    """Raises on errors, and says plainly when the access token has expired or is invalid."""
    if r.status_code == 401 or (r.status_code >= 400 and '"code":190' in r.text.replace(" ", "")):
        log.error("Meta rejected WHATSAPP_TOKEN (expired or invalid). Put a permanent System User token in .env "
                  "and restart the bot; see README, 'Permanent access token'. Meta said: %s", r.text[:300])
    r.raise_for_status()


def verify_signature(body: bytes, header: str | None) -> bool:
    """Checks X-Hub-Signature-256. If no app secret is configured, skips the check (dev only)."""
    if not config.WHATSAPP_APP_SECRET:
        return True
    if not header or not header.startswith("sha256="):
        return False
    expected = hmac.new(config.WHATSAPP_APP_SECRET.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header.removeprefix("sha256="))


def extract_messages(payload: dict) -> list[dict]:
    """Returns [{id, from, name, text, button, quoted}] for incoming messages; ignores status updates."""
    out = []
    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            value = change.get("value", {})
            names = {c.get("wa_id"): c.get("profile", {}).get("name") for c in value.get("contacts", [])}
            for m in value.get("messages", []):
                mtype, button = m.get("type"), None
                if mtype == "text":
                    text = m["text"]["body"]
                elif mtype == "button":
                    text = m["button"].get("text", "")
                elif mtype == "interactive":
                    i = m["interactive"]
                    choice = i.get("button_reply") or i.get("list_reply") or {}
                    text, button = choice.get("title", ""), choice.get("id")
                else:
                    text = f"[customer sent a {mtype} message, which I can't read yet]"
                out.append({"id": m["id"], "from": m["from"], "name": names.get(m["from"]), "text": text,
                            "button": button, "quoted": m.get("context", {}).get("id")})
    return out


def extract_failures(payload: dict) -> list[tuple[str, str]]:
    """Returns [(message id, error)] for messages that Meta could not deliver."""
    return [(s["id"], json.dumps(s.get("errors", []))[:300])
            for entry in payload.get("entry", []) for change in entry.get("changes", [])
            for s in change.get("value", {}).get("statuses", []) if s.get("status") == "failed"]


def extract_echoes(payload: dict) -> list[dict]:
    """Messages staff typed in the WhatsApp Business app, when the number is used in the app and the API together."""
    return [{"id": m["id"], "to": m["to"], "text": m.get("text", {}).get("body") or f"[staff sent a {m.get('type')} message]"}
            for entry in payload.get("entry", []) for change in entry.get("changes", [])
            if change.get("field") == "smb_message_echoes"
            for m in change.get("value", {}).get("message_echoes", [])]


def _url() -> str:
    return f"https://graph.facebook.com/{config.GRAPH_API_VERSION}/{config.WHATSAPP_PHONE_NUMBER_ID}/messages"


def _headers() -> dict:
    return {"Authorization": f"Bearer {config.WHATSAPP_TOKEN}"}


async def send_text(to: str, text: str, buttons: list[tuple[str, str]] | None = None) -> list[str]:
    """Sends a text, with up to 3 (id, title) buttons, and returns Meta's message ids."""
    ids = []
    # WhatsApp text limit is 4096 chars (1024 with buttons); split long replies.
    parts = [{"type": "text", "text": {"body": text[i:i + 4000], "preview_url": False}} for i in range(0, len(text), 4000)]
    if buttons:
        parts = [{"type": "interactive", "interactive": {
            "type": "button", "body": {"text": text},
            "action": {"buttons": [{"type": "reply", "reply": {"id": i, "title": t}} for i, t in buttons]}}}]
    async with httpx.AsyncClient(timeout=20) as client:
        for part in parts:
            r = await client.post(_url(), headers=_headers(), json={"messaging_product": "whatsapp", "to": to, **part})
            _check(r)
            ids += [m["id"] for m in r.json().get("messages", [])]
    return ids


async def mark_read(msg_id: str) -> None:
    async with httpx.AsyncClient(timeout=10) as client:
        r = await client.post(_url(), headers=_headers(), json={
            "messaging_product": "whatsapp", "status": "read", "message_id": msg_id})
        if r.status_code == 401:
            _check(r)
