<div align="center">

# 🌸 Palora — AI Companion Platform

### *Build emotional connections with personalized AI companions powered by real-time voice, memory, and empathy*

<br/>

[![Live Demo](https://img.shields.io/badge/🚀%20Live%20Demo-paloracom.vercel.app-6366f1?style=for-the-badge&logo=vercel&logoColor=white)](https://paloracom.vercel.app)
[![API Docs](https://img.shields.io/badge/📖%20API%20Docs-Swagger%20UI-10b981?style=for-the-badge&logo=fastapi&logoColor=white)](https://palora-i44h.onrender.com/docs)
[![Backend Status](https://img.shields.io/badge/Backend-Live%20on%20Render-0ea5e9?style=for-the-badge&logo=render&logoColor=white)](https://palora-i44h.onrender.com)

<br/>

![Python](https://img.shields.io/badge/Python-3.11.9-3776AB?style=flat-square&logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-0.110-009688?style=flat-square&logo=fastapi&logoColor=white)
![React](https://img.shields.io/badge/React-18.3-61DAFB?style=flat-square&logo=react&logoColor=black)
![TypeScript](https://img.shields.io/badge/TypeScript-5.8-3178C6?style=flat-square&logo=typescript&logoColor=white)
![MongoDB](https://img.shields.io/badge/MongoDB-Atlas-47A248?style=flat-square&logo=mongodb&logoColor=white)
![License](https://img.shields.io/badge/License-MIT-yellow?style=flat-square)

<br/>

> **Palora** is a full-stack AI companion platform that lets users create deeply personalized companions with custom personalities, persistent memory, real-time voice conversations, and emotion-aware responses — all running on a production-grade FastAPI + React architecture.

</div>

---

## 📸 Overview

Palora bridges the gap between generic chatbots and emotionally intelligent digital companions. Each companion remembers your conversations, adapts to your emotional state via a custom ML pipeline, responds in a cloned voice via ElevenLabs, and proactively reminds you of events you mention — making it feel genuinely present.

---

## ✨ Features (v2)

| Area | What it does |
|---|---|
| **Memory engine** | Semantic memories (bge-small embeddings) with importance, pinning, expiry, dedup/merge, auto-correction, related memories, rolling chat + relationship summaries, editable in the UI |
| **Knowledge base** | Upload notes or `.txt/.md` docs per companion; chunked, embedded and retrieved into replies (RAG) |
| **Emotional intelligence** | Emotion detection (ML classifier + lexicon + LLM), mood log and trends (Insights page), emotion-adaptive replies and voice |
| **Real-time voice** | WebSocket call with in-browser VAD, barge-in, sentence-pipelined TTS, voice cloning, prosody analysis, shared text/voice context, animated avatar |
| **Proactive companion** | Reminders + follow-ups from conversation, birthdays/anniversaries, daily check-ins, greetings, quiet hours, in-app + **Web Push** notifications |
| **Personalisation** | Personality, humour, speech style, reply length, emoji use, custom rules, templates, learned preferences, relationship-aware behaviour |
| **Security & privacy** | JWT with revocation, rate limits, strict CORS, isolated guest sessions, data export, account deletion |
| **Quality** | Backend (pytest), frontend (vitest), browser e2e (Playwright), retrieval + response-quality evals, metrics endpoint |

## 🛠️ Stack

React 18 · Vite · TypeScript · Tailwind · TanStack Query — FastAPI · MongoDB · Groq (`openai/gpt-oss-120b` chat, `gpt-oss-20b` extraction, Whisper STT) · ElevenLabs TTS · fastembed · scikit-learn

## 🚀 Run locally

```powershell
# Frontend
npm install
npm run dev                         # http://localhost:8080
npm run voice                       # voice cloning server on :8100 (separate terminal; see below)

# Backend
cd palora-backend
python -m venv .venv; .venv\Scripts\activate
pip install -r requirements-dev.txt
copy .env.example .env              # fill in the values below
uvicorn main:app --reload --port 8000
```

### Environment variables (`palora-backend/.env`)

| Variable | Required | Notes |
|---|---|---|
| `SECRET_KEY` | ✅ | 32+ random chars in production |
| `MONGO_URI`, `MONGO_DB` | ✅ | e.g. `mongodb://localhost:27017`, `palora` |
| `GROQ_API_KEY` | ✅ | chat, extraction, speech-to-text |
| `ELEVENLABS_API_KEY` | for voice | starts with `sk_`; enable the **voices_write** permission for voice cloning |
| `ALLOWED_ORIGINS` | prod | comma-separated frontend URLs |
| `CRON_SECRET` | prod | protects `/internal/tick` and `/internal/metrics` |
| `ENABLE_WORKER` | optional | in-process scheduler (default on) |
| `VAPID_PUBLIC_KEY`, `VAPID_PRIVATE_KEY`, `VAPID_SUBJECT` | for push | generate with `vapid --gen` (py-vapid) |
| `VOICE_SERVER_URL`, `VOICE_SERVER_SECRET` | for free cloning | self-hosted voice server (see below) |
| `LLM_MODEL`, `LLM_EXTRACT_MODEL` | optional | Groq model overrides |

Frontend: `VITE_API_URL` (defaults to `http://localhost:8000`).

## 🎙️ Free voice cloning (self-hosted)

`voice-server/` runs [Kyutai Pocket TTS](https://github.com/kyutai-labs/pocket-tts) on CPU. Palora tries ElevenLabs cloning first and
uses this server when the ElevenLabs plan doesn't allow cloning; if the server is down, companions fall back to the default voice.

1. Accept the terms at https://huggingface.co/kyutai/pocket-tts and create a **read** token at https://huggingface.co/settings/tokens.
2. Local: in `voice-server/.env` add `HF_TOKEN=hf_...`, then
   `python -m venv .venv; .venv\Scripts\pip install torch --index-url https://download.pytorch.org/whl/cpu; .venv\Scripts\pip install -r requirements.txt; .venv\Scripts\uvicorn server:app --port 8100`
3. Production: create an Oracle Cloud Always Free Ubuntu VM, copy `voice-server/` to it, run `HF_TOKEN=hf_... bash setup-oracle.sh`,
   and put the printed `VOICE_SERVER_URL` / `VOICE_SERVER_SECRET` into Render.

## ⏰ Proactive messages in production

Free hosting sleeps when idle, so point any cron service at the tick endpoint every 5 minutes:

```
POST https://<backend>/internal/tick      header  X-Cron-Secret: <CRON_SECRET>
```

Metrics: `GET /internal/metrics` with the same header (request/LLM latency p50/p95, error counts).

## 🧪 Tests & evals

```powershell
cd palora-backend; .venv\Scripts\python -m pytest -q          # API, memory, proactive, voice
.venv\Scripts\python evals\eval_memory_retrieval.py            # retrieval recall@6
.venv\Scripts\python evals\eval_response_quality.py            # LLM-judged reply quality (needs GROQ key)
cd ..; npx vitest run                                          # frontend unit tests
$env:E2E_CHANNEL="msedge"; npm run test:e2e                   # browser e2e in installed Edge (backend must be running)
$env:E2E_PUSH=1; npm run test:e2e                              # + real Web Push round trip
```

## 🗃️ Data migrations

On startup the backend migrates v1 data automatically (embedded chat messages → `messages`, memory format, settings). **Back up your database before the first v2 deploy.**

## 🔭 Roadmap

Video avatar (lip-synced), Hindi/Marathi voice, mobile app, group conversations.
