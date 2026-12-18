import io
import wave

import numpy as np

from conftest import make_companion, signup
from routes.voice import split_sentences
from services import voice


def _wav(seconds=1.0, freq=180.0, sr=16000) -> bytes:
    t = np.arange(int(sr * seconds)) / sr
    x = (0.3 * np.sin(2 * np.pi * freq * t) * 32767).astype(np.int16)
    b = io.BytesIO()
    with wave.open(b, "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(sr), w.writeframes(x.tobytes())
    return b.getvalue()


def test_split_sentences():
    s, rest = split_sentences("Hi there! How are you? I was")
    assert s == ["Hi there!", "How are you?"] and rest == "I was"
    s, rest = split_sentences("I was thinking", final=True)
    assert s == ["I was thinking"] and rest == ""


def test_prosody_pitch():
    p = voice.prosody(_wav(freq=180), words=4)
    assert 160 < p["pitch_hz"] < 200 and p["pitch"] == "medium" and p["pace"] == "fast"


def test_emotion_voice_settings():
    c = {"voice_settings": {"stability": 0.5, "style": 0.2, "speed": 1.0, "similarity_boost": 0.75}}
    assert voice.voice_settings_for(c, "sadness")["stability"] > 0.5
    assert voice.voice_settings_for(c, "joy")["style"] > 0.2


def test_voice_websocket_turn(client, db, fake_llm, monkeypatch):
    monkeypatch.setattr(voice, "transcribe", lambda audio, name, language=None: {"text": "I had a rough day at work", "duration": 2})
    monkeypatch.setattr(voice, "tts", lambda text, vid, vs=None: b"mp3:" + text.encode())
    fake_llm.reply = "Oh no. Tell me what happened? I'm listening."
    h = signup(client)
    c = make_companion(client, h)
    token = h["Authorization"].split()[1]
    with client.websocket_connect("/voice/ws") as ws:
        ws.send_json({"type": "auth", "token": token, "companion_id": c["id"]})
        ready = ws.receive_json()
        assert ready["type"] == "ready"
        ws.send_bytes(_wav())
        got = []
        while (m := ws.receive_json())["type"] != "turn_end":
            got.append(m)
        assert [m["type"] for m in got][:2] == ["status", "transcript"]
        audio = [m for m in got if m["type"] == "audio"]
        assert [a["seq"] for a in audio] == list(range(len(audio))) and len(audio) == 3
    msgs = list(db.messages.find({"chat_id": ready["chat_id"]}).sort("seq"))
    assert [m["modality"] for m in msgs] == ["voice", "voice"]
    assert msgs[1]["content"] == "Oh no. Tell me what happened? I'm listening."


def test_voice_websocket_rejects_bad_token(client):
    with client.websocket_connect("/voice/ws") as ws:
        ws.send_json({"type": "auth", "token": "bad", "companion_id": "x"})
        assert ws.receive_json()["fatal"] is True


def test_companion_created_with_default_voice_when_cloning_fails(client, monkeypatch):
    from conftest import signup
    from services import voice

    monkeypatch.setattr(voice, "to_wav16k", lambda data, suffix: b"wav")
    monkeypatch.setattr(voice, "prosody", lambda wav, dur=None: {})

    def deny(*a, **k):
        raise voice.VoiceError("Voice cloning isn't enabled on the voice service account right now.")
    monkeypatch.setattr(voice, "clone_voice", deny)
    h = signup(client)
    r = client.post("/companions", headers=h, data={"data": '{"name": "Maya"}'}, files={"voice_file": ("v.mp3", b"x" * 100)})
    assert r.status_code == 201 and r.json()["has_voice"] is False and "isn't enabled" in r.json()["voice_warning"]


def test_local_voice_server_clone_tts_delete(monkeypatch):
    from core.config import get_settings
    from services import voice

    s = get_settings()
    monkeypatch.setattr(s, "voice_server_url", "http://vs")
    monkeypatch.setattr(s, "voice_server_secret", "x" * 20)
    calls = []

    class R:
        def __init__(self, code, js=None, content=b""):
            self.status_code, self._js, self.content, self.text = code, js, content, ""

        def json(self):
            return self._js

    def fake(method, url, **kw):
        calls.append((method, url))
        return {"POST http://vs/voices": R(200, {"voice_id": "ab" * 16}), "POST http://vs/tts": R(200, content=b"MP3"),
                "DELETE http://vs/voices/" + "ab" * 16: R(200)}[f"{method} {url}"]
    monkeypatch.setattr(voice.requests, "request", fake)
    monkeypatch.setattr(voice, "_clone_elevenlabs", lambda *a: (_ for _ in ()).throw(voice.VoiceError("plan")))
    vid = voice.clone_voice("Maya", b"audio", "a.wav")
    assert vid == "local:" + "ab" * 16
    assert voice.tts("hi", vid) == b"MP3"
    voice.delete_voice(vid)
    assert [c[0] for c in calls] == ["POST", "POST", "DELETE"]
