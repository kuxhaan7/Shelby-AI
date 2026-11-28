"""HTTP API tests — real app and real stores in a temp dir, scripted fake model, no network."""

import time
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import patch

import litellm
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

    last = None  # the most recent instance, so tests can see what the agent sent

    def __init__(self):
        FakeClient.last = self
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
    monkeypatch.setattr(main, "_owner_agent", None)  # each test gets a fresh agent and stores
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
# Web chat answers only from the loaded documents. The search and the model are faked here.

DOC_ANSWER = {
    "answer": "FPL is making its grid more resilient. [r.pdf p.54]",
    "abstained": False,
    "abstain_reason": None,
    "citations": [{"statement": "FPL is making its grid more resilient.", "source": "r.pdf",
                   "page": 54, "quote": "more resilient energy grid"}],
    "llm": {"model": "test-model", "cost_usd": 0.0, "cache_hit": False},
}
NO_ANSWER = {"answer": "I don't have that in the loaded documents.", "abstained": True,
             "abstain_reason": "low_retrieval_score", "citations": []}


@contextmanager
def fake_answer(result=DOC_ANSWER, error=None):
    """Replace the document search + model call. Yields the list of calls made to it."""
    calls = []

    def fake(question, visibility=None, **_):
        calls.append({"question": question, "visibility": visibility})
        if error:
            raise error
        return result

    with patch("shelby.public_chat.answer", fake):
        yield calls


def test_a_question_is_answered_from_the_documents_with_citations(client):
    with fake_answer():
        body = chat(client, "How does FPL prepare for storms?").json()
    assert body["reply"].startswith("FPL is making its grid more resilient.")
    assert body["grounded"] is True and body["abstained"] is False
    assert body["citations"][0]["source"] == "r.pdf" and body["citations"][0]["page"] == 54
    assert body["model"] == "test-model"


def test_a_question_the_documents_do_not_cover_is_declined_not_guessed(client):
    with fake_answer(NO_ANSWER):
        body = chat(client, "What is the capital of France?").json()
    assert body["abstained"] is True and body["citations"] == []
    assert body["reply"].startswith("I don't have that in the loaded documents.")


def test_a_greeting_gets_a_fixed_reply_and_searches_nothing(client):
    with fake_answer(error=AssertionError("searched")) as calls:
        body = chat(client, "hi").json()
    assert "Shelby" in body["reply"] and calls == []
    assert body["grounded"] is False


def test_an_image_only_message_is_declined(client):
    image = [{"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": "AAAA"}}]
    with fake_answer(error=AssertionError("searched")) as calls:
        body = chat(client, image).json()
    assert "can't analyze images" in body["reply"] and calls == []


def test_anonymous_visitors_can_only_search_public_documents(client):
    with fake_answer() as calls:
        chat(client, "How does FPL prepare for storms?")
    assert calls[0]["visibility"] == ["public"]


def owner_chat(client, content="hi"):
    return client.post("/chat", headers=OWNER, json={"messages": [{"role": "user", "content": content}]})


def test_the_owner_gets_the_full_agent_not_the_document_chat(client):
    FakeClient.script = [reply("end_turn", text("Hey Kush."))]
    with fake_answer(error=AssertionError("the owner must not get the document chat")):
        body = owner_chat(client, "hi").json()
    assert body["reply"] == "Hey Kush." and body["grounded"] is False
    offered = {t["name"] for t in FakeClient.last.calls[0]["tools"]}
    assert {"web_search", "read_memory", "learn_skill", "search_documents"} <= offered


def test_the_owner_agent_can_use_its_tools(client):
    FakeClient.script = [reply("tool_use", tool_use("calculate", {"expression": "6 * 7"})),
                         reply("end_turn", text("It's 42."))]
    assert owner_chat(client, "what is 6 times 7?").json()["reply"] == "It's 42."
    tool_result = FakeClient.last.calls[1]["messages"][-1]["content"][0]
    assert tool_result["type"] == "tool_result" and tool_result["content"] == "42"


def test_a_viewer_still_gets_the_document_chat(client):
    from shelby.api.rbac import Role, User, current_user
    main.app.dependency_overrides[current_user] = lambda: User(id="v", role=Role.VIEWER, email="v@x.com")
    try:
        with fake_answer() as calls:
            chat(client, "How does FPL prepare for storms?")
    finally:
        main.app.dependency_overrides.clear()
    assert calls[0]["visibility"] == ["public"]


def test_the_owner_agents_spend_counts_toward_the_daily_cap(client):
    from shelby import llm
    before = llm.stats()["cost_usd"]
    FakeClient.script = [reply("end_turn", text("ok"))]
    owner_chat(client)
    assert llm.stats()["cost_usd"] > before


def test_a_visitor_cannot_choose_their_own_visibility(client):
    with fake_answer() as calls:
        client.post("/chat", json={"messages": [{"role": "user", "content": "q q q q q q"}],
                                   "visibility": "owner"})
    assert calls[0]["visibility"] == ["public"]


def test_web_chat_code_has_no_route_to_tools_or_private_stores():
    from shelby import public_chat
    names = set(vars(public_chat))
    assert not names & {"NotesStore", "SkillRegistry", "dispatch", "ShelbyAgent", "TOOL_SCHEMAS"}


def test_chat_rejects_bad_request_bodies(client):
    assert client.post("/chat", json={}).status_code == 422
    assert client.post("/chat", json={"messages": [{"role": "system", "content": "x"}]}).status_code == 422
    assert client.post("/chat", json={"messages": []}).status_code == 422  # nothing to answer


def test_chat_stream_flag_on_chat_is_rejected(client):
    assert chat(client, stream=True).status_code == 400


def test_chat_maps_model_errors_to_http_statuses(client):
    def lite(cls):
        return cls(message="boom", llm_provider="anthropic", model="m")

    with fake_answer(error=lite(litellm.RateLimitError)):
        assert chat(client, "a real question here").status_code == 429
    with fake_answer(error=lite(litellm.AuthenticationError)):
        r = chat(client, "a real question here")
        assert r.status_code == 502 and "credentials" in r.json()["detail"]
    with fake_answer(error=RuntimeError("kaboom")):
        assert chat(client, "a real question here").status_code == 500


def test_chat_stream_sends_the_answer_then_done(client):
    with fake_answer():
        r = client.post("/chat/stream", json={"messages": [{"role": "user", "content": "storms?"}]})
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
    assert r.text == f"data: {DOC_ANSWER['answer']}\n\ndata: [DONE]\n\n"


def test_chat_stream_keeps_multi_line_answers_valid(client):
    with fake_answer({**DOC_ANSWER, "answer": "line one\nline two"}):
        r = client.post("/chat/stream", json={"messages": [{"role": "user", "content": "storms?"}]})
    assert r.text == "data: line one\ndata: line two\n\ndata: [DONE]\n\n"


def test_chat_stream_reports_errors_in_band(client):
    with fake_answer(error=RuntimeError("kaboom")):
        r = client.post("/chat/stream", json={"messages": [{"role": "user", "content": "storms?"}]})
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


# ── guardrails over HTTP ─────────────────────────────────────────────────────

def test_too_many_chat_requests_get_429_with_a_wait_time(client, monkeypatch):
    monkeypatch.setenv("SHELBY_RATE_LIMIT_PER_MIN", "2")
    with fake_answer():
        assert [chat(client, "storm plan?").status_code for _ in range(2)] == [200, 200]
        blocked = chat(client, "storm plan?")
    assert blocked.status_code == 429 and int(blocked.headers["Retry-After"]) > 0


def test_the_owner_is_not_rate_limited(client, monkeypatch):
    monkeypatch.setenv("SHELBY_RATE_LIMIT_PER_MIN", "1")
    FakeClient.script = [reply("end_turn", text("ok")) for _ in range(3)]
    codes = [owner_chat(client, "storm plan?").status_code for _ in range(3)]
    assert codes == [200, 200, 200]


def test_the_voice_routes_share_the_rate_limit(client, monkeypatch):
    monkeypatch.setenv("SHELBY_RATE_LIMIT_PER_MIN", "1")
    monkeypatch.delenv("ELEVENLABS_API_KEY", raising=False)
    assert client.post("/tts", json={"text": "hi"}).status_code == 503   # allowed in, then unavailable
    assert client.post("/tts", json={"text": "hi"}).status_code == 429


def test_the_chat_stops_when_the_daily_spend_cap_is_reached(client, monkeypatch):
    monkeypatch.setattr(main.spend_cap, "exceeded", lambda: True)
    with fake_answer(error=AssertionError("must not search")):
        r = chat(client, "storm plan?")
    assert r.status_code == 503 and "usage limit" in r.json()["detail"]


def test_personal_details_never_reach_the_search(client):
    with fake_answer() as calls:
        body = chat(client, "I am jane@example.com. How many customers does FPL serve?").json()
    assert "jane@example.com" not in calls[0]["question"]
    assert "removed personal details" in body["reply"]


# ── observability over HTTP ──────────────────────────────────────────────────

def test_every_response_carries_a_request_id(client):
    first, second = client.get("/health"), client.get("/health")
    assert len(first.headers["X-Request-ID"]) == 32
    assert first.headers["X-Request-ID"] != second.headers["X-Request-ID"]


def test_a_well_formed_request_id_from_the_caller_is_kept(client):
    assert client.get("/health", headers={"X-Request-ID": "trace-1234abcd"}).headers["X-Request-ID"] == "trace-1234abcd"


def test_a_malformed_request_id_is_replaced(client):
    bad = "x\ninjected: header"
    r = client.get("/health", headers={"X-Request-ID": "short"})
    assert r.headers["X-Request-ID"] != "short" and len(r.headers["X-Request-ID"]) == 32
    assert bad not in r.headers["X-Request-ID"]


def test_log_lines_carry_the_request_id(client, caplog):
    import logging
    from shelby.observability import RequestIdFilter
    caplog.handler.addFilter(RequestIdFilter())
    with caplog.at_level(logging.INFO, logger="shelby.api.main"):
        client.get("/health", headers={"X-Request-ID": "trace-1234abcd"})
    assert any(getattr(r, "request_id", "") == "trace-1234abcd" and "request GET /health" in r.getMessage()
               for r in caplog.records)


def test_metrics_are_owner_only(client):
    assert client.get("/admin/metrics").status_code == 401
    assert client.get("/admin/metrics", headers=OWNER).status_code == 200


def test_metrics_count_requests_by_route_pattern_and_chat_outcomes(client):
    with fake_answer():
        chat(client, "storm plan?")
    chat(client, "hi")
    client.delete("/webhooks/some-name")
    body = client.get("/admin/metrics", headers=OWNER).json()
    assert body["events"]["chat.answer"] == 1 and body["events"]["chat.small_talk"] == 1
    assert body["requests"]["POST /chat 200"] == 2
    assert "DELETE /webhooks/{name} 401" in body["requests"]      # the pattern, not each raw URL
    assert body["latency"]["POST /chat"]["count"] == 2
    assert "spend_today_usd" in body and "calls" in body["llm"]


# ── files: CSV upload and downloads (owner only) ─────────────────────────────

MESSY_CSV = b"id,state,amount\n1,CA,$1,200.00\n2,ca,$30.00\n2,ca,$30.00\n3,TX,\n"


def test_the_owner_can_upload_a_csv_and_the_agent_gets_its_path(client, tmp_path):
    r = client.post("/files", headers=OWNER, files={"file": ("sales report.csv", MESSY_CSV)})
    assert r.status_code == 200
    body = r.json()
    assert body["name"] == "sales_report.csv" and body["bytes"] == len(MESSY_CSV)
    assert (tmp_path / "uploads" / "sales_report.csv").read_bytes() == MESSY_CSV
    assert body["path"] == str((tmp_path / "uploads" / "sales_report.csv").resolve())


def test_only_the_owner_can_upload(client):
    from shelby.api.rbac import Role, User, current_user
    assert client.post("/files", files={"file": ("a.csv", b"x\n1\n")}).status_code == 401
    main.app.dependency_overrides[current_user] = lambda: User(id="v", role=Role.VIEWER, email="v@x.com")
    try:
        assert client.post("/files", files={"file": ("a.csv", b"x\n1\n")}).status_code == 403
    finally:
        main.app.dependency_overrides.clear()


def test_uploads_must_be_small_non_empty_csvs_with_a_plain_name(client, tmp_path, monkeypatch):
    def up(name, data=b"x\n1\n"):
        return client.post("/files", headers=OWNER, files={"file": (name, data)})

    assert up("notes.txt").status_code == 400
    assert up("empty.csv", b"").status_code == 400
    monkeypatch.setattr(main, "MAX_UPLOAD_BYTES", 10)
    assert up("big.csv", b"x" * 11).status_code == 413
    monkeypatch.setattr(main, "MAX_UPLOAD_BYTES", 1024)
    assert up("../../escape.csv").json()["name"] == "escape.csv"  # folders are dropped
    assert not (tmp_path.parent / "escape.csv").exists()


def test_downloads_come_only_from_the_outbox(client, tmp_path):
    (tmp_path / "outbox").mkdir(exist_ok=True)
    (tmp_path / "outbox" / "clean.csv").write_bytes(b"a\n1\n")
    (tmp_path / "memory.json").write_text("{}")
    assert client.get("/files/clean.csv").status_code == 401
    r = client.get("/files/clean.csv", headers=OWNER)
    assert r.status_code == 200 and r.text == "a\n1\n"
    assert "attachment" in r.headers["content-disposition"]
    assert client.get("/files/memory.json", headers=OWNER).status_code == 404
    assert client.get("/files/..%2Fmemory.json", headers=OWNER).status_code == 404


def test_the_agent_repairs_an_uploaded_csv_and_the_reply_links_the_result(client, tmp_path):
    pytest.importorskip("langgraph")
    path = client.post("/files", headers=OWNER, files={"file": ("sales.csv", MESSY_CSV)}).json()["path"]
    FakeClient.script = [reply("tool_use", tool_use("repair_dataset", {"path": path})),
                         reply("end_turn", text("Cleaned it."))]
    body = owner_chat(client, f"[Uploaded file: sales.csv at {path}]\n\nfix this").json()
    assert body["reply"] == "Cleaned it."
    names = [f["name"] for f in body["files"]]
    assert "sales_clean.csv" in names and all(f["url"] == f"/files/{f['name']}" for f in body["files"])
    assert client.get("/files/sales_clean.csv", headers=OWNER).status_code == 200

