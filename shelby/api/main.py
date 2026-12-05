"""Shelby web server: the public chat UI and API, plus owner-only management routes."""

from __future__ import annotations

import json
import logging
import os
import re
import time
import uuid
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path

import anthropic
import litellm
from fastapi import BackgroundTasks, Depends, FastAPI, File, Header, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, PlainTextResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool

from .. import llm, public_chat
from ..agent import ShelbyAgent
from ..guardrails import client_ip, rate_limiter, spend_cap
from ..memory.notes import NotesStore
from ..observability import configure_logging, metrics, request_id_var
from .. import paths
from ..scheduler import TaskScheduler
from ..skills.registry import SkillRegistry
from ..webhooks import registry as webhooks
from ..KushEstates import Estates, db, seller_tools
from .estates_routes import router as estates_router
from .google_login import router as auth_router
from .rbac import Permission, Role, User, current_user, require, visibilities_for
from .models import ChatRequest, ChatResponse, FileLink, TTSRequest, WebhookCreateRequest

log = logging.getLogger(__name__)
configure_logging()

STATIC_DIR = Path(__file__).parent / "static"
# The built KushEstates dashboard (web/dist). Only the owner is ever served it; see kushestates_dashboard().
DASHBOARD_DIR = Path(__file__).resolve().parents[2] / "web" / "dist"
MAX_WEBHOOK_BYTES = 1024 * 1024
MAX_UPLOAD_BYTES = 25 * 1024 * 1024
UPLOAD_SUFFIXES = (".csv", ".csv.gz")

# Set at startup. Web chat never touches these: it only searches documents (public_chat).
# Skills and notes are the owner's private state, reachable only through the owner-only routes below.
skills: SkillRegistry | None = None
notes: NotesStore | None = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    global skills, notes

    skills = SkillRegistry()
    notes = NotesStore()
    scheduler = TaskScheduler(skill_registry=skills)
    await run_in_threadpool(scheduler.start)

    try:
        # KushEstates needs Postgres, which is optional: without a URL the app runs as before.
        # A startup failure (database down, failed migration) is logged and leaves the estates
        # routes answering 503; the public app and the scheduler keep running.
        app.state.estates = None
        app.state.estates_failed = False
        if db.database_url():
            try:
                app.state.estates = await run_in_threadpool(_open_estates)
            except Exception:
                log.exception("KushEstates failed to start; its routes answer 503")
                app.state.estates_failed = True
                try:
                    db.get_engine().dispose()
                except Exception:
                    log.exception("could not dispose the KushEstates database engine")

        yield
    finally:
        scheduler.shutdown()


def _open_estates() -> Estates:
    db.run_migrations()  # before Estates.open, which reads the agents table
    estates = Estates.open(db.get_engine())
    seller_tools.register(estates.sellers)
    return estates


app = FastAPI(
    title="Shelby AI",
    description="Claude-powered agent. Public chat is tool-less; management routes need the owner token.",
    version="1.0.0",
    lifespan=lifespan,
)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get(
    "/dashboard-assets/assets/{path:path}", include_in_schema=False,
    dependencies=[Depends(require(Permission.MANAGE_ESTATES))],
)
def dashboard_asset(path: str):
    """The built dashboard's JS and CSS, for the owner only (Vite's base is /dashboard-assets/).
    Looked up per request so a build that appears after startup is picked up."""
    root = (DASHBOARD_DIR / "assets").resolve()
    target = (root / path).resolve()
    if not target.is_file() or root not in target.parents:
        raise HTTPException(404, "Not found.")
    return FileResponse(target)


app.include_router(auth_router)
app.include_router(estates_router)


# ── Request IDs and timing ───────────────────────────────────────────────────

_REQUEST_ID = re.compile(r"[A-Za-z0-9-]{8,64}")


@app.middleware("http")
async def observe(request: Request, call_next):
    """Give every request an ID (the caller's X-Request-ID if it is well formed), return it
    in the response, and log and count each request with its route, status and duration."""
    supplied = request.headers.get("x-request-id", "")
    request_id = supplied if _REQUEST_ID.fullmatch(supplied) else uuid.uuid4().hex
    token = request_id_var.set(request_id)
    started = time.perf_counter()
    status = 500
    try:
        response = await call_next(request)
        status = response.status_code
        response.headers["X-Request-ID"] = request_id
        return response
    finally:
        seconds = time.perf_counter() - started
        route = getattr(request.scope.get("route"), "path", "unmatched")  # the pattern, not the raw URL
        metrics.record_request(request.method, route, status, seconds)
        log.info("request %s %s -> %d in %.3fs", request.method, request.url.path, status, seconds)
        request_id_var.reset(token)


# ── Web UI and health ────────────────────────────────────────────────────────

@app.get("/", include_in_schema=False)
async def index():
    # Shelby's own page, for everyone. The owner reaches KushEstates from its header button.
    # GOOGLE_SITE_VERIFICATION holds the code for Google's meta-tag verification.
    # (A value ending in .html is the file method, served by the route below.)
    code = os.getenv("GOOGLE_SITE_VERIFICATION", "")
    if code and not code.endswith(".html"):
        html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
        tag = f'<meta name="google-site-verification" content="{code}">'
        return HTMLResponse(html.replace("</head>", f"  {tag}\n</head>", 1))
    return FileResponse(STATIC_DIR / "index.html")


@app.get(
    "/kushestates", include_in_schema=False,
    dependencies=[Depends(require(Permission.MANAGE_ESTATES))],
)
async def kushestates_dashboard():
    """The KushEstates dashboard, for the signed-in owner only."""
    dashboard = DASHBOARD_DIR / "index.html"
    if not dashboard.is_file():
        raise HTTPException(404, "The KushEstates dashboard is not built.")
    return FileResponse(dashboard)


@app.get("/google{code}.html", include_in_schema=False)
async def google_site_verification_file(code: str):
    """Serve Google Search Console's HTML-file verification.

    Set GOOGLE_SITE_VERIFICATION to the exact filename Google gives you (for example
    google23b564cf2b84afcd.html). Any other /google*.html path returns 404, so this
    never acts as an open verification server for other hostnames.
    """
    filename = f"google{code}.html"
    if filename == os.getenv("GOOGLE_SITE_VERIFICATION", ""):
        return PlainTextResponse(f"google-site-verification: {filename}")
    raise HTTPException(404)


@app.get("/health")
async def health():
    return {"status": "ok", "webhooks": len(webhooks.list_webhooks())}


# ── Chat (public) ────────────────────────────────────────────────────────────

def _error_status(exc: Exception) -> tuple[int, str]:
    """Map a model-call exception to (http_status, message).

    Without this, a bad key, exhausted rate limits across the whole fallback chain,
    or a network blip would surface as a bare 500 with no explanation.
    """
    if isinstance(exc, (litellm.AuthenticationError, litellm.PermissionDeniedError)):
        return 502, "The model provider rejected this server's credentials."
    if isinstance(exc, litellm.RateLimitError):
        return 429, "Rate limited by the model provider. Try again shortly."
    if isinstance(exc, (litellm.APIConnectionError, litellm.Timeout, litellm.ServiceUnavailableError)):
        return 502, "Could not reach the model provider from the server."
    if isinstance(exc, litellm.APIError):
        return 502, "The model provider returned an error."
    if isinstance(exc, anthropic.AuthenticationError):
        return 502, "Claude API rejected the request: ANTHROPIC_API_KEY is missing or invalid."
    if isinstance(exc, anthropic.PermissionDeniedError):
        return 502, "Claude API denied the request — check the API key's permissions."
    if isinstance(exc, anthropic.RateLimitError):
        return 429, "Rate limited on every model in the fallback chain. Try again shortly."
    if isinstance(exc, anthropic.APIStatusError):
        return 502, f"Claude API error ({exc.status_code}): {getattr(exc, 'message', str(exc))}"
    if isinstance(exc, anthropic.APIConnectionError):
        return 502, "Could not reach the Claude API from the server."
    return 500, f"Unexpected error: {exc}"


def guard_chat(request: Request, user: User = Depends(current_user)) -> User:
    """Before any chat work: stop floods and runaway spend. The owner is exempt from the rate limit."""
    if spend_cap.exceeded():
        metrics.incr("guard.spend_cap")
        raise HTTPException(503, "Shelby has reached today's usage limit. Please try again tomorrow.")
    if user.role is not Role.OWNER:
        peer = request.client.host if request.client else None
        caller = user.id if user.role is not Role.ANONYMOUS else client_ip(peer, request.headers.get("x-forwarded-for"))
        wait = rate_limiter.check(caller)
        if wait:
            metrics.incr("guard.rate_limited")
            raise HTTPException(429, f"Too many requests. Try again in {int(wait)} seconds.",
                                headers={"Retry-After": str(int(wait))})
    return user


_owner_agent: ShelbyAgent | None = None


def _record_owner_usage(usage) -> None:
    """Record the owner agent's spend in the container's ledger; does nothing without a database."""
    from datetime import datetime, timezone

    from ..KushEstates.ledger import LedgerEntry

    estates = getattr(app.state, "estates", None)  # resolved per call, not captured at startup
    if estates is None:
        return
    estates.ledger.record(LedgerEntry(
        ts=datetime.now(timezone.utc), workspace="kushestates", agent="shelby", deal_id=None,
        model=usage.model, input_tokens=usage.input_tokens, output_tokens=usage.output_tokens,
        cache_read_tokens=usage.cache_read_tokens, cache_write_tokens=usage.cache_write_tokens,
        cost_usd=usage.cost_usd,
    ))


def _respond(messages: list[dict], user: User) -> public_chat.PublicReply:
    """The owner gets the full agent (tools, memory, skills, web search, MCP). Everyone else
    gets the document chat, which has no tools and can't reach anything private."""
    global _owner_agent
    if user.role is not Role.OWNER:
        return public_chat.respond(messages, visibilities_for(user))
    if _owner_agent is None:
        _owner_agent = ShelbyAgent(user=user, notes_store=notes, skill_registry=skills,
                                   usage_sink=_record_owner_usage)
    files: list[str] = []
    text, usage = _owner_agent.chat_with_usage(messages, collect_files=files)
    return public_chat.PublicReply(text, kind="agent", model=usage.model, cost_usd=usage.cost_usd,
                                   files=_download_links(files))


def _download_links(queued: list[str]) -> list[dict]:
    """Files the agent attached, as links the browser can download (see /files/{name}).
    Only files in the outbox can be downloaded."""
    outbox = paths.outbox_dir().resolve()
    links = []
    for raw in dict.fromkeys(queued):  # keep order, drop repeats
        p = Path(raw).resolve()
        if p.parent == outbox:
            links.append({"name": p.name, "url": f"/files/{p.name}"})
        else:
            log.warning("Not offering %s for download: it isn't in the outbox", p)
    return links


def _record_reply(reply: public_chat.PublicReply) -> None:
    metrics.incr(f"chat.{reply.kind}")
    if reply.pii_redacted:
        metrics.incr("guard.pii_redacted", reply.pii_redacted)
    if reply.cache_hit:
        metrics.incr("chat.cache_hit")
    log.info("chat kind=%s model=%s cost=$%.5f cache_hit=%s pii_redacted=%d",
             reply.kind, reply.model, reply.cost_usd, reply.cache_hit, reply.pii_redacted)


@app.post("/chat", response_model=ChatResponse)
async def chat(req: ChatRequest, user: User = Depends(guard_chat)):
    """Web chat. Visitors and viewers: answers only from the public documents, with citations,
    no tools and no memory. The signed-in owner: the full Shelby agent (see _respond)."""
    if req.stream:
        raise HTTPException(400, "Use /chat/stream for streaming responses")

    messages = [m.model_dump() for m in req.messages]
    try:
        # Searching and the model call are synchronous, so run them in a thread.
        reply = await run_in_threadpool(lambda: _respond(messages, user))
    except Exception as exc:
        log.exception("Chat request failed")
        status, detail = _error_status(exc)
        raise HTTPException(status, detail)
    _record_reply(reply)
    return ChatResponse(
        reply=reply.text, model=reply.model, grounded=reply.grounded,
        abstained=reply.abstained, citations=reply.citations,
        files=[FileLink(**f) for f in reply.files],
    )


@app.post("/chat/stream")
async def chat_stream(req: ChatRequest, user: User = Depends(guard_chat)):
    """Like /chat, as server-sent events ending with [DONE]. The answer is sent in one piece,
    because it is checked against the documents (or finished by the agent) before it is shown."""
    messages = [m.model_dump() for m in req.messages]

    async def events() -> AsyncGenerator[str, None]:
        try:
            reply = await run_in_threadpool(lambda: _respond(messages, user))
            _record_reply(reply)
            # A server-sent event is one "data:" line per line of text.
            yield "".join(f"data: {line}\n" for line in reply.text.split("\n")) + "\n"
        except Exception as exc:
            log.exception("Streaming chat failed")
            yield f"data: [ERROR] {_error_status(exc)[1]}\n\n"
        yield "data: [DONE]\n\n"

    return StreamingResponse(events(), media_type="text/event-stream")


# ── Voice (ElevenLabs) ───────────────────────────────────────────────────────

@app.post("/stt", dependencies=[Depends(guard_chat)])
async def stt(audio: UploadFile = File(...)):
    """Transcribe a browser mic recording to text."""
    if not os.getenv("ELEVENLABS_API_KEY"):
        raise HTTPException(503, "Voice input unavailable (ELEVENLABS_API_KEY not set)")
    data = await audio.read()
    if not data:
        raise HTTPException(400, "Empty audio upload")

    from ..tools.voice import transcribe
    text, err = await run_in_threadpool(transcribe, data, audio.content_type or "audio/webm")
    if not text:
        raise HTTPException(422, err or "Could not transcribe audio")
    return {"text": text}


@app.post("/tts", dependencies=[Depends(guard_chat)])
async def tts(req: TTSRequest):
    """Turn Shelby's reply into an MP3 the browser can play."""
    if not os.getenv("ELEVENLABS_API_KEY"):
        raise HTTPException(503, "Voice output unavailable (ELEVENLABS_API_KEY not set)")
    text = req.text.strip()
    if not text:
        raise HTTPException(400, "Empty text")

    from ..tools.voice import synthesise_mp3
    audio, err = await run_in_threadpool(synthesise_mp3, text)
    if audio is None:
        raise HTTPException(502, err or "TTS failed")
    return Response(content=audio, media_type="audio/mpeg")


# ── Files (owner-only): upload a CSV for the data-quality tools, download results ──

def _safe_name(filename: str) -> str:
    """A plain file name: no folders, only letters, digits, '.', '_' and '-'."""
    return re.sub(r"[^A-Za-z0-9._-]", "_", Path(filename or "").name).lstrip(".")[:100]


@app.post("/files", dependencies=[Depends(require(Permission.RUN_DATA_QUALITY))])
async def upload_file(file: UploadFile = File(...)):
    """Save a CSV to uploads/ and return its path, which the chat then hands to the agent.
    Uploading a file with the same name again replaces it (handy for a weekly export)."""
    name = _safe_name(file.filename)
    if not name.lower().endswith(UPLOAD_SUFFIXES):
        raise HTTPException(400, "Only .csv and .csv.gz files can be uploaded.")
    data = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, f"Files are limited to {MAX_UPLOAD_BYTES // (1024 * 1024)} MB.")
    if not data:
        raise HTTPException(400, "The file is empty.")
    path = paths.uploads_dir() / name
    await run_in_threadpool(path.write_bytes, data)
    log.info("Uploaded %s (%d bytes)", name, len(data))
    return {"name": name, "path": str(path.resolve()), "bytes": len(data)}


@app.get("/files/{name}", dependencies=[Depends(require(Permission.SEND_FILES))])
async def download_file(name: str):
    """Download a file the agent produced (it lives in the outbox)."""
    path = paths.outbox_dir() / _safe_name(name)
    if _safe_name(name) != name or not path.is_file():
        raise HTTPException(404, "No such file.")
    return FileResponse(path, filename=name)


# ── Webhooks: an outside event runs a saved skill ────────────────────────────
# Setup is owner-only. Triggering needs only the webhook's own secret.

@app.get("/webhooks", dependencies=[Depends(require(Permission.MANAGE_WEBHOOKS))])
async def webhooks_list():
    """List registered webhooks (secrets are never returned)."""
    return {"webhooks": webhooks.list_webhooks()}


@app.post("/webhooks", dependencies=[Depends(require(Permission.MANAGE_WEBHOOKS))])
async def webhooks_create(req: WebhookCreateRequest):
    """Register a webhook bound to an existing skill. The secret is returned once."""
    result = webhooks.create(req.name, req.skill_name, req.secret, skill_registry=skills)
    if not result.get("ok"):
        raise HTTPException(400, result.get("error", "Could not create webhook."))
    return result


@app.delete("/webhooks/{name}", dependencies=[Depends(require(Permission.MANAGE_WEBHOOKS))])
async def webhooks_delete(name: str):
    """Remove a webhook by name."""
    result = webhooks.remove(name)
    if not result.get("ok"):
        raise HTTPException(404, result.get("error", "Not found."))
    return result


@app.post("/webhooks/{name}")
async def webhooks_trigger(
    name: str,
    request: Request,
    background_tasks: BackgroundTasks,
    x_shelby_secret: str | None = Header(default=None),
):
    """Run the webhook's skill with the request's JSON body as its keyword arguments.

    The secret goes in the X-Shelby-Secret header, or in ?secret= for services that
    can't set headers. The skill runs in the background, so this returns immediately.
    """
    hook = webhooks.get(name)
    if not hook:
        raise HTTPException(404, "Unknown webhook.")
    if not webhooks.verify(name, x_shelby_secret or request.query_params.get("secret") or ""):
        raise HTTPException(401, "Invalid or missing webhook secret.")

    raw = await request.body()
    if len(raw) > MAX_WEBHOOK_BYTES:
        raise HTTPException(413, "Payload too large.")
    try:
        payload = json.loads(raw) if raw else {}
        if not isinstance(payload, dict):
            payload = {"payload": payload}
    except json.JSONDecodeError:
        payload = {"raw": raw.decode("utf-8", errors="replace")}

    background_tasks.add_task(_run_webhook_skill, name, hook["skill"], payload)
    return {"status": "accepted", "webhook": name}


def _run_webhook_skill(name: str, skill_name: str, payload: dict) -> None:
    try:
        result = skills.run(skill_name, payload)
    except Exception as exc:
        result = f"raised: {exc}"
        log.error("Webhook '%s' -> skill '%s' %s", name, skill_name, result)
    log.info("Webhook '%s' ran skill '%s': %s", name, skill_name, str(result)[:300])


# ── Admin (owner-only) ───────────────────────────────────────────────────────

@app.get("/admin/overview", dependencies=[Depends(require(Permission.VIEW_ADMIN))])
async def admin_overview():
    """Everything Shelby has saved: memory, skills, and webhooks."""
    return await run_in_threadpool(lambda: {
        "memory": notes.as_list(),
        "skills": skills.list(),
        "webhooks": webhooks.list_webhooks(),
    })


@app.get("/admin/metrics", dependencies=[Depends(require(Permission.VIEW_ADMIN))])
async def admin_metrics():
    """Request counts, latencies, guardrail events and model spend since the server started."""
    return {**metrics.snapshot(), "llm": llm.stats(), "spend_today_usd": round(spend_cap.spent_today(), 5)}
