"""Are the comps real, close, recent and alike? The Handbook's comp-selection rules as checks.

Handbook: same bed/bath/sqft within 0.25-0.5 mi, sold 3-6 months ago, bracket the subject's
size (+-10%), start tight, and do not cherry-pick the highest outlier. These checks advise the
owner on the deal page. They never block anything: a thin market can justify a wide comp.
"""

from dataclasses import dataclass, field
from datetime import date, timedelta
from statistics import median

from shelby.KushEstates.geo import Place, distance_mi
from shelby.KushEstates.models import Check, Comp

MAX_DISTANCE_MI = 0.5
MAX_AGE_DAYS = 183  # six months
SQFT_BAND = 0.10
OUTLIER_BAND = 0.25
MIN_COMPS = 3


@dataclass
class CompReport:
    comp: Comp
    place: Place | None
    distance_mi: float | None
    checks: list[Check] = field(default_factory=list)


def _check(rule: str, passed: bool, detail: str = "") -> Check:
    return Check(rule=rule, passed=passed, detail="" if passed else detail)


def check_comps(
    subject: Place | None, subject_sqft: float | None, comps: list[Comp],
    places: list[Place | None], today: date,
) -> tuple[list[CompReport], list[Check]]:
    """Per-comp reports and the checks that look at the comps as a set."""
    ppsf = [c.sold_price / c.sqft for c in comps]
    mid = median(ppsf) if ppsf else 0.0
    reports = []
    for comp, place, price_per_sqft in zip(comps, places, ppsf):
        dist = distance_mi(subject, place) if subject and place else None
        checks = [_check("comp_address_found", place is not None, "Google could not find this address")]
        if place is not None and subject is not None:
            checks.append(_check(
                "comp_distance", dist <= MAX_DISTANCE_MI,
                f"{dist:.2f} mi from the subject; the Handbook says within {MAX_DISTANCE_MI} mi",
            ))
        if comp.sold_date is None:
            checks.append(_check("comp_recent", False, "No sold date; the Handbook says sold within 3-6 months"))
        else:
            age = (today - comp.sold_date).days
            checks.append(_check(
                "comp_recent", 0 <= age <= MAX_AGE_DAYS,
                f"Sold {comp.sold_date.isoformat()}, "
                + ("in the future" if age < 0 else f"{age} days ago; the Handbook says within 6 months"),
            ))
        if subject_sqft:
            gap = abs(comp.sqft - subject_sqft) / subject_sqft
            checks.append(_check(
                "comp_size", gap <= SQFT_BAND,
                f"{comp.sqft:,.0f} sqft is {gap:.0%} from the subject's {subject_sqft:,.0f}; the Handbook brackets within {SQFT_BAND:.0%}",
            ))
        if mid and len(comps) >= MIN_COMPS:
            off = abs(price_per_sqft - mid) / mid
            checks.append(_check(
                "comp_outlier", off <= OUTLIER_BAND,
                f"${price_per_sqft:,.0f}/sqft is {off:.0%} from the median ${mid:,.0f}/sqft: do not cherry-pick outliers",
            ))
        reports.append(CompReport(comp, place, dist, checks))

    summary = [_check("comp_count", len(comps) >= MIN_COMPS, f"{len(comps)} comps; need at least {MIN_COMPS}")]
    return reports, summary
