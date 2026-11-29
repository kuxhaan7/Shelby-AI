"""Handbook house-rule checks, run on agent output before an approval is created.

Pure functions. Rule names are stable strings the approval UI and tests rely on.
A failed check blocks the owner's approve button until fixed or overridden.
"""

import re

from shelby.KushEstates.analysis import Analysis
from shelby.KushEstates.models import Check, Deal

I_OR_WE = r"(?:i|we)"

# KushEstates holds a purchase contract; it never owns the property.
OWNERSHIP_PATTERNS = [
    re.compile(rf"\b{I_OR_WE}\s+(?:currently\s+|now\s+)?(?:own|have\s+owned)\b", re.I),
    re.compile(r"\b(?:i\s*'?\s*m|i\s+am|we\s+are|we\s*'?\s*re)\s+the\s+(?:property\s+)?owners?\b", re.I),
    re.compile(r"\b(?:my|our)\s+(?:property|house|home)\b", re.I),
    re.compile(r"\bowned\s+by\s+(?:me|us|kushestates)\b", re.I),
    re.compile(r"\bkushestates\s+(?:owns|is\s+the\s+owner)\b", re.I),
]

RELIGIONS = r"(?:christian|muslim|jewish|catholic|hindu)"
RACES = r"(?:white|whites|black|blacks|hispanic|hispanics|asian|asians)"

FAIR_HOUSING_PATTERNS = [
    re.compile(r"\bno[\s-]+(?:kids|children)\b", re.I),
    re.compile(r"\b(?:famil(?:y|ies)|adults?|singles?|couples?|men|women|seniors?)[\s-]+only\b", re.I),
    re.compile(rf"\b{RELIGIONS}\s+(?:neighborhood|community|buyers?|tenants?|famil(?:y|ies))\b", re.I),
    re.compile(rf"\b{RACES}[\s-]+(?:only|neighborhood|community)\b", re.I),
    re.compile(r"\bno[\s-]+(?:section[\s-]*8|handicapped|disabled|wheelchairs?)\b", re.I),
    re.compile(r"\b(?:perfect|ideal)\s+for\s+(?:young\s+)?(?:singles|couples|christians)\b", re.I),
    re.compile(r"\badult[\s-]+(?:community|living)\b", re.I),
    re.compile(r"\b(?:55|62)\s*\+\s*(?:community|neighborhood|living|only|development)", re.I),
]

DISCLOSURE_PATTERNS = [
    re.compile(r"equitable\s+interest", re.I),
    re.compile(r"\bas[\s-]is\b", re.I),
]

AND_OR_ASSIGNS_PATTERN = re.compile(r"and\s*/\s*or\s+assigns", re.I)
ATTORNEY_REVIEW_PATTERN = re.compile(r"attorney[\s-]+(?:review|approval)|(?:review|approval)\s+by\s+(?:an?\s+|the\s+)?attorney", re.I)

_STREET_WORDS = {
    "street": "st", "avenue": "ave", "road": "rd", "boulevard": "blvd", "drive": "dr",
    "lane": "ln", "court": "ct", "place": "pl", "terrace": "ter", "parkway": "pkwy",
    "highway": "hwy", "north": "n", "south": "s", "east": "e", "west": "w",
}


def _normalize_street(text: str) -> str:
    """Lowercase, drop punctuation, collapse whitespace, abbreviate street words."""
    words = re.sub(r"[^a-z0-9]+", " ", text.lower()).split()
    return " ".join(_STREET_WORDS.get(w, w) for w in words)


PHASE_1_KINDS = ("call_script", "call_summary", "deal_analysis", "offer")


def _scan(rule: str, patterns: list[re.Pattern], text: str, failure: str) -> Check:
    for pattern in patterns:
        match = pattern.search(text)
        if match:
            return Check(rule=rule, passed=False, detail=f"{failure}: \"{match.group(0)}\"")
    return Check(rule=rule, passed=True)


def check_no_ownership_claims(text: str) -> Check:
    return _scan(
        "no_ownership_claim", OWNERSHIP_PATTERNS, text,
        "Implies ownership; KushEstates holds a purchase contract, not the property",
    )


def check_fair_housing(text: str) -> Check:
    return _scan("fair_housing", FAIR_HOUSING_PATTERNS, text, "Protected-class language")


def check_marketing(text: str, *, address: str, pof_verified: bool) -> list[Check]:
    checks = [check_no_ownership_claims(text), check_fair_housing(text)]

    missing = [p.pattern for p in DISCLOSURE_PATTERNS if not p.search(text)]
    checks.append(Check(
        rule="disclosure", passed=not missing,
        detail="" if not missing else
        'Missing the disclosure "KushEstates holds equitable interest; property sold as-is."',
    ))

    # The street part (house number and name) is what must stay private. An empty
    # address leaves nothing to withhold, so the check passes.
    street = _normalize_street(address.split(",")[0])
    leaked = bool(street) and not pof_verified and f" {street} " in f" {_normalize_street(text)} "
    checks.append(Check(
        rule="address_withheld", passed=not leaked,
        detail=f'Full address "{street}" before proof of funds is verified' if leaked else "",
    ))
    return checks


def check_contract(text: str) -> list[Check]:
    has_assigns = bool(AND_OR_ASSIGNS_PATTERN.search(text))
    has_review = bool(ATTORNEY_REVIEW_PATTERN.search(text))
    return [
        Check(rule="and_or_assigns", passed=has_assigns,
              detail="" if has_assigns else 'Missing the "and/or assigns" clause'),
        Check(rule="attorney_review", passed=has_review,
              detail="" if has_review else "Missing the attorney-review step"),
    ]


def check_deal_flags(analysis: Analysis) -> list[Check]:
    """Price-limit flags become failed checks; informational flags do not."""
    checks = []
    for flag in analysis.flags:
        if "above MAO" in flag:
            checks.append(Check(rule="above_mao", passed=False, detail=flag))
        elif "above the seller ceiling" in flag:
            checks.append(Check(rule="above_seller_ceiling", passed=False, detail=flag))
    return checks or [Check(rule="above_mao", passed=True)]


# "$190,000", "$ 190000.50", "$190k", "$1.2M"
DOLLAR_PATTERN = re.compile(r"\$\s*(\d[\d,]*(?:\.\d+)?)\s*([km])?\b", re.I)
_SCALE = {"": 1, "k": 1_000, "m": 1_000_000}

# Rules that depend on the deal's numbers (and the offer text against them). They are
# recomputed when the owner decides, so edits to the numbers after drafting are caught.
PRICE_RULES = frozenset({"above_mao", "above_seller_ceiling", "offer_price_above_ceiling", "analysis_unavailable"})


def _dollar_amounts(text: str) -> list[tuple[str, float]]:
    found = []
    for m in DOLLAR_PATTERN.finditer(text):
        digits = m.group(1).replace(",", "").rstrip(".")
        if not digits:
            continue
        found.append((m.group(0).strip(), float(digits) * _SCALE[(m.group(2) or "").lower()]))
    return found


def check_offer_price(text: str, analysis: Analysis) -> Check:
    """Every dollar amount in an offer must be at or below the seller ceiling. Quoting a comp
    or the ARV fails too, on purpose: the owner overrides it with a reason."""
    ceiling = analysis.max_seller_price
    above = [raw for raw, amount in _dollar_amounts(text) if amount > ceiling + 0.5]
    if not above:
        return Check(rule="offer_price_above_ceiling", passed=True)
    return Check(rule="offer_price_above_ceiling", passed=False,
                 detail=f"The offer names {', '.join(above)}, above the seller ceiling ${ceiling:,.0f}")


def price_checks(kind: str, draft: str, analysis: Analysis) -> list[Check]:
    checks = check_deal_flags(analysis)
    if kind == "offer":
        checks.append(check_offer_price(draft, analysis))
    return checks


def run_checks(kind: str, draft: str, deal: Deal, analysis: Analysis | None) -> list[Check]:
    if kind not in PHASE_1_KINDS:
        raise ValueError(f"No house-rule checks defined for kind {kind!r}")
    checks: list[Check] = []
    if kind in ("call_script", "call_summary", "offer"):
        checks += [check_no_ownership_claims(draft), check_fair_housing(draft)]
    if kind in ("offer", "deal_analysis") and analysis is not None:
        checks += price_checks(kind, draft, analysis)
    return checks
