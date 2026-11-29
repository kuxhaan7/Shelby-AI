import pytest

from shelby.KushEstates import rules
from shelby.KushEstates.analysis import analyze
from shelby.KushEstates.models import Comp, Deal, Numbers
from shelby.KushEstates.settings import EstatesSettings

DISCLOSURE = "KushEstates holds equitable interest; property sold as-is."
ADDRESS = "123 Maple Street, Newark, NJ"


def by_rule(checks, rule):
    return next(c for c in checks if c.rule == rule)


def make_analysis(**kw):
    comps = [Comp(address=f"{i} Test St", sold_price=320000, sqft=1600) for i in range(3)]
    numbers = Numbers(comps=comps, subject_sqft=1600, repairs=25000, **kw)
    return analyze(numbers, EstatesSettings(repair_buffer=0))


@pytest.mark.parametrize(
    "text",
    [
        "I own this property",
        "we own the house",
        "our property is available",
        "I'm the owner and I can sell it",
        "We are the owners of this home",
        "my house is for sale",
    ],
)
def test_ownership_claims_fail(text):
    check = rules.check_no_ownership_claims(text)
    assert check.rule == "no_ownership_claim"
    assert not check.passed


@pytest.mark.parametrize(
    "text",
    [
        "KushEstates holds a purchase contract",
        "Please send it to the owner's agent",
        "The owner of record is the seller",
        "We disown nothing; the owners association meets monthly",
    ],
)
def test_ownership_claims_pass_on_legitimate_text(text):
    assert rules.check_no_ownership_claims(text).passed


@pytest.mark.parametrize("text", ["no kids", "Families only", "adults only", "Christian neighborhood"])
def test_fair_housing_phrases_fail(text):
    check = rules.check_fair_housing(text)
    assert check.rule == "fair_housing"
    assert not check.passed


def test_fair_housing_neutral_text_passes():
    assert rules.check_fair_housing("Three bedroom colonial near the train, needs a full rehab.").passed


def test_marketing_needs_the_equitable_interest_and_as_is_disclosure():
    ok = rules.check_marketing(f"Great deal. {DISCLOSURE}", address=ADDRESS, pof_verified=False)
    assert by_rule(ok, "disclosure").passed
    no_interest = rules.check_marketing("Sold as-is.", address=ADDRESS, pof_verified=False)
    assert not by_rule(no_interest, "disclosure").passed
    no_as_is = rules.check_marketing("KushEstates holds equitable interest.", address=ADDRESS, pof_verified=False)
    assert not by_rule(no_as_is, "disclosure").passed


def test_marketing_address_is_withheld_until_proof_of_funds():
    text = f"Contract available at 123 Maple Street. {DISCLOSURE}"
    assert not by_rule(rules.check_marketing(text, address=ADDRESS, pof_verified=False), "address_withheld").passed
    assert by_rule(rules.check_marketing(text, address=ADDRESS, pof_verified=True), "address_withheld").passed
    clean = f"Contract available in Newark. {DISCLOSURE}"
    assert by_rule(rules.check_marketing(clean, address=ADDRESS, pof_verified=False), "address_withheld").passed


def test_marketing_also_runs_ownership_and_fair_housing():
    checks = rules.check_marketing(f"We own this home, no kids. {DISCLOSURE}", address=ADDRESS, pof_verified=True)
    assert not by_rule(checks, "no_ownership_claim").passed
    assert not by_rule(checks, "fair_housing").passed


def test_contract_needs_and_or_assigns_and_attorney_review():
    good = rules.check_contract("Buyer and/or assigns agrees. This is subject to attorney review.")
    assert by_rule(good, "and_or_assigns").passed
    assert by_rule(good, "attorney_review").passed
    bad = rules.check_contract("Buyer agrees to purchase.")
    assert not by_rule(bad, "and_or_assigns").passed
    assert not by_rule(bad, "attorney_review").passed


def test_deal_flags_become_failed_above_mao_checks():
    a = make_analysis(buyer_price=210000, assignment_fee=10000)
    assert any("above MAO" in f for f in a.flags)
    checks = rules.check_deal_flags(a)
    failed = [c for c in checks if not c.passed]
    assert [c.rule for c in failed] == ["above_mao"]
    assert "above MAO" in failed[0].detail


def test_deal_flags_asking_price_above_ceiling():
    a = make_analysis(asking_price=199000, assignment_fee=10000)
    failed = [c for c in rules.check_deal_flags(a) if not c.passed]
    assert [c.rule for c in failed] == ["above_seller_ceiling"]


def test_deal_flags_pass_when_no_violations():
    a = make_analysis(buyer_price=150000, assignment_fee=10000)
    assert a.flags == []
    checks = rules.check_deal_flags(a)
    assert len(checks) == 1 and checks[0].rule == "above_mao" and checks[0].passed


def test_missing_fee_flag_is_informational_not_a_failed_check():
    a = make_analysis()
    assert any("No assignment fee" in f for f in a.flags)
    checks = rules.check_deal_flags(a)
    assert all(c.passed for c in checks)


def test_run_checks_by_kind():
    deal = Deal(address=ADDRESS)
    a = make_analysis(buyer_price=210000, assignment_fee=10000)
    for kind in ("call_script", "call_summary"):
        names = {c.rule for c in rules.run_checks(kind, "hello", deal, None)}
        assert names == {"no_ownership_claim", "fair_housing"}
    offer = rules.run_checks("offer", "we own this, hello", deal, a)
    assert {c.rule for c in offer} == {
        "no_ownership_claim", "fair_housing", "above_mao", "offer_price_above_ceiling",
    }
    assert not by_rule(offer, "no_ownership_claim").passed
    assert not by_rule(offer, "above_mao").passed
    analysis_only = rules.run_checks("deal_analysis", "table", deal, a)
    assert {c.rule for c in analysis_only} == {"above_mao"}
    with pytest.raises(ValueError):
        rules.run_checks("mystery", "x", deal, None)


@pytest.mark.parametrize(
    "text",
    [
        "adults-only",
        "Family only",
        "perfect for a christian family",
        "no Section-8",
        "no section 8",
        "adult community",
        "55+ community",
        "exclusive white neighborhood",
        "no-kids",
    ],
)
def test_fair_housing_variants_fail(text):
    assert not rules.check_fair_housing(text).passed


@pytest.mark.parametrize(
    "text",
    [
        "Christian Lee is the title officer",
        "families welcome to tour",
        "children's park nearby",
        "a 55-unit building",
        "Section 8 vouchers are accepted",
    ],
)
def test_fair_housing_neutral_variants_pass(text):
    assert rules.check_fair_housing(text).passed


FULL = "123 Maple Street, Apt 4B, Newark, NJ"


@pytest.mark.parametrize(
    "text",
    [
        "Located at 123 Maple Street.",
        "123  Maple Street",
        "123 Maple St",
        "123 maple st.",
        "123 MAPLE STREET, Unit 4",
        "Near 123\nMaple Street today",
    ],
)
def test_address_leaks_are_caught_across_formats(text):
    checks = rules.check_marketing(f"{text} {DISCLOSURE}", address=FULL, pof_verified=False)
    assert not by_rule(checks, "address_withheld").passed


def test_abbreviated_stored_address_catches_the_spelled_out_street():
    checks = rules.check_marketing("At 45 North Oak Avenue", address="45 N Oak Ave, Newark, NJ", pof_verified=False)
    assert not by_rule(checks, "address_withheld").passed
    checks = rules.check_marketing("At 45 N. Oak Ave.", address="45 North Oak Avenue, Newark", pof_verified=False)
    assert not by_rule(checks, "address_withheld").passed


def test_address_check_ignores_other_streets_and_empty_address():
    ok = rules.check_marketing("At 1230 Maple Street in Newark", address=FULL, pof_verified=False)
    assert by_rule(ok, "address_withheld").passed
    ok = rules.check_marketing("Anything at all", address="", pof_verified=False)
    assert by_rule(ok, "address_withheld").passed


def test_an_offer_amount_above_the_seller_ceiling_fails_naming_the_amount():
    a = make_analysis(assignment_fee=10000)  # seller ceiling $189,000
    check = rules.check_offer_price("We offer $195,000 cash, or $180k if you need a fast close.", a)
    assert check.rule == "offer_price_above_ceiling" and not check.passed
    assert "$195,000" in check.detail and "$189,000" in check.detail
    assert "180" not in check.detail


@pytest.mark.parametrize("text", [
    "We offer $185,000 cash.", "Our offer is $180k.", "No figures here.", "Earnest money $1,000.",
])
def test_offer_amounts_at_or_below_the_ceiling_pass(text):
    a = make_analysis(assignment_fee=10000)
    assert rules.check_offer_price(text, a).passed


@pytest.mark.parametrize("text", ["Comps sold for $1.2M.", "Comps sold around $320k.", "$ 250,000.50"])
def test_offer_amount_formats_are_parsed(text):
    a = make_analysis(assignment_fee=10000)
    assert not rules.check_offer_price(text, a).passed
