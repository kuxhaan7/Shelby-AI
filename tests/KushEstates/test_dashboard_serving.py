"""Owner-only serving of the dashboard at `/kushestates` (Shelby stays at `/`). No database: nothing here touches Postgres."""
import pytest
from fastapi.testclient import TestClient

from shelby.api import main, sessions

OWNER = {"Authorization": "Bearer owner-secret"}


@pytest.fixture(autouse=True)
def env(monkeypatch):
    monkeypatch.setenv("SHELBY_OWNER_TOKEN", "owner-secret")
    monkeypatch.setenv("SHELBY_SESSION_SECRET", "x" * 40)
    monkeypatch.setenv("SHELBY_VIEWER_EMAILS", "guest@example.com")
    monkeypatch.delenv("SHELBY_OWNER_EMAILS", raising=False)
    monkeypatch.delenv("GOOGLE_SITE_VERIFICATION", raising=False)


@pytest.fixture
def dist(tmp_path, monkeypatch):
    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text("<html>DASHBOARD-MARKER</html>", encoding="utf-8")
    (tmp_path / "assets" / "app.js").write_text("console.log(1)", encoding="utf-8")
    (tmp_path / "secret.txt").write_text("nope", encoding="utf-8")
    monkeypatch.setattr(main, "DASHBOARD_DIR", tmp_path)
    return tmp_path


@pytest.fixture
def client():
    return TestClient(main.app)  # no lifespan: it needs no scheduler or database


def _viewer_cookie():
    return {sessions.SESSION_COOKIE: sessions.sign({"sub": "1", "email": "guest@example.com"}, sessions.SESSION_SALT)}


def test_everyone_including_the_owner_gets_shelby_at_root(client, dist):
    for kwargs in ({}, {"cookies": _viewer_cookie()}, {"headers": OWNER}):
        r = client.get("/", **kwargs)
        assert r.status_code == 200 and "DASHBOARD-MARKER" not in r.text
        assert r.content == (main.STATIC_DIR / "index.html").read_bytes()


def test_shelby_page_has_a_kushestates_button_that_only_the_owner_sees():
    html = (main.STATIC_DIR / "index.html").read_text(encoding="utf-8")
    assert 'id="estates-btn"' in html and 'id="estates-btn" class="hbtn label estates" hidden' in html
    assert "isOwner){ const eb=document.getElementById('estates-btn'); eb.hidden=false" in html
    assert "location.href='/kushestates'" in html


def test_owner_gets_the_dashboard_at_kushestates(client, dist):
    r = client.get("/kushestates", headers=OWNER)
    assert r.status_code == 200 and "DASHBOARD-MARKER" in r.text


def test_kushestates_needs_the_owner(client, dist):
    for kwargs in ({}, {"cookies": _viewer_cookie()}):
        r = client.get("/kushestates", **kwargs)
        assert r.status_code in (401, 403) and "DASHBOARD-MARKER" not in r.text


def test_kushestates_is_404_for_the_owner_when_no_dashboard_build_exists(client, tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DASHBOARD_DIR", tmp_path / "missing")
    assert client.get("/kushestates", headers=OWNER).status_code == 404


def test_site_verification_still_applies_to_the_public_path(client, dist, monkeypatch):
    monkeypatch.setenv("GOOGLE_SITE_VERIFICATION", "abc123")
    assert 'content="abc123"' in client.get("/").text


def test_built_assets_are_served_to_the_owner_but_nothing_else_from_the_build_or_source(client, dist):
    assert client.get("/dashboard-assets/assets/app.js", headers=OWNER).text == "console.log(1)"
    assert client.get("/dashboard-assets/secret.txt", headers=OWNER).status_code == 404
    assert client.get("/dashboard-assets/assets/../secret.txt", headers=OWNER).status_code == 404
    assert client.get("/dashboard-assets/assets/%2e%2e/secret.txt", headers=OWNER).status_code == 404
    assert client.get("/dashboard-assets/src/main.tsx", headers=OWNER).status_code == 404


def test_built_assets_need_the_owner(client, dist):
    for kwargs in ({}, {"cookies": _viewer_cookie()}):
        r = client.get("/dashboard-assets/assets/app.js", **kwargs)
        assert r.status_code in (401, 403) and "console.log" not in r.text


def test_every_asset_url_in_a_real_build_resolves(client):
    """Needs `npm run build` in web/; skipped without it (Docker and CI build it)."""
    built = main.DASHBOARD_DIR / "index.html"
    if not built.is_file():
        pytest.skip("web/dist is not built")
    import re

    urls = re.findall(r'(?:src|href)="(/dashboard-assets/[^"]+)"', built.read_text(encoding="utf-8"))
    assert urls
    for url in urls:
        assert client.get(url, headers=OWNER).status_code == 200, url
