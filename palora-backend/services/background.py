"""Background execution for post-turn work (extraction, summarisation).

Work never runs on the request path and failures are logged, never raised.
Tests set `INLINE = True` to run tasks synchronously.
"""
import logging
from concurrent.futures import ThreadPoolExecutor

log = logging.getLogger("palora.background")

INLINE = False
_pool = ThreadPoolExecutor(max_workers=3, thread_name_prefix="palora-bg")


def _run(fn, *args, **kwargs):
    try:
        fn(*args, **kwargs)
    except Exception:
        log.exception("Background task %s failed", getattr(fn, "__name__", fn))


def submit(fn, *args, **kwargs) -> None:
    if INLINE:
        _run(fn, *args, **kwargs)
    else:
        _pool.submit(_run, fn, *args, **kwargs)
