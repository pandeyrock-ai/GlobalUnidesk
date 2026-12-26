import hashlib
import hmac
import json
import os

os.environ["DB_PATH"] = "data/test.db"
os.environ["WHATSAPP_VERIFY_TOKEN"] = "vt"
os.environ["WHATSAPP_APP_SECRET"] = "secret"
os.environ["OWNER_WHATSAPP_NUMBER"] = "919999999999"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import agent, main, store, whatsapp  # noqa: E402


@pytest.fixture(autouse=True)
def fresh_db():
    if os.path.exists("data/test.db"):
        os.remove("data/test.db")
    store.init_db()
    yield


def payload(text, msg_id="wamid.1", sender="911234567890"):
    return {"entry": [{"changes": [{"value": {
        "contacts": [{"wa_id": sender, "profile": {"name": "Ravi"}}],
        "messages": [{"id": msg_id, "from": sender, "type": "text", "text": {"body": text}}]}}]}]}


def sign(body: bytes) -> str:
    return "sha256=" + hmac.new(b"secret", body, hashlib.sha256).hexdigest()


def test_verify_webhook():
    c = TestClient(main.app)
    ok = c.get("/webhook", params={"hub.mode": "subscribe", "hub.verify_token": "vt", "hub.challenge": "42"})
    assert ok.status_code == 200 and ok.text == "42"
    assert c.get("/webhook", params={"hub.mode": "subscribe", "hub.verify_token": "x"}).status_code == 403


def test_bad_signature_rejected():
    body = json.dumps(payload("hi")).encode()
    r = TestClient(main.app).post("/webhook", content=body, headers={"X-Hub-Signature-256": "sha256=bad"})
    assert r.status_code == 401


def test_full_flow_with_tools_and_dedup(monkeypatch):
    sent, calls = [], iter([
        {"content": "", "tool_calls": [{"id": "t1", "function": {
            "name": "save_lead", "arguments": json.dumps({"interest": "website", "score": "warm"})}}]},
        {"content": "Hi Ravi! Happy to help with a website."},
    ])

    prompts = []

    async def fake_chat(messages):
        prompts.append(messages[0]["content"])
        return next(calls)

    async def fake_send(to, text, buttons=None):
        sent.append((to, text))

    async def noop(*a, **k):
        pass

    monkeypatch.setattr(agent, "_chat", fake_chat)
    monkeypatch.setattr(whatsapp, "send_text", fake_send)
    monkeypatch.setattr(whatsapp, "mark_read", noop)

    body = json.dumps(payload("I need a website")).encode()
    c = TestClient(main.app)
    for _ in range(2):  # second delivery is a Meta retry and must be ignored
        assert c.post("/webhook", content=body, headers={"X-Hub-Signature-256": sign(body)}).status_code == 200

    assert sent == [("911234567890", "Hi Ravi! Happy to help with a website.")]
    lead = store.get_lead("911234567890")
    # The profile name is only a hint in the prompt; it is not saved as the customer's real name.
    assert lead["name"] is None and lead["interest"] == "website" and lead["score"] == "warm"
    assert "profile name (unconfirmed" in prompts[0] and "Ravi" in prompts[0]


@pytest.mark.anyio
async def test_handoff_pauses_bot(monkeypatch):
    alerts = []

    async def owner(msg):
        alerts.append(msg)

    r = await agent.run_tool("911234567890", "handoff_to_human", {"reason": "wants to talk to owner"}, owner)
    assert r["ok"] and store.in_handoff("911234567890") and "Handoff" in alerts[0]


@pytest.fixture
def anyio_backend():
    return "asyncio"
