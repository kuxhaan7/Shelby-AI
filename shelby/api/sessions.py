"""Signed, expiring cookies for login.

A cookie value is signed with SHELBY_SESSION_SECRET, so the browser can carry it but can't
edit it, and it stops working after max_age seconds. Each kind of cookie uses its own salt,
so a login-in-progress cookie can never be passed off as a finished session.

If the secret is missing or too short, nothing verifies: login fails closed.
"""

from __future__ import annotations

import os
from typing import Any

from itsdangerous import BadData, URLSafeTimedSerializer

SESSION_COOKIE = "shelby_session"   # a finished login
LOGIN_COOKIE = "shelby_oauth_tx"    # the few minutes between "go to Google" and "back again"
SESSION_SALT = "shelby.session"
LOGIN_SALT = "shelby.login"
LOGIN_MAX_AGE = 600                 # seconds


def session_max_age() -> int:
    return int(os.getenv("SHELBY_SESSION_HOURS", "8")) * 3600


# Terraform creates every Secret Manager slot holding this value until the real one is added.
PLACEHOLDER = "REPLACE_ME"


def secret_env(name: str) -> str:
    """A secret from the environment, or "" if it is missing or still the placeholder.
    Without this, a slot nobody filled in would make "REPLACE_ME" a working password."""
    value = os.getenv(name, "").strip()
    return "" if value == PLACEHOLDER else value


def is_configured() -> bool:
    return len(secret_env("SHELBY_SESSION_SECRET")) >= 32


def _serializer(salt: str) -> URLSafeTimedSerializer:
    if not is_configured():
        raise RuntimeError("SHELBY_SESSION_SECRET must be set to a random string of at least 32 characters.")
    return URLSafeTimedSerializer(os.environ["SHELBY_SESSION_SECRET"], salt=salt)


def sign(data: dict[str, Any], salt: str) -> str:
    return _serializer(salt).dumps(data)


def unsign(token: str | None, salt: str, max_age: int) -> dict[str, Any] | None:
    """The data inside a cookie, or None if it is missing, edited, expired, or misconfigured."""
    if not token or not is_configured():
        return None
    try:
        data = _serializer(salt).loads(token, max_age=max_age)
    except BadData:  # bad signature, expired, or malformed
        return None
    return data if isinstance(data, dict) else None
