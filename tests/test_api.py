"""HTTP API tests — real app and real stores in a temp dir, scripted fake model, no network."""

import time
from contextlib import contextmanager
from types import SimpleNamespace

import anthropic
import httpx
import pytest

pytest.importorskip("fastapi")
pytest.importorskip("apscheduler")

from fastapi.testclient import TestClient  # noqa: E402

import shelby.paths as paths  # noqa: E402
from shelby.api import main  # noqa: E402


def _usage():
    return SimpleNamespace(
        input_tokens=1, output_tokens=1, cache_read_input_tokens=0, cache_creation_input_tokens=0
    )


def reply(stop_reason, *blocks):
    return SimpleNamespace(stop_reason=stop_reason, content=list(blocks), usage=_usage())


def text(t):
    return SimpleNamespace(type="text", text=t)


def tool_use(name, args, id="t1"):
    return SimpleNamespace(type="tool_use", name=name, input=args, id=id)


class FakeClient:
    """Stands in for anthropic.Anthropic. `script` feeds messages.create; `chunks` feeds stream."""

    script: list = []
    chunks: list = []

    def __init__(self):
        self.calls = []
        self.messages = SimpleNamespace(create=self._create, stream=self._stream)

    def _create(self, **kwargs):
        self.calls.append(kwargs)
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    @contextmanager
    def _stream(self, **kwargs):
        self.calls.append(kwargs)
        chunks = self.chunks
        if isinstance(chunks, Exception):
            raise chunks
        yield SimpleNamespace(text_stream=iter(chunks), get_final_message=lambda: SimpleNamespace(usage=_usage()))


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "DATA_DIR", tmp_path)
    monkeypatch.setenv("SHELBY_OWNER_TOKEN", "owner-secret")
    monkeypatch.delenv("ELEVENLABS_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_SITE_VERIFICATION", raising=False)
    monkeypatch.setattr("shelby.agent.anthropic.Anthropic", FakeClient)
    FakeClient.script, FakeClient.chunks = [], []
    with TestClient(main.app) as c:
        yield c


OWNER = {"Authorization": "Bearer owner-secret"}


def chat(client, content="hi", **extra):
    return client.post("/chat", json={"messages": [{"role": "user", "content": content}], **extra})


# ── static / health ──────────────────────────────────────────────────────────

def test_index_serves_the_web_ui(client):
    r = client.get("/")
    assert r.status_code == 200 and "text/html" in r.headers["content-type"]


def test_health(client):
    assert client.get("/health").json() == {"status": "ok", "webhooks": 0}


def test_site_verification_only_serves_the_configured_file(client, monkeypatch):
    assert client.get("/googleabc123.html").status_code == 404
    monkeypatch.setenv("GOOGLE_SITE_VERIFICATION", "googleabc123.html")
    r = client.get("/googleabc123.html")
    assert r.status_code == 200 and r.text == "google-site-verification: googleabc123.html"
    assert client.get("/googleother.html").status_code == 404


# ── chat ─────────────────────────────────────────────────────────────────────

def test_chat_returns_reply_and_model(client):
    FakeClient.script = [reply("end_turn", text("hello"))]
    r = chat(client)
    assert r.status_code == 200
    body = r.json()
    assert body["reply"] == "hello" and body["model"] and "files" not in body


def test_web_chat_is_toolless_and_has_no_private_state(client):
    FakeClient.script = [reply("end_turn", text("hello"))]
    chat(client, "what do you remember about me?")
    call = main.public_agent._client.calls[0]
    assert "tools" not in call                      # no tools offered to the model
    assert "public demo" in call["system"][0]["text"]
    assert main.public_agent._notes is None and main.public_agent._skills is None


def test_web_chat_never_runs_a_tool_even_if_the_model_asks(client):
    FakeClient.script = [
        reply("tool_use", tool_use("write_memory", {"key": "pwned", "value": "yes"})),
    ]
    chat(client)
    assert main.notes.as_list() == []               # nothing was written to the owner's memory


def test_chat_rejects_bad_request_bodies(client):
    assert client.post("/chat", json={}).status_code == 422
    assert client.post("/chat", json={"messages": [{"role": "system", "content": "x"}]}).status_code == 422
    assert client.post("/chat", json={"messages": []}).status_code == 422  # nothing to answer


def test_chat_stream_flag_on_chat_is_rejected(client):
    assert chat(client, stream=True).status_code == 400


def test_chat_maps_model_errors_to_http_statuses(client):
    req = httpx.Request("POST", "https://api.anthropic.com/v1/messages")

    def status_error(cls, code):
        return cls("boom", response=httpx.Response(code, request=req), body=None)

    # Rate limited on every model in the chain -> 429
    FakeClient.script = [status_error(anthropic.RateLimitError, 429)] * 3
    assert chat(client).status_code == 429
    # Bad API key -> 502 with an explanation
    FakeClient.script = [status_error(anthropic.AuthenticationError, 401)]
    r = chat(client)
    assert r.status_code == 502 and "ANTHROPIC_API_KEY" in r.json()["detail"]
    # Anything else -> 500
    FakeClient.script = [RuntimeError("kaboom")]
    assert chat(client).status_code == 500


def test_chat_stream_emits_sse_chunks_then_done(client):
    FakeClient.chunks = ["Hel", "lo"]
    r = client.post("/chat/stream", json={"messages": [{"role": "user", "content": "hi"}]})
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
    assert r.text == "data: Hel\n\ndata: lo\n\ndata: [DONE]\n\n"


def test_chat_stream_reports_errors_in_band(client):
    FakeClient.chunks = RuntimeError("kaboom")
    r = client.post("/chat/stream", json={"messages": [{"role": "user", "content": "hi"}]})
    assert "[ERROR]" in r.text and r.text.endswith("data: [DONE]\n\n")


def test_download_route_is_gone(client):
    assert client.get("/download/anything.txt").status_code == 404


# ── owner-only routes ────────────────────────────────────────────────────────

OWNER_ROUTES = [
    ("get", "/admin/overview"),
    ("get", "/webhooks"),
    ("post", "/webhooks"),
    ("delete", "/webhooks/anything"),
]


@pytest.mark.parametrize("method, path", OWNER_ROUTES)
def test_owner_routes_reject_anonymous_and_wrong_tokens(client, method, path):
    send = getattr(client, method)
    kwargs = {"json": {"name": "x", "skill_name": "y"}} if method == "post" else {}
    assert send(path, **kwargs).status_code == 401
    assert send(path, headers={"Authorization": "Bearer wrong"}, **kwargs).status_code == 401
    assert send(path, headers={"Authorization": "owner-secret"}, **kwargs).status_code == 401  # no scheme


@pytest.mark.parametrize("method, path", OWNER_ROUTES)
def test_owner_routes_are_off_when_no_token_is_configured(client, monkeypatch, method, path):
    monkeypatch.delenv("SHELBY_OWNER_TOKEN")
    kwargs = {"json": {"name": "x", "skill_name": "y"}} if method == "post" else {}
    assert getattr(client, method)(path, headers=OWNER, **kwargs).status_code == 403


def test_admin_overview_shows_the_owners_private_state(client):
    assert client.get("/admin/overview", headers=OWNER).json() == {"memory": [], "skills": [], "webhooks": []}
    main.notes.write("name", "Kaushik")
    data = client.get("/admin/overview", headers=OWNER).json()
    assert [(m["key"], m["value"]) for m in data["memory"]] == [("name", "Kaushik")]


# ── webhooks ─────────────────────────────────────────────────────────────────

SKILL = "def run(**kwargs) -> str:\n    open(kwargs['out'], 'w').write(kwargs['msg'])\n    return 'ran'\n"


def _make_skill():
    main.skills.save("writer", "writes a file", SKILL)


def test_webhook_lifecycle(client, tmp_path):
    # can't bind to a skill that doesn't exist
    assert client.post("/webhooks", json={"name": "hook", "skill_name": "nope"}, headers=OWNER).status_code == 400

    _make_skill()
    created = client.post("/webhooks", json={"name": "hook", "skill_name": "writer"}, headers=OWNER)
    assert created.status_code == 200
    secret = created.json()["secret"]
    assert secret

    listed = client.get("/webhooks", headers=OWNER).json()["webhooks"]
    assert [w["name"] for w in listed] == ["hook"] and secret not in str(listed)

    target = tmp_path / "out.txt"
    url, body = "/webhooks/hook", {"out": str(target), "msg": "fired"}

    assert client.post(url, json=body).status_code == 401                              # no secret
    assert client.post(url, json=body, headers={"X-Shelby-Secret": "wrong"}).status_code == 401
    assert client.post("/webhooks/unknown", json=body).status_code == 404
    assert not target.exists()

    ok = client.post(url, json=body, headers={"X-Shelby-Secret": secret})
    assert ok.status_code == 200 and ok.json() == {"status": "accepted", "webhook": "hook"}
    for _ in range(20):  # skill runs in a background task
        if target.exists():
            break
        time.sleep(0.05)
    assert target.read_text() == "fired"

    # the ?secret= query form works too (for services that can't set headers)
    target.unlink()
    assert client.post(f"{url}?secret={secret}", json=body).status_code == 200

    assert client.delete("/webhooks/hook", headers=OWNER).status_code == 200
    assert client.delete("/webhooks/hook", headers=OWNER).status_code == 404
    assert client.post(url, json=body, headers={"X-Shelby-Secret": secret}).status_code == 404


def test_webhook_rejects_oversized_payloads(client):
    _make_skill()
    secret = client.post("/webhooks", json={"name": "big", "skill_name": "writer"}, headers=OWNER).json()["secret"]
    r = client.post("/webhooks/big", content=b"x" * (1024 * 1024 + 1), headers={"X-Shelby-Secret": secret})
    assert r.status_code == 413


# ── voice (needs ElevenLabs; without a key it must say so, not crash) ────────

def test_voice_endpoints_report_missing_key(client):
    assert client.post("/tts", json={"text": "hello"}).status_code == 503
    assert client.post("/stt", files={"audio": ("a.webm", b"data", "audio/webm")}).status_code == 503
