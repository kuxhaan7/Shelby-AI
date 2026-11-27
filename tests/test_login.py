"""Login: signed cookies, the allowlist, and the Google callback. No network: Google is faked."""

import time
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from shelby.api import google_login, sessions
from shelby.api.allowlist import role_for_email
from shelby.api.rbac import Permission, User, current_user, require

CLIENT_ID = "test-client-id.apps.googleusercontent.com"
SECRET = "x" * 40


@pytest.fixture(autouse=True)
def env(monkeypatch):
    monkeypatch.setenv("SHELBY_SESSION_SECRET", SECRET)
    monkeypatch.setenv("GOOGLE_CLIENT_ID", CLIENT_ID)
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "client-secret")
    monkeypatch.setenv("SHELBY_OWNER_EMAILS", "Boss@Example.com")
    monkeypatch.setenv("SHELBY_VIEWER_EMAILS", "guest@example.com, other@example.com")
    monkeypatch.delenv("SHELBY_OWNER_TOKEN", raising=False)


# ── signed cookies ───────────────────────────────────────────────────────────

def test_signed_cookie_round_trips():
    token = sessions.sign({"email": "a@b.c"}, sessions.SESSION_SALT)
    assert sessions.unsign(token, sessions.SESSION_SALT, 60) == {"email": "a@b.c"}


def test_tampered_cookie_is_rejected():
    token = sessions.sign({"email": "a@b.c"}, sessions.SESSION_SALT)
    assert sessions.unsign(token[:-2] + "xx", sessions.SESSION_SALT, 60) is None


def test_expired_cookie_is_rejected():
    token = sessions.sign({"email": "a@b.c"}, sessions.SESSION_SALT)
    assert sessions.unsign(token, sessions.SESSION_SALT, 60) is not None  # fine now
    two_minutes_later = time.time() + 120
    with patch("itsdangerous.timed.time.time", return_value=two_minutes_later):
        assert sessions.unsign(token, sessions.SESSION_SALT, 60) is None


def test_cookie_with_the_wrong_purpose_is_rejected():
    token = sessions.sign({"email": "a@b.c"}, sessions.LOGIN_SALT)
    assert sessions.unsign(token, sessions.SESSION_SALT, 60) is None


def test_cookie_signed_with_another_secret_is_rejected(monkeypatch):
    token = sessions.sign({"email": "a@b.c"}, sessions.SESSION_SALT)
    monkeypatch.setenv("SHELBY_SESSION_SECRET", "y" * 40)
    assert sessions.unsign(token, sessions.SESSION_SALT, 60) is None


def test_nothing_verifies_without_a_strong_secret(monkeypatch):
    token = sessions.sign({"email": "a@b.c"}, sessions.SESSION_SALT)
    monkeypatch.setenv("SHELBY_SESSION_SECRET", "short")
    assert sessions.unsign(token, sessions.SESSION_SALT, 60) is None


# ── allowlist ────────────────────────────────────────────────────────────────

def test_allowlist_roles_ignore_case_and_spacing():
    assert role_for_email("boss@example.com") == "owner"
    assert role_for_email("  GUEST@example.com ") == "viewer"
    assert role_for_email("other@example.com") == "viewer"


def test_unlisted_or_empty_email_gets_nothing():
    assert role_for_email("stranger@example.com") is None
    assert role_for_email("") is None
    assert role_for_email(None) is None


# ── current_user with a cookie ───────────────────────────────────────────────

probe = FastAPI()


@probe.get("/who")
def who(user: User = Depends(current_user)):
    return {"role": user.role.value, "email": user.email}


@probe.get("/admin", dependencies=[Depends(require(Permission.VIEW_ADMIN))])
def admin():
    return {"ok": True}


def _cookie(email):
    return {sessions.SESSION_COOKIE: sessions.sign({"sub": "123", "email": email}, sessions.SESSION_SALT)}


def test_session_cookie_gives_the_allowlisted_role():
    client = TestClient(probe)
    assert client.get("/who", cookies=_cookie("boss@example.com")).json()["role"] == "owner"
    assert client.get("/who", cookies=_cookie("guest@example.com")).json()["role"] == "viewer"


def test_viewer_cookie_cannot_reach_owner_routes():
    assert TestClient(probe).get("/admin", cookies=_cookie("guest@example.com")).status_code == 403


def test_owner_cookie_reaches_owner_routes():
    assert TestClient(probe).get("/admin", cookies=_cookie("boss@example.com")).status_code == 200


def test_removing_an_email_locks_them_out_even_with_a_valid_cookie(monkeypatch):
    client = TestClient(probe)
    cookies = _cookie("guest@example.com")
    assert client.get("/who", cookies=cookies).json()["role"] == "viewer"
    monkeypatch.setenv("SHELBY_VIEWER_EMAILS", "")
    assert client.get("/who", cookies=cookies).json()["role"] == "anonymous"


def test_cookie_for_an_email_never_on_the_list_is_anonymous():
    assert TestClient(probe).get("/who", cookies=_cookie("stranger@example.com")).json()["role"] == "anonymous"


def test_forged_cookie_is_anonymous():
    client = TestClient(probe)
    assert client.get("/who", cookies={sessions.SESSION_COOKIE: "not-a-real-cookie"}).json()["role"] == "anonymous"


# ── /auth/login ──────────────────────────────────────────────────────────────

app = FastAPI()
app.include_router(google_login.router)


@pytest.fixture
def client():
    return TestClient(app, follow_redirects=False)


def test_login_redirects_to_google_with_state_nonce_and_pkce(client):
    response = client.get("/auth/login")
    assert response.status_code == 302
    url = urlparse(response.headers["location"])
    query = parse_qs(url.query)
    assert url.netloc == "accounts.google.com"
    assert query["client_id"] == [CLIENT_ID]
    assert query["redirect_uri"] == ["http://localhost:8000/auth/callback"]
    assert query["code_challenge_method"] == ["S256"]
    assert query["state"][0] and query["nonce"][0] and query["code_challenge"][0]
    assert sessions.LOGIN_COOKIE in response.cookies


def test_each_login_gets_a_fresh_state(client):
    first = parse_qs(urlparse(client.get("/auth/login").headers["location"]).query)["state"]
    second = parse_qs(urlparse(client.get("/auth/login").headers["location"]).query)["state"]
    assert first != second


def test_login_is_off_when_not_configured(client, monkeypatch):
    monkeypatch.delenv("GOOGLE_CLIENT_SECRET")
    assert client.get("/auth/login").status_code == 503


# ── /auth/callback ───────────────────────────────────────────────────────────

def _start_login(client):
    """Begin a login; returns (state, nonce) and leaves the login cookie on the client."""
    response = client.get("/auth/login")
    query = parse_qs(urlparse(response.headers["location"]).query)
    return query["state"][0], query["nonce"][0]


def _finish(client, state, nonce, email="guest@example.com", verified=True):
    claims = {"sub": "g-1", "email": email, "email_verified": verified, "nonce": nonce}
    with patch.object(google_login, "_exchange_code", return_value="fake-id-token"), \
         patch.object(google_login, "verify_id_token", return_value=claims):
        return client.get("/auth/callback", params={"code": "abc", "state": state})


def test_allowlisted_user_gets_a_session_cookie(client):
    state, nonce = _start_login(client)
    response = _finish(client, state, nonce)
    assert response.status_code == 303 and response.headers["location"] == "/"
    assert sessions.SESSION_COOKIE in response.cookies
    set_cookie = response.headers["set-cookie"].lower()
    assert "httponly" in set_cookie and "samesite=lax" in set_cookie


def test_user_not_on_the_allowlist_gets_no_session(client):
    state, nonce = _start_login(client)
    response = _finish(client, state, nonce, email="stranger@example.com")
    assert response.status_code == 403
    assert sessions.SESSION_COOKIE not in response.cookies


def test_unverified_google_email_is_refused(client):
    state, nonce = _start_login(client)
    assert _finish(client, state, nonce, verified=False).status_code == 403


def test_wrong_state_is_refused(client):
    _, nonce = _start_login(client)
    assert _finish(client, "some-other-state", nonce).status_code == 400


def test_callback_without_starting_a_login_is_refused(client):
    assert client.get("/auth/callback", params={"code": "abc", "state": "x"}).status_code == 400


def test_google_error_is_refused(client):
    assert client.get("/auth/callback", params={"error": "access_denied"}).status_code == 400


def test_bad_id_token_is_refused(client):
    state, _ = _start_login(client)
    with patch.object(google_login, "_exchange_code", return_value="t"), \
         patch.object(google_login, "verify_id_token", side_effect=ValueError("bad")):
        response = client.get("/auth/callback", params={"code": "abc", "state": state})
    assert response.status_code == 401 and sessions.SESSION_COOKIE not in response.cookies


# ── ID token checks (real signature verification with a throwaway key) ───────

@pytest.fixture(scope="module")
def keypair():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


def _token(keypair, **overrides):
    now = int(time.time())
    claims = {"iss": "https://accounts.google.com", "aud": CLIENT_ID, "sub": "g-1", "iat": now,
              "exp": now + 300, "nonce": "n1", "email": "guest@example.com", "email_verified": True}
    claims.update(overrides)
    return jwt.encode(claims, keypair, algorithm="RS256")


def _verify(keypair, token, nonce="n1"):
    with patch.object(google_login, "_signing_key", return_value=keypair.public_key()):
        return google_login.verify_id_token(token, CLIENT_ID, nonce)


def test_valid_id_token_passes(keypair):
    assert _verify(keypair, _token(keypair))["email"] == "guest@example.com"


@pytest.mark.parametrize("override", [
    {"aud": "someone-elses-client-id"},
    {"iss": "https://evil.example.com"},
    {"exp": int(time.time()) - 10},
])
def test_id_token_for_wrong_audience_issuer_or_expired_is_rejected(keypair, override):
    with pytest.raises(ValueError):
        _verify(keypair, _token(keypair, **override))


def test_id_token_with_wrong_nonce_is_rejected(keypair):
    with pytest.raises(ValueError):
        _verify(keypair, _token(keypair), nonce="a-different-nonce")


def test_id_token_signed_by_another_key_is_rejected(keypair):
    other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    with pytest.raises(ValueError):
        _verify(keypair, _token(other))


def test_login_is_off_while_the_google_keys_are_still_placeholders(monkeypatch):
    from fastapi import HTTPException
    from shelby.api import google_login
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "REPLACE_ME")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "REPLACE_ME")
    monkeypatch.setenv("SHELBY_SESSION_SECRET", "x" * 40)
    try:
        google_login._settings()
        raise AssertionError("login should be off")
    except HTTPException as exc:
        assert exc.status_code == 503
