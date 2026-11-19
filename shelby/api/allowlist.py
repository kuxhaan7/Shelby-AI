"""Who is allowed to log in, and as what. Anyone not listed here gets no access.

Set in .env as comma-separated emails:
    SHELBY_OWNER_EMAILS=you@example.com
    SHELBY_VIEWER_EMAILS=interviewer@example.com, other@example.com

Read on every call, so removing an email takes effect on that person's next request,
even if their cookie is still valid.
"""

from __future__ import annotations

import os


def _emails(variable: str) -> set[str]:
    return {e.strip().lower() for e in os.getenv(variable, "").split(",") if e.strip()}


def role_for_email(email: str | None) -> str | None:
    """'owner', 'viewer', or None if this email is not on the allowlist."""
    address = (email or "").strip().lower()
    if not address:
        return None
    if address in _emails("SHELBY_OWNER_EMAILS"):
        return "owner"
    if address in _emails("SHELBY_VIEWER_EMAILS"):
        return "viewer"
    return None
