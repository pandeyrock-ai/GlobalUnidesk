"""The AI agent: builds the prompt from business.md, calls OpenRouter with tools, runs tool calls."""
import json
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx

from . import calcom, config, handoff, office, store

OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
MAX_TOOL_ROUNDS = 5

SYSTEM_RULES = """You are the WhatsApp assistant for the business described below.
Rules:
- Reply like a friendly human on WhatsApp: short (1-4 sentences), plain text, no markdown headers or tables.
- Reply in the customer's language (English, Hindi or Hinglish as they write).
- Only state facts found in the business knowledge. If you don't know, say you'll check with the team and call handoff_to_human.
- Never invent prices, discounts, or availability.
- Naturally collect name, what they need, budget and timeline; call save_lead whenever you learn something new. Score leads using the rules in the knowledge.
- To book a call: {booking}
- Call handoff_to_human if the customer asks for a person, is angry, or asks something you can't answer.
- Never state or estimate a visa success rate, number of visas, or number of students placed. If asked, say a counsellor can discuss it.
- Never say a counsellor will reply within a set number of minutes or hours. When the office is closed, say they will reply after it opens.
- Greetings: follow the "First message" section of the knowledge. Write in proper sentences with correct spelling and capitals.
- Never address the customer by their WhatsApp profile name: it is often a nickname or handle, not their real name. Use a name only once they tell you it.
Current date/time: {now} ({tz}). The Noida office is {office} now. Customer's WhatsApp number: {user}.

=== BUSINESS KNOWLEDGE ===
{knowledge}
"""

TOOLS = [
    {"type": "function", "function": {
        "name": "save_lead", "description": "Save or update details about this customer.",
        "parameters": {"type": "object", "properties": {
            "name": {"type": "string"}, "email": {"type": "string"},
            "interest": {"type": "string", "description": "Service/product they want"},
            "budget": {"type": "string"}, "timeline": {"type": "string"},
            "score": {"type": "string", "enum": ["hot", "warm", "cold"]},
            "notes": {"type": "string"}}}}},
    {"type": "function", "function": {
        "name": "check_slots", "description": "Get free meeting slots starting from a date.",
        "parameters": {"type": "object", "required": ["date_from"], "properties": {
            "date_from": {"type": "string", "description": "YYYY-MM-DD"},
            "days": {"type": "integer", "description": "How many days to look ahead (1-14)"}}}}},
    {"type": "function", "function": {
        "name": "book_meeting", "description": "Book a meeting in a slot returned by check_slots.",
        "parameters": {"type": "object", "required": ["start", "name", "email"], "properties": {
            "start": {"type": "string", "description": "Exact ISO start time from check_slots"},
            "name": {"type": "string"}, "email": {"type": "string"}}}}},
    {"type": "function", "function": {
        "name": "handoff_to_human", "description": "Alert the owner to take over this chat.",
        "parameters": {"type": "object", "required": ["reason"], "properties": {
            "reason": {"type": "string"}}}}},
]


def load_knowledge() -> str:
    p = Path(config.KNOWLEDGE_PATH)
    return p.read_text(encoding="utf-8") if p.exists() else "(no business knowledge configured)"


def booking_rule() -> str:
    if config.BOOKING_URL:
        return f"share this link so they can pick a free time themselves: {config.BOOKING_URL}"
    if calcom.enabled():
        return ("ask for their preferred day, call check_slots, offer 2-3 options, get name + email, then call book_meeting. "
                "Confirm the time back to them.")
    return ("ask for their name and the day and time they prefer (Monday to Saturday, 10 am to 6 pm IST), call save_lead, then call "
            "handoff_to_human. Say a counsellor will confirm the time. Never say the call is booked.")


def system_prompt(user: str, profile_name: str | None = None) -> str:
    tz = ZoneInfo(config.TIMEZONE)
    lead = store.get_lead(user)
    prompt = SYSTEM_RULES.format(now=datetime.now(tz).strftime("%A %d %B %Y %H:%M"), tz=config.TIMEZONE,
                                 booking=booking_rule(),
                                 office="open" if office.is_open() else f"closed (opens {office.next_open()})",
                                 user=user, knowledge=load_knowledge())
    if lead:
        prompt += f"\n=== WHAT WE KNOW ABOUT THIS CUSTOMER ===\n{json.dumps(lead, default=str)}\n"
    if profile_name and not (lead or {}).get("name"):
        prompt += (f"\nWhatsApp profile name (unconfirmed, do not greet them with it): {profile_name}\n")
    return prompt


async def run_tool(user: str, name: str, args: dict, send_owner=None) -> dict:
    try:
        if name == "save_lead":
            return {"ok": True, "lead": store.save_lead(user, **args)}
        if name == "check_slots":
            if not calcom.enabled():
                return {"ok": False, "error": "Booking not set up. Offer to have the team call them instead."}
            return {"ok": True, "slots": await calcom.get_slots(args["date_from"], args.get("days", 3))}
        if name == "book_meeting":
            if not calcom.enabled():
                return {"ok": False, "error": "Booking not set up."}
            booking = await calcom.create_booking(args["start"], args["name"], args["email"], user)
            store.save_lead(user, name=args["name"], email=args["email"], notes=f"Booked {args['start']}")
            return {"ok": True, "booking": booking}
        if name == "handoff_to_human":
            await handoff.start(user, args.get("reason") or "asked for a person", send_owner)
            return {"ok": True, "note": "Chat passed to the team. Tell the customer, in their language: " + handoff.customer_text("en")}
        return {"ok": False, "error": f"unknown tool {name}"}
    except Exception as e:  # surface errors to the model so it can recover gracefully
        return {"ok": False, "error": str(e)}


async def _chat(messages: list[dict]) -> dict:
    async with httpx.AsyncClient(timeout=60) as client:
        r = await client.post(OPENROUTER_URL, headers={
            "Authorization": f"Bearer {config.OPENROUTER_API_KEY}", "X-Title": "WhatsApp AI Agent"},
            json={"model": config.OPENROUTER_MODEL, "messages": messages, "tools": TOOLS, "temperature": 0.4, "max_tokens": 800})
        r.raise_for_status()
    return r.json()["choices"][0]["message"]


async def respond(user: str, text: str, send_owner=None, profile_name: str | None = None) -> str:
    """Process one incoming customer message and return the reply text."""
    store.add_message(user, "user", text)
    messages = [{"role": "system", "content": system_prompt(user, profile_name)}, *store.history(user, config.HISTORY_TURNS)]
    for _ in range(MAX_TOOL_ROUNDS):
        msg = await _chat(messages)
        calls = msg.get("tool_calls") or []
        if not calls:
            reply = (msg.get("content") or "").strip() or "Sorry, could you say that again?"
            store.add_message(user, "assistant", reply)
            return reply
        messages.append({"role": "assistant", "content": msg.get("content") or "", "tool_calls": calls})
        for call in calls:
            try:
                args = json.loads(call["function"].get("arguments") or "{}")
            except json.JSONDecodeError:
                args = {}
            result = await run_tool(user, call["function"]["name"], args, send_owner)
            messages.append({"role": "tool", "tool_call_id": call["id"], "content": json.dumps(result, default=str)})
    if not store.in_handoff(user):
        await handoff.start(user, "the bot could not finish its answer", send_owner)
    reply = handoff.customer_text("en")
    store.add_message(user, "assistant", reply)
    return reply
