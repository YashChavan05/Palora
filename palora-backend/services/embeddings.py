"""Text embeddings for semantic memory.

Primary backend: fastembed (ONNX, CPU) with BAAI/bge-small-en-v1.5 (384 dims).
Fallback/test backend: a deterministic hashing embedder (no model download).

Every stored vector records the model id that produced it; vectors from different
models are never compared, they are re-embedded instead.
"""
import hashlib
import logging
import math
import re
import threading

import numpy as np

from core.config import get_settings

log = logging.getLogger("palora.embeddings")

HASH_DIM = 384
HASH_MODEL_ID = "hash-v1"

_model = None
_model_failed = False
_lock = threading.Lock()


def _fastembed():
    global _model, _model_failed
    if _model is None and not _model_failed:
        with _lock:
            if _model is None and not _model_failed:
                try:
                    from fastembed import TextEmbedding

                    _model = TextEmbedding(
                        model_name=get_settings().embedding_model,
                        cache_dir=get_settings().embedding_cache_dir,
                    )
                    log.info("Loaded embedding model %s", get_settings().embedding_model)
                except Exception as e:  # download/ONNX failure: degrade, don't crash
                    _model_failed = True
                    log.error("Embedding model unavailable, using hash embeddings: %s", e)
    return _model


def model_id() -> str:
    s = get_settings()
    if s.embedding_backend == "fastembed" and _fastembed() is not None:
        return s.embedding_model
    return HASH_MODEL_ID


_TOKEN = re.compile(r"[a-z0-9']+")


def _hash_vec(text: str) -> list[float]:
    vec = np.zeros(HASH_DIM, dtype=np.float32)
    toks = _TOKEN.findall(text.lower())
    feats = toks + [f"{a}_{b}" for a, b in zip(toks, toks[1:])]
    for f in feats:
        h = int.from_bytes(hashlib.blake2b(f.encode(), digest_size=8).digest(), "little")
        vec[h % HASH_DIM] += 1.0 if (h >> 63) & 1 else -1.0
    n = float(np.linalg.norm(vec))
    return (vec / n).tolist() if n else vec.tolist()


def embed_passages(texts: list[str]) -> list[list[float]]:
    if not texts:
        return []
    m = _fastembed() if get_settings().embedding_backend == "fastembed" else None
    if m is None:
        return [_hash_vec(t) for t in texts]
    return [v.astype(np.float32).tolist() for v in m.passage_embed(texts)]


def embed_query(text: str) -> list[float]:
    m = _fastembed() if get_settings().embedding_backend == "fastembed" else None
    if m is None:
        return _hash_vec(text)
    return next(iter(m.query_embed([text]))).astype(np.float32).tolist()


def cosine(a, b) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    va, vb = np.asarray(a, dtype=np.float32), np.asarray(b, dtype=np.float32)
    na, nb = float(np.linalg.norm(va)), float(np.linalg.norm(vb))
    if na == 0 or nb == 0:
        return 0.0
    return float(np.dot(va, vb) / (na * nb))


def cosine_many(query, matrix: list[list[float]]) -> list[float]:
    if not matrix:
        return []
    q = np.asarray(query, dtype=np.float32)
    m = np.asarray(matrix, dtype=np.float32)
    qn = float(np.linalg.norm(q))
    norms = np.linalg.norm(m, axis=1)
    norms[norms == 0] = 1.0
    if qn == 0:
        return [0.0] * len(matrix)
    return [float(x) for x in (m @ q) / (norms * qn)]


def thresholds() -> dict[str, float]:
    """Similarity thresholds tuned per backend (bge scores sit higher than hash scores)."""
    if model_id() == HASH_MODEL_ID:
        return {"duplicate": 0.9, "related": 0.5, "relevant": 0.12}
    return {"duplicate": 0.93, "related": 0.78, "relevant": 0.6}


def recency_weight(days: float, half_life_days: float = 30.0) -> float:
    return math.exp(-max(days, 0.0) * math.log(2) / half_life_days)
