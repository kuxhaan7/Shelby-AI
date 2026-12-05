"""The consent gate and the agent's check tool: no one is contacted unless the gate says yes."""

from datetime import date, datetime, timedelta, timezone

import pytest

from shelby.KushEstates import seller_tools
from shelby.KushEstates.models import Consent, Contact, Seller
from shelby.KushEstates.outreach import ContactBlocked, MAX_CONTACTS_PER_DAY, check_contact
from shelby.KushEstates.sellers import SellerStore
from shelby.api.rbac import ANONYMOUS_USER, OWNER_USER
from shelby.tools import _external, dispatch, schemas_for
from tests.KushEstates.test_routes import OWNER, client  # noqa: F401  (client is a fixture)

# 2026-12-02 15:00 UTC is 10:00 in New Jersey: inside calling hours.
NOON = datetime(2026, 12, 2, 15, 0, tzinfo=timezone.utc)


def _seller(**over) -> Seller:
    base = dict(
        id="s1", version=1, workspace="kushestates", address="12 Oak St, Newark, NJ", phone="+19735550142",
        consent=Consent(given_at=date(2026, 11, 28), source="web form", ai_calls_ok=True, recorded_by="kushaan"),
        created_at=NOON, updated_at=NOON,
    )
    return Seller(**{**base, **over})


def _contact(at, outcome="no_answer", channel="human") -> Contact:
    return Contact(at=at, channel=channel, outcome=outcome, note="", actor="kushaan")


# ── the rules ────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("channel", ["human", "ai"])
def test_a_consenting_seller_in_calling_hours_may_be_contacted(channel):
    d = check_contact(_seller(), channel, NOON)
    assert d.allowed and d.reasons == () and d.explain() == "OK to contact."


def test_an_opted_out_seller_is_never_contactable():
    d = check_contact(_seller(opted_out_at=NOON - timedelta(days=3)), "human", NOON)
    assert not d.allowed and d.reasons == ("the seller opted out",)


def test_a_wrong_number_is_never_contactable_again():
    s = _seller(contacts=[_contact(NOON - timedelta(days=10), "wrong_number")])
    assert check_contact(s, "human", NOON).reasons == ("the number was reported wrong",)


def test_an_ai_call_needs_ai_consent_but_a_human_call_does_not():
    s = _seller(consent=Consent(given_at=date(2026, 11, 28), source="x", ai_calls_ok=False, recorded_by="k"))
    assert check_contact(s, "human", NOON).allowed
    assert check_contact(s, "ai", NOON).reasons == ("the seller did not agree to AI calls",)


@pytest.mark.parametrize("hour_utc, ok", [(12, False), (13, True)])   # 7:30 and 8:30 in New Jersey (EST)
def test_calling_opens_at_8am_eastern(hour_utc, ok):
    at = datetime(2026, 12, 2, hour_utc, 30, tzinfo=timezone.utc)
    assert check_contact(_seller(), "human", at).allowed is ok


@pytest.mark.parametrize("hour_utc, ok", [(1, True), (2, False), (3, False)])   # 8:30pm, 9:30pm, 10:30pm EST
def test_the_last_call_may_start_before_nine_pm(hour_utc, ok):
    at = datetime(2026, 12, 3, hour_utc, 30, tzinfo=timezone.utc)
    d = check_contact(_seller(), "human", at)
    assert d.allowed is ok
    assert ok or "outside calling hours" in d.reasons[0]


def test_summer_time_moves_the_window_with_it():
    # 12:30 UTC in July is 8:30 EDT (inside); in December the same UTC time is 7:30 EST (outside)
    assert check_contact(_seller(), "human", datetime(2026, 7, 1, 12, 30, tzinfo=timezone.utc)).allowed
    assert not check_contact(_seller(), "human", datetime(2026, 12, 1, 12, 30, tzinfo=timezone.utc)).allowed


def test_a_seller_already_contacted_twice_today_is_left_alone():
    recent = [_contact(NOON - timedelta(hours=h)) for h in (2, 5)]
    assert len(recent) == MAX_CONTACTS_PER_DAY
    assert "already contacted 2 times" in check_contact(_seller(contacts=recent), "human", NOON).reasons[0]
    old = [_contact(NOON - timedelta(hours=h)) for h in (25, 30)]
    assert check_contact(_seller(contacts=old), "human", NOON).allowed


def test_every_reason_is_reported_not_just_the_first():
    s = _seller(opted_out_at=NOON, contacts=[_contact(NOON - timedelta(days=1), "wrong_number")],
                consent=Consent(given_at=date(2026, 11, 28), source="x", ai_calls_ok=False, recorded_by="k"))
    night = datetime(2026, 12, 2, 5, 0, tzinfo=timezone.utc)
    assert len(check_contact(s, "ai", night).reasons) == 4


def test_a_naive_time_is_refused():
    with pytest.raises(ValueError):
        check_contact(_seller(), "human", datetime(2026, 12, 2, 10, 0))


# ── the store ────────────────────────────────────────────────────────────────

def _create(store, **over):
    args = {"consent_given_at": date.today(), "consent_source": "web form", **over}
    return store.create("12 Oak St, Newark, NJ", "(973) 555-0142", **args)


def test_require_contact_returns_the_seller_or_raises_with_every_reason(db):
    store = SellerStore(db)
    s = _create(store, ai_calls_ok=False)
    assert store.require_contact(s.id, "human", NOON).id == s.id
    with pytest.raises(ContactBlocked, match="did not agree to AI calls") as err:
        store.require_contact(s.id, "ai", NOON)
    assert err.value.decision.reasons == ("the seller did not agree to AI calls",)
    store.opt_out(s.id, expected_version=1)
    with pytest.raises(ContactBlocked, match="opted out"):
        store.require_contact(s.id, "human", NOON)


# ── the route ────────────────────────────────────────────────────────────────

def test_can_contact_route_says_why(client):
    body = {"address": "12 Oak St, Newark, NJ", "phone": "973-555-0142", "ai_calls_ok": False,
            "consent_given_at": date.today().isoformat(), "consent_source": "web form"}
    s = client.post("/estates/sellers", json=body, headers=OWNER).json()
    r = client.get(f"/estates/sellers/{s['id']}/can-contact?channel=ai", headers=OWNER)
    assert r.status_code == 200 and r.json()["allowed"] is False
    assert "the seller did not agree to AI calls" in r.json()["reasons"]
    assert client.get(f"/estates/sellers/{s['id']}/can-contact?channel=robot", headers=OWNER).status_code == 422
    assert client.get("/estates/sellers/" + "0" * 32 + "/can-contact", headers=OWNER).status_code == 404
    assert client.get(f"/estates/sellers/{s['id']}/can-contact").status_code in (401, 403)


# ── the agent's tool ─────────────────────────────────────────────────────────

@pytest.fixture
def tool(db):
    store = SellerStore(db)
    seller_tools.register(store)
    yield store
    _external.pop(seller_tools.TOOL_NAME, None)


def _ask(address, channel="human"):
    return dispatch(seller_tools.TOOL_NAME, {"address": address, "channel": channel})


def test_the_tool_reports_the_gates_answer_and_nothing_private(tool):
    s = _create(tool, name="Pat Doe", ai_calls_ok=False)
    out = _ask("12 oak st, newark, nj", "ai")
    assert "did not agree to AI calls" in out
    assert "9735550142" not in out and "Pat" not in out
    tool.opt_out(s.id, expected_version=1)
    assert "opted out" in _ask("12 Oak St, Newark, NJ", "human")


def test_an_address_with_no_seller_means_no_consent_so_do_not_contact(tool):
    assert "do not contact" in _ask("99 Nowhere Rd", "human").lower()


def test_the_tool_is_offered_to_the_owner_but_refused_to_everyone_else(tool):
    names = lambda user: [t["name"] for t in schemas_for(user)]
    assert seller_tools.TOOL_NAME in names(OWNER_USER)
    assert seller_tools.TOOL_NAME not in names(ANONYMOUS_USER)
    out = dispatch(seller_tools.TOOL_NAME, {"address": "x", "channel": "ai"}, user=ANONYMOUS_USER)
    assert out.startswith("Permission denied")


def test_dodo_may_use_the_tool_and_registering_twice_is_fine(tool):
    from shelby.KushEstates.agents import DEFAULT_AGENTS
    assert seller_tools.TOOL_NAME in DEFAULT_AGENTS["dodo"].allowed_tools
    seller_tools.register(tool)   # reopening Estates registers again
