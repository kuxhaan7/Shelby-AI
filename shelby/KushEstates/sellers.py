"""The seller calling list: sellers who agreed to be in KushEstates, and every contact with them.

Consent is set once, when the seller is added, and is never edited afterwards. An opted-out seller
stays on the list so they are never contacted again; no contact can be logged for them.
"""

from datetime import date, datetime, timezone

from sqlalchemy import Column, DateTime, Engine, Integer, MetaData, String, Table
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.sql import func

from shelby.KushEstates.models import Consent, Contact, ContactOutcome, Seller
from shelby.KushEstates.outreach import Channel, ContactBlocked, Decision, check_contact
from shelby.KushEstates.repo import VersionedRepo

sellers_table = Table(
    "sellers",
    MetaData(),
    Column("id", String(32), primary_key=True),
    Column("workspace", String, nullable=False),
    Column("version", Integer, nullable=False),
    Column("data", JSONB, nullable=False),
    Column("created_at", DateTime(timezone=True), server_default=func.now(), nullable=False),
    Column("updated_at", DateTime(timezone=True), server_default=func.now(), nullable=False),
    Column("deal_id", String(32), nullable=True),
)


def _now() -> datetime:
    return datetime.now(timezone.utc)


class OptedOut(ValueError):
    """The seller opted out: nobody may contact them."""


class SellerStore:
    def __init__(self, engine: Engine):
        self.repo = VersionedRepo(engine, sellers_table, Seller, index=lambda s: {"deal_id": s.deal_id})

    def create(
        self, address: str, phone: str, *, consent_given_at: date, consent_source: str,
        ai_calls_ok: bool = True, name: str = "", actor: str = "kushaan",
    ) -> Seller:
        if consent_given_at > date.today():
            raise ValueError("the consent date cannot be in the future")
        if not consent_source.strip():
            raise ValueError("say where the consent came from")
        now = _now()
        consent = Consent(given_at=consent_given_at, source=consent_source.strip(),
                          ai_calls_ok=ai_calls_ok, recorded_by=actor)
        seller = Seller(address=address, phone=phone, name=name, consent=consent, created_at=now, updated_at=now)
        return self.repo.create(seller)

    def get(self, seller_id: str) -> Seller:
        return self.repo.get(seller_id)

    def list(self) -> list[Seller]:
        return self.repo.list()

    def update(self, seller: Seller, expected_version: int) -> Seller:
        return self.repo.update(seller.model_copy(update={"updated_at": _now()}), expected_version)

    def may_contact(self, seller_id: str, channel: Channel, now: datetime | None = None) -> Decision:
        """The consent gate's answer for this seller, this channel, right now."""
        return check_contact(self.get(seller_id), channel, now)

    def require_contact(self, seller_id: str, channel: Channel, now: datetime | None = None) -> Seller:
        """The seller, or ContactBlocked. Whatever places a call or sends a message calls this
        first, immediately before acting."""
        seller = self.get(seller_id)
        decision = check_contact(seller, channel, now)
        if not decision.allowed:
            raise ContactBlocked(decision)
        return seller

    def log_contact(
        self, seller_id: str, *, channel: str, outcome: ContactOutcome, note: str = "",
        expected_version: int, actor: str = "kushaan",
    ) -> Seller:
        """Record a call. "do_not_call" also opts the seller out, so they are never called again."""
        seller = self.get(seller_id)
        if seller.opted_out_at is not None:
            raise OptedOut("this seller opted out: do not contact them")
        if channel == "ai" and not seller.consent.ai_calls_ok:
            raise ValueError("this seller has not agreed to AI calls")
        now = _now()
        contact = Contact(at=now, channel=channel, outcome=outcome, note=note.strip(), actor=actor)
        changes: dict = {"contacts": [*seller.contacts, contact], "last_contact_at": now}
        if outcome == "do_not_call":
            changes["opted_out_at"] = now
        return self.update(seller.model_copy(update=changes), expected_version)

    def opt_out(self, seller_id: str, *, expected_version: int) -> Seller:
        seller = self.get(seller_id)
        if seller.opted_out_at is not None:
            raise ValueError("this seller already opted out")
        return self.update(seller.model_copy(update={"opted_out_at": _now()}), expected_version)

    def link_deal(self, seller_id: str, deal_id: str, *, expected_version: int) -> Seller:
        seller = self.get(seller_id)
        return self.update(seller.model_copy(update={"deal_id": deal_id}), expected_version)
