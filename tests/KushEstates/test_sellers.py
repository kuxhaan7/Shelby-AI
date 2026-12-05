"""The seller calling list: consent is required and fixed, opted-out sellers are never contacted."""

from datetime import date, timedelta

import pytest

from shelby.KushEstates.models import normalize_us_phone
from shelby.KushEstates.repo import VersionConflict
from shelby.KushEstates.sellers import OptedOut, SellerStore
from tests.KushEstates.test_routes import OWNER, client  # noqa: F401  (client is a fixture)

TODAY = date.today()


def _seller(store, **over):
    args = {"address": "12 Oak St, Newark, NJ", "phone": "(973) 555-0142",
            "consent_given_at": TODAY, "consent_source": "web form", **over}
    return store.create(args.pop("address"), args.pop("phone"), **args)


# ── phone numbers ────────────────────────────────────────────────────────────

@pytest.mark.parametrize("raw", ["(973) 555-0142", "973.555.0142", "+1 973 555 0142", "19735550142", "9735550142"])
def test_us_numbers_are_stored_in_e164(raw):
    assert normalize_us_phone(raw) == "+19735550142"


@pytest.mark.parametrize("raw", ["", "555-0142", "+44 20 7946 0958", "(073) 555-0142", "(973) 055-0142", "97355501421"])
def test_numbers_that_are_not_us_numbers_are_refused(raw):
    with pytest.raises(ValueError):
        normalize_us_phone(raw)


# ── store ────────────────────────────────────────────────────────────────────

def test_create_records_consent_and_normalises_the_phone(db):
    s = _seller(SellerStore(db), name="Pat")
    assert s.version == 1 and s.phone == "+19735550142" and s.name == "Pat"
    assert s.consent.given_at == TODAY and s.consent.source == "web form"
    assert s.consent.ai_calls_ok is True and s.consent.recorded_by == "kushaan"
    assert s.last_contact_at is None and s.opted_out_at is None and s.deal_id is None
    assert SellerStore(db).get(s.id) == s


def test_consent_needs_a_source_and_a_date_that_is_not_in_the_future(db):
    store = SellerStore(db)
    with pytest.raises(ValueError):
        _seller(store, consent_source="   ")
    with pytest.raises(ValueError):
        _seller(store, consent_given_at=TODAY + timedelta(days=1))
    assert store.list() == []


def test_logging_a_call_sets_last_contact_and_keeps_the_history(db):
    store = SellerStore(db)
    s = _seller(store)
    s = store.log_contact(s.id, channel="human", outcome="no_answer", note=" try evening ", expected_version=1)
    s = store.log_contact(s.id, channel="human", outcome="reached", expected_version=2)
    assert [c.outcome for c in s.contacts] == ["no_answer", "reached"]
    assert s.contacts[0].note == "try evening" and s.contacts[0].channel == "human"
    assert s.last_contact_at == s.contacts[-1].at
    assert s.opted_out_at is None


def test_a_stale_version_is_refused(db):
    store = SellerStore(db)
    s = _seller(store)
    store.log_contact(s.id, channel="human", outcome="voicemail", expected_version=1)
    with pytest.raises(VersionConflict):
        store.log_contact(s.id, channel="human", outcome="reached", expected_version=1)


def test_an_opted_out_seller_can_never_be_contacted_again(db):
    store = SellerStore(db)
    s = _seller(store)
    s = store.opt_out(s.id, expected_version=1)
    assert s.opted_out_at is not None
    for channel in ("human", "ai"):
        with pytest.raises(OptedOut):
            store.log_contact(s.id, channel=channel, outcome="reached", expected_version=s.version)
    with pytest.raises(ValueError):
        store.opt_out(s.id, expected_version=s.version)


def test_do_not_call_on_a_call_opts_the_seller_out(db):
    store = SellerStore(db)
    s = _seller(store)
    s = store.log_contact(s.id, channel="human", outcome="do_not_call", expected_version=1)
    assert s.opted_out_at is not None and s.opted_out_at == s.last_contact_at


def test_an_ai_call_needs_ai_consent(db):
    store = SellerStore(db)
    s = _seller(store, ai_calls_ok=False)
    with pytest.raises(ValueError, match="AI calls"):
        store.log_contact(s.id, channel="ai", outcome="reached", expected_version=1)
    assert store.log_contact(s.id, channel="human", outcome="reached", expected_version=1).version == 2


# ── routes ───────────────────────────────────────────────────────────────────

BODY = {"address": "12 Oak St, Newark, NJ", "phone": "973-555-0142",
        "consent_given_at": TODAY.isoformat(), "consent_source": "verbal, on the first call"}


def _post(client, **over):
    r = client.post("/estates/sellers", json={**BODY, **over}, headers=OWNER)
    assert r.status_code == 201, r.text
    return r.json()


def test_create_and_list_sellers(client):
    s = _post(client, name="Pat")
    assert s["phone"] == "+19735550142" and s["consent"]["ai_calls_ok"] is True
    listed = client.get("/estates/sellers", headers=OWNER).json()
    assert [x["id"] for x in listed] == [s["id"]]


@pytest.mark.parametrize("bad", [
    {"phone": "555-0142"},
    {"consent_source": ""},
    {"consent_given_at": None},
    {"address": ""},
    {"opted_out_at": "2026-11-01T00:00:00Z"},   # not a field the caller may set
    {"consent": {"given_at": "2026-11-01"}},
])
def test_create_refuses_bad_bodies(client, bad):
    r = client.post("/estates/sellers", json={**BODY, **bad}, headers=OWNER)
    assert r.status_code == 422, r.text


def test_create_without_consent_fields_is_refused(client):
    body = {k: v for k, v in BODY.items() if not k.startswith("consent")}
    assert client.post("/estates/sellers", json=body, headers=OWNER).status_code == 422


def test_a_future_consent_date_is_refused(client):
    r = client.post("/estates/sellers", json={**BODY, "consent_given_at": (TODAY + timedelta(days=2)).isoformat()},
                    headers=OWNER)
    assert r.status_code == 400


def test_patch_changes_contact_details_but_never_consent(client):
    s = _post(client)
    r = client.patch(f"/estates/sellers/{s['id']}", json={"expected_version": 1, "phone": "(609) 555-0177"},
                     headers=OWNER)
    assert r.status_code == 200 and r.json()["phone"] == "+16095550177"
    r = client.patch(f"/estates/sellers/{s['id']}",
                     json={"expected_version": 2, "consent_source": "changed"}, headers=OWNER)
    assert r.status_code == 422
    stale = client.patch(f"/estates/sellers/{s['id']}", json={"expected_version": 1, "name": "x"}, headers=OWNER)
    assert stale.status_code == 409 and stale.json()["current_version"] == 2


def test_log_a_call_then_opt_out_then_calls_are_refused(client):
    s = _post(client)
    r = client.post(f"/estates/sellers/{s['id']}/contacts",
                    json={"expected_version": 1, "outcome": "call_back", "note": "after 5pm"}, headers=OWNER)
    assert r.status_code == 200, r.text
    assert r.json()["contacts"][0]["channel"] == "human" and r.json()["last_contact_at"]
    assert client.post(f"/estates/sellers/{s['id']}/contacts",
                       json={"expected_version": 2, "outcome": "reached", "channel": "ai"},
                       headers=OWNER).status_code == 422  # AI calls are not logged through this route
    assert client.post(f"/estates/sellers/{s['id']}/opt-out", json={"expected_version": 2},
                       headers=OWNER).status_code == 200
    refused = client.post(f"/estates/sellers/{s['id']}/contacts",
                          json={"expected_version": 3, "outcome": "reached"}, headers=OWNER)
    assert refused.status_code == 400 and "opted out" in refused.json()["detail"]


def test_to_deal_creates_a_linked_lead_deal_once(client):
    s = _post(client, name="Pat")
    r = client.post(f"/estates/sellers/{s['id']}/to-deal", json={"expected_version": 1}, headers=OWNER)
    assert r.status_code == 201, r.text
    deal, seller = r.json()["deal"], r.json()["seller"]
    assert deal["stage"] == "lead" and deal["address"] == BODY["address"]
    assert deal["seller_name"] == "Pat" and deal["seller_phone"] == "+19735550142"
    assert seller["deal_id"] == deal["id"]
    again = client.post(f"/estates/sellers/{s['id']}/to-deal", json={"expected_version": 2}, headers=OWNER)
    assert again.status_code == 400
    assert len(client.get("/estates/deals", headers=OWNER).json()) == 1


def test_unknown_seller_is_404(client):
    assert client.post("/estates/sellers/" + "0" * 32 + "/opt-out", json={"expected_version": 1},
                       headers=OWNER).status_code == 404
