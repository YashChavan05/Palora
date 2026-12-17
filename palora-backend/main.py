import logging
import threading
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from core import metrics
from core.config import get_settings
from database import ensure_indexes, get_db
from routes import account, auth, chats, companions, memories, public, voice
from services import embeddings, emotion, migrations, proactive

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("palora")


def _warm_up():
    try:
        emotion.classify("warming up the emotion model")
        embeddings.embed_query("warm up")
    except Exception:
        log.exception("Model warm-up failed")


@asynccontextmanager
async def lifespan(app: FastAPI):
    s = get_settings()
    stop = threading.Event()
    try:
        db = get_db()
        ensure_indexes(db)
        migrations.run_all(db)
    except Exception:
        log.exception("Startup database work failed; requests needing the database will error")
    threading.Thread(target=_warm_up, daemon=True).start()
    if s.enable_worker:
        threading.Thread(target=proactive.run_worker, args=(get_db, s.worker_interval_seconds, stop), daemon=True).start()
    yield
    stop.set()


app = FastAPI(title="Palora API", version="2.0.0", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=get_settings().origins, allow_credentials=False,
                   allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
                   allow_headers=["Authorization", "Content-Type"], expose_headers=["X-Request-ID"])


@app.middleware("http")
async def request_context(request: Request, call_next):
    rid = request.headers.get("x-request-id") or uuid.uuid4().hex[:12]
    start = time.perf_counter()
    try:
        response = await call_next(request)
    except Exception:
        log.exception("Unhandled error [%s] %s %s", rid, request.method, request.url.path)
        response = JSONResponse({"detail": "Something went wrong on our side.", "request_id": rid}, status_code=500)
    response.headers["X-Request-ID"] = rid
    route = request.scope.get("route")
    metrics.record(f"http {request.method} {getattr(route, 'path', 'unmatched')}", (time.perf_counter() - start) * 1000,
                   ok=response.status_code < 500)
    log.info("%s %s %s %.0fms [%s]", request.method, request.url.path, response.status_code,
             (time.perf_counter() - start) * 1000, rid)
    return response


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    errors = [{k: e.get(k) for k in ("loc", "msg", "type")} for e in exc.errors()]
    first = errors[0] if errors else {}
    field = ".".join(str(x) for x in first.get("loc", [])[1:])
    return JSONResponse({"detail": f"{field}: {first.get('msg', 'invalid')}" if field else "Invalid request",
                         "errors": errors}, status_code=422)


app.include_router(auth.router, prefix="/auth", tags=["auth"])
app.include_router(companions.router, prefix="/companions", tags=["companions"])
app.include_router(chats.router, prefix="/chats", tags=["chats"])
app.include_router(memories.router, prefix="/memories", tags=["memories"])
app.include_router(account.router, tags=["account"])
app.include_router(voice.router, tags=["voice"])
app.include_router(public.router, tags=["public"])


@app.get("/")
def root():
    return {"message": "Welcome to Palora API", "docs": "/docs"}
