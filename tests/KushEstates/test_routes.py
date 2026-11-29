"""The /estates API: owner-only, backed by Postgres, errors mapped to status codes."""

from datetime import date
import json
import re

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("apscheduler")

from fastapi.testclient import TestClient  # noqa: E402

import shelby.paths as paths  # noqa: E402
from shelby.api import main, sessions  # noqa: E402
from shelby.api.estates_routes import router  # noqa: E402
from tests.KushEstates.conftest import TEST_URL  # noqa: E402
from tests.KushEstates.fakes import reply, text  # noqa: E402

OWNER = {"Authorization": "Bearer owner-secret"}


def _app_client(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "DATA_DIR", tmp_path)
    monkeypatch.setenv("SHELBY_OWNER_TOKEN", "owner-secret")
    monkeypatch.setenv("SHELBY_SESSION_SECRET", "x" * 40)
    monkeypatch.setenv("SHELBY_VIEWER_EMAILS", "guest@example.com")
    monkeypatch.delenv("SHELBY_OWNER_EMAILS", raising=False)
    monkeypatch.delenv("ELEVENLABS_API_KEY", raising=False)
    monkeypatch.setattr(main, "_owner_agent", None)
    return TestClient(main.app)


@pytest.fixture
def client(db, fake_model, tmp_path, monkeypatch):
    monkeypatch.setenv("SHELBY_DATABASE_URL", TEST_URL)
    with _app_client(tmp_path, monkeypatch) as c:
        yield c


@pytest.fixture
def nodb_client(tmp_path, monkeypatch):
    monkeypatch.delenv("SHELBY_DATABASE_URL", raising=False)
    with _app_client(tmp_path, monkeypatch) as c:
        yield c


def _new_deal(client, **extra):
    r = client.post("/estates/deals", json={"address": "12 Oak St", **extra}, headers=OWNER)
    assert r.status_code == 201, r.text
    return r.json()


def _concrete(path):
    return re.sub(r"\{[^}]+\}", "x", path)


def test_estates_routes_return_503_when_no_database_is_configured(nodb_client):
    assert main.app.state.estates is None
    r = nodb_client.get("/estates/deals", headers=OWNER)
    assert r.status_code == 503
    assert r.json()["detail"] == "KushEstates database is not configured"
    assert nodb_client.get("/estates/overview", headers=OWNER).status_code == 503
    assert nodb_client.get("/health").status_code == 200


def test_anonymous_and_viewer_are_refused_on_every_estates_route(nodb_client):
    calls = [(m, _concrete(r.path)) for r in router.routes for m in r.methods - {"HEAD", "OPTIONS"}]
    assert len(calls) >= 15
    for method, url in calls:
        anon = nodb_client.request(method, url, json={})
        assert anon.status_code in (401, 403), (method, url, anon.status_code)
    nodb_client.cookies.set(sessions.SESSION_COOKIE,
                            sessions.sign({"sub": "1", "email": "guest@example.com"}, sessions.SESSION_SALT))
    for method, url in calls:
        viewer = nodb_client.request(method, url, json={})
        assert viewer.status_code == 403, (method, url, viewer.status_code)


def test_create_get_and_list_deals(client):
    deal = _new_deal(client, state="NJ", seller_name="Sam", numbers={"asking_price": 150000})
    assert re.fullmatch(r"[0-9a-f]{32}", deal["id"])
    assert deal["version"] == 1 and deal["stage"] == "lead"
    got = client.get(f"/estates/deals/{deal['id']}", headers=OWNER)
    assert got.status_code == 200 and got.json()["numbers"]["asking_price"] == 150000
    listed = client.get("/estates/deals", headers=OWNER).json()
    assert [d["id"] for d in listed] == [deal["id"]]


def test_patch_with_a_stale_version_is_409_with_current_version(client):
    deal = _new_deal(client)
    url = f"/estates/deals/{deal['id']}"
    ok = client.patch(url, json={"expected_version": 1, "notes": "hello"}, headers=OWNER)
    assert ok.status_code == 200 and ok.json()["version"] == 2 and ok.json()["notes"] == "hello"
    stale = client.patch(url, json={"expected_version": 1, "notes": "again"}, headers=OWNER)
    assert stale.status_code == 409
    assert stale.json()["current_version"] == 2 and "detail" in stale.json()


def test_string_currency_like_320000_dollars_is_422(client):
    r = client.post("/estates/deals", json={"address": "1 A St", "numbers": {"arv": "$320,000"}}, headers=OWNER)
    assert r.status_code == 422
    r = client.post("/estates/deals", json={"address": "1 A St", "numbers": {"arv": "320000"}}, headers=OWNER)
    assert r.status_code == 422
    deal = _new_deal(client)
    r = client.patch(f"/estates/deals/{deal['id']}",
                     json={"expected_version": 1, "numbers": {"asking_price": "$1"}}, headers=OWNER)
    assert r.status_code == 422


@pytest.mark.parametrize("field", ["stage", "history", "id", "version", "workspace", "dead_reason", "bogus"])
def test_bodies_reject_fields_the_owner_may_not_set(client, field):
    assert client.post("/estates/deals", json={"address": "1 A St", field: "x"}, headers=OWNER).status_code == 422
    deal = _new_deal(client)
    r = client.patch(f"/estates/deals/{deal['id']}", json={"expected_version": 1, field: "x"}, headers=OWNER)
    assert r.status_code == 422
    assert client.get(f"/estates/deals/{deal['id']}", headers=OWNER).json()["stage"] == "lead"


def test_a_deal_id_with_path_characters_is_404(client):
    assert client.get("/estates/deals/..%2F..%2Fx", headers=OWNER).status_code == 404
    assert client.get("/estates/deals/not-a-real-id", headers=OWNER).status_code == 404
    assert client.patch("/estates/deals/not-a-real-id", json={"expected_version": 1}, headers=OWNER).status_code == 404
    assert client.post("/estates/deals/not-a-real-id/analysis", headers=OWNER).status_code == 404


def test_analysis_with_two_comps_is_422(client):
    comps = [{"address": f"{i} B St", "sold_price": 200000, "sqft": 1000} for i in (1, 2)]
    deal = _new_deal(client, numbers={"comps": comps, "subject_sqft": 1000, "repairs": 20000})
    r = client.post(f"/estates/deals/{deal['id']}/analysis", headers=OWNER)
    assert r.status_code == 422


def test_analysis_returns_figures_and_changes_nothing(client):
    comps = [{"address": f"{i} B St", "sold_price": 200000, "sqft": 1000} for i in (1, 2, 3)]
    deal = _new_deal(client, numbers={"comps": comps, "subject_sqft": 1000, "repairs": 20000})
    r = client.post(f"/estates/deals/{deal['id']}/analysis", headers=OWNER)
    assert r.status_code == 200
    body = r.json()
    assert body["arv"] == 200000 and "| MAO |" in body["render"]
    assert client.get(f"/estates/deals/{deal['id']}", headers=OWNER).json()["version"] == 1


def test_move_changes_stage_only_with_a_reason_and_creates_the_entry_task(client):
    deal = _new_deal(client)
    url = f"/estates/deals/{deal['id']}/move"
    assert client.post(url, json={"stage": "analysis", "expected_version": 1}, headers=OWNER).status_code == 422
    assert client.post(url, json={"stage": "analysis", "reason": " ", "expected_version": 1},
                       headers=OWNER).status_code == 422
    assert client.post(url, json={"stage": "lead", "reason": "x", "expected_version": 1},
                       headers=OWNER).status_code == 400
    stale = client.post(url, json={"stage": "analysis", "reason": "go", "expected_version": 9}, headers=OWNER)
    assert stale.status_code == 409 and stale.json()["current_version"] == 1
    ok = client.post(url, json={"stage": "analysis", "reason": "go", "expected_version": 1}, headers=OWNER)
    assert ok.status_code == 200 and ok.json()["stage"] == "analysis"
    tasks = client.get("/estates/tasks", params={"deal_id": deal["id"]}, headers=OWNER).json()
    assert len(tasks) == 1


def test_tasks_create_list_and_patch(client):
    deal = _new_deal(client)
    t = client.post("/estates/tasks", json={"title": "Call back", "assignee": "kushaan", "deal_id": deal["id"]},
                    headers=OWNER)
    assert t.status_code == 201 and t.json()["source"] == "human"
    assert client.post("/estates/tasks", json={"title": "x", "assignee": "k", "deal_id": "nope"},
                       headers=OWNER).status_code == 404
    url = f"/estates/tasks/{t.json()['id']}"
    done = client.patch(url, json={"expected_version": 1, "status": "done"}, headers=OWNER)
    assert done.status_code == 200 and done.json()["status"] == "done"
    assert client.patch(url, json={"expected_version": 1, "status": "open"}, headers=OWNER).status_code == 409
    assert client.get("/estates/tasks", params={"status": "open"}, headers=OWNER).json() == []
    assert len(client.get("/estates/tasks", params={"status": "done"}, headers=OWNER).json()) == 1
    assert client.patch(url, json={"expected_version": 2, "source": "orchestrator"}, headers=OWNER).status_code == 422


def test_run_then_decision_flow_through_http(client, fake_model):
    deal = _new_deal(client, seller_name="Sam")
    fake_model.script += [reply("end_turn", text("Hi Sam, this is Kushaan. Are you open to an offer?"))]
    run = client.post(f"/estates/deals/{deal['id']}/run", json={"kind": "call_script"}, headers=OWNER)
    assert run.status_code == 200, run.text
    approval = run.json()
    assert approval["status"] == "pending" and approval["kind"] == "call_script"

    pending = client.get("/estates/approvals", params={"status": "pending", "deal_id": deal["id"]}, headers=OWNER)
    assert [a["id"] for a in pending.json()] == [approval["id"]]

    decided = client.post(f"/estates/approvals/{approval['id']}/decision",
                          json={"decision": "approve"}, headers=OWNER)
    assert decided.status_code == 200 and decided.json()["status"] == "approved"
    tasks = client.get("/estates/tasks", params={"deal_id": deal["id"]}, headers=OWNER).json()
    assert [t["title"] for t in tasks] == ["Make the call using the approved script"]

    again = client.post(f"/estates/approvals/{approval['id']}/decision", json={"decision": "approve"}, headers=OWNER)
    assert again.status_code == 409


def test_run_error_mapping(client, fake_model):
    deal = _new_deal(client)
    url = f"/estates/deals/{deal['id']}/run"
    assert client.post(url, json={"kind": "nope"}, headers=OWNER).status_code == 400
    assert client.post(url, json={"kind": "offer"}, headers=OWNER).status_code == 400
    fake_model.script += [RuntimeError("boom")]
    assert client.post(url, json={"kind": "call_script"}, headers=OWNER).status_code == 502
    client.post(f"/estates/deals/{deal['id']}/move",
                json={"stage": "closing", "reason": "x", "expected_version": 1}, headers=OWNER)
    assert client.post(url, json={"kind": "call_script"}, headers=OWNER).status_code == 400  # no agent there


def test_a_failed_check_decision_is_409_with_the_checks(client, fake_model):
    deal = _new_deal(client)
    fake_model.script += [reply("end_turn", text("Hi, I own this property and will sell it to you."))]
    approval = client.post(f"/estates/deals/{deal['id']}/run", json={"kind": "call_script"}, headers=OWNER).json()
    url = f"/estates/approvals/{approval['id']}/decision"
    r = client.post(url, json={"decision": "approve"}, headers=OWNER)
    assert r.status_code == 409
    failed = [c for c in r.json()["checks"] if not c["passed"]]
    assert failed and failed[0]["rule"] == "no_ownership_claim" and "detail" in r.json()
    over = client.post(url, json={"decision": "approve", "override_reason": "owner confirmed it is a joke"},
                       headers=OWNER)
    assert over.status_code == 200 and over.json()["override_reason"]


def test_overview_counts_deals_by_stage_and_pending_approvals(client, fake_model):
    first, second = _new_deal(client), _new_deal(client)
    client.post(f"/estates/deals/{second['id']}/move",
                json={"stage": "analysis", "reason": "go", "expected_version": 1}, headers=OWNER)
    fake_model.script += [reply("end_turn", text("Hello there."))]
    client.post(f"/estates/deals/{first['id']}/run", json={"kind": "call_script"}, headers=OWNER)
    r = client.get("/estates/overview", headers=OWNER)
    assert r.status_code == 200
    body = r.json()
    assert body["deals_by_stage"]["lead"] == 1 and body["deals_by_stage"]["analysis"] == 1
    assert body["deals_by_stage"]["dead"] == 0 and len(body["deals_by_stage"]) == 12
    assert body["pending_approvals"] == 1 and body["open_tasks"] == 1
    assert body["spend_today_usd"] > 0
    assert set(body["review"]) == {"closed_deals", "avg_days_lead_to_contract", "avg_days_contract_to_closing"}


def test_agents_are_listed(client):
    names = [a["name"] for a in client.get("/estates/agents", headers=OWNER).json()]
    assert "acquisitions" in names


def test_settings_round_trip(client):
    current = client.get("/estates/settings", headers=OWNER).json()
    assert current["flip_rate"] == 0.7
    current["flip_rate"] = 0.65
    current["default_assignment_fee"] = 10000
    put = client.put("/estates/settings", json=current, headers=OWNER)
    assert put.status_code == 200 and put.json()["flip_rate"] == 0.65
    again = client.get("/estates/settings", headers=OWNER).json()
    assert again["flip_rate"] == 0.65 and again["default_assignment_fee"] == 10000
    assert client.put("/estates/settings", json={**current, "surprise": 1}, headers=OWNER).status_code == 422
    assert client.put("/estates/settings", json={**current, "repair_ranges": {"light": [1, 2]}},
                      headers=OWNER).status_code == 422


BAD_SETTINGS = [
    {"flip_rate": -0.1}, {"flip_rate": 1.5}, {"rental_rate": 0}, {"stress_pct": 1.1}, {"repair_buffer": -1},
    {"default_assignment_fee": -1},
    {"repair_ranges": {"light": [60, 10], "medium": [25, 35], "heavy": [40, 60]}},
    {"repair_ranges": {"light": [10, 20], "medium": [25, 35]}},
    {"agent_models": {"acquisitions": ""}}, {"agent_models": {"acquisitions": "x" * 101}},
    {"agent_models": {"": "m"}},
]


@pytest.mark.parametrize("change", BAD_SETTINGS)
def test_settings_put_rejects_out_of_range_values_and_keeps_the_stored_ones(client, change):
    before = client.get("/estates/settings", headers=OWNER).json()
    assert client.put("/estates/settings", json={**before, **change}, headers=OWNER).status_code == 422
    assert client.get("/estates/settings", headers=OWNER).json() == before


def test_settings_put_rejects_nan(client):
    before = client.get("/estates/settings", headers=OWNER).json()
    body = json.dumps({**before, "flip_rate": float("nan")})
    r = client.put("/estates/settings", content=body, headers={**OWNER, "Content-Type": "application/json"})
    assert r.status_code == 422
    assert client.get("/estates/settings", headers=OWNER).json() == before


def test_infinite_money_is_422(client):
    body = '{"address": "1 A St", "numbers": {"arv": Infinity}}'
    r = client.post("/estates/deals", content=body, headers={**OWNER, "Content-Type": "application/json"})
    assert r.status_code == 422


def test_a_provider_error_is_not_echoed_but_is_logged(client, fake_model, caplog):
    deal = _new_deal(client)
    fake_model.script += [RuntimeError("sk-ant-SECRET123 provider said: 401")]
    with caplog.at_level("ERROR"):
        r = client.post(f"/estates/deals/{deal['id']}/run", json={"kind": "call_script"}, headers=OWNER)
    assert r.status_code == 502
    assert "SECRET123" not in r.text
    assert "SECRET123" in caplog.text


# ── address and comp validation ──────────────────────────────────────────────

@pytest.fixture
def set_geocoder():
    def put(geocoder):
        main.app.state.geocoder = geocoder

    yield put
    main.app.state._state.pop("geocoder", None)


class _FakeGeo:
    """Subject at the origin; each comp address maps to a miles-north offset, or is unknown."""

    def __init__(self, miles):
        self.miles, self.calls = miles, []

    def suggest(self, text):
        return [f"{text} Rd, Paterson, NJ, USA"]

    def geocode(self, address):
        from shelby.KushEstates.geo import Place

        self.calls.append(address)
        if address == "12 Oak St":
            return Place("12 Oak St, Paterson, NJ 07501, USA", 40.0, -74.0, precise=True, partial=False)
        if address not in self.miles:
            return None
        return Place(address, 40.0 + self.miles[address] / 69.09, -74.0, precise=True, partial=False)


def test_validate_reports_the_address_and_each_comp(client, set_geocoder):
    comps = [
        {"address": "near", "sold_price": 320000, "sqft": 1560, "sold_date": date.today().isoformat()},
        {"address": "far", "sold_price": 320000, "sqft": 1560, "sold_date": date.today().isoformat()},
        {"address": "ghost", "sold_price": 320000, "sqft": 1560},
    ]
    deal = _new_deal(client, numbers={"comps": comps, "subject_sqft": 1560})
    geo = _FakeGeo({"near": 0.2, "far": 2.0})
    set_geocoder(geo)
    body = client.post(f"/estates/deals/{deal['id']}/validate", headers=OWNER).json()
    assert body["address"]["place"]["formatted"].startswith("12 Oak St, Paterson")
    near, far, ghost = body["comps"]
    assert near["distance_mi"] == pytest.approx(0.2, abs=0.01)
    assert all(c["passed"] for c in near["checks"])
    assert {c["rule"] for c in far["checks"] if not c["passed"]} == {"comp_distance"}
    assert ghost["place"] is None and ghost["distance_mi"] is None
    assert body["summary"][0] == {"rule": "comp_count", "passed": True, "detail": ""}


def test_validate_is_503_without_a_key_and_502_when_google_refuses(client, set_geocoder, monkeypatch):
    deal = _new_deal(client)
    url = f"/estates/deals/{deal['id']}/validate"
    set_geocoder(None)
    monkeypatch.delenv("GOOGLE_MAPS_API_KEY", raising=False)
    assert client.post(url, headers=OWNER).status_code == 503

    from shelby.KushEstates.geo import GeocodeError

    class Refusing:
        def geocode(self, address):
            raise GeocodeError("Geocoding refused: REQUEST_DENIED")

    set_geocoder(Refusing())
    r = client.post(url, headers=OWNER)
    assert r.status_code == 502 and "REQUEST_DENIED" in r.json()["detail"]


def test_validate_needs_the_owner(client):
    deal = _new_deal(client)
    assert client.post(f"/estates/deals/{deal['id']}/validate").status_code in (401, 403)


def test_suggest_returns_addresses_and_needs_three_characters(client, set_geocoder):
    set_geocoder(_FakeGeo({}))
    ok = client.get("/estates/places/suggest", params={"q": "12 Oak"}, headers=OWNER)
    assert ok.json() == {"suggestions": ["12 Oak Rd, Paterson, NJ, USA"]}
    assert client.get("/estates/places/suggest", params={"q": "12"}, headers=OWNER).status_code == 422
    assert client.get("/estates/places/suggest", params={"q": "12 Oak"}).status_code in (401, 403)
