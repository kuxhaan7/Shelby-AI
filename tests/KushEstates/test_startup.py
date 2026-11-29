"""A KushEstates startup failure (database down, failed migration) must not stop the app:
it is logged, the estates routes answer 503 and the public app and scheduler run normally."""

import logging

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402


class _Engine:
    disposed = False

    def dispose(self):
        self.disposed = True


@pytest.fixture
def broken_startup(tmp_path, monkeypatch):
    import shelby.paths as paths
    from shelby.api import main

    engine = _Engine()
    monkeypatch.setattr(paths, "DATA_DIR", tmp_path)
    monkeypatch.setenv("SHELBY_OWNER_TOKEN", "owner-secret")
    monkeypatch.setenv("SHELBY_DATABASE_URL", "postgresql://nobody@127.0.0.1:1/none")
    monkeypatch.setattr(main.db, "get_engine", lambda url=None: engine)

    def fail():
        raise RuntimeError("connection refused")

    monkeypatch.setattr(main, "_open_estates", fail)
    shutdowns = []
    real_shutdown = main.TaskScheduler.shutdown
    monkeypatch.setattr(main.TaskScheduler, "shutdown",
                        lambda self: (shutdowns.append(True), real_shutdown(self)))
    return main, engine, shutdowns


def test_a_failed_estates_startup_is_logged_and_the_app_still_serves(broken_startup, caplog):
    main, engine, shutdowns = broken_startup
    with caplog.at_level(logging.ERROR), TestClient(main.app) as client:
        assert client.get("/health").status_code == 200
        r = client.get("/estates/deals", headers={"Authorization": "Bearer owner-secret"})
        assert r.status_code == 503
        assert "KushEstates is unavailable: see the server log" in r.text
        assert main.app.state.estates is None
    assert engine.disposed
    assert shutdowns == [True]
    assert any("KushEstates" in rec.getMessage() and rec.exc_info for rec in caplog.records)
