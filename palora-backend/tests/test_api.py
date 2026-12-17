from datetime import datetime, timedelta, timezone

from bson import ObjectId

from conftest import make_companion, send, signup
from core.utils import utcnow
from services import memory_engine, migrations, proactive


def test_auth_flow_and_revocation(client):
    h = signup(client)
    assert client.get("/auth/me", headers=h).json()["email"] == "a@example.com"
    assert client.post("/auth/signup", json={"email": "A@example.com", "password": "password123"}).status_code == 400
    assert client.post("/auth/login", data={"username": "a@example.com", "password": "nope-nope"}).status_code == 401
    r = client.post("/auth/login", data={"username": "A@Example.com", "password": "password123"})
    assert r.status_code == 200
    assert client.get("/auth/me").status_code == 401
    assert client.post("/auth/logout-all", headers=h).status_code == 200
    assert client.get("/auth/me", headers=h).status_code == 401  # old token revoked


def test_settings_validation(client):
    h = signup(client)
    assert client.put("/auth/settings", json={"timezone": "Mars/Base"}, headers=h).status_code == 422
    assert client.put("/auth/settings", json={"checkin_time": "25:00"}, headers=h).status_code == 422
    s = client.put("/auth/settings", json={"daily_checkin": True, "checkin_time": "19:30"}, headers=h).json()
    assert s["daily_checkin"] and s["checkin_time"] == "19:30" and s["timezone"] == "Asia/Kolkata"


def test_companion_crud_and_isolation(client, db):
    h1, h2 = signup(client), signup(client, "b@example.com")
    c = make_companion(client, h1, memories=["User's sister is Priya", ""])
    assert c["memory_count"] == 1 and c["relationship"] == "best friend" and not c["has_voice"]
    assert client.get(f"/companions/{c['id']}", headers=h2).status_code == 404
    r = client.patch(f"/companions/{c['id']}", json={"humor": 90, "emoji_usage": "none", "user_id": "hack"}, headers=h1)
    assert r.json()["humor"] == 90 and db.companions.find_one({"_id": c["id"]})["user_id"] != "hack"
    assert client.patch(f"/companions/{c['id']}", json={"humor": 500}, headers=h1).status_code == 422
    chat = client.post("/chats", json={"companion_id": c["id"]}, headers=h1).json()
    send(client, h1, chat["id"], "hello there my friend")
    assert client.delete(f"/companions/{c['id']}", headers=h1).status_code == 200
    assert db.messages.count_documents({}) == 0 and db.memories.count_documents({}) == 0


def test_chat_turn_memory_injection_and_extraction(client, db, fake_llm):
    h = signup(client)
    c = make_companion(client, h, memories=["User's dog Bruno passed away last year"])
    chat = client.post("/chats/open", json={"companion_id": c["id"]}, headers=h).json()
    tomorrow = (utcnow() + timedelta(days=2)).astimezone(timezone(timedelta(hours=5, minutes=30)))
    fake_llm.json_reply = {
        "memories": [{"op": "add", "content": "User has a job interview at Google", "type": "event", "importance": 8,
                      "entities": ["google"]},
                     {"op": "add", "content": "User feels unwell today", "type": "fact", "expires_in_days": 2}],
        "events": [{"title": "Job interview at Google", "datetime": tomorrow.strftime("%Y-%m-%dT10:00"),
                    "remind": True, "follow_up": True}],
        "important_dates": [{"label": "User's birthday", "kind": "birthday", "month": 5, "day": 4}],
        "emotion": {"label": "anxiety", "intensity": 0.7, "cause": "job interview"},
        "preferences": [{"key": "reply_length", "value": "short"}],
        "open_threads": ["Google interview on Friday"],
        "companion_self_facts": ["Maya loves rainy days"],
    }
    events = send(client, h, chat["id"], "I miss my dog bruno so much, and I'm scared about my interview")
    assert [e["type"] for e in events][0] == "start" and events[-1]["type"] == "done"
    assert any("Bruno" in m["content"] for m in events[0]["memories_used"])
    system = fake_llm.calls[0][0]["content"]
    assert "Bruno" in system and "Maya" in system  # memory + persona injected
    msgs = client.get(f"/chats/{chat['id']}/messages", headers=h).json()["messages"]
    assert [m["seq"] for m in msgs] == [1, 2] and msgs[1]["role"] == "assistant"
    assert db.memories.count_documents({"companion_id": c["id"], "type": {"$ne": "companion_self"}}) == 3
    assert db.memories.find_one({"content": "User feels unwell today"})["expires_at"] is not None
    assert db.scheduled_events.count_documents({"kind": "reminder"}) == 1
    assert db.scheduled_events.count_documents({"kind": "followup"}) == 1
    assert db.important_dates.count_documents({}) == 1
    log = db.emotion_logs.find_one({"message_id": msgs[0]["id"]})
    assert log["label"] == "anxiety" and log["source"] == "llm"
    comp = db.companions.find_one({"_id": c["id"]})
    assert comp["learned_preferences"][0]["value"] == "short" and comp["open_threads"] == ["Google interview on Friday"]
    # Second turn: same extraction must not duplicate memories or events.
    send(client, h, chat["id"], "still thinking about the google interview honestly")
    assert db.memories.count_documents({"companion_id": c["id"], "type": {"$ne": "companion_self"}}) == 3
    assert db.scheduled_events.count_documents({}) == 2
    assert "short" in fake_llm.calls[-2][0]["content"] or "short" in fake_llm.calls[-1][0]["content"]


def test_llm_failure_reports_error(client, fake_llm):
    h = signup(client)
    c = make_companion(client, h)
    chat = client.post("/chats", json={"companion_id": c["id"]}, headers=h).json()
    fake_llm.fail = True
    events = send(client, h, chat["id"], "hello hello hello")
    assert events[-1]["type"] == "error"


def test_memory_crud_dedup_expiry_and_correction(client, db, fake_llm):
    h, h2 = signup(client), signup(client, "b@example.com")
    c = make_companion(client, h)
    body = {"companion_id": c["id"], "content": "User loves mango ice cream", "importance": 6}
    m1 = client.post("/memories", json=body, headers=h).json()
    m2 = client.post("/memories", json=body, headers=h).json()
    assert m1["id"] == m2["id"] and m2["result"] == "merged"
    assert client.patch(f"/memories/{m1['id']}", json={"content": "x"}, headers=h2).status_code == 404
    r = client.patch(f"/memories/{m1['id']}", json={"content": "User loves vanilla ice cream", "pinned": True}, headers=h)
    assert r.json()["pinned"] and r.json()["source"] == "user"
    past = (utcnow() - timedelta(days=1)).isoformat()
    assert client.post("/memories", json={**body, "content": "temp", "expires_at": past}, headers=h).status_code == 422
    db.memories.insert_one({"_id": "old", "user_id": db.users.find_one()["_id"], "companion_id": c["id"],
                            "content": "User is at the airport", "type": "fact", "importance": 5,
                            "expires_at": utcnow() - timedelta(hours=1), "created_at": utcnow()})
    ids = [m["id"] for m in client.get(f"/memories?companion_id={c['id']}", headers=h).json()]
    assert "old" not in ids and m1["id"] in ids
    assert client.get("/memories/search?q=vanilla", headers=h).json()[0]["id"] == m1["id"]
    # Extraction correcting an extracted memory
    mem, _ = memory_engine.create_memory(db, user_id=db.users.find_one({"email": "a@example.com"})["_id"],
                                         companion_id=c["id"], content="User lives in Pune", source="extracted",
                                         entities=["pune"])
    chat = client.post("/chats", json={"companion_id": c["id"]}, headers=h).json()
    fake_llm.json_reply = {"memories": [{"op": "update", "id": mem["_id"], "content": "User moved to Mumbai from Pune"}]}
    send(client, h, chat["id"], "Actually I moved from pune to mumbai last month")
    assert db.memories.find_one({"_id": mem["_id"]})["content"] == "User moved to Mumbai from Pune"
    assert client.get(f"/memories/{mem['_id']}/related", headers=h).status_code == 200
    assert client.delete(f"/memories/{m1['id']}", headers=h).status_code == 200


def test_summarisation_after_long_chat(client, db, fake_llm):
    h = signup(client)
    c = make_companion(client, h)
    chat = client.post("/chats", json={"companion_id": c["id"]}, headers=h).json()
    for i in range(12):
        send(client, h, chat["id"], f"message number {i} about my day")
    ch = db.chats.find_one({"_id": chat["id"]})
    assert ch["summary"] == "They talked about life." and ch["summarized_count"] > 0
    assert db.companions.find_one({"_id": c["id"]})["relationship_summary"] == "A close bond."


def test_greeting_once(client, db):
    h = signup(client)
    c = make_companion(client, h)
    chat = client.post("/chats", json={"companion_id": c["id"]}, headers=h).json()
    assert client.post(f"/chats/{chat['id']}/greeting", headers=h).json()["message"]["kind"] == "greeting"
    assert client.post(f"/chats/{chat['id']}/greeting", headers=h).json()["message"] is None


def _setup_event(client, db, kind="reminder", fire=None, **settings):
    h = signup(client)
    if settings:
        client.put("/auth/settings", json=settings, headers=h)
    c = make_companion(client, h)
    user = db.users.find_one()
    now = utcnow()
    db.scheduled_events.insert_one({"_id": "ev1", "user_id": user["_id"], "companion_id": c["id"], "chat_id": None,
                                    "title": "Dentist appointment", "kind": kind, "event_at": now,
                                    "fire_at": fire or now - timedelta(minutes=1), "status": "pending", "attempts": 0})
    return h, c


def test_proactive_reminder_and_notification(client, db):
    h, c = _setup_event(client, db, quiet_hours_enabled=False)
    assert proactive.tick(db)["events"] == 1
    assert db.scheduled_events.find_one({"_id": "ev1"})["status"] == "done"
    n = client.get("/notifications", headers=h).json()
    assert n["unread"] == 1 and n["items"][0]["kind"] == "reminder"
    client.post("/notifications/read", headers=h)
    assert client.get("/notifications", headers=h).json()["unread"] == 0
    assert proactive.tick(db)["events"] == 0  # idempotent


def test_proactive_respects_preferences_and_lateness(client, db):
    _setup_event(client, db, reminders=False, quiet_hours_enabled=False)
    proactive.tick(db)
    assert db.scheduled_events.find_one({"_id": "ev1"})["status"] == "skipped"
    db.scheduled_events.update_one({"_id": "ev1"}, {"$set": {"status": "pending", "fire_at": utcnow() - timedelta(days=1)}})
    db.users.update_one({}, {"$set": {"settings.reminders": True}})
    proactive.tick(db)
    assert db.scheduled_events.find_one({"_id": "ev1"})["status"] == "expired"


def test_proactive_quiet_hours_reschedules(client, db):
    _setup_event(client, db, quiet_hours_enabled=True, quiet_start="00:00", quiet_end="23:59", timezone="UTC")
    proactive.tick(db)
    ev = db.scheduled_events.find_one({"_id": "ev1"})
    assert ev["status"] == "pending" and ev["fire_at"] > utcnow()


def test_proactive_retry_then_fail(client, db, fake_llm):
    _setup_event(client, db, quiet_hours_enabled=False)
    fake_llm.fail = True
    for _ in range(3):
        db.scheduled_events.update_one({"_id": "ev1", "status": "pending"}, {"$set": {"fire_at": utcnow()}})
        proactive.tick(db)
    assert db.scheduled_events.find_one({"_id": "ev1"})["status"] == "failed"


def test_daily_checkin_and_dates(client, db):
    h = signup(client, tz="UTC")
    client.put("/auth/settings", json={"daily_checkin": True, "checkin_time": "00:00", "quiet_hours_enabled": False}, headers=h)
    c = make_companion(client, h)
    now = utcnow().replace(hour=12)
    db.important_dates.insert_one({"_id": "d1", "user_id": db.users.find_one()["_id"], "companion_id": c["id"],
                                   "label": "User's birthday", "kind": "birthday", "month": now.month, "day": now.day,
                                   "last_fired_year": None})
    res = proactive.tick(db, now)
    assert res["checkins"] == 1 and res["dates"] == 1
    assert proactive.tick(db, now) == {"events": 0, "dates": 0, "checkins": 0}


def test_anonymous_sessions_are_isolated(client, fake_llm):
    a = client.post("/anonymous-chat", json={"message": "my secret is pineapple"}).json()
    b = client.post("/anonymous-chat", json={"message": "hello stranger"}).json()
    assert a["session_id"] != b["session_id"]
    client.post("/anonymous-chat", json={"message": "what did I say", "session_id": a["session_id"]})
    assert "pineapple" in str(fake_llm.calls[-1]) and "pineapple" not in str(fake_llm.calls[1])


def test_rate_limit(client, monkeypatch):
    from core.config import get_settings

    monkeypatch.setattr(get_settings(), "rate_limit_enabled", True)
    codes = [client.post("/anonymous-chat", json={"message": "hi"}).status_code for _ in range(16)]
    assert codes[-1] == 429 and codes[0] == 200


def test_export_and_delete_account(client, db):
    h = signup(client)
    c = make_companion(client, h, memories=["User likes tea"])
    exp = client.get("/account/export", headers=h).json()
    assert exp["user"]["email"] == "a@example.com" and "password" not in exp["user"] and len(exp["memories"]) == 1
    assert "embedding" not in exp["memories"][0]
    assert client.request("DELETE", "/account", json={"password": "wrong-pass"}, headers=h).status_code == 400
    assert client.request("DELETE", "/account", json={"password": "password123"}, headers=h).status_code == 200
    assert db.users.count_documents({}) == 0 and db.companions.count_documents({}) == 0


def test_mood_insights(client, db):
    h = signup(client)
    c = make_companion(client, h)
    chat = client.post("/chats", json={"companion_id": c["id"]}, headers=h).json()
    send(client, h, chat["id"], "I feel so lonely and sad tonight")
    send(client, h, chat["id"], "I got the job and I am so happy today")
    m = client.get("/insights/mood?days=7", headers=h).json()
    assert m["total"] == 2 and set(m["distribution"]) == {"loneliness", "joy"}


def test_internal_tick_auth(client):
    assert client.post("/internal/tick").status_code == 403
    assert client.post("/internal/tick", headers={"X-Cron-Secret": "cron-test-secret"}).status_code == 200


def test_v1_migration(db):
    db.users.insert_one({"_id": "u1", "email": "Old@Example.com", "password": "x", "settings": {"voiceMessages": True, "callSounds": False, "dataCollection": False}})
    db.companions.insert_one({"_id": "c1", "user_id": "u1", "name": "Mom", "personality": "Warm, Caring",
                              "description": "Relationship: Mother. Age: 55. Style: supportive",
                              "memories": ["Trip to Goa: beach (2019)"], "voice_id": None,
                              "created_at": datetime(2026, 1, 1, tzinfo=timezone.utc)})
    db.chats.insert_one({"_id": "ch1", "user_id": "u1", "companion_id": "c1", "updated_at": utcnow(),
                         "messages": [{"role": "user", "content": "hi"}, {"role": "assistant", "content": "hey"}]})
    db.memories.insert_one({"_id": ObjectId(), "user_id": "u1", "companion_id": "c1", "content": "User likes chess",
                            "created_at": utcnow()})
    migrations.run_all(db)
    migrations.run_all(db)  # idempotent
    assert db.users.find_one({"_id": "u1"})["email"] == "old@example.com"
    assert db.users.find_one({"_id": "u1"})["settings"] == {"call_sounds": False}
    c = db.companions.find_one({"_id": "c1"})
    assert c["relationship"] == "mother" and c["age"] == 55 and c["traits"] == ["Warm", "Caring"] and "memories" not in c
    assert [m["seq"] for m in db.messages.find({"chat_id": "ch1"}).sort("seq")] == [1, 2]
    assert db.chats.find_one({"_id": "ch1"})["message_count"] == 2
    assert db.memories.count_documents({"user_id": "u1"}) == 2
    assert all(isinstance(m["_id"], str) for m in db.memories.find())


def test_knowledge_base_rag_and_push(client, fake_llm, db):
    h = signup(client)
    c = make_companion(client, h)
    r = client.post(f"/companions/{c['id']}/knowledge", headers=h,
                    data={"title": "Trip plan", "text": "Goa trip: flight on 3 Jan, staying at Casa Azul in Anjuna."})
    assert r.status_code == 201 and r.json()["chunks"] == 1
    docs = client.get(f"/companions/{c['id']}/knowledge", headers=h).json()
    assert docs[0]["title"] == "Trip plan"
    chat = client.post("/chats", headers=h, json={"companion_id": c["id"]}).json()
    send(client, h, chat["id"], "where am I staying on the Goa trip Anjuna?")
    assert any("Casa Azul" in m["content"] for call in fake_llm.calls for m in call)
    assert client.post(f"/companions/{c['id']}/knowledge", headers=h, files={"file": ("x.pdf", b"x")}).status_code == 400
    assert client.delete(f"/companions/{c['id']}/knowledge/{docs[0]['id']}", headers=h).status_code == 200
    assert "key" in client.get("/push/public-key").json()
    sub = {"endpoint": "https://push.example/abc", "keys": {"p256dh": "k", "auth": "a"}}
    assert client.post("/push/subscribe", headers=h, json=sub).status_code == 200
    assert db.push_subscriptions.count_documents({}) == 1
