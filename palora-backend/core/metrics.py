"""In-process metrics (request rates, latency percentiles, error counts, AI call health)."""
import threading
import time
from collections import defaultdict, deque

_lock = threading.Lock()
_started = time.time()
_counts: dict[str, int] = defaultdict(int)
_latency: dict[str, deque] = defaultdict(lambda: deque(maxlen=500))


def record(name: str, ms: float | None = None, ok: bool = True) -> None:
    with _lock:
        _counts[f"{name}.total"] += 1
        if not ok:
            _counts[f"{name}.errors"] += 1
        if ms is not None:
            _latency[name].append(ms)


def snapshot() -> dict:
    with _lock:
        lat = {}
        for k, v in _latency.items():
            s = sorted(v)
            lat[k] = {"p50": round(s[len(s) // 2], 1), "p95": round(s[int(len(s) * 0.95) - 1 if len(s) > 1 else 0], 1), "n": len(s)}
        return {"uptime_s": int(time.time() - _started), "counts": dict(_counts), "latency_ms": lat}
