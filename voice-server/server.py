"""Palora voice server: free, self-hosted voice cloning with Kyutai Pocket TTS (CPU only).

POST   /voices          multipart `file` (any audio, 10 s - 2 min of clear speech) -> {"voice_id"}
POST   /tts             {"voice_id", "text"} -> audio/mpeg
DELETE /voices/{id}
GET    /health
Every call except /health needs the header `X-Voice-Secret: <VOICE_SERVER_SECRET>`.
"""
import hmac
import logging
import os
import re
import subprocess
import tempfile
import threading
import uuid
from collections import OrderedDict

import imageio_ffmpeg
import torch
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, File, Header, HTTPException, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response
from pydantic import BaseModel, Field

load_dotenv()
SECRET = os.environ.get("VOICE_SERVER_SECRET", "")
DATA = os.path.abspath(os.environ.get("VOICE_DATA_DIR", "voices"))
MAX_UPLOAD = 15 * 1024 * 1024
FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()
os.makedirs(DATA, exist_ok=True)
torch.set_num_threads(int(os.environ.get("TORCH_THREADS", os.cpu_count() or 4)))
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("voice-server")
if len(SECRET) < 16:
    raise SystemExit("Set VOICE_SERVER_SECRET (16+ random characters) in voice-server/.env")

app = FastAPI(title="Palora voice server")
_model, _model_err, _lock, _cache = None, None, threading.Lock(), OrderedDict()


def _load():
    global _model, _model_err
    try:
        from pocket_tts import TTSModel
        _model = TTSModel.load_model()
        log.info("Pocket TTS loaded (sample rate %s)", _model.sample_rate)
    except Exception as e:  # keep serving /health with the reason
        _model_err = str(e)
        log.exception("Model failed to load")


threading.Thread(target=_load, daemon=True).start()


def auth(x_voice_secret: str = Header(default="")):
    if not hmac.compare_digest(x_voice_secret.encode(), SECRET.encode()):
        raise HTTPException(401, "Bad voice server secret")


def model():
    if _model is None:
        raise HTTPException(503, _model_err or "Voice model is still loading")
    return _model


def _path(voice_id: str) -> str:
    if not re.fullmatch(r"[0-9a-f]{32}", voice_id):
        raise HTTPException(404, "Voice not found")
    return os.path.join(DATA, f"{voice_id}.pt")


def _ffmpeg(args: list[str], data: bytes) -> bytes:
    p = subprocess.run([FFMPEG, "-hide_banner", "-loglevel", "error", *args], input=data, capture_output=True, timeout=120)
    if p.returncode != 0:
        raise HTTPException(400, "Could not read that audio file")
    return p.stdout


def _state(voice_id: str):
    if voice_id in _cache:
        _cache.move_to_end(voice_id)
        return _cache[voice_id]
    path = _path(voice_id)
    if not os.path.exists(path):
        raise HTTPException(404, "Voice not found")
    st = torch.load(path, weights_only=True)
    _cache[voice_id] = st
    if len(_cache) > 20:
        _cache.popitem(last=False)
    return st


def _clone(data: bytes) -> str:
    m = model()
    wav = _ffmpeg(["-i", "pipe:0", "-ac", "1", "-ar", str(m.sample_rate), "-t", "30", "-f", "wav", "pipe:1"], data)
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as f:
        f.write(wav)
    try:
        with _lock:
            st = m.get_state_for_audio_prompt(f.name, truncate=True)
    except ValueError as e:  # e.g. cloning weights not downloaded (terms not accepted / no HF token)
        raise HTTPException(503, str(e)) from e
    finally:
        os.unlink(f.name)
    voice_id = uuid.uuid4().hex
    torch.save(st, _path(voice_id))
    return voice_id


def _speak(voice_id: str, text: str) -> bytes:
    m, st = model(), _state(voice_id)
    with _lock:
        audio = m.generate_audio(st, text, max_tokens=max(50, len(text) * 2))
    pcm = (audio.clamp(-1, 1) * 32767).to(torch.int16).numpy().tobytes()
    return _ffmpeg(["-f", "s16le", "-ar", str(m.sample_rate), "-ac", "1", "-i", "pipe:0", "-b:a", "64k", "-f", "mp3", "pipe:1"], pcm)


class SpeakIn(BaseModel):
    voice_id: str
    text: str = Field(min_length=1, max_length=1000)


@app.get("/health")
def health():
    return {"status": "ok" if _model else ("error" if _model_err else "loading"), "detail": _model_err}


@app.post("/voices", dependencies=[Depends(auth)])
async def create_voice(file: UploadFile = File(...)):
    data = await file.read(MAX_UPLOAD + 1)
    if not data or len(data) > MAX_UPLOAD:
        raise HTTPException(413, "Audio must be under 15 MB")
    return {"voice_id": await run_in_threadpool(_clone, data)}


@app.post("/tts", dependencies=[Depends(auth)])
async def tts(body: SpeakIn):
    return Response(await run_in_threadpool(_speak, body.voice_id, body.text), media_type="audio/mpeg")


@app.delete("/voices/{voice_id}", dependencies=[Depends(auth)])
def delete_voice(voice_id: str):
    path = _path(voice_id)
    _cache.pop(voice_id, None)
    if os.path.exists(path):
        os.remove(path)
    return {"deleted": True}
