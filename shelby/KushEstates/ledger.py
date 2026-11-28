"""The usage ledger: insert-only rows of agent token use and cost, in Postgres."""

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone

from sqlalchemy import (
    BigInteger, Column, DateTime, Engine, Integer, MetaData, Numeric, String, Table, cast, func, select,
)
from sqlalchemy import Date as SaDate

ledger_table = Table(
    "usage_ledger",
    MetaData(),
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column("ts", DateTime(timezone=True), nullable=False),
    Column("workspace", String, nullable=False),
    Column("agent", String, nullable=False),
    Column("deal_id", String(32), nullable=True),
    Column("model", String, nullable=False),
    Column("input_tokens", Integer, nullable=False),
    Column("output_tokens", Integer, nullable=False),
    Column("cache_read_tokens", Integer, nullable=False),
    Column("cache_write_tokens", Integer, nullable=False),
    Column("cost_usd", Numeric(14, 6), nullable=False),
)
_t = ledger_table.c


@dataclass
class LedgerEntry:
    ts: datetime
    workspace: str
    agent: str
    deal_id: str | None
    model: str
    input_tokens: int
    output_tokens: int
    cache_read_tokens: int
    cache_write_tokens: int
    cost_usd: float


def _utc_midnight(d: date) -> datetime:
    return datetime.combine(d, time.min, tzinfo=timezone.utc)


def _totals():
    return [
        func.sum(_t.cost_usd).label("cost"),
        func.sum(_t.input_tokens).label("inp"),
        func.sum(_t.output_tokens).label("out"),
    ]


def _bucket(row) -> dict:
    return {"cost_usd": float(row.cost), "input_tokens": int(row.inp), "output_tokens": int(row.out)}


class Ledger:
    def __init__(self, engine: Engine):
        self.engine = engine

    def record(self, entry: LedgerEntry) -> None:
        values = {
            "ts": entry.ts, "workspace": entry.workspace, "agent": entry.agent,
            "deal_id": entry.deal_id, "model": entry.model,
            "input_tokens": entry.input_tokens, "output_tokens": entry.output_tokens,
            "cache_read_tokens": entry.cache_read_tokens,
            "cache_write_tokens": entry.cache_write_tokens, "cost_usd": entry.cost_usd,
        }
        with self.engine.begin() as conn:
            conn.execute(ledger_table.insert().values(**values))

    def entries(self, day: date, workspace: str = "kushestates") -> list[LedgerEntry]:
        """Entries whose timestamp falls on the given UTC day, oldest first."""
        start = _utc_midnight(day)
        stmt = (
            select(ledger_table)
            .where(_t.workspace == workspace, _t.ts >= start, _t.ts < start + timedelta(days=1))
            .order_by(_t.ts, _t.id)
        )
        with self.engine.connect() as conn:
            rows = conn.execute(stmt).all()
        return [
            LedgerEntry(
                ts=r.ts, workspace=r.workspace, agent=r.agent, deal_id=r.deal_id, model=r.model,
                input_tokens=r.input_tokens, output_tokens=r.output_tokens,
                cache_read_tokens=r.cache_read_tokens, cache_write_tokens=r.cache_write_tokens,
                cost_usd=float(r.cost_usd),
            )
            for r in rows
        ]

    def summary(self, days: int = 30, workspace: str = "kushestates") -> dict:
        """Totals over the last `days` UTC days (today included), grouped in SQL."""
        today = datetime.now(timezone.utc).date()
        since = _utc_midnight(today - timedelta(days=days - 1))
        scope = (_t.workspace == workspace, _t.ts >= since)
        day = cast(func.timezone("UTC", _t.ts), SaDate).label("day")
        with self.engine.connect() as conn:
            by_day = conn.execute(select(day, *_totals()).where(*scope).group_by(day).order_by(day)).all()
            by_agent = conn.execute(select(_t.agent, *_totals()).where(*scope).group_by(_t.agent)).all()
            by_deal = conn.execute(
                select(_t.deal_id, *_totals()).where(*scope, _t.deal_id.is_not(None)).group_by(_t.deal_id)
            ).all()
        today_usd = 0.0
        days_out = []
        for r in by_day:
            days_out.append({"date": r.day.isoformat(), **_bucket(r)})
            if r.day == today:
                today_usd = float(r.cost)
        return {
            "by_day": days_out,
            "by_agent": {r.agent: _bucket(r) for r in by_agent},
            "by_deal": {r.deal_id: _bucket(r) for r in by_deal},
            "today_usd": today_usd,
        }
