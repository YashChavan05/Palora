"""Thin wrapper around the Groq chat API.

Always import this module (``from services import llm``) and call ``llm.chat(...)``
so tests can monkeypatch the functions in one place.
"""
import json
import logging
import re
import threading
from typing import Iterator

import time

from core import metrics
from core.config import get_settings

log = logging.getLogger("palora.llm")


class LLMError(RuntimeError):
    """The language model could not produce a usable answer."""


_client = None
_lock = threading.Lock()


def _get_client():
    global _client
    if _client is None:
        with _lock:
            if _client is None:
                from groq import Groq

                key = get_settings().groq_api_key
                if not key:
                    raise LLMError("GROQ_API_KEY is not configured")
                _client = Groq(api_key=key, timeout=45.0, max_retries=2)
    return _client


def _extra(model: str, max_tokens: int | None) -> dict:
    """Reasoning models spend tokens thinking before answering: budget for it and keep effort low."""
    if model.startswith("openai/gpt-oss"):
        return {"reasoning_effort": get_settings().llm_reasoning_effort,
                "max_tokens": (max_tokens or 600) + 1500}
    if model.startswith("qwen/"):
        return {"reasoning_effort": "none", "max_tokens": max_tokens}
    return {"max_tokens": max_tokens}


def _create(**kw):
    t = time.perf_counter()
    try:
        r = _get_client().chat.completions.create(**kw)
        metrics.record(f"llm {kw['model']}", (time.perf_counter() - t) * 1000)
        return r
    except Exception:
        metrics.record(f"llm {kw['model']}", ok=False)
        raise


def chat(
    messages: list[dict],
    *,
    model: str | None = None,
    temperature: float = 0.8,
    max_tokens: int | None = 600,
) -> str:
    try:
        model = model or get_settings().llm_model
        resp = _create(
            model=model, messages=messages, temperature=temperature, **_extra(model, max_tokens)
        )
    except LLMError:
        raise
    except Exception as e:  # network, auth, rate limit
        log.warning("LLM chat failed: %s", e)
        raise LLMError(str(e)) from e
    text = (resp.choices[0].message.content or "").strip()
    if not text:
        raise LLMError("Empty response from model")
    return text


def stream(
    messages: list[dict],
    *,
    model: str | None = None,
    temperature: float = 0.85,
    max_tokens: int | None = 600,
) -> Iterator[str]:
    try:
        model = model or get_settings().llm_model
        resp = _create(
            model=model, messages=messages, temperature=temperature, stream=True, **_extra(model, max_tokens)
        )
        for chunk in resp:
            if not chunk.choices:
                continue
            delta = chunk.choices[0].delta.content
            if delta:
                yield delta
    except LLMError:
        raise
    except Exception as e:
        log.warning("LLM stream failed: %s", e)
        raise LLMError(str(e)) from e


def _parse_json(text: str) -> dict:
    text = text.strip()
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", text, re.DOTALL)
        if not m:
            raise
        data = json.loads(m.group())
    if not isinstance(data, dict):
        raise ValueError("Expected a JSON object")
    return data


def chat_json(
    messages: list[dict],
    *,
    model: str | None = None,
    temperature: float = 0.2,
    max_tokens: int | None = 1200,
) -> dict:
    """Ask for a JSON object. Retries once on malformed output."""
    last_err: Exception | None = None
    for _ in range(2):
        try:
            m = model or get_settings().llm_extract_model
            resp = _create(
                model=m, messages=messages, temperature=temperature,
                response_format={"type": "json_object"}, **_extra(m, max_tokens),
            )
            return _parse_json(resp.choices[0].message.content or "")
        except LLMError:
            raise
        except Exception as e:
            last_err = e
            log.warning("LLM JSON call failed: %s", e)
    raise LLMError(f"Could not get valid JSON from model: {last_err}")
