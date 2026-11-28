import pytest

from shelby.KushEstates.approvals import ApprovalStore
from shelby.KushEstates.models import Check, Stage
from shelby.KushEstates.repo import VersionConflict
from shelby.KushEstates.tasks import TaskStore

DEAL_A, DEAL_B = "a" * 32, "b" * 32


@pytest.fixture
def tasks(db):
    return TaskStore(db)


@pytest.fixture
def approvals(db):
    return ApprovalStore(db)


def _approval(approvals, deal_id=DEAL_A, **extra):
    return approvals.create(
        deal_id=deal_id, agent="comms", kind="offer_email", from_stage=Stage.ANALYSIS,
        target_stage=Stage.OFFER, draft="Hi Pat", **extra,
    )


def test_task_list_filters_by_status_and_deal(tasks):
    t1 = tasks.create("Call seller", assignee="kushaan", source="human", deal_id=DEAL_A)
    t2 = tasks.create("Order title", assignee="tony", source="orchestrator", deal_id=DEAL_B)
    done = tasks.update(t1.model_copy(update={"status": "done"}), t1.version)
    assert t1.status == "open" and t1.workspace == "kushestates" and done.version == 2
    assert [t.id for t in tasks.list(status="open")] == [t2.id]
    assert [t.id for t in tasks.list(status="done")] == [t1.id]
    assert [t.id for t in tasks.list(deal_id=DEAL_B)] == [t2.id]
    assert tasks.list(status="done", deal_id=DEAL_B) == []
    assert {t.id for t in tasks.list()} == {t1.id, t2.id}
    assert tasks.get(t1.id).status == "done"


def test_approval_defaults_to_pending_and_keeps_its_checks(approvals):
    a = _approval(approvals, checks=[Check(rule="mao", passed=False, detail="over MAO")])
    assert a.status == "pending" and a.version == 1 and a.workspace == "kushestates"
    got = approvals.get(a.id)
    assert got == a
    assert got.checks == [Check(rule="mao", passed=False, detail="over MAO")]
    assert got.from_stage is Stage.ANALYSIS and got.target_stage is Stage.OFFER
    assert [x.id for x in approvals.list(status="pending")] == [a.id]
    assert approvals.list(status="approved") == []


def test_approval_update_with_stale_version_conflicts(approvals):
    a = _approval(approvals)
    approvals.update(a.model_copy(update={"status": "approved", "decided_by": "kushaan"}), 1)
    with pytest.raises(VersionConflict):
        approvals.update(a.model_copy(update={"status": "rejected"}), 1)
    assert approvals.get(a.id).status == "approved"


def test_approval_list_newest_first(approvals):
    first = _approval(approvals)
    second = _approval(approvals, deal_id=DEAL_B)
    assert [a.id for a in approvals.list()] == [second.id, first.id]
    assert [a.id for a in approvals.list(deal_id=DEAL_A)] == [first.id]
