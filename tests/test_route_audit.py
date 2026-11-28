"""Every route must be protected by a permission, or be on this short, reviewed list of public ones.

Adding a route without `Depends(require(...))` fails this test, so a forgotten check can't ship.
"""

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("apscheduler")

from fastapi.routing import APIRoute  # noqa: E402

from shelby.api import main  # noqa: E402
from shelby.api.rbac import Permission  # noqa: E402

# Public on purpose, and why.
PUBLIC_ROUTES = {
    ("GET", "/"): "the web UI",
    ("GET", "/health"): "uptime check; reveals only a count",
    ("GET", "/google{code}.html"): "Search Console verification; serves only the configured file",
    ("POST", "/chat"): "public chat: rate limited, spend capped, role decides which documents",
    ("POST", "/chat/stream"): "same as /chat",
    ("POST", "/stt"): "voice in: rate limited, off without an API key",
    ("POST", "/tts"): "voice out: rate limited, off without an API key",
    ("POST", "/webhooks/{name}"): "checks the webhook's own secret",
    ("GET", "/auth/login"): "starts Google login",
    ("GET", "/auth/callback"): "finishes Google login (checks state and nonce)",
    ("POST", "/auth/logout"): "clears the caller's own cookie",
    ("GET", "/auth/me"): "tells the caller their own role",
}


def _permissions(dependant) -> set[Permission]:
    found = set()
    for dep in dependant.dependencies:
        permission = getattr(dep.call, "permission", None)
        if permission:
            found.add(permission)
        found |= _permissions(dep)
    return found


def _api_routes(routes, inherited=frozenset()):
    """Every APIRoute with the permissions it inherits from the router it was included through.

    Newer FastAPI nests included routers (like /auth) one level down, so a plain loop over
    app.routes would silently skip them. Anything this walker doesn't recognise fails the
    test instead of being skipped."""
    for route in routes:
        if isinstance(route, APIRoute):
            yield route, inherited
        elif hasattr(route, "original_router"):
            context = route.include_context
            extra = {getattr(d.dependency, "permission", None) for d in context.dependencies} - {None}
            yield from _api_routes(route.original_router.routes, inherited | extra)
        elif type(route).__name__ not in ("Route", "Mount"):
            pytest.fail(f"the audit doesn't know how to inspect {type(route).__name__}")


def _routes():
    for route, inherited in _api_routes(main.app.routes):
        for method in route.methods - {"HEAD", "OPTIONS"}:
            yield method, route.path, route, inherited


def test_every_route_requires_a_permission_or_is_deliberately_public():
    unprotected = [
        f"{method} {path}" for method, path, route, inherited in _routes()
        if not (_permissions(route.dependant) or inherited) and (method, path) not in PUBLIC_ROUTES
    ]
    assert not unprotected, f"routes with no permission check and not on the public list: {unprotected}"


def test_the_public_list_has_no_stale_entries():
    existing = {(method, path) for method, path, _, _ in _routes()}
    assert set(PUBLIC_ROUTES) <= existing, set(PUBLIC_ROUTES) - existing


def test_owner_routes_ask_for_owner_permissions():
    required = {(m, p): _permissions(r.dependant) for m, p, r, _ in _routes()}
    assert required[("GET", "/admin/overview")] == {Permission.VIEW_ADMIN}
    assert required[("GET", "/admin/metrics")] == {Permission.VIEW_ADMIN}
    assert required[("POST", "/webhooks")] == {Permission.MANAGE_WEBHOOKS}
    assert required[("DELETE", "/webhooks/{name}")] == {Permission.MANAGE_WEBHOOKS}


def test_estates_routes_require_the_estates_permission():
    required = {(m, p): _permissions(r.dependant) | set(inherited) for m, p, r, inherited in _routes()}
    estates = {key: perms for key, perms in required.items() if key[1].startswith("/estates")}
    assert required[("GET", "/estates/deals")] == {Permission.MANAGE_ESTATES}
    assert len(estates) >= 15
    assert all(perms == {Permission.MANAGE_ESTATES} for perms in estates.values()), estates
