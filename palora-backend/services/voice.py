"""Speech: Groq Whisper STT, ElevenLabs TTS/cloning, ffmpeg conversion, prosody."""
import io
import logging
import os
import subprocess
import tempfile
import wave

import numpy as np
import requests

from core.config import get_settings
from services import persona

log = logging.getLogger("palora.voice")
EL = "https://api.elevenlabs.io/v1"
HALLUCINATIONS = {"", "you", "thank you.", "thanks for watching!", "thank you for watching.", "bye.", "."}


class VoiceError(RuntimeError):
    pass


def to_wav16k(data: bytes, suffix: str = ".bin") -> bytes:
    import imageio_ffmpeg

    with tempfile.TemporaryDirectory() as d:
        src, dst = os.path.join(d, "in" + suffix), os.path.join(d, "out.wav")
        open(src, "wb").write(data)
        r = subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-i", src, "-ar", "16000", "-ac", "1", dst],
                           stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=60)
        if r.returncode != 0:
            raise VoiceError("Could not read this audio file")
        return open(dst, "rb").read()


def _pcm(wav_bytes: bytes) -> tuple[np.ndarray, int]:
    with wave.open(io.BytesIO(wav_bytes)) as w:
        sr, n, ch, sw = w.getframerate(), w.getnframes(), w.getnchannels(), w.getsampwidth()
        raw = w.readframes(n)
    if sw != 2:
        raise VoiceError("Expected 16-bit PCM WAV")
    x = np.frombuffer(raw, np.int16).astype(np.float32) / 32768.0
    return (x.reshape(-1, ch).mean(axis=1) if ch > 1 else x), sr


def prosody(wav_bytes: bytes, words: int | None = None) -> dict:
    """Energy, pitch (autocorrelation on voiced frames) and speaking pace."""
    x, sr = _pcm(wav_bytes)
    if x.size < sr // 4:
        return {}
    frame = int(sr * 0.04)
    frames = x[: x.size // frame * frame].reshape(-1, frame)
    rms = np.sqrt((frames ** 2).mean(axis=1))
    voiced = frames[rms > max(0.01, np.percentile(rms, 60))]
    f0s = []
    lo, hi = sr // 400, sr // 70
    for f in voiced[:200]:
        f = f - f.mean()
        ac = np.correlate(f, f, "full")[frame - 1:]
        if ac[0] <= 0 or hi >= ac.size:
            continue
        lag = lo + int(np.argmax(ac[lo:hi]))
        if ac[lag] / ac[0] > 0.3:
            f0s.append(sr / lag)
    pitch = float(np.median(f0s)) if f0s else 0.0
    energy = float(rms.mean())
    out = {"energy": "energetic" if energy > 0.05 else "soft" if energy < 0.015 else "calm",
           "pitch": "unknown" if not pitch else "low" if pitch < 140 else "high" if pitch > 220 else "medium",
           "pitch_hz": round(pitch, 1)}
    if words:
        wps = words / (x.size / sr)
        out["pace"] = "slow" if wps < 1.8 else "fast" if wps > 3.3 else "normal"
    return out


LANG_CODES = {"english": "en", "hindi": "hi", "marathi": "mr", "urdu": "ur", "spanish": "es", "french": "fr",
              "german": "de", "tamil": "ta", "telugu": "te", "bengali": "bn", "gujarati": "gu"}


def transcribe(audio: bytes, filename: str = "audio.wav", language: str | None = "English") -> dict:
    """Speech to text in the companion's language. Without a fixed language Whisper guesses, and an Indian accent
    speaking English can come back written in Urdu or Hindi script."""
    from services.llm import _get_client

    code = LANG_CODES.get((language or "english").strip().lower(), "en")
    try:
        r = _get_client().audio.transcriptions.create(file=(filename, audio), model=get_settings().stt_model,
                                                      response_format="verbose_json", temperature=0, language=code)
    except Exception as e:
        raise VoiceError(f"Transcription failed: {e}") from e
    text = (getattr(r, "text", "") or "").strip()
    segs = getattr(r, "segments", None) or []
    nsp = [s.get("no_speech_prob", 0) if isinstance(s, dict) else getattr(s, "no_speech_prob", 0) for s in segs]
    if text.lower() in HALLUCINATIONS or (nsp and min(nsp) > 0.6):
        text = ""
    return {"text": text, "duration": float(getattr(r, "duration", 0) or 0)}


def voice_settings_for(companion: dict, emotion: str | None) -> dict:
    """Companion's voice settings, nudged to suit the user's emotional state."""
    vs = dict(persona.normalise_voice_settings(companion.get("voice_settings")))
    if emotion in ("sadness", "grief", "loneliness", "fear", "anxiety", "stress", "guilt", "shame"):
        vs.update(stability=vs["stability"] + 0.15, style=vs["style"] - 0.1, speed=vs["speed"] - 0.05)
    elif emotion in ("joy", "excitement", "pride", "love", "gratitude", "surprise"):
        vs.update(stability=vs["stability"] - 0.1, style=vs["style"] + 0.15, speed=vs["speed"] + 0.04)
    elif emotion in ("anger", "frustration"):
        vs.update(stability=vs["stability"] + 0.2, style=vs["style"] - 0.1)
    return persona.normalise_voice_settings(vs)


def _key() -> str:
    k = get_settings().elevenlabs_api_key
    if not k:
        raise VoiceError("ELEVENLABS_API_KEY is not configured")
    return k


LOCAL = "local:"  # voice ids cloned on the self-hosted voice server


def _vs(method: str, path: str, **kw):
    s = get_settings()
    return requests.request(method, s.voice_server_url.rstrip("/") + path,
                            headers={"X-Voice-Secret": s.voice_server_secret}, **kw)


def tts(text: str, voice_id: str | None, settings: dict | None = None) -> bytes:
    s = get_settings()
    if voice_id and voice_id.startswith(LOCAL):
        try:
            r = _vs("POST", "/tts", json={"voice_id": voice_id[len(LOCAL):], "text": text[:1000]}, timeout=90)
            if r.status_code == 200:
                return r.content
            log.warning("Voice server TTS failed (%s): %s", r.status_code, r.text[:200])
        except requests.RequestException as e:
            log.warning("Voice server unreachable: %s", e)
        voice_id = None  # fall back to the default ElevenLabs voice
    vs = persona.normalise_voice_settings(settings)
    body = {"text": text, "model_id": s.tts_model,
            "voice_settings": {**vs, "use_speaker_boost": True}}
    for vid in dict.fromkeys([voice_id or s.default_voice_id, s.default_voice_id]):
        try:
            r = requests.post(f"{EL}/text-to-speech/{vid}?output_format=mp3_44100_64", json=body,
                              headers={"xi-api-key": _key()}, timeout=30)
        except requests.RequestException as e:
            raise VoiceError(f"Speech synthesis failed: {e}") from e
        if r.status_code == 200:
            return r.content
        log.warning("TTS with voice %s failed (%s): %s", vid, r.status_code, r.text[:200])
        if r.status_code not in (400, 404, 422):  # only retry with default voice for voice problems
            break
    raise VoiceError("Speech synthesis failed")


def clone_voice(name: str, audio: bytes, filename: str) -> str:
    """ElevenLabs if the plan allows it, otherwise the free self-hosted voice server."""
    s = get_settings()
    if not s.elevenlabs_api_key and s.voice_server_url:
        return _clone_local(audio, filename)
    try:
        return _clone_elevenlabs(name, audio, filename)
    except VoiceError:
        if not s.voice_server_url:
            raise
        return _clone_local(audio, filename)


def _clone_local(audio: bytes, filename: str) -> str:
    try:
        r = _vs("POST", "/voices", files={"file": (filename, audio)}, timeout=180)
    except requests.RequestException as e:
        log.warning("Voice server unreachable: %s", e)
        raise VoiceError("The voice cloning server is offline right now. The default voice is used instead.") from e
    if r.status_code != 200:
        log.warning("Voice server cloning failed (%s): %s", r.status_code, r.text[:300])
        raise VoiceError("That recording couldn't be used for cloning. Try 30 seconds to 2 minutes of clear speech."
                         if r.status_code == 400 else "Voice cloning isn't available right now. The default voice is used instead.")
    return LOCAL + r.json()["voice_id"]


def _clone_elevenlabs(name: str, audio: bytes, filename: str) -> str:
    r = requests.post(f"{EL}/voices/add", headers={"xi-api-key": _key()}, data={"name": name[:60]},
                      files={"files": (filename, audio)}, timeout=120)
    if r.status_code != 200:
        log.warning("Voice cloning failed (%s): %s", r.status_code, r.text[:300])
        t = r.text.lower()
        if r.status_code in (401, 403) or "permission" in t or "unauthorized" in t:
            raise VoiceError("Voice cloning isn't enabled on the voice service account right now. The default voice is used instead.")
        if "instant_voice_cloning" in t or "subscription" in t or "quota" in t or "limit" in t:
            raise VoiceError("Voice cloning isn't available on the current voice plan. The default voice is used instead.")
        if r.status_code in (400, 422):
            raise VoiceError("That recording couldn't be used for cloning. Try 30 seconds to 2 minutes of clear speech.")
        raise VoiceError("Voice cloning failed. Please try again later.")
    return r.json()["voice_id"]


def delete_voice(voice_id: str | None) -> None:
    if not voice_id or voice_id == get_settings().default_voice_id:
        return
    if voice_id.startswith(LOCAL):
        try:
            _vs("DELETE", f"/voices/{voice_id[len(LOCAL):]}", timeout=20)
        except Exception as e:
            log.warning("Could not delete local voice %s: %s", voice_id, e)
        return
    try:
        requests.delete(f"{EL}/voices/{voice_id}", headers={"xi-api-key": _key()}, timeout=20)
    except Exception as e:
        log.warning("Could not delete ElevenLabs voice %s: %s", voice_id, e)

