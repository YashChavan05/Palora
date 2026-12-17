import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.update({
    "SECRET_KEY": "test-secret-key-that-is-long-enough-1234567890",
    "MONGO_URI": "mongodb://test-host:27017",
    "EMBEDDING_BACKEND": "hash",
    "ENABLE_WORKER": "false",
    "RATE_LIMIT_ENABLED": "false",
    "CRON_SECRET": "cron-test-secret",
    "GROQ_API_KEY": "test",
    "ELEVENLABS_API_KEY": "test",
})

import mongomock  # noqa: E402
import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import database  # noqa: E402
from core.ratelimit import limiter  # noqa: E402
from services import background, llm  # noqa: E402


class FakeLLM:
    """Scriptable stand-in for Groq. Records every prompt it receives."""

    def __init__(self):
        self.reply = "Hey, good to hear from you."
        self.json_reply: dict = {}
        self.calls: list[list[dict]] = []
        self.fail = False

    def chat(self, messages, **kw):
        self.calls.append(messages)
        if self.fail:
            raise llm.LLMError("down")
        return self.reply

    def stream(self, messages, **kw):
        self.calls.append(messages)
        if self.fail:
            raise llm.LLMError("down")
        for word in self.reply.split(" "):
            yield word + " "

    def chat_json(self, messages, **kw):
        self.calls.append(messages)
        if self.fail:
            raise llm.LLMError("down")
        if "chat_summary" in messages[-1]["content"]:
            return {"chat_summary": "They talked about life.", "relationship_summary": "A close bond."}
        return self.json_reply


@pytest.fixture()
def db():
    d = mongomock.MongoClient(tz_aware=True)["palora_test"]
    database.set_db(d)
    database.ensure_indexes(d)
    limiter.reset()
    background.INLINE = True
    yield d


@pytest.fixture()
def fake_llm(monkeypatch):
    f = FakeLLM()
    monkeypatch.setattr(llm, "chat", f.chat)
    monkeypatch.setattr(llm, "stream", f.stream)
    monkeypatch.setattr(llm, "chat_json", f.chat_json)
    return f


@pytest.fixture()
def client(db, fake_llm):
    import main

    with TestClient(main.app) as c:
        yield c


def signup(client, email="a@example.com", password="password123", name="Asha", tz="Asia/Kolkata"):
    r = client.post("/auth/signup", json={"email": email, "password": password, "name": name, "timezone": tz})
    assert r.status_code == 201, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def make_companion(client, headers, **fields):
    import json

    data = {"name": "Maya", "relationship": "best friend", "traits": ["warm", "funny"], **fields}
    r = client.post("/companions", data={"data": json.dumps(data)}, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()


def send(client, headers, chat_id, text):
    import json

    r = client.post(f"/chats/{chat_id}/messages", json={"content": text}, headers=headers)
    assert r.status_code == 200, r.text
    return [json.loads(line) for line in r.text.strip().splitlines()]
