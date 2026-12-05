"""KushEstates domain models."""

import re
from datetime import date, datetime, timezone
from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field, field_validator


class Stage(str, Enum):
    LEAD = "lead"
    ANALYSIS = "analysis"
    OFFER = "offer"
    CONTRACT = "contract"
    OPEN_TITLE = "open_title"
    MARKETING = "marketing"
    SHOWINGS = "showings"
    ASSIGNMENT = "assignment"
    TITLE_CLEARANCE = "title_clearance"
    CLOSING = "closing"
    POST_CLOSE = "post_close"
    DEAD = "dead"


class ExitType(str, Enum):
    ASSIGNMENT = "assignment"
    DOUBLE_CLOSE = "double_close"


class Comp(BaseModel):
    address: str
    sold_price: float = Field(gt=0)
    sqft: float = Field(gt=0)
    distance_mi: float | None = None
    sold_date: date | None = None


class Numbers(BaseModel):
    asking_price: float | None = Field(default=None, ge=0)
    arv: float | None = Field(default=None, ge=0)
    repairs: float | None = Field(default=None, ge=0)
    repair_level: Literal["light", "medium", "heavy"] | None = None
    assignment_fee: float | None = Field(default=None, ge=0)
    buyer_price: float | None = Field(default=None, ge=0)
    subject_sqft: float | None = Field(default=None, ge=0)
    comps: list[Comp] = Field(default_factory=list)
    buyer_type: Literal["flip", "rental"] = "flip"


def _now() -> datetime:
    return datetime.now(timezone.utc)


class HistoryEvent(BaseModel):
    at: datetime
    actor: str
    kind: str
    detail: dict = Field(default_factory=dict)


class Deal(BaseModel):
    id: str = ""
    version: int = 0
    workspace: str = "kushestates"
    address: str
    state: str = "NJ"
    seller_name: str = ""
    seller_phone: str = ""
    motivation: str = ""
    stage: Stage = Stage.LEAD
    exit_type: ExitType = ExitType.ASSIGNMENT
    numbers: Numbers = Field(default_factory=Numbers)
    notes: str = ""
    history: list[HistoryEvent] = Field(default_factory=list)
    dead_reason: str | None = None
    created_at: datetime = Field(default_factory=_now)
    updated_at: datetime = Field(default_factory=_now)


_NANP = re.compile(r"[2-9]\d{2}[2-9]\d{6}")


def normalize_us_phone(raw: str) -> str:
    """A US phone number in E.164 form (+1 and ten digits). Anything else raises ValueError.

    Accepts the usual ways of writing one: (973) 555-0142, 973.555.0142, +1 973 555 0142."""
    digits = re.sub(r"\D", "", raw or "")
    if len(digits) == 11 and digits.startswith("1"):
        digits = digits[1:]
    if not _NANP.fullmatch(digits):
        raise ValueError("enter a US phone number with area code, e.g. (973) 555-0142")
    return "+1" + digits


class Consent(BaseModel):
    """The seller's agreement to be stored in KushEstates and, when ai_calls_ok, called by Shelby's AI voice."""

    given_at: date
    source: str = Field(min_length=1, max_length=200)
    ai_calls_ok: bool = True
    recorded_by: str


ContactOutcome = Literal["reached", "no_answer", "voicemail", "call_back", "not_interested", "wrong_number", "do_not_call"]


class Contact(BaseModel):
    at: datetime
    channel: Literal["human", "ai"]
    outcome: ContactOutcome
    note: str = ""
    actor: str


class Seller(BaseModel):
    """A seller on the calling list: one row per seller and property."""

    id: str = ""
    version: int = 0
    workspace: str = "kushestates"
    address: str = Field(min_length=1)
    phone: str
    name: str = ""
    consent: Consent
    opted_out_at: datetime | None = None
    last_contact_at: datetime | None = None
    contacts: list[Contact] = Field(default_factory=list)
    deal_id: str | None = None
    created_at: datetime = Field(default_factory=_now)
    updated_at: datetime = Field(default_factory=_now)

    @field_validator("phone")
    @classmethod
    def _e164(cls, v: str) -> str:
        return normalize_us_phone(v)


class Check(BaseModel):
    rule: str
    passed: bool
    detail: str = ""


class Task(BaseModel):
    id: str = ""
    version: int = 0
    workspace: str = "kushestates"
    deal_id: str | None = None
    title: str
    assignee: str
    due: date | None = None
    status: Literal["open", "done"] = "open"
    source: Literal["human", "orchestrator"]
    created_at: datetime = Field(default_factory=_now)


class Approval(BaseModel):
    id: str = ""
    version: int = 0
    workspace: str = "kushestates"
    deal_id: str
    agent: str
    kind: str
    from_stage: Stage
    target_stage: Stage | None = None
    draft: str
    edited_body: str | None = None
    checks: list[Check] = Field(default_factory=list)
    status: Literal["pending", "approved", "edited", "rejected"] = "pending"
    override_reason: str | None = None
    decided_by: str | None = None
    decided_at: datetime | None = None
    created_at: datetime = Field(default_factory=_now)
