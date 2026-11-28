from datetime import datetime, timedelta, timezone

import pytest

from shelby.KushEstates.deals import DealStore, review_metrics
from shelby.KushEstates.models import Deal, HistoryEvent, Stage
from shelby.KushEstates.pipeline import STAGES, TASK_ON_ENTRY, next_stage
from shelby.KushEstates.repo import VersionConflict


@pytest.fixture
def store(db):
    return DealStore(db)


def test_new_deal_starts_at_lead_with_a_created_event_and_workspace_kushestates(store):
    deal = store.create("12 Oak St", seller_name="Pat")
    assert deal.stage is Stage.LEAD
    assert deal.workspace == "kushestates" and deal.version == 1
    assert [e.kind for e in deal.history] == ["created"]
    assert deal.history[0].actor == "kushaan"
    assert store.get(deal.id) == deal
    assert [d.id for d in store.list(stage=Stage.LEAD)] == [deal.id]
    assert store.list(stage=Stage.OFFER) == []


def test_move_stage_records_actor_from_to_reason_and_approval_id(store):
    deal = store.create("12 Oak St")
    moved = store.move_stage(
        deal.id, Stage.ANALYSIS, reason="call done", expected_version=1,
        actor="kushaan", approval_id="a" * 32,
    )
    assert moved.stage is Stage.ANALYSIS and moved.version == 2
    ev = moved.history[-1]
    assert ev.kind == "stage_change" and ev.actor == "kushaan"
    assert ev.detail == {
        "from": "lead", "to": "analysis", "reason": "call done", "approval_id": "a" * 32,
    }
    assert store.get(deal.id).stage is Stage.ANALYSIS
    assert [d.id for d in store.list(stage=Stage.ANALYSIS)] == [deal.id]


def test_move_to_the_same_stage_is_rejected(store):
    deal = store.create("12 Oak St")
    with pytest.raises(ValueError):
        store.move_stage(deal.id, Stage.LEAD, reason="x", expected_version=1, actor="kushaan")


def test_move_to_dead_requires_a_reason_and_stores_it(store):
    deal = store.create("12 Oak St")
    with pytest.raises(ValueError):
        store.move_stage(deal.id, Stage.DEAD, reason="  ", expected_version=1, actor="kushaan")
    dead = store.move_stage(
        deal.id, Stage.DEAD, reason="seller backed out", expected_version=1, actor="kushaan"
    )
    assert dead.stage is Stage.DEAD and dead.dead_reason == "seller backed out"


def test_move_with_a_stale_version_raises_version_conflict(store):
    deal = store.create("12 Oak St")
    store.move_stage(deal.id, Stage.ANALYSIS, reason="r", expected_version=1, actor="kushaan")
    with pytest.raises(VersionConflict):
        store.move_stage(deal.id, Stage.OFFER, reason="r", expected_version=1, actor="kushaan")


def test_next_stage_follows_the_handbook_order_and_ends_at_post_close():
    assert [s.value for s in STAGES] == [
        "lead", "analysis", "offer", "contract", "open_title", "marketing",
        "showings", "assignment", "title_clearance", "closing", "post_close",
    ]
    assert next_stage(Stage.LEAD) is Stage.ANALYSIS
    assert next_stage(Stage.CLOSING) is Stage.POST_CLOSE
    assert next_stage(Stage.POST_CLOSE) is None


def test_every_stage_has_an_entry_task():
    for stage in Stage:
        title, assignee = TASK_ON_ENTRY[stage]
        assert title and assignee


T0 = datetime(2026, 1, 1, tzinfo=timezone.utc)


def _deal(lead_to_contract: int, contract_to_closing: int) -> Deal:
    def ev(day, frm, to):
        return HistoryEvent(
            at=T0 + timedelta(days=day), actor="kushaan", kind="stage_change",
            detail={"from": frm, "to": to},
        )

    c = lead_to_contract
    return Deal(
        address="x",
        history=[
            HistoryEvent(at=T0, actor="kushaan", kind="created", detail={}),
            ev(c, "offer", "contract"),
            ev(c + contract_to_closing, "title_clearance", "closing"),
        ],
        stage=Stage.CLOSING,
    )


def test_review_metrics_average_the_days_between_stage_entries():
    m = review_metrics([_deal(10, 30), _deal(20, 50)])
    assert m == {
        "closed_deals": 2,
        "avg_days_lead_to_contract": 15.0,
        "avg_days_contract_to_closing": 40.0,
    }


def test_review_metrics_are_none_when_no_deal_has_closed():
    m = review_metrics([Deal(address="x")])
    assert m == {
        "closed_deals": 0,
        "avg_days_lead_to_contract": None,
        "avg_days_contract_to_closing": None,
    }
