"""Who may do what: roles, permissions, and the FastAPI checks built on them.

Routes never look at a role name. They ask for a Permission, and ROLE_PERMISSIONS below
is the one table that says which roles hold it. Deny by default: a role holds only what
is listed for it.

Today the only way to become the owner is the SHELBY_OWNER_TOKEN bearer token. Google
login will add `viewer` and a second way to be `owner`; `current_user` is the one place
that will change when it does.
"""

from __future__ import annotations

import hmac
import os
from dataclasses import dataclass
from enum import Enum

from fastapi import Cookie, Depends, Header, HTTPException

from .allowlist import role_for_email
from .sessions import SESSION_COOKIE, SESSION_SALT, session_max_age, unsign



class Role(str, Enum):
    ANONYMOUS = "anonymous"  # anyone on the website, not logged in
    VIEWER = "viewer"        # logged in and on the allowlist (e.g. an interviewer)
    OWNER = "owner"          # you


class Permission(str, Enum):
    CHAT = "chat"
    SEARCH_PUBLIC_DOCS = "search_public_docs"
    USE_OWN_MEMORY = "use_own_memory"
    SEARCH_OWNER_DOCS = "search_owner_docs"
    MANAGE_SKILLS = "manage_skills"
    MANAGE_WEBHOOKS = "manage_webhooks"
    VIEW_ADMIN = "view_admin"


_PUBLIC = frozenset({Permission.CHAT, Permission.SEARCH_PUBLIC_DOCS})

ROLE_PERMISSIONS: dict[Role, frozenset[Permission]] = {
    Role.ANONYMOUS: _PUBLIC,
    Role.VIEWER: _PUBLIC | {Permission.USE_OWN_MEMORY},
    Role.OWNER: frozenset(Permission),
}


@dataclass(frozen=True)
class User:
    id: str
    role: Role
    email: str | None = None

    def can(self, permission: Permission) -> bool:
        return permission in ROLE_PERMISSIONS.get(self.role, frozenset())


ANONYMOUS_USER = User(id="anonymous", role=Role.ANONYMOUS)


def visibilities_for(user: User) -> list[str]:
    """Which document visibilities this user may search. Decided here, never by the request."""
    allowed = ["public"] if user.can(Permission.SEARCH_PUBLIC_DOCS) else []
    if user.can(Permission.SEARCH_OWNER_DOCS):
        allowed.append("owner")
    return allowed


def current_user(
    authorization: str | None = Header(default=None),
    session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
) -> User:
    """Work out who is calling. A missing or wrong credential means anonymous, not an error:
    whether that is allowed is up to each route's `require(...)`.

    Two ways in: the owner bearer token (for scripts), or a login session cookie. The
    cookie only says *who* someone is; their role is looked up in the allowlist on every
    request, so removing an email locks that person out immediately."""
    expected = os.getenv("SHELBY_OWNER_TOKEN", "")
    scheme, _, supplied = (authorization or "").partition(" ")
    if expected and scheme.lower() == "bearer" and hmac.compare_digest(supplied.encode(), expected.encode()):
        return User(id="owner", role=Role.OWNER)

    data = unsign(session, SESSION_SALT, session_max_age())
    if data:
        role = role_for_email(data.get("email"))
        if role:
            return User(id=str(data.get("sub", "")), role=Role(role), email=data["email"])
    return ANONYMOUS_USER


def require(permission: Permission):
    """A route dependency: let the call through only if the caller holds *permission*."""

    def dependency(user: User = Depends(current_user)) -> User:
        if user.can(permission):
            return user
        if user.role is Role.ANONYMOUS:
            if not os.getenv("SHELBY_OWNER_TOKEN"):
                raise HTTPException(403, "Owner access is disabled: SHELBY_OWNER_TOKEN is not set.")
            raise HTTPException(401, "Authentication required.", headers={"WWW-Authenticate": "Bearer"})
        raise HTTPException(403, "You don't have permission to do that.")

    return dependency
