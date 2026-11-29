"""Address lookup and the Handbook's comp-selection checks."""

from datetime import date

import httpx
import pytest

from shelby.KushEstates.comps import check_comps
from shelby.KushEstates.geo import GeocodeError, GoogleGeocoder, Place, distance_mi
from shelby.KushEstates.models import Comp

TODAY = date(2026, 11, 29)
SUBJECT = Place("12 Oak St, Paterson, NJ 07501, USA", 40.9168, -74.1718, precise=True, partial=False)


def _near(miles: float) -> Place:  # due north: 1 degree of latitude is about 69.09 miles
    return Place("x", SUBJECT.lat + miles / 69.09, SUBJECT.lng, precise=True, partial=False)


def _comp(price=320000, sqft=1560, sold=date(2026, 9, 1), address="9 Elm St"):
    return Comp(address=address, sold_price=price, sqft=sqft, sold_date=sold)


def _rules(report):
    return {c.rule: c for c in report.checks}


def test_distance_is_great_circle_miles():
    assert distance_mi(SUBJECT, _near(0.25)) == pytest.approx(0.25, abs=0.01)


def test_a_close_recent_similar_comp_passes_everything():
    reports, summary = check_comps(SUBJECT, 1560, [_comp()] * 3, [_near(0.2)] * 3, TODAY)
    assert all(c.passed for r in reports for c in r.checks)
    assert summary[0].passed


def test_far_old_small_and_unfound_comps_fail_their_own_check():
    comps = [_comp(sqft=1000), _comp(sold=date(2026, 1, 1)), _comp(), _comp(sold=None)]
    places = [_near(0.1), _near(0.1), _near(0.9), None]
    reports, _ = check_comps(SUBJECT, 1560, comps, places, TODAY)
    assert not _rules(reports[0])["comp_size"].passed
    assert not _rules(reports[1])["comp_recent"].passed
    assert not _rules(reports[2])["comp_distance"].passed
    assert not _rules(reports[3])["comp_address_found"].passed
    assert not _rules(reports[3])["comp_recent"].passed
    assert reports[3].distance_mi is None


def test_the_highest_outlier_is_flagged():
    comps = [_comp(price=320000), _comp(price=318000), _comp(price=322000), _comp(price=450000)]
    reports, _ = check_comps(SUBJECT, 1560, comps, [_near(0.1)] * 4, TODAY)
    assert [_rules(r)["comp_outlier"].passed for r in reports] == [True, True, True, False]


def test_fewer_than_three_comps_fails_the_count():
    _, summary = check_comps(SUBJECT, 1560, [_comp()] * 2, [_near(0.1)] * 2, TODAY)
    assert not summary[0].passed


def test_a_future_sold_date_is_not_recent():
    reports, _ = check_comps(SUBJECT, 1560, [_comp(sold=date(2027, 1, 1))], [_near(0.1)], TODAY)
    assert not _rules(reports[0])["comp_recent"].passed


def _google(payload, status=200):
    transport = httpx.MockTransport(lambda request: httpx.Response(status, json=payload))
    return GoogleGeocoder("SECRET-KEY", httpx.Client(transport=transport))


def test_google_ok_result_becomes_a_place():
    place = _google({"status": "OK", "results": [{
        "formatted_address": "12 Oak St, Paterson, NJ 07501, USA",
        "geometry": {"location": {"lat": 40.9, "lng": -74.1}, "location_type": "ROOFTOP"},
    }]}).geocode("12 oak st paterson")
    assert place == Place("12 Oak St, Paterson, NJ 07501, USA", 40.9, -74.1, precise=True, partial=False)


def test_google_zero_results_is_none_and_partial_and_imprecise_are_reported():
    assert _google({"status": "ZERO_RESULTS", "results": []}).geocode("nowhere") is None
    place = _google({"status": "OK", "results": [{
        "formatted_address": "Oak St, Paterson, NJ, USA", "partial_match": True,
        "geometry": {"location": {"lat": 1, "lng": 2}, "location_type": "GEOMETRIC_CENTER"},
    }]}).geocode("oak st")
    assert not place.precise and place.partial


def test_google_refusal_raises_without_leaking_the_key():
    with pytest.raises(GeocodeError, match="REQUEST_DENIED") as err:
        _google({"status": "REQUEST_DENIED", "error_message": "API not enabled"}).geocode("x")
    assert "SECRET-KEY" not in str(err.value)


def test_a_network_failure_raises_without_leaking_the_key():
    def boom(request):
        raise httpx.ConnectError("down for key=SECRET-KEY", request=request)

    geocoder = GoogleGeocoder("SECRET-KEY", httpx.Client(transport=httpx.MockTransport(boom)))
    with pytest.raises(GeocodeError) as err:
        geocoder.geocode("x")
    assert "SECRET-KEY" not in str(err.value)


def test_from_env_needs_a_key(monkeypatch):
    monkeypatch.delenv("GOOGLE_MAPS_API_KEY", raising=False)
    assert GoogleGeocoder.from_env() is None
    monkeypatch.setenv("GOOGLE_MAPS_API_KEY", "REPLACE_ME")
    assert GoogleGeocoder.from_env() is None
    monkeypatch.setenv("GOOGLE_MAPS_API_KEY", "k")
    assert GoogleGeocoder.from_env() is not None


def test_suggest_reads_the_predicted_addresses_and_caps_them():
    payload = {"suggestions": [{"placePrediction": {"text": {"text": f"{n} Oak St, Paterson, NJ, USA"}}} for n in range(8)]
               + [{"queryPrediction": {"text": {"text": "ignored"}}}]}
    found = _google(payload).suggest("oak")
    assert found == [f"{n} Oak St, Paterson, NJ, USA" for n in range(5)]


def test_suggest_refusal_raises_without_leaking_the_key():
    with pytest.raises(GeocodeError, match="HTTP 403") as err:
        _google({"error": {"message": "API has not been used"}}, status=403).suggest("oak")
    assert "SECRET-KEY" not in str(err.value)


def test_a_byte_order_mark_in_the_key_is_ignored(monkeypatch):
    monkeypatch.setenv("GOOGLE_MAPS_API_KEY", "﻿AIzaKEY\r\n")
    assert GoogleGeocoder.from_env()._key == "AIzaKEY"


def test_an_unencodable_key_names_the_failure_without_leaking_it():
    ok = httpx.MockTransport(lambda request: httpx.Response(200, json={}))
    geocoder = GoogleGeocoder("éKEY", httpx.Client(transport=ok))
    with pytest.raises(GeocodeError, match="UnicodeEncodeError") as err:
        geocoder.suggest("x")
    assert "KEY" not in str(err.value)
