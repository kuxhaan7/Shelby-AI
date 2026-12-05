"""The consent gate: may this seller be contacted, on this channel, right now?

Every outbound path (the agent's check tool, the AI-call log, and later the Twilio caller)
asks `check_contact` and obeys the answer. Nothing else decides who may be contacted.

The gate only ever says no for a reason it can name, and it names every reason it finds, so the
owner sees why. It refuses when:
  - the seller opted out (they said stop, or were marked do-not-call);
  - the number was reported wrong;
  - an AI call is asked for but the seller did not agree to AI calls;
  - it is outside calling hours (8am to 9pm in the seller's time zone, Eastern for New Jersey);
  - the seller was already contacted `MAX_CONTACTS_PER_DAY` times in the last 24 hours.

It cannot know whether a number is on a do-not-call list. Consent given directly to the owner
is what permits the call; checking the registry is still the owner's job.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Literal
from zoneinfo import ZoneInfo

from shelby.KushEstates.models import Seller

Channel = Literal["human", "ai"]

CALLING_TZ = ZoneInfo("America/New_York")
CALLING_START_HOUR = 8     # inclusive, local time
CALLING_END_HOUR = 21      # exclusive: the last call may start at 8:59pm
MAX_CONTACTS_PER_DAY = 2


@dataclass(frozen=True)
class Decision:
    allowed: bool
    reasons: tuple[str, ...] = ()

    def explain(self) -> str:
        return "OK to contact." if self.allowed else "Do not contact: " + "; ".join(self.reasons)


class ContactBlocked(ValueError):
    """The consent gate said no. The message names every reason."""

    def __init__(self, decision: Decision):
        super().__init__(decision.explain())
        self.decision = decision


def check_contact(seller: Seller, channel: Channel, now: datetime | None = None) -> Decision:
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    reasons: list[str] = []

    if seller.opted_out_at is not None:
        reasons.append("the seller opted out")
    if any(c.outcome == "wrong_number" for c in seller.contacts):
        reasons.append("the number was reported wrong")
    if channel == "ai" and not seller.consent.ai_calls_ok:
        reasons.append("the seller did not agree to AI calls")

    local = now.astimezone(CALLING_TZ)
    if not CALLING_START_HOUR <= local.hour < CALLING_END_HOUR:
        reasons.append(f"outside calling hours ({CALLING_START_HOUR}am to {CALLING_END_HOUR - 12}pm Eastern)")

    recent = [c for c in seller.contacts if c.at > now - timedelta(hours=24)]
    if len(recent) >= MAX_CONTACTS_PER_DAY:
        reasons.append(f"already contacted {len(recent)} times in the last 24 hours")

    return Decision(allowed=not reasons, reasons=tuple(reasons))
