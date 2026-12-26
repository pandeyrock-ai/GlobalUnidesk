"""End-to-end tests through the real webhook. Only the outside HTTP calls (Meta, OpenRouter, Resend) are faked."""
import json
import time
from datetime import datetime
from zoneinfo import ZoneInfo

import httpx
import pytest
from fastapi.testclient import TestClient
from test_smoke import fresh_db, sign  # noqa: F401

from app import agent, config, handoff, main, office, replies, store

OWNER, USER = "919999999999", "911234567890"
IST = ZoneInfo("Asia/Kolkata")
SATURDAY, SUNDAY = datetime(2026, 12, 26, 11, 0, tzinfo=IST), datetime(2026, 12, 27, 11, 0, tzinfo=IST)


class World:
    def __init__(self):
        self.sent, self.emails, self.ai, self.fail_to, self.n = [], [], [], set(), 0

    def respond(self, url, body):
        if "openrouter" in url:
            if not self.ai:
                return 500, {}
            return 200, {"choices": [{"message": self.ai.pop(0)}]}
        if "resend" in url:
            self.emails.append(body)
            return 200, {}
        if body.get("status") == "read":
            return 200, {}
        if body["to"] in self.fail_to:
            return 400, {"error": {"code": 131047}}
        self.n += 1
        self.sent.append((body["to"], body, f"wamid.out{self.n}"))
        return 200, {"messages": [{"id": f"wamid.out{self.n}"}]}

    def texts(self, to):
        return [b["text"]["body"] if b["type"] == "text" else b["interactive"]["body"]["text"] for t, b, _ in self.sent if t == to]

    def last_id(self, to):
        return [i for t, _, i in self.sent if t == to][-1]


@pytest.fixture
def world(monkeypatch):
    w = World()

    async def post(self, url, json=None, headers=None):  # noqa: A002
        code, data = w.respond(url, json)
        return httpx.Response(code, json=data, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    monkeypatch.setattr(office, "now", lambda: SATURDAY)
    return w


count = 0


def hook(value, field="messages"):
    body = json.dumps({"entry": [{"changes": [{"field": field, "value": value}]}]}).encode()
    r = TestClient(main.app).post("/webhook", content=body, headers={"X-Hub-Signature-256": sign(body)})
    assert r.status_code == 200


def say(sender, text, quoted=None, button=None):
    global count
    count += 1
    m = {"id": f"wamid.in{count}", "from": sender, "type": "text", "text": {"body": text}}
    if button:
        m = {**m, "type": "interactive", "interactive": {"button_reply": {"id": button, "title": text}}}
    if quoted:
        m["context"] = {"id": quoted}
    hook({"messages": [m]})


def test_office_hours_and_next_opening():
    at = lambda *a: datetime(2026, 12, *a, tzinfo=IST)  # noqa: E731
    assert office.is_open(at(26, 10, 0)) and office.is_open(at(26, 17, 59))
    assert not office.is_open(at(26, 18, 0)) and not office.is_open(at(26, 9, 59)) and not office.is_open(at(27, 12, 0))
    assert office.next_open(at=at(26, 19, 0)) == "Monday 28 December at 10 am"
    assert office.next_open(at=at(28, 8, 0)) == "Monday 28 December at 10 am"
    assert office.next_open("hi", at(26, 19, 0)) == "सोमवार, 28/12 को 10 बजे"


def test_closed_date(monkeypatch):
    monkeypatch.setattr(config, "OFFICE_CLOSED_DATES", {"2026-12-28"})
    assert office.next_open(at=SUNDAY) == "Tuesday 29 December at 10 am"


@pytest.mark.parametrize("text,expected", [
    ("I want to talk to a counsellor", True), ("connect me to someone", True), ("agent", True), ("human please", True),
    ("Mujhe counsellor se baat karni hai", True), ("काउंसलर से बात करनी है", True), ("please call me", True), ("call kar do", True),
    ("Counsellor", True), ("I don’t want to talk to an agent", False), ("Is human biology a good course?", False),
    ("Do you have an agent in Nepal?", False), ("What is the UK visa fee?", False), ("Hi", False)])
def test_asks_for_a_person(text, expected):
    assert replies.wants_human(text) is expected


@pytest.mark.parametrize("text,expected", [("Hi", True), ("Hello sir!", True), ("नमस्ते", True), ("Good morning", True), ("hii 👋", True),
                                           ("Hi, what is the APS fee?", False), ("history", False)])
def test_greeting_match(text, expected):
    assert replies.is_greeting(text) is expected


def test_fixed_texts_fit_whatsapp_limits(monkeypatch):
    monkeypatch.setattr(office, "now", lambda: SUNDAY)
    for lang in ("en", "hi"):
        assert len(replies.greeting(lang)) <= 1024 and "{" not in replies.greeting(lang)
        assert len(replies.buttons(lang)) == 3 and all(len(t) <= 20 for _, t in replies.buttons(lang))
        assert all(replies.quick_reply(k, lang) for k in replies.load()["quick_replies"])


def test_greeting_needs_no_ai_and_has_buttons(world):
    say(USER, "Hi")
    to, body, _ = world.sent[0]
    assert to == USER and "welcome to Global Unidesk" in body["interactive"]["body"]["text"] and "closed" not in str(body)
    assert [b["reply"]["id"] for b in body["interactive"]["action"]["buttons"]] == ["counselling", "countries", "human"]


def test_greeting_when_closed_and_in_hindi(world, monkeypatch):
    monkeypatch.setattr(office, "now", lambda: SUNDAY)
    say(USER, "नमस्ते")
    assert "अभी बंद है" in world.texts(USER)[0] and "सोमवार, 28/12" in world.texts(USER)[0]


def test_button_quick_reply_and_booking_link(world, monkeypatch):
    say(USER, "Free counselling", button="counselling")
    assert "first counselling session is free" in world.texts(USER)[0] and "http" not in world.texts(USER)[0]
    monkeypatch.setattr(config, "BOOKING_URL", "https://example.test/book")
    say(USER, "Free counselling", button="counselling")
    assert world.texts(USER)[1].endswith("https://example.test/book")


def test_full_handoff_round_trip(world):
    say(USER, "I want to talk to a counsellor")
    assert "A counsellor will reply to you here" in world.texts(USER)[0]
    assert f"+{USER}" in world.texts(OWNER)[0] and "I want to talk to a counsellor" in world.texts(OWNER)[0]

    say(USER, "My budget is 20 lakh")  # bot stays quiet, staff see it
    assert len(world.texts(USER)) == 1 and "My budget is 20 lakh" in world.texts(OWNER)[1]

    say(OWNER, "Hello, this is the counsellor.", quoted=world.last_id(OWNER))
    assert world.texts(USER)[-1] == "Hello, this is the counsellor."
    say(OWNER, "/address", quoted=world.last_id(OWNER))
    assert "Unit 1603" in world.texts(USER)[-1]

    say(OWNER, "done", quoted=world.last_id(OWNER))
    assert not store.in_handoff(USER)
    world.ai = [{"content": "Sure!"}]
    say(USER, "Thanks. Which intake is next?")
    assert world.texts(USER)[-1] == "Sure!"


def test_ai_can_hand_off(world):
    world.ai = [{"content": "", "tool_calls": [{"id": "1", "function": {
        "name": "handoff_to_human", "arguments": '{"reason": "refund question"}'}}]}, {"content": "A counsellor will reply here."}]
    say(USER, "I need a refund")
    assert store.in_handoff(USER) and "refund question" in world.texts(OWNER)[0] and len(world.texts(USER)) == 1


def test_ai_outage_goes_to_a_person_instead_of_silence(world):
    say(USER, "What is the UK visa fee?")
    assert store.in_handoff(USER) and "could not answer" in world.texts(USER)[0] and "bot had an error" in world.texts(OWNER)[0]


def test_failed_alert_is_kept_emailed_once_and_resent(world, monkeypatch):
    for k, v in {"RESEND_API_KEY": "k", "ALERT_EMAIL_TO": "a@example.test", "ALERT_EMAIL_FROM": "b@example.test"}.items():
        monkeypatch.setattr(config, k, v)
    world.fail_to = {OWNER}
    say(USER, "talk to a human")
    say(USER, "hello?")
    assert "I have passed this chat" in world.texts(USER)[0]  # the customer is answered even though the alert failed
    assert len(world.emails) == 1 and USER in world.emails[0]["text"]
    world.fail_to = set()
    say(OWNER, "list")
    assert "Handoff needed" in world.texts(OWNER)[0] and "hello?" in world.texts(OWNER)[0]
    assert "WAITING" in world.texts(OWNER)[1] and store.undelivered() == []


def test_alert_that_meta_reports_failed_later(world):
    say(USER, "talk to a human")
    hook({"statuses": [{"id": world.last_id(OWNER), "status": "failed", "errors": [{"code": 131047}]}]})
    assert [u for u, _ in store.undelivered()] == [USER]


def test_away_message_once_when_closed(world, monkeypatch):
    say(USER, "talk to a human")
    monkeypatch.setattr(office, "now", lambda: SUNDAY)
    say(USER, "anyone there?")
    say(USER, "hello??")
    assert len(world.texts(USER)) == 2 and "Monday 28 December at 10 am" in world.texts(USER)[1]


def test_handoff_when_closed_gives_opening_time_once(world, monkeypatch):
    monkeypatch.setattr(office, "now", lambda: SUNDAY)
    say(USER, "talk to a human")
    say(USER, "ok")
    assert len(world.texts(USER)) == 1 and "Monday 28 December at 10 am" in world.texts(USER)[0]


def test_staff_cannot_message_strangers_or_after_24_hours(world):
    say(OWNER, "reply 918888888888 special offer")
    assert world.texts("918888888888") == [] and "never written" in world.texts(OWNER)[-1]
    say(USER, "talk to a human")
    with store._conn() as c:
        c.execute("UPDATE messages SET ts=ts-90000")
    say(OWNER, f"reply {USER} hello")
    assert len(world.texts(USER)) == 1 and "24 hours" in world.texts(OWNER)[-1]


def test_customer_cannot_use_staff_commands(world):
    say(USER, "talk to a human")
    say(USER, f"resume {USER}")
    say(USER, "list")
    assert store.in_handoff(USER) and len(world.texts(USER)) == 1


def test_owner_can_still_test_the_bot(world):
    say(OWNER, "Hi")
    assert "welcome to Global Unidesk" in world.texts(OWNER)[0]


def test_answered_chat_returns_to_bot_but_waiting_chat_does_not(world):
    say(USER, "talk to a human")
    with store._conn() as c:
        c.execute("UPDATE messages SET ts=ts-200000")
    assert handoff.active(USER)
    store.set_state(USER, replied_ts=time.time() - 100000)
    assert not handoff.active(USER)


def test_reply_typed_in_the_whatsapp_app_pauses_the_bot(world):
    hook({"message_echoes": [{"id": "wamid.e1", "to": USER, "from": "91931", "type": "text", "text": {"body": "Hi from staff"}}]},
         field="smb_message_echoes")
    say(USER, "Thank you")
    assert world.texts(USER) == [] and "Thank you" in world.texts(OWNER)[0]


def test_free_message_warning_once(world, monkeypatch):
    monkeypatch.setattr(handoff, "FREE_MESSAGES", 5)
    for _ in range(6):
        world.ai.append({"content": "ok"})
        say(USER, "question")
    assert len([t for t in world.texts(OWNER) if "free WhatsApp messages" in t]) == 1


def test_works_on_the_database_of_the_running_bot(world):
    with store._conn() as c:
        c.executescript("DROP TABLE handoff_state; DROP TABLE sent;")
        c.execute("INSERT INTO handoff VALUES (?,?,?)", (USER, "old", time.time()))
    store.init_db()
    say(USER, "still waiting")
    assert "still waiting" in world.texts(OWNER)[0]


def test_prompt_never_offers_a_booking_that_does_not_exist():
    assert "Never say the call is booked" in agent.system_prompt(USER) and "success rate" in agent.system_prompt(USER)


def test_owner_can_rehearse_a_handoff_from_one_phone(world):
    say(OWNER, "talk to a counsellor")
    alert_id = [i for _, b, i in world.sent if "Handoff needed" in str(b)][0]
    say(OWNER, "Reply from staff", quoted=alert_id)
    assert world.texts(OWNER)[-1] == "Reply from staff"
    say(OWNER, "done", quoted=alert_id)
    assert not store.in_handoff(OWNER)
