"""KushEstates over HTTP: owner-only routes for sellers, deals, tasks, approvals, agents and settings.

A deal's stage changes only through POST /deals/{id}/move (the owner's manual move, reason
required) or an approval decision; create and PATCH bodies cannot carry a stage. Request bodies
are explicit models that forbid unknown fields, and money must be a JSON number, never a string.
"""

from __future__ import annotations

import json
from dataclasses import asdict
from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from starlette.concurrency import run_in_threadpool

from ..KushEstates import Estates
from ..KushEstates.analysis import AnalysisError, analyze, render
from ..KushEstates.comps import check_comps
from ..KushEstates.deals import review_metrics
from ..KushEstates.geo import GeocodeError, Geocoder, GoogleGeocoder
from ..KushEstates.models import Comp, ContactOutcome, ExitType, Numbers, Stage, normalize_us_phone
from ..KushEstates.orchestrator import (
    AgentFailed, AlreadyDecided, ChecksFailed, SpendCapReached, StageHasNoAgent, StaleApproval,
)
from ..KushEstates.repo import NotFound, VersionConflict
from ..KushEstates.settings import EstatesSettings
from .rbac import Permission, require


def _error(status: int, detail: str, **extra) -> JSONResponse:
    return JSONResponse({"detail": detail, **extra}, status_code=status)


def _map_error(exc: Exception) -> JSONResponse | None:
    """The status for a KushEstates error, or None for anything this module does not own."""
    if isinstance(exc, NotFound):
        return _error(404, "Not found.")
    if isinstance(exc, VersionConflict):
        return _error(409, str(exc), current_version=exc.current_version)
    if isinstance(exc, ChecksFailed):
        return _error(409, str(exc), checks=[c.model_dump(mode="json") for c in exc.checks])
    if isinstance(exc, (AlreadyDecided, StaleApproval)):
        return _error(409, str(exc))
    if isinstance(exc, RequestValidationError):
        # Without the offending input: FastAPI echoes it, and NaN or Infinity cannot be sent as JSON.
        errors = [{"loc": list(e["loc"]), "msg": e["msg"], "type": e["type"]} for e in exc.errors()]
        return _error(422, "Invalid request.", errors=errors)
    if isinstance(exc, ValidationError):
        return _error(422, "Invalid data.", errors=json.loads(exc.json(include_url=False)))
    if isinstance(exc, AnalysisError):  # a ValueError, so it must come before the 400 below
        return _error(422, str(exc))
    if isinstance(exc, SpendCapReached):
        return _error(503, str(exc))
    if isinstance(exc, GeocodeError):
        return _error(502, str(exc))
    if isinstance(exc, AgentFailed):
        return _error(502, str(exc))
    if isinstance(exc, (StageHasNoAgent, ValueError)):
        return _error(400, str(exc))
    return None


class EstatesRoute(APIRoute):
    """Maps KushEstates errors to status codes for the routes of this router only."""

    def get_route_handler(self):
        handler = super().get_route_handler()

        async def guarded(request: Request):
            try:
                return await handler(request)
            except Exception as exc:
                response = _map_error(exc)
                if response is None:
                    raise
                return response

        return guarded


def get_estates(request: Request) -> Estates:
    estates = getattr(request.app.state, "estates", None)
    if estates is None:
        if getattr(request.app.state, "estates_failed", False):
            raise HTTPException(503, "KushEstates is unavailable: see the server log")
        raise HTTPException(503, "KushEstates database is not configured")
    return estates


router = APIRouter(
    prefix="/estates", route_class=EstatesRoute,
    dependencies=[Depends(require(Permission.MANAGE_ESTATES))],
)
Est = Annotated[Estates, Depends(get_estates)]


def get_geocoder(request: Request) -> Geocoder:
    geocoder = getattr(request.app.state, "geocoder", None) or GoogleGeocoder.from_env()
    if geocoder is None:
        raise HTTPException(503, "Address checks are off: GOOGLE_MAPS_API_KEY is not set")
    return geocoder


Geo = Annotated[Geocoder, Depends(get_geocoder)]


# ── request bodies ───────────────────────────────────────────────────────────

class Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


# Strict: a JSON number only. "$320,000" and "320000" are refused, never coerced.
Money = Annotated[float, Field(strict=True, ge=0, allow_inf_nan=False)]
Positive = Annotated[float, Field(strict=True, gt=0, allow_inf_nan=False)]


class CompIn(Body):
    address: str
    sold_price: Positive
    sqft: Positive
    distance_mi: Money | None = None
    sold_date: date | None = None


class NumbersIn(Body):
    asking_price: Money | None = None
    arv: Money | None = None
    repairs: Money | None = None
    repair_level: Literal["light", "medium", "heavy"] | None = None
    assignment_fee: Money | None = None
    buyer_price: Money | None = None
    subject_sqft: Money | None = None
    comps: list[CompIn] = []
    buyer_type: Literal["flip", "rental"] = "flip"

    def to_numbers(self) -> Numbers:
        data = self.model_dump(exclude_unset=True)
        data["comps"] = [Comp(**c) for c in data.get("comps", [])]
        return Numbers(**data)


class DealFields(Body):
    state: str | None = Field(default=None, min_length=1, max_length=50)
    seller_name: str | None = None
    seller_phone: str | None = None
    motivation: str | None = None
    exit_type: ExitType | None = None
    numbers: NumbersIn | None = None
    notes: str | None = None


class DealCreate(DealFields):
    address: str = Field(min_length=1)


class DealPatch(DealFields):
    expected_version: int
    address: str | None = Field(default=None, min_length=1)


class MoveBody(Body):
    stage: Stage
    reason: str
    expected_version: int

    @field_validator("reason")
    @classmethod
    def _reason_required(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("a reason is required")
        return v


class RunBody(Body):
    kind: str
    instructions: str | None = None


class TaskCreate(Body):
    title: str = Field(min_length=1)
    assignee: str = Field(min_length=1)
    deal_id: str | None = None
    due: date | None = None


class TaskPatch(Body):
    expected_version: int
    title: str | None = Field(default=None, min_length=1)
    assignee: str | None = Field(default=None, min_length=1)
    due: date | None = None
    status: Literal["open", "done"] | None = None


class DecisionBody(Body):
    decision: Literal["approve", "edit", "reject"]
    edited_body: str | None = None
    override_reason: str | None = None


Phone = Annotated[str, Field(min_length=1, max_length=40)]


class PhoneBody(Body):
    """Rejects a number that is not a US phone number, as a 422 on the phone field."""

    @field_validator("phone", check_fields=False)
    @classmethod
    def _us_phone(cls, v: str | None) -> str | None:
        return None if v is None else normalize_us_phone(v)


class SellerCreate(PhoneBody):
    address: str = Field(min_length=1, max_length=300)
    phone: Phone
    name: str = Field(default="", max_length=200)
    consent_given_at: date
    consent_source: str = Field(min_length=1, max_length=200)
    ai_calls_ok: bool = True


class SellerPatch(PhoneBody):
    """Contact details only. Consent is recorded once and cannot be changed here."""

    expected_version: int
    address: str | None = Field(default=None, min_length=1, max_length=300)
    phone: Phone | None = None
    name: str | None = Field(default=None, max_length=200)


class ContactBody(Body):
    """A call the owner placed. AI calls are not logged through this route."""

    expected_version: int
    outcome: ContactOutcome
    note: str = Field(default="", max_length=2000)


class VersionBody(Body):
    expected_version: int


class SettingsBody(EstatesSettings):
    model_config = ConfigDict(extra="forbid")


def _fields(body: DealFields) -> dict:
    """The fields the caller actually sent, ready to apply to a deal."""
    sent = body.model_dump(exclude_unset=True, exclude={"numbers", "expected_version", "address"})
    if "numbers" in body.model_fields_set and body.numbers is not None:
        sent["numbers"] = body.numbers.to_numbers()
    return {k: v for k, v in sent.items() if v is not None}


def _check_version(current: int, expected: int) -> None:
    if current != expected:
        raise VersionConflict(current)


# ── overview ─────────────────────────────────────────────────────────────────

@router.get("/overview")
def overview(est: Est):
    deals = est.deals.list()
    by_stage = {s.value: 0 for s in Stage}
    for d in deals:
        by_stage[d.stage.value] += 1
    return {
        "deals_by_stage": by_stage,
        "pending_approvals": len(est.approvals.list(status="pending")),
        "open_tasks": len(est.tasks.list(status="open")),
        "spend_today_usd": est.ledger.summary(days=1)["today_usd"],
        "review": review_metrics(deals),
    }


# ── sellers ──────────────────────────────────────────────────────────────────

@router.get("/sellers")
def list_sellers(est: Est):
    return est.sellers.list()


@router.post("/sellers", status_code=201)
def create_seller(body: SellerCreate, est: Est):
    return est.sellers.create(
        body.address.strip(), body.phone, name=body.name.strip(), consent_given_at=body.consent_given_at,
        consent_source=body.consent_source, ai_calls_ok=body.ai_calls_ok,
    )


@router.patch("/sellers/{seller_id}")
def patch_seller(seller_id: str, body: SellerPatch, est: Est):
    seller = est.sellers.get(seller_id)
    _check_version(seller.version, body.expected_version)
    changes = body.model_dump(exclude_unset=True, exclude={"expected_version"})
    changes = {k: v.strip() if isinstance(v, str) else v for k, v in changes.items() if v is not None}
    return est.sellers.update(seller.model_copy(update=changes), body.expected_version)


@router.post("/sellers/{seller_id}/contacts")
def log_seller_contact(seller_id: str, body: ContactBody, est: Est):
    return est.sellers.log_contact(
        seller_id, channel="human", outcome=body.outcome, note=body.note, expected_version=body.expected_version,
    )


@router.get("/sellers/{seller_id}/can-contact")
def can_contact_seller(seller_id: str, est: Est, channel: Literal["human", "ai"] = "ai"):
    """The consent gate's answer for this seller right now, with every reason when it is no."""
    d = est.sellers.may_contact(seller_id, channel)
    return {"allowed": d.allowed, "reasons": list(d.reasons)}


@router.post("/sellers/{seller_id}/opt-out")
def opt_out_seller(seller_id: str, body: VersionBody, est: Est):
    return est.sellers.opt_out(seller_id, expected_version=body.expected_version)


@router.post("/sellers/{seller_id}/to-deal", status_code=201)
def seller_to_deal(seller_id: str, body: VersionBody, est: Est):
    """Start a lead deal from the seller's address, name and phone, and link the two."""
    seller = est.sellers.get(seller_id)
    _check_version(seller.version, body.expected_version)
    if seller.deal_id is not None:
        raise ValueError("this seller is already in the pipeline")
    deal = est.deals.create(
        seller.address, seller_name=seller.name, seller_phone=seller.phone,
        notes=f"From the seller list. Consent {seller.consent.given_at.isoformat()} ({seller.consent.source}).",
    )
    linked = est.sellers.link_deal(seller_id, deal.id, expected_version=body.expected_version)
    return {"seller": linked, "deal": deal}


# ── deals ────────────────────────────────────────────────────────────────────

@router.get("/deals")
def list_deals(est: Est, stage: Stage | None = None):
    return est.deals.list(**({"stage": stage} if stage else {}))


@router.post("/deals", status_code=201)
def create_deal(body: DealCreate, est: Est):
    return est.deals.create(body.address, **_fields(body))


@router.get("/deals/{deal_id}")
def get_deal(deal_id: str, est: Est):
    return est.deals.get(deal_id)


@router.patch("/deals/{deal_id}")
def patch_deal(deal_id: str, body: DealPatch, est: Est):
    deal = est.deals.get(deal_id)
    _check_version(deal.version, body.expected_version)
    changes = _fields(body)
    if body.address is not None:
        changes["address"] = body.address
    return est.deals.update(deal.model_copy(update=changes), body.expected_version)


@router.post("/deals/{deal_id}/move")
def move_deal(deal_id: str, body: MoveBody, est: Est):
    return est.orchestrator.move_stage(
        deal_id, body.stage, reason=body.reason.strip(), expected_version=body.expected_version,
    )


@router.post("/deals/{deal_id}/analysis")
def deal_analysis(deal_id: str, est: Est):
    """Compute the analysis from the deal's numbers and the settings. Changes nothing."""
    deal = est.deals.get(deal_id)
    result = analyze(deal.numbers, est.settings.get())
    return {**asdict(result), "render": render(result)}


@router.get("/places/suggest")
def suggest_addresses(geo: Geo, q: Annotated[str, Query(min_length=3, max_length=200)]):
    """Street addresses that complete what the owner has typed in an address box."""
    return {"suggestions": geo.suggest(q.strip())}


def _place_json(place) -> dict | None:
    return None if place is None else {
        "formatted": place.formatted, "lat": place.lat, "lng": place.lng,
        "precise": place.precise, "partial": place.partial,
    }


@router.post("/deals/{deal_id}/validate")
def validate_deal(deal_id: str, est: Est, geo: Geo):
    """Look up the deal's address and its comps on Google and check the comps against the
    Handbook's selection rules. Advisory: it changes nothing and blocks nothing."""
    deal = est.deals.get(deal_id)
    subject = geo.geocode(deal.address)
    comps = deal.numbers.comps
    places = [geo.geocode(c.address) for c in comps]
    reports, summary = check_comps(subject, deal.numbers.subject_sqft, comps, places, date.today())
    return {
        "address": {"input": deal.address, "place": _place_json(subject)},
        "comps": [
            {"address": r.comp.address, "place": _place_json(r.place), "distance_mi": r.distance_mi,
             "checks": [c.model_dump(mode="json") for c in r.checks]}
            for r in reports
        ],
        "summary": [c.model_dump(mode="json") for c in summary],
    }


@router.post("/deals/{deal_id}/run")
async def run_agent(deal_id: str, body: RunBody, est: Est):
    """Run the stage's agent. The draft is stored as a pending approval; nothing else changes."""
    return await run_in_threadpool(est.orchestrator.run_stage, deal_id, body.kind, body.instructions)


# ── tasks ────────────────────────────────────────────────────────────────────

@router.get("/tasks")
def list_tasks(est: Est, status: Literal["open", "done"] | None = None, deal_id: str | None = None):
    return est.tasks.list(status=status, deal_id=deal_id)


@router.post("/tasks", status_code=201)
def create_task(body: TaskCreate, est: Est):
    if body.deal_id is not None:
        est.deals.get(body.deal_id)  # 404 for a deal that does not exist
    return est.tasks.create(
        body.title, assignee=body.assignee, source="human", deal_id=body.deal_id, due=body.due,
    )


@router.patch("/tasks/{task_id}")
def patch_task(task_id: str, body: TaskPatch, est: Est):
    task = est.tasks.get(task_id)
    _check_version(task.version, body.expected_version)
    changes = body.model_dump(exclude_unset=True, exclude={"expected_version"})
    changes = {k: v for k, v in changes.items() if v is not None or k == "due"}
    return est.tasks.update(task.model_copy(update=changes), body.expected_version)


# ── approvals ────────────────────────────────────────────────────────────────

@router.get("/approvals")
def list_approvals(
    est: Est, status: Literal["pending", "approved", "edited", "rejected"] | None = None,
    deal_id: str | None = None,
):
    return est.approvals.list(status=status, deal_id=deal_id)


@router.post("/approvals/{approval_id}/decision")
async def decide(approval_id: str, body: DecisionBody, est: Est):
    return await run_in_threadpool(
        lambda: est.orchestrator.decide(
            approval_id, body.decision, edited_body=body.edited_body, override_reason=body.override_reason,
        )
    )


# ── agents and settings ──────────────────────────────────────────────────────

@router.get("/agents")
def list_agents(est: Est):
    return est.agents.list()


@router.get("/settings")
def get_settings(est: Est):
    return est.settings.get()


@router.put("/settings")
def put_settings(body: SettingsBody, est: Est):
    return est.settings.put(EstatesSettings(**body.model_dump()))
