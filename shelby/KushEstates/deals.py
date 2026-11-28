"""The deal store: a thin layer over VersionedRepo."""

from datetime import datetime, timezone

from sqlalchemy import Column, DateTime, Engine, Integer, MetaData, String, Table
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.sql import func

from shelby.KushEstates.models import Deal, HistoryEvent, Stage
from shelby.KushEstates.repo import VersionedRepo

deals_table = Table(
    "deals",
    MetaData(),
    Column("id", String(32), primary_key=True),
    Column("workspace", String, nullable=False),
    Column("version", Integer, nullable=False),
    Column("data", JSONB, nullable=False),
    Column("created_at", DateTime(timezone=True), server_default=func.now(), nullable=False),
    Column("updated_at", DateTime(timezone=True), server_default=func.now(), nullable=False),
    Column("stage", String, nullable=False),
)


def _now() -> datetime:
    return datetime.now(timezone.utc)


class DealStore:
    def __init__(self, engine: Engine):
        self.repo = VersionedRepo(
            engine, deals_table, Deal, index=lambda d: {"stage": d.stage.value}
        )

    def create(self, address: str, **fields) -> Deal:
        now = _now()
        deal = Deal(
            address=address,
            history=[HistoryEvent(at=now, actor="kushaan", kind="created", detail={})],
            created_at=now,
            updated_at=now,
            **fields,
        )
        return self.repo.create(deal)

    def get(self, deal_id: str) -> Deal:
        return self.repo.get(deal_id)

    def list(self, **filters) -> list[Deal]:
        if isinstance(filters.get("stage"), Stage):
            filters["stage"] = filters["stage"].value
        return self.repo.list(**filters)

    def update(self, deal: Deal, expected_version: int) -> Deal:
        return self.repo.update(deal.model_copy(update={"updated_at": _now()}), expected_version)

    def move_stage(
        self,
        deal_id: str,
        stage: Stage,
        *,
        reason: str,
        expected_version: int,
        actor: str,
        approval_id: str | None = None,
    ) -> Deal:
        deal = self.get(deal_id)
        if stage is deal.stage:
            raise ValueError(f"deal is already at {stage.value}")
        if stage is Stage.DEAD and not reason.strip():
            raise ValueError("moving a deal to dead needs a reason")
        event = HistoryEvent(
            at=_now(),
            actor=actor,
            kind="stage_change",
            detail={
                "from": deal.stage.value,
                "to": stage.value,
                "reason": reason,
                "approval_id": approval_id,
            },
        )
        changed = deal.model_copy(
            update={
                "stage": stage,
                "history": [*deal.history, event],
                "dead_reason": reason if stage is Stage.DEAD else deal.dead_reason,
            }
        )
        return self.update(changed, expected_version)


def _entered(deal: Deal, stage: str) -> datetime | None:
    for e in deal.history:
        if e.kind == "stage_change" and e.detail.get("to") == stage:
            return e.at
    return None


def _avg(values: list[float]) -> float | None:
    return sum(values) / len(values) if values else None


def review_metrics(deals: list[Deal]) -> dict:
    to_contract: list[float] = []
    to_closing: list[float] = []
    closed = 0
    for d in deals:
        contract, closing = _entered(d, "contract"), _entered(d, "closing")
        if closing is not None:
            closed += 1
        start = next((e.at for e in d.history if e.kind == "created"), d.created_at)
        if contract is not None:
            to_contract.append((contract - start).total_seconds() / 86400)
        if contract is not None and closing is not None:
            to_closing.append((closing - contract).total_seconds() / 86400)
    return {
        "closed_deals": closed,
        "avg_days_lead_to_contract": _avg(to_contract),
        "avg_days_contract_to_closing": _avg(to_closing),
    }
