"""Sign in with Google (OpenID Connect, authorization-code flow with PKCE).

  /auth/login     sends the browser to Google, remembering a one-time state, nonce and PKCE key
  /auth/callback  Google sends the browser back here with a code; we trade it for an ID token,
                  check the token, check the email against the allowlist, and set a session cookie
  /auth/logout    clears the session cookie
  /auth/me        says who the caller is

Needs in .env: GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET, SHELBY_SESSION_SECRET. Optional:
GOOGLE_REDIRECT_URI (default http://localhost:8000/auth/callback).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import logging
import os
import secrets
from functools import lru_cache
from urllib.parse import urlencode

import httpx
import jwt
from fastapi import APIRouter, Cookie, Depends, HTTPException
from fastapi.responses import JSONResponse, RedirectResponse

from . import sessions
from .allowlist import role_for_email
from .rbac import User, current_user

log = logging.getLogger(__name__)

router = APIRouter(prefix="/auth", tags=["auth"])

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
JWKS_URL = "https://www.googleapis.com/oauth2/v3/certs"
ISSUERS = ["https://accounts.google.com", "accounts.google.com"]


def _settings() -> tuple[str, str, str]:
    client_id = sessions.secret_env("GOOGLE_CLIENT_ID")
    client_secret = sessions.secret_env("GOOGLE_CLIENT_SECRET")
    redirect_uri = os.getenv("GOOGLE_REDIRECT_URI", "http://localhost:8000/auth/callback")
    if not (client_id and client_secret and sessions.is_configured()):
        raise HTTPException(503, "Login is not configured on this server.")
    return client_id, client_secret, redirect_uri


def _secure_cookies(redirect_uri: str) -> bool:
    return redirect_uri.startswith("https://")


# ── the two network steps, kept small so tests can replace them ──────────────

def _exchange_code(code: str, verifier: str) -> str:
    """Trade the one-time code for Google's ID token."""
    client_id, client_secret, redirect_uri = _settings()
    response = httpx.post(
        TOKEN_URL,
        data={
            "code": code,
            "client_id": client_id,
            "client_secret": client_secret,
            "redirect_uri": redirect_uri,
            "grant_type": "authorization_code",
            "code_verifier": verifier,
        },
        timeout=10,
    )
    response.raise_for_status()
    return response.json()["id_token"]


@lru_cache(maxsize=1)
def _jwks() -> jwt.PyJWKClient:
    return jwt.PyJWKClient(JWKS_URL)


def _signing_key(id_token: str):
    """Google's public key that signed this token."""
    return _jwks().get_signing_key_from_jwt(id_token).key


def verify_id_token(id_token: str, client_id: str, nonce: str) -> dict:
    """Check the token's signature, issuer, audience, expiry and nonce. Raises ValueError if bad."""
    try:
        claims = jwt.decode(
            id_token,
            _signing_key(id_token),
            algorithms=["RS256"],
            audience=client_id,
            issuer=ISSUERS,
            options={"require": ["exp", "iat", "iss", "aud", "sub"]},
        )
    except jwt.PyJWTError as exc:
        raise ValueError(f"Invalid ID token: {exc}") from exc
    if not hmac.compare_digest(str(claims.get("nonce", "")), nonce):
        raise ValueError("Invalid ID token: nonce mismatch.")
    return claims


# ── routes ───────────────────────────────────────────────────────────────────

@router.get("/login")
def login():
    client_id, _, redirect_uri = _settings()
    state = secrets.token_urlsafe(32)
    nonce = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()

    url = AUTH_URL + "?" + urlencode({
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": "openid email",
        "state": state,
        "nonce": nonce,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "prompt": "select_account",
    })
    response = RedirectResponse(url, status_code=302)
    response.set_cookie(
        sessions.LOGIN_COOKIE,
        sessions.sign({"state": state, "nonce": nonce, "verifier": verifier}, sessions.LOGIN_SALT),
        max_age=sessions.LOGIN_MAX_AGE, httponly=True, samesite="lax", secure=_secure_cookies(redirect_uri),
    )
    return response


@router.get("/callback")
def callback(
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
    login_cookie: str | None = Cookie(default=None, alias=sessions.LOGIN_COOKIE),
):
    client_id, _, redirect_uri = _settings()
    if error:
        raise HTTPException(400, "Google sign-in was cancelled or failed.")

    pending = sessions.unsign(login_cookie, sessions.LOGIN_SALT, sessions.LOGIN_MAX_AGE)
    if not pending or not code or not state or not hmac.compare_digest(state, pending["state"]):
        raise HTTPException(400, "Login session expired or invalid. Please try again.")

    try:
        claims = verify_id_token(_exchange_code(code, pending["verifier"]), client_id, pending["nonce"])
    except ValueError as exc:
        log.warning("Rejected Google sign-in: %s", exc)
        raise HTTPException(401, "Could not verify your Google sign-in.")
    except httpx.HTTPError as exc:
        log.error("Google token exchange failed: %s", exc)
        raise HTTPException(502, "Could not reach Google. Please try again.")

    email = claims.get("email")
    if claims.get("email_verified") is not True or not email:
        raise HTTPException(403, "Your Google email is not verified.")
    if role_for_email(email) is None:
        log.warning("Sign-in refused: %s is not on the allowlist", email)
        raise HTTPException(403, "This account does not have access.")

    response = RedirectResponse("/", status_code=303)
    response.delete_cookie(sessions.LOGIN_COOKIE)
    response.set_cookie(
        sessions.SESSION_COOKIE,
        sessions.sign({"sub": claims["sub"], "email": email}, sessions.SESSION_SALT),
        max_age=sessions.session_max_age(), httponly=True, samesite="lax", secure=_secure_cookies(redirect_uri),
    )
    return response


@router.post("/logout")
def logout():
    response = JSONResponse({"ok": True})
    response.delete_cookie(sessions.SESSION_COOKIE)
    return response


@router.get("/me")
def me(user: User = Depends(current_user)):
    return {"role": user.role.value, "email": user.email}
