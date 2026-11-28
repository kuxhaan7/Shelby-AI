import pytest
from pydantic import ValidationError

from shelby.KushEstates.analysis import Analysis, AnalysisError, analyze, render
from shelby.KushEstates.models import Comp, Numbers
from shelby.KushEstates.settings import EstatesSettings


def comps(*pairs):
    return [Comp(address="%d Test St" % i, sold_price=p, sqft=s) for i, (p, s) in enumerate(pairs)]


HANDBOOK = ((310000, 1550), (320000, 1600), (316000, 1580))
FLAT = ((320000, 1600),) * 3


def nums(pairs=HANDBOOK, sqft=1560, **kw):
    return Numbers(comps=comps(*pairs), subject_sqft=sqft, **kw)


NO_BUFFER = EstatesSettings(repair_buffer=0)


def test_arv_takes_the_lower_of_comps_average_and_ppsf():
    a = analyze(nums(repairs=25000), NO_BUFFER)
    assert a.arv == pytest.approx(312000)
    assert a.arv_method == "ppsf"
    assert a.arv_comps_avg == pytest.approx(315333.33, abs=0.01)


def test_mao_matches_the_handbook_example():
    assert analyze(nums(repairs=25000), NO_BUFFER).mao == pytest.approx(193400)


def test_mao_199k_example_and_seller_ceiling():
    a = analyze(nums(FLAT, 1600, repairs=25000, assignment_fee=10000), NO_BUFFER)
    assert a.mao == pytest.approx(199000)
    assert a.max_seller_price == pytest.approx(189000)


def test_buyer_price_above_mao_is_flagged_with_the_gap():
    a = analyze(nums(FLAT, 1600, repairs=25000, buyer_price=210000), NO_BUFFER)
    assert any("$11,000 above MAO" in f for f in a.flags)
    assert a.buyer_profit == pytest.approx(85000)


def test_asking_price_above_the_seller_ceiling_is_flagged():
    a = analyze(nums(FLAT, 1600, repairs=25000, assignment_fee=10000, asking_price=190000), NO_BUFFER)
    assert any("seller ceiling" in f.lower() and "190,000" in f for f in a.flags)
    b = analyze(nums(FLAT, 1600, repairs=25000, assignment_fee=9000, asking_price=190000), NO_BUFFER)
    assert not any("asking" in f.lower() for f in b.flags)


def test_no_fee_makes_ceiling_equal_mao_and_flags_it():
    a = analyze(nums(FLAT, 1600, repairs=25000), NO_BUFFER)
    assert a.fee is None
    assert a.max_seller_price == a.mao
    assert "No assignment fee set; the seller ceiling equals MAO" in a.flags


def test_settings_default_fee_is_used_when_deal_has_none():
    a = analyze(nums(FLAT, 1600, repairs=25000), EstatesSettings(repair_buffer=0, default_assignment_fee=8000))
    assert a.fee == 8000
    assert a.max_seller_price == pytest.approx(191000)


def test_rental_uses_the_80_percent_rate():
    a = analyze(nums(FLAT, 1600, repairs=25000, buyer_type="rental"), NO_BUFFER)
    assert a.rate == 0.80
    assert a.mao == pytest.approx(231000)


def test_default_ten_percent_buffer_applies_to_repairs():
    a = analyze(nums(FLAT, 1600, repairs=25000), EstatesSettings())
    assert a.repairs_total == pytest.approx(27500)
    assert a.mao == pytest.approx(196500)


def test_repairs_come_from_the_level_midpoint_when_not_given():
    a = analyze(nums(FLAT, 1500, repair_level="medium"), EstatesSettings())
    assert a.repairs_base == pytest.approx(45000)


def test_stress_test_deducts_four_percent_of_arv():
    a = analyze(nums(FLAT, 1600, repairs=25000, buyer_price=200000), NO_BUFFER)
    assert a.buyer_profit == pytest.approx(95000)
    assert a.buyer_profit_stressed == pytest.approx(95000 - 0.04 * 320000)


@pytest.mark.parametrize("n", [0, 1, 2])
def test_fewer_than_three_comps_is_an_error(n):
    numbers = Numbers(comps=comps(*FLAT[:n]), subject_sqft=1600, repairs=1000)
    with pytest.raises(AnalysisError, match="3 comps"):
        analyze(numbers, EstatesSettings())


@pytest.mark.parametrize("sqft", [None, 0])
def test_missing_or_nonpositive_subject_sqft_is_an_error(sqft):
    with pytest.raises(AnalysisError, match="sqft"):
        analyze(nums(FLAT, sqft, repairs=1000), EstatesSettings())


def test_comp_with_zero_sqft_is_rejected_by_the_model():
    with pytest.raises(ValidationError):
        Comp(address="x", sold_price=100000, sqft=0)


def test_neither_repairs_nor_level_given_is_an_error():
    with pytest.raises(AnalysisError, match="repair"):
        analyze(nums(FLAT, 1600), EstatesSettings())


def test_render_lists_every_figure_with_its_inputs():
    a = analyze(nums(repairs=25000), NO_BUFFER)
    assert isinstance(a, Analysis)
    text = render(a)
    assert "312,000" in text
    assert "193,400" in text
    assert "ppsf" in text
