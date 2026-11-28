"""The whole phase-1 flow over HTTP with the fake model: lead to contract, every step approved."""

from datetime import datetime, timezone

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("apscheduler")

from shelby.api import sessions  # noqa: E402
from shelby.KushEstates.ledger import Ledger  # noqa: E402
from tests.KushEstates.fakes import reply, text  # noqa: E402
from tests.KushEstates.test_routes import OWNER, _app_client, _new_deal  # noqa: E402
from tests.KushEstates.conftest import TEST_URL  # noqa: E402

SPOT_CHECK = [
    ("GET", "/estates/deals"), ("POST", "/estates/deals/x/run"), ("PUT", "/estates/settings"),
]


@pytest.fixture
def client(db, fake_model, tmp_path, monkeypatch):
    monkeypatch.setenv("SHELBY_DATABASE_URL", TEST_URL)
    with _app_client(tmp_path, monkeypatch) as c:
        yield c


def _refused_for_viewer_and_anonymous(client):
    client.cookies.clear()
    for method, url in SPOT_CHECK:
        assert client.request(method, url, json={}).status_code in (401, 403), (method, url)
    client.cookies.set(sessions.SESSION_COOKIE,
                       sessions.sign({"sub": "1", "email": "guest@example.com"}, sessions.SESSION_SALT))
    for method, url in SPOT_CHECK:
        assert client.request(method, url, json={}).status_code == 403, (method, url)
    client.cookies.clear()


def _run(client, deal_id, kind, **extra):
    r = client.post(f"/estates/deals/{deal_id}/run", json={"kind": kind, **extra}, headers=OWNER)
    assert r.status_code == 200, r.text
    approval = r.json()
    assert approval["status"] == "pending" and approval["kind"] == kind
    return approval


def _approve(client, approval, **body):
    r = client.post(f"/estates/approvals/{approval['id']}/decision",
                    json={"decision": "approve", **body}, headers=OWNER)
    assert r.status_code == 200, r.text
    return r.json()


def _stage(client, deal_id):
    return client.get(f"/estates/deals/{deal_id}", headers=OWNER).json()["stage"]


def test_a_deal_goes_from_lead_to_contract_through_approvals(client, fake_model, db):
    _refused_for_viewer_and_anonymous(client)
    deal = _new_deal(client, seller_name="Sam", state="NJ")
    did = deal["id"]
    assert deal["stage"] == "lead"

    # call_script: approving creates the call task; the stage does not change
    fake_model.script += [reply("end_turn", text("Hi Sam, this is Kushaan. Are you open to an offer?"))]
    _approve(client, _run(client, did, "call_script"))
    assert _stage(client, did) == "lead"
    titles = [t["title"] for t in client.get("/estates/tasks", params={"deal_id": did}, headers=OWNER).json()]
    assert titles == ["Make the call using the approved script"]

    # call_summary with the owner's notes: approving moves the deal to analysis
    fake_model.script += [reply("end_turn", text("Sam is motivated and open to a quick close."))]
    summary = _run(client, did, "call_summary", instructions="Sam wants out in 30 days.")
    assert summary["target_stage"] == "analysis"
    _approve(client, summary)
    assert _stage(client, did) == "analysis"

    # the numbers: three comps, a buyer price under MAO
    comps = [{"address": f"{i} B St", "sold_price": 200000, "sqft": 1000} for i in (1, 2, 3)]
    current = client.get(f"/estates/deals/{did}", headers=OWNER).json()
    patched = client.patch(f"/estates/deals/{did}", headers=OWNER, json={
        "expected_version": current["version"],
        "numbers": {"comps": comps, "subject_sqft": 1000, "repairs": 20000,
                    "assignment_fee": 10000, "buyer_price": 100000},
    })
    assert patched.status_code == 200, patched.text

    fake_model.script += [reply("end_turn", text("ARV $200,000; the buyer price sits under MAO."))]
    analysis = _run(client, did, "deal_analysis")
    assert analysis["draft"] and analysis["checks"]
    assert all(c["passed"] for c in analysis["checks"])
    _approve(client, analysis)
    assert _stage(client, did) == "offer"

    fake_model.script += [reply("end_turn", text("We offer $90,000, closing in 30 days, as-is."))]
    _approve(client, _run(client, did, "offer"))
    assert _stage(client, did) == "contract"

    # nothing runs at contract
    r = client.post(f"/estates/deals/{did}/run", json={"kind": "offer"}, headers=OWNER)
    assert r.status_code == 400

    # history: created plus the three approval-driven stage changes (call_script moves nothing)
    final = client.get(f"/estates/deals/{did}", headers=OWNER).json()
    kinds = [e["kind"] for e in final["history"]]
    assert kinds == ["created", "stage_change", "stage_change", "stage_change"]
    moves = [(e["detail"]["from"], e["detail"]["to"]) for e in final["history"][1:]]
    assert moves == [("lead", "analysis"), ("analysis", "offer"), ("offer", "contract")]
    approved = {a["id"] for a in client.get("/estates/approvals", params={"status": "approved", "deal_id": did},
                                            headers=OWNER).json()}
    assert all(e["detail"]["approval_id"] in approved for e in final["history"][1:])

    # the ledger: one entry per agent run (four), tagged acquisitions and this deal
    entries = Ledger(db).entries(datetime.now(timezone.utc).date())
    mine = [e for e in entries if e.deal_id == did]
    assert len(mine) == 4 and {e.agent for e in mine} == {"acquisitions"}
    assert client.get("/estates/overview", headers=OWNER).json()["spend_today_usd"] > 0

    _refused_for_viewer_and_anonymous(client)


def test_an_ownership_claim_needs_an_override_reason(client, fake_model):
    deal = _new_deal(client)
    fake_model.script += [reply("end_turn", text("Hello, I own this property and I am ready to sell."))]
    approval = _run(client, deal["id"], "call_script")
    assert any(not c["passed"] for c in approval["checks"])
    url = f"/estates/approvals/{approval['id']}/decision"
    refused = client.post(url, json={"decision": "approve"}, headers=OWNER)
    assert refused.status_code == 409
    assert any(not c["passed"] and c["rule"] == "no_ownership_claim" for c in refused.json()["checks"])
    ok = client.post(url, json={"decision": "approve", "override_reason": "Owner reviewed the wording."},
                     headers=OWNER)
    assert ok.status_code == 200 and ok.json()["override_reason"]
