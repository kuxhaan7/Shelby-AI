"""RBAC: the role-to-permission table, and who counts as which role."""

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from shelby.api.rbac import (
    ANONYMOUS_USER,
    Permission,
    Role,
    User,
    ROLE_PERMISSIONS,
    current_user,
    require,
    visibilities_for,
)

VIEWER = User(id="v", role=Role.VIEWER, email="v@example.com")
OWNER = User(id="owner", role=Role.OWNER)


# ── the permission table ─────────────────────────────────────────────────────

def test_anonymous_can_only_chat_and_search_public_docs():
    held = {p for p in Permission if ANONYMOUS_USER.can(p)}
    assert held == {Permission.CHAT, Permission.SEARCH_PUBLIC_DOCS}


def test_viewer_adds_only_their_own_memory_and_hr_policies():
    held = {p for p in Permission if VIEWER.can(p)}
    assert held == {Permission.CHAT, Permission.SEARCH_PUBLIC_DOCS, Permission.USE_OWN_MEMORY,
                    Permission.READ_HR_POLICIES}


def test_owner_holds_every_permission():
    assert all(OWNER.can(p) for p in Permission)


def test_only_the_owner_can_reach_private_things():
    private = [Permission.SEARCH_OWNER_DOCS, Permission.MANAGE_WEBHOOKS, Permission.VIEW_ADMIN]
    for permission in private:
        assert not ANONYMOUS_USER.can(permission)
        assert not VIEWER.can(permission)
        assert OWNER.can(permission)


def test_every_role_has_an_entry_in_the_table():
    assert set(ROLE_PERMISSIONS) == set(Role)


# ── which documents each role may search ─────────────────────────────────────

def test_visibility_is_decided_by_role():
    assert visibilities_for(ANONYMOUS_USER) == ["public"]
    assert visibilities_for(VIEWER) == ["public"]
    assert visibilities_for(OWNER) == ["public", "owner"]


# ── who is calling ───────────────────────────────────────────────────────────

app = FastAPI()


@app.get("/whoami")
def whoami(user: User = Depends(current_user)):
    return {"role": user.role.value}


@app.get("/admin", dependencies=[Depends(require(Permission.VIEW_ADMIN))])
def admin():
    return {"ok": True}


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("SHELBY_OWNER_TOKEN", "owner-secret")
    return TestClient(app)


def test_no_credential_is_anonymous(client):
    assert client.get("/whoami").json() == {"role": "anonymous"}


def test_correct_owner_token_is_owner(client):
    assert client.get("/whoami", headers={"Authorization": "Bearer owner-secret"}).json() == {"role": "owner"}


@pytest.mark.parametrize("header", ["Bearer wrong", "owner-secret", "Basic owner-secret", "Bearer "])
def test_wrong_or_malformed_credentials_are_anonymous(client, header):
    assert client.get("/whoami", headers={"Authorization": header}).json() == {"role": "anonymous"}


def test_owner_token_is_ignored_when_none_is_configured(client, monkeypatch):
    monkeypatch.delenv("SHELBY_OWNER_TOKEN")
    assert client.get("/whoami", headers={"Authorization": "Bearer "}).json() == {"role": "anonymous"}


# ── the route guard ──────────────────────────────────────────────────────────

def test_guard_returns_401_for_anonymous(client):
    assert client.get("/admin").status_code == 401


def test_guard_lets_the_owner_in(client):
    assert client.get("/admin", headers={"Authorization": "Bearer owner-secret"}).status_code == 200


def test_guard_is_closed_when_no_token_is_configured(client, monkeypatch):
    monkeypatch.delenv("SHELBY_OWNER_TOKEN")
    assert client.get("/admin").status_code == 403


def test_guard_returns_403_for_a_logged_in_user_without_the_permission():
    guarded = FastAPI()
    guarded.dependency_overrides[current_user] = lambda: VIEWER

    @guarded.get("/admin", dependencies=[Depends(require(Permission.VIEW_ADMIN))])
    def admin_route():
        return {"ok": True}

    assert TestClient(guarded).get("/admin").status_code == 403


def test_the_terraform_placeholder_is_never_a_working_owner_token(monkeypatch):
    monkeypatch.setenv("SHELBY_OWNER_TOKEN", "REPLACE_ME")
    assert current_user(authorization="Bearer REPLACE_ME", session=None).role is Role.ANONYMOUS
