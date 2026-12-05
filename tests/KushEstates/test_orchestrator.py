"""The orchestrator: runs an agent for a deal stage, stores the output as an approval, and moves
the deal only when the owner approves."""

import logging
import threading
from datetime import datetime, timezone

import pytest

from shelby.KushEstates import Estates
from shelby.KushEstates.agents import SAFE_TOOLS
from shelby.KushEstates.models import Comp, Numbers, Stage
from shelby.KushEstates.orchestrator import (
    AgentFailed, AlreadyDecided, ChecksFailed, SpendCapReached, StageHasNoAgent, StaleApproval,
)
from shelby.KushEstates.pipeline import TASK_ON_ENTRY
from shelby.KushEstates.settings import EstatesSettings
from tests.KushEstates.fakes import reply, text, tool_use

ADDRESS = "12 Elm Street, Newark, NJ"


@pytest.fixture
def estates(db, fake_model):
    return Estates.open(db)


def _say(fake_model, *texts):
    fake_model.script += [reply("end_turn", text(t)) for t in texts]


def _lead(estates):
    return estates.deals.create(ADDRESS, seller_name="Pat", motivation="inherited, out of state")


def _analysis_deal(estates):
    estates.settings.put(EstatesSettings(repair_buffer=0))
    comps = [Comp(address="%d Test St" % i, sold_price=p, sqft=s)
             for i, (p, s) in enumerate(((310000, 1550), (320000, 1600), (316000, 1580)))]
    numbers = Numbers(comps=comps, subject_sqft=1560, repairs=25000, buyer_price=200000)
    return estates.deals.create(ADDRESS, stage=Stage.ANALYSIS, numbers=numbers)


def _stage_changes(deal):
    return [e for e in deal.history if e.kind == "stage_change"]


def test_the_dodo_agent_can_use_web_search_but_not_send_file(estates, fake_model):
    from shelby import tools
    from shelby.KushEstates import seller_tools
    seller_tools.register(estates.sellers)      # what the app does when KushEstates opens
    try:
        _run_dodo_tool_check(estates, fake_model)
    finally:
        tools._external.pop(seller_tools.TOOL_NAME, None)


def _run_dodo_tool_check(estates, fake_model):
    deal = _lead(estates)
    fake_model.script += [
        reply("tool_use", tool_use("send_file", {"path": "x.txt"})),
        reply("end_turn", text("Opening: Hi Pat")),
    ]
    estates.orchestrator.run_stage(deal.id, "call_script")
    calls = fake_model.last.calls
    names = {t["name"] for t in calls[0]["tools"]}
    assert names == SAFE_TOOLS
    assert "web_search" in names and "send_file" not in names
    refused = calls[1]["messages"][-1]["content"][0]["content"]
    assert "not available to this agent" in refused


def test_run_call_script_creates_a_pending_approval_with_no_target_stage(estates, fake_model):
    deal = _lead(estates)
    _say(fake_model, "Opening: Hi Pat, this is Kushaan.")
    approval = estates.orchestrator.run_stage(deal.id, "call_script", instructions="keep it short")
    assert approval.status == "pending"
    assert approval.target_stage is None and approval.from_stage is Stage.LEAD
    assert approval.draft == "Opening: Hi Pat, this is Kushaan."
    assert approval.agent == "dodo" and approval.kind == "call_script"
    assert estates.approvals.get(approval.id) == approval
    sent = str(fake_model.last.calls[0]["messages"])
    assert ADDRESS in sent and "call_script" in sent and "keep it short" in sent
    rows = estates.ledger.entries(datetime.now(timezone.utc).date())
    assert len(rows) == 1
    assert (rows[0].agent, rows[0].deal_id) == ("dodo", deal.id)
    assert estates.deals.get(deal.id).stage is Stage.LEAD


def test_approving_a_call_script_creates_a_task_for_kushaan_and_does_not_move_the_stage(estates, fake_model):
    deal = _lead(estates)
    _say(fake_model, "Opening: Hi Pat.")
    approval = estates.orchestrator.run_stage(deal.id, "call_script")
    decided = estates.orchestrator.decide(approval.id, "approve")
    assert decided.status == "approved" and decided.decided_by == "kushaan"
    assert decided.decided_at is not None
    assert estates.approvals.get(approval.id).status == "approved"
    after = estates.deals.get(deal.id)
    assert after.stage is Stage.LEAD and after.version == deal.version
    tasks = estates.tasks.list(deal_id=deal.id)
    assert [(t.title, t.assignee, t.source) for t in tasks] == [
        ("Make the call using the approved script", "kushaan", "orchestrator")
    ]


def test_approving_a_call_summary_moves_the_deal_to_analysis_with_an_entry_task_and_history_linking_the_approval(
    estates, fake_model,
):
    deal = _lead(estates)
    _say(fake_model, "Facts: 3 bed. Motivation: inherited. Next step: comps.")
    approval = estates.orchestrator.run_stage(deal.id, "call_summary", instructions="Pat said 3 bed")
    assert approval.target_stage is Stage.ANALYSIS
    estates.orchestrator.decide(approval.id, "approve")
    after = estates.deals.get(deal.id)
    assert after.stage is Stage.ANALYSIS
    [move] = _stage_changes(after)
    assert move.detail["approval_id"] == approval.id
    assert (move.detail["from"], move.detail["to"], move.actor) == ("lead", "analysis", "kushaan")
    title, assignee = TASK_ON_ENTRY[Stage.ANALYSIS]
    assert [(t.title, t.assignee) for t in estates.tasks.list(deal_id=deal.id)] == [(title, assignee)]


def test_deal_analysis_prompt_contains_the_computed_numbers(estates, fake_model):
    deal = _analysis_deal(estates)
    _say(fake_model, "The deal works if repairs hold.")
    approval = estates.orchestrator.run_stage(deal.id, "deal_analysis")
    sent = str(fake_model.last.calls[0]["messages"])
    assert "Computed analysis" in sent and "193,400" in sent
    assert approval.draft == "The deal works if repairs hold."
    assert approval.target_stage is Stage.OFFER
    above = [c for c in approval.checks if c.rule == "above_mao"]
    assert above and not above[0].passed


def test_a_failed_check_blocks_approval_until_an_override_reason_is_given(estates, fake_model):
    deal = _lead(estates)
    _say(fake_model, "Seller said: I own this property outright.")
    approval = estates.orchestrator.run_stage(deal.id, "call_summary")
    assert any(not c.passed and c.rule == "no_ownership_claim" for c in approval.checks)
    with pytest.raises(ChecksFailed) as err:
        estates.orchestrator.decide(approval.id, "approve")
    assert [c.rule for c in err.value.checks] == ["no_ownership_claim"]
    assert estates.approvals.get(approval.id).status == "pending"
    assert estates.deals.get(deal.id).stage is Stage.LEAD
    decided = estates.orchestrator.decide(approval.id, "approve", override_reason="quoting the seller")
    assert decided.status == "approved" and decided.override_reason == "quoting the seller"
    assert estates.approvals.get(approval.id).override_reason == "quoting the seller"
    assert estates.deals.get(deal.id).stage is Stage.ANALYSIS


def test_edit_stores_the_edited_body_and_moves_the_stage_like_approve(estates, fake_model):
    deal = _lead(estates)
    _say(fake_model, "Draft summary.")
    approval = estates.orchestrator.run_stage(deal.id, "call_summary")
    decided = estates.orchestrator.decide(approval.id, "edit", edited_body="Better summary.")
    assert decided.status == "edited" and decided.edited_body == "Better summary."
    assert decided.draft == "Draft summary."
    after = estates.deals.get(deal.id)
    assert after.stage is Stage.ANALYSIS
    assert _stage_changes(after)[0].detail["approval_id"] == approval.id


def test_edit_rechecks_the_edited_body(estates, fake_model):
    deal = _lead(estates)
    _say(fake_model, "Clean summary.")
    approval = estates.orchestrator.run_stage(deal.id, "call_summary")
    with pytest.raises(ChecksFailed):
        estates.orchestrator.decide(approval.id, "edit", edited_body="We own this house now.")
    assert estates.approvals.get(approval.id).status == "pending"
    assert estates.deals.get(deal.id).stage is Stage.LEAD
    with pytest.raises(ValueError):
        estates.orchestrator.decide(approval.id, "edit", edited_body="   ")


def test_reject_changes_nothing_but_the_approval(estates, fake_model):
    deal = _lead(estates)
    _say(fake_model, "Summary.")
    approval = estates.orchestrator.run_stage(deal.id, "call_summary")
    decided = estates.orchestrator.decide(approval.id, "reject")
    assert decided.status == "rejected" and decided.decided_by == "kushaan"
    after = estates.deals.get(deal.id)
    assert after.stage is Stage.LEAD and after.version == deal.version
    assert estates.tasks.list() == []


def test_stage_without_an_agent_raises_stage_has_no_agent(estates, fake_model):
    deal = estates.deals.create(ADDRESS, stage=Stage.CONTRACT)
    for kind in ("offer", "call_script", "made_up"):
        with pytest.raises(StageHasNoAgent):
            estates.orchestrator.run_stage(deal.id, kind)
    assert estates.approvals.list() == []


def test_kind_must_match_the_deal_stage(estates, fake_model):
    deal = _lead(estates)
    with pytest.raises(ValueError):
        estates.orchestrator.run_stage(deal.id, "offer")
    with pytest.raises(ValueError):
        estates.orchestrator.run_stage(deal.id, "made_up")
    assert estates.approvals.list() == []


def test_deciding_twice_raises_already_decided_and_moves_the_deal_once(estates, fake_model):
    deal = _lead(estates)
    _say(fake_model, "Summary.")
    approval = estates.orchestrator.run_stage(deal.id, "call_summary")
    estates.orchestrator.decide(approval.id, "approve")
    for decision in ("approve", "edit", "reject"):
        with pytest.raises(AlreadyDecided):
            estates.orchestrator.decide(approval.id, decision, edited_body="x")
    after = estates.deals.get(deal.id)
    assert after.stage is Stage.ANALYSIS and len(_stage_changes(after)) == 1
    assert len(estates.tasks.list()) == 1


def test_a_concurrent_decision_on_the_same_approval_loses_the_compare_and_swap(estates, fake_model):
    deal = _lead(estates)
    _say(fake_model, "Summary.")
    approval = estates.orchestrator.run_stage(deal.id, "call_summary")
    # Another decision lands after this one has loaded the approval but before it saves.
    real_get = estates.approvals.get

    def get_then_race(approval_id):
        loaded = real_get(approval_id)
        estates.approvals.update(loaded.model_copy(update={"status": "rejected"}), loaded.version)
        return loaded

    estates.approvals.get = get_then_race
    with pytest.raises(AlreadyDecided):
        estates.orchestrator.decide(approval.id, "approve")
    estates.approvals.get = real_get
    assert estates.approvals.get(approval.id).status == "rejected"
    assert estates.deals.get(deal.id).stage is Stage.LEAD
    assert estates.tasks.list() == []


def test_a_deal_edited_during_the_decision_undoes_the_claim_and_raises_stale_approval(estates, fake_model):
    deal = _lead(estates)
    _say(fake_model, "Summary.")
    approval = estates.orchestrator.run_stage(deal.id, "call_summary")
    real_get, calls = estates.deals.get, []

    def get_then_edit(deal_id):
        loaded = real_get(deal_id)
        if not calls:  # only the orchestrator's first read races with an edit
            calls.append(1)
            estates.deals.update(loaded.model_copy(update={"notes": "edited"}), loaded.version)
        return loaded

    estates.deals.get = get_then_edit
    with pytest.raises(StaleApproval):
        estates.orchestrator.decide(approval.id, "approve")
    estates.deals.get = real_get
    assert estates.approvals.get(approval.id).status == "pending"
    assert estates.deals.get(deal.id).stage is Stage.LEAD
    assert estates.tasks.list() == []


def test_an_approve_racing_a_manual_move_to_the_same_stage_undoes_the_claim(estates, fake_model):
    deal = _lead(estates)
    _say(fake_model, "Summary.")
    approval = estates.orchestrator.run_stage(deal.id, "call_summary")
    real_update, raced = estates.approvals.update, []

    def claim_then_manual_move(record, expected_version):
        saved = real_update(record, expected_version)
        if not raced:  # right after the claim, the owner moves the deal by hand
            raced.append(1)
            estates.orchestrator.move_stage(
                deal.id, Stage.ANALYSIS, reason="by hand", expected_version=deal.version
            )
        return saved

    estates.approvals.update = claim_then_manual_move
    with pytest.raises(StaleApproval):
        estates.orchestrator.decide(approval.id, "approve")
    estates.approvals.update = real_update
    after_approval = estates.approvals.get(approval.id)
    assert after_approval.status == "pending" and after_approval.decided_by is None
    after = estates.deals.get(deal.id)
    assert after.stage is Stage.ANALYSIS
    [move] = _stage_changes(after)
    assert move.detail["approval_id"] is None
    title, _ = TASK_ON_ENTRY[Stage.ANALYSIS]
    assert [t.title for t in estates.tasks.list(deal_id=deal.id)] == [title]


def test_a_non_stale_error_from_the_move_undoes_the_claim_and_reaches_the_caller(estates, fake_model):
    deal = _lead(estates)
    _say(fake_model, "Summary.")
    approval = estates.orchestrator.run_stage(deal.id, "call_summary")

    def broken_move(*args, **kwargs):
        raise RuntimeError("database down")

    estates.deals.move_stage = broken_move
    with pytest.raises(RuntimeError, match="database down"):
        estates.orchestrator.decide(approval.id, "approve")
    assert estates.approvals.get(approval.id).status == "pending"
    assert estates.tasks.list() == []


def test_a_failed_entry_task_after_the_move_is_logged_and_the_decision_stands(
    estates, fake_model, caplog,
):
    deal = _lead(estates)
    _say(fake_model, "Summary.")
    approval = estates.orchestrator.run_stage(deal.id, "call_summary")

    def broken_create(*args, **kwargs):
        raise RuntimeError("tasks table down")

    estates.tasks.create = broken_create
    with caplog.at_level(logging.ERROR):
        decided = estates.orchestrator.decide(approval.id, "approve")
    assert decided.status == "approved"
    assert estates.approvals.get(approval.id).status == "approved"
    assert estates.deals.get(deal.id).stage is Stage.ANALYSIS
    assert "tasks table down" in caplog.text


def test_a_manual_move_creates_the_entry_task(estates, fake_model):
    deal = _lead(estates)
    moved = estates.orchestrator.move_stage(
        deal.id, Stage.ANALYSIS, reason="by hand", expected_version=deal.version
    )
    assert moved.stage is Stage.ANALYSIS
    title, assignee = TASK_ON_ENTRY[Stage.ANALYSIS]
    assert [(t.title, t.assignee, t.source) for t in estates.tasks.list(deal_id=deal.id)] == [
        (title, assignee, "orchestrator")
    ]


def test_a_whitespace_override_reason_does_not_override_a_failed_check(estates, fake_model):
    deal = _lead(estates)
    _say(fake_model, "We own this house.")
    approval = estates.orchestrator.run_stage(deal.id, "call_summary")
    with pytest.raises(ChecksFailed):
        estates.orchestrator.decide(approval.id, "approve", override_reason="   ")
    assert estates.approvals.get(approval.id).status == "pending"
    assert estates.deals.get(deal.id).stage is Stage.LEAD


def test_two_threads_approving_the_same_approval_only_one_wins(estates, fake_model):
    deal = _lead(estates)
    _say(fake_model, "Summary.")
    approval = estates.orchestrator.run_stage(deal.id, "call_summary")
    barrier = threading.Barrier(2, timeout=10)
    real_get = estates.approvals.get

    def get_then_wait(approval_id):
        loaded = real_get(approval_id)
        barrier.wait()  # both threads have read the pending approval before either decides
        return loaded

    estates.approvals.get = get_then_wait
    results, errors = [], []

    def approve():
        try:
            results.append(estates.orchestrator.decide(approval.id, "approve"))
        except (AlreadyDecided, StaleApproval) as exc:
            errors.append(exc)

    threads = [threading.Thread(target=approve) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    estates.approvals.get = real_get
    assert len(results) == 1 and len(errors) == 1
    after = estates.deals.get(deal.id)
    assert after.stage is Stage.ANALYSIS and len(_stage_changes(after)) == 1
    title, _ = TASK_ON_ENTRY[Stage.ANALYSIS]
    assert [t.title for t in estates.tasks.list(deal_id=deal.id)] == [title]


def test_approving_after_a_manual_move_raises_stale_approval(estates, fake_model):
    deal = _lead(estates)
    _say(fake_model, "Summary.")
    approval = estates.orchestrator.run_stage(deal.id, "call_summary")
    moved = estates.orchestrator.move_stage(
        deal.id, Stage.ANALYSIS, reason="did it by hand", expected_version=deal.version
    )
    assert _stage_changes(moved)[0].detail["approval_id"] is None
    with pytest.raises(StaleApproval):
        estates.orchestrator.decide(approval.id, "approve")
    assert estates.approvals.get(approval.id).status == "pending"
    assert len(_stage_changes(estates.deals.get(deal.id))) == 1


def test_a_call_script_stays_approvable_after_the_deal_moves(estates, fake_model):
    deal = _lead(estates)
    _say(fake_model, "Opening.")
    approval = estates.orchestrator.run_stage(deal.id, "call_script")
    estates.orchestrator.move_stage(deal.id, Stage.ANALYSIS, reason="by hand", expected_version=deal.version)
    assert estates.orchestrator.decide(approval.id, "approve").status == "approved"
    assert estates.deals.get(deal.id).stage is Stage.ANALYSIS
    # The call is no longer the next step, so approving the old script makes no call task.
    titles = [t.title for t in estates.tasks.list(deal_id=deal.id)]
    assert titles == [TASK_ON_ENTRY[Stage.ANALYSIS][0]]


@pytest.mark.parametrize("said", ["", "   ", "Max iterations reached."])
def test_empty_or_max_iterations_reply_is_a_failure_with_no_approval(estates, fake_model, said):
    deal = _lead(estates)
    _say(fake_model, said)
    with pytest.raises(AgentFailed):
        estates.orchestrator.run_stage(deal.id, "call_script")
    assert estates.approvals.list() == []


def test_an_agent_exception_is_a_failure_with_no_approval(estates, fake_model):
    deal = _lead(estates)
    fake_model.script += [RuntimeError("model down")]
    with pytest.raises(AgentFailed) as err:
        estates.orchestrator.run_stage(deal.id, "call_script")
    assert isinstance(err.value.__cause__, RuntimeError)
    assert estates.approvals.list() == []


def test_spend_cap_reached_refuses_the_run_with_no_approval(estates, fake_model, monkeypatch):
    monkeypatch.setattr("shelby.guardrails.spend_cap.exceeded", lambda: True)
    deal = _lead(estates)
    _say(fake_model, "Opening.")
    with pytest.raises(SpendCapReached):
        estates.orchestrator.run_stage(deal.id, "call_script")
    assert estates.approvals.list() == []
    assert fake_model.last is None


def test_the_agent_model_comes_from_settings_when_set(estates, fake_model):
    estates.settings.put(EstatesSettings(agent_models={"dodo": "claude-custom-1"}))
    deal = _lead(estates)
    _say(fake_model, "Opening.")
    estates.orchestrator.run_stage(deal.id, "call_script")
    assert fake_model.last.calls[0]["model"] == "claude-custom-1"


# --- price-limit checks are re-run on the deal's current numbers at decision time ---

def _set_numbers(estates, deal_id, **changes):
    deal = estates.deals.get(deal_id)
    numbers = deal.numbers.model_copy(update=changes)
    return estates.deals.update(deal.model_copy(update={"numbers": numbers}), deal.version)


def _offer_deal(estates):
    deal = _analysis_deal(estates)
    deal = estates.deals.update(deal.model_copy(update={"stage": Stage.OFFER}), deal.version)
    return _set_numbers(estates, deal.id, buyer_price=150000, assignment_fee=10000)


def test_fixing_the_numbers_after_drafting_clears_a_stale_above_mao_check(estates, fake_model):
    deal = _analysis_deal(estates)
    _say(fake_model, "Analysis.")
    approval = estates.orchestrator.run_stage(deal.id, "deal_analysis")
    assert any(c.rule == "above_mao" and not c.passed for c in approval.checks)
    _set_numbers(estates, deal.id, buyer_price=150000)
    decided = estates.orchestrator.decide(approval.id, "approve")
    assert decided.status == "approved"
    assert all(c.passed for c in decided.checks)
    assert estates.deals.get(deal.id).stage is Stage.OFFER


def test_raising_the_buyer_price_after_drafting_fails_the_approval(estates, fake_model):
    deal = _analysis_deal(estates)
    _set_numbers(estates, deal.id, buyer_price=150000)
    _say(fake_model, "Analysis.")
    approval = estates.orchestrator.run_stage(deal.id, "deal_analysis")
    assert all(c.passed for c in approval.checks)
    _set_numbers(estates, deal.id, buyer_price=250000)
    with pytest.raises(ChecksFailed) as err:
        estates.orchestrator.decide(approval.id, "approve")
    assert [c.rule for c in err.value.checks] == ["above_mao"]
    with pytest.raises(ChecksFailed):
        estates.orchestrator.decide(approval.id, "edit", edited_body="Edited analysis.")
    assert estates.approvals.get(approval.id).status == "pending"


def test_numbers_that_no_longer_analyze_need_an_override(estates, fake_model):
    deal = _analysis_deal(estates)
    _say(fake_model, "Analysis.")
    approval = estates.orchestrator.run_stage(deal.id, "deal_analysis")
    _set_numbers(estates, deal.id, comps=[], buyer_price=150000)
    with pytest.raises(ChecksFailed) as err:
        estates.orchestrator.decide(approval.id, "approve")
    [failed] = err.value.checks
    assert failed.rule == "analysis_unavailable" and "comps" in failed.detail
    decided = estates.orchestrator.decide(approval.id, "approve", override_reason="comps pending")
    assert decided.override_reason == "comps pending"
    assert [c.rule for c in decided.checks if not c.passed] == ["analysis_unavailable"]


def test_an_offer_naming_a_price_above_the_seller_ceiling_fails(estates, fake_model):
    deal = _offer_deal(estates)  # seller ceiling $183,400
    _say(fake_model, "We can offer $190,000 cash, closing in 21 days.")
    approval = estates.orchestrator.run_stage(deal.id, "offer")
    [failed] = [c for c in approval.checks if not c.passed]
    assert failed.rule == "offer_price_above_ceiling" and "$190,000" in failed.detail
    with pytest.raises(ChecksFailed):
        estates.orchestrator.decide(approval.id, "approve")
    decided = estates.orchestrator.decide(
        approval.id, "edit", edited_body="We can offer $180,000 cash, closing in 21 days."
    )
    assert decided.status == "edited" and all(c.passed for c in decided.checks)
    assert estates.deals.get(deal.id).stage is Stage.CONTRACT


def test_raising_the_fee_after_drafting_rechecks_the_offer_text(estates, fake_model):
    deal = _offer_deal(estates)
    _say(fake_model, "We can offer $180,000 cash.")
    approval = estates.orchestrator.run_stage(deal.id, "offer")
    assert all(c.passed for c in approval.checks)
    _set_numbers(estates, deal.id, assignment_fee=20000)  # ceiling drops to $173,400
    with pytest.raises(ChecksFailed) as err:
        estates.orchestrator.decide(approval.id, "approve")
    assert [c.rule for c in err.value.checks] == ["offer_price_above_ceiling"]
