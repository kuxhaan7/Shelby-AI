"""Shelby web server: the public chat UI and API, plus owner-only management routes."""

from __future__ import annotations

import json
import logging
import os
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path

import anthropic
import litellm
from fastapi import BackgroundTasks, Depends, FastAPI, File, Header, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, PlainTextResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool

from .. import public_chat
from ..memory.notes import NotesStore
from ..scheduler import HeartbeatScheduler
from ..skills.registry import SkillRegistry
from ..webhooks import registry as webhooks
from .google_login import router as auth_router
from .rbac import Permission, User, current_user, require, visibilities_for
from .models import ChatRequest, ChatResponse, TTSRequest, WebhookCreateRequest

log = logging.getLogger(__name__)

STATIC_DIR = Path(__file__).parent / "static"
MAX_WEBHOOK_BYTES = 1024 * 1024

# Set at startup. Web chat never touches these: it only searches documents (public_chat).
# Skills and notes are the owner's private state, reachable only through the owner-only routes below.
skills: SkillRegistry | None = None
notes: NotesStore | None = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    global skills, notes

    skills = SkillRegistry()
    notes = NotesStore()
    scheduler = HeartbeatScheduler()
    await run_in_threadpool(scheduler.start)

    yield

    scheduler.shutdown()


app = FastAPI(
    title="Shelby AI",
    description="Claude-powered agent. Public chat is tool-less; management routes need the owner token.",
    version="1.0.0",
    lifespan=lifespan,
)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
app.include_router(auth_router)


# ── Web UI and health ────────────────────────────────────────────────────────

@app.get("/", include_in_schema=False)
async def index():
    # GOOGLE_SITE_VERIFICATION holds the code for Google's meta-tag verification.
    # (A value ending in .html is the file method, served by the route below.)
    code = os.getenv("GOOGLE_SITE_VERIFICATION", "")
    if code and not code.endswith(".html"):
        html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
        tag = f'<meta name="google-site-verification" content="{code}">'
        return HTMLResponse(html.replace("</head>", f"  {tag}\n</head>", 1))
    return FileResponse(STATIC_DIR / "index.html")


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


@app.post("/chat", response_model=ChatResponse)
async def chat(req: ChatRequest, user: User = Depends(current_user)):
    """Web chat: answers only from the loaded documents, with citations.

    It has no tools and no memory. Which documents it may search depends on the caller's
    role (anonymous and viewers: public documents; the owner: public and owner documents).
    """
    if req.stream:
        raise HTTPException(400, "Use /chat/stream for streaming responses")

    messages = [m.model_dump() for m in req.messages]
    try:
        # Searching and the model call are synchronous, so run them in a thread.
        reply = await run_in_threadpool(lambda: public_chat.respond(messages, visibilities_for(user)))
    except Exception as exc:
        log.exception("Chat request failed")
        status, detail = _error_status(exc)
        raise HTTPException(status, detail)
    return ChatResponse(
        reply=reply.text, model=reply.model, grounded=reply.grounded,
        abstained=reply.abstained, citations=reply.citations,
    )


@app.post("/chat/stream")
async def chat_stream(req: ChatRequest, user: User = Depends(current_user)):
    """Like /chat, as server-sent events ending with [DONE]. The answer is sent in one piece,
    because it is checked against the documents before any of it is shown."""
    messages = [m.model_dump() for m in req.messages]
    allowed = visibilities_for(user)

    async def events() -> AsyncGenerator[str, None]:
        try:
            reply = await run_in_threadpool(lambda: public_chat.respond(messages, allowed))
            # A server-sent event is one "data:" line per line of text.
            yield "".join(f"data: {line}\n" for line in reply.text.split("\n")) + "\n"
        except Exception as exc:
            log.exception("Streaming chat failed")
            yield f"data: [ERROR] {_error_status(exc)[1]}\n\n"
        yield "data: [DONE]\n\n"

    return StreamingResponse(events(), media_type="text/event-stream")


# ── Voice (ElevenLabs) ───────────────────────────────────────────────────────

@app.post("/stt")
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


@app.post("/tts")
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
