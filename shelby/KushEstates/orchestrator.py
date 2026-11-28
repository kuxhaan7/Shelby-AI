"""The orchestrator: runs the agent for a deal's stage, stores its output as an approval, and
moves the deal only when the owner approves.

Nothing here contacts anyone. A deal's stage changes only through an approved (or edited)
approval or the owner's own manual move, and both are recorded in the deal's history.
Figures come from analysis.py; the model only narrates them.
"""

from datetime import datetime, timezone
from typing import Callable, Literal

from shelby import guardrails
from shelby.KushEstates.agents import AgentDefinition, AgentRegistry
from shelby.KushEstates.analysis import Analysis, analyze, render
from shelby.KushEstates.approvals import ApprovalStore
from shelby.KushEstates.deals import DealStore
from shelby.KushEstates.ledger import Ledger, LedgerEntry
from shelby.KushEstates.models import Approval, Check, Deal, Stage
from shelby.KushEstates.pipeline import KIND_RULES, TASK_ON_ENTRY
from shelby.KushEstates.repo import VersionConflict
from shelby.KushEstates.rules import run_checks
from shelby.KushEstates.settings import SettingsStore
from shelby.KushEstates.tasks import TaskStore

MAX_ITERATIONS_REPLY = "Max iterations reached."
CALL_SCRIPT_TASK = "Make the call using the approved script"
# Kinds whose prompt carries the computed analysis (the offer must stay within its ceiling).
_ANALYSIS_KINDS = ("deal_analysis", "offer")


class StageHasNoAgent(Exception):
    pass


class AgentFailed(Exception):
    pass


class SpendCapReached(Exception):
    pass


class AlreadyDecided(Exception):
    pass


class StaleApproval(Exception):
    pass


class ChecksFailed(Exception):
    def __init__(self, checks: list[Check]):
        super().__init__("house-rule checks failed: " + ", ".join(c.rule for c in checks))
        self.checks = checks


# agent_factory(definition, model, usage_sink) -> an object with chat_with_usage(messages)
AgentFactory = Callable[[AgentDefinition, str | None, Callable], object]


def _shelby_agent(definition: AgentDefinition, model: str | None, usage_sink: Callable):
    from shelby.agent import ShelbyAgent  # imported here: it pulls in the whole tool stack

    return ShelbyAgent(
        system=definition.role_prompt,
        allowed_tools=frozenset(definition.allowed_tools),
        model=model,
        usage_sink=usage_sink,
    )


def _now() -> datetime:
    return datetime.now(timezone.utc)


class Orchestrator:
    def __init__(
        self,
        deals: DealStore,
        tasks: TaskStore,
        approvals: ApprovalStore,
        settings: SettingsStore,
        agents: AgentRegistry,
        ledger: Ledger,
        agent_factory: AgentFactory | None = None,
    ):
        self.deals, self.tasks, self.approvals = deals, tasks, approvals
        self.settings, self.agents, self.ledger = settings, agents, ledger
        self.agent_factory = agent_factory or _shelby_agent

    # --- running an agent ---

    def run_stage(self, deal_id: str, kind: str, instructions: str | None = None) -> Approval:
        deal = self.deals.get(deal_id)
        definition = next((a for a in self.agents.list() if deal.stage in a.stages), None)
        if definition is None:
            raise StageHasNoAgent(f"no agent works in the {deal.stage.value} stage")
        if kind not in KIND_RULES:
            raise ValueError(f"unknown kind {kind!r}")
        run_in, target = KIND_RULES[kind]
        if run_in is not deal.stage:
            raise ValueError(f"{kind} runs in {run_in.value}; the deal is at {deal.stage.value}")
        if guardrails.spend_cap.exceeded():
            raise SpendCapReached("the daily spend cap is reached; try again tomorrow")

        settings = self.settings.get()
        analysis = analyze(deal.numbers, settings) if kind in _ANALYSIS_KINDS else None
        prompt = _prompt(deal, kind, instructions, analysis)
        model = settings.agent_models.get(definition.name) or definition.model
        agent = self.agent_factory(definition, model, self._ledger_sink(definition.name, deal.id))
        try:
            reply, _usage = agent.chat_with_usage([{"role": "user", "content": prompt}])
        except Exception as exc:
            raise AgentFailed(f"the {definition.name} agent failed: {exc}") from exc
        if not reply.strip() or reply.strip() == MAX_ITERATIONS_REPLY:
            raise AgentFailed(f"the {definition.name} agent returned no usable reply")

        return self.approvals.create(
            deal_id=deal.id, agent=definition.name, kind=kind, from_stage=deal.stage,
            target_stage=target, draft=reply, checks=run_checks(kind, reply, deal, analysis),
        )

    def _ledger_sink(self, agent: str, deal_id: str) -> Callable:
        def record(usage) -> None:
            self.ledger.record(LedgerEntry(
                ts=_now(), workspace=self.deals.repo.workspace, agent=agent, deal_id=deal_id,
                model=usage.model, input_tokens=usage.input_tokens, output_tokens=usage.output_tokens,
                cache_read_tokens=usage.cache_read_tokens, cache_write_tokens=usage.cache_write_tokens,
                cost_usd=usage.cost_usd,
            ))
        return record

    # --- the owner's decision ---

    def decide(
        self,
        approval_id: str,
        decision: Literal["approve", "edit", "reject"],
        *,
        edited_body: str | None = None,
        override_reason: str | None = None,
        actor: str = "kushaan",
    ) -> Approval:
        approval = self.approvals.get(approval_id)
        if approval.status != "pending":
            raise AlreadyDecided(f"approval {approval_id} is already {approval.status}")
        if decision not in ("approve", "edit", "reject"):
            raise ValueError(f"unknown decision {decision!r}")
        stamp = {"decided_by": actor, "decided_at": _now()}
        if decision == "reject":
            return self._claim(approval, {"status": "rejected", **stamp})

        deal = self.deals.get(approval.deal_id)
        if approval.target_stage is not None and deal.stage is not approval.from_stage:
            raise StaleApproval(
                f"the deal moved to {deal.stage.value} after this {approval.kind} was drafted"
            )
        changes: dict = {"status": "approved", **stamp}
        checks = approval.checks
        if decision == "edit":
            if not (edited_body or "").strip():
                raise ValueError("an edit needs the edited body")
            checks = _recheck(approval, edited_body, deal)
            changes.update(status="edited", edited_body=edited_body, checks=checks)
        failed = [c for c in checks if not c.passed]
        reason = (override_reason or "").strip()
        if failed and not reason:
            raise ChecksFailed(failed)
        if reason:
            changes["override_reason"] = reason

        # Claim the approval first (compare-and-swap), so a concurrent decision on it cannot
        # also win; only the winner applies its effect on the deal.
        decided = self._claim(approval, changes)
        if approval.target_stage is None:
            self.tasks.create(CALL_SCRIPT_TASK, assignee="kushaan", source="orchestrator", deal_id=deal.id)
            return decided
        try:
            self.deals.move_stage(
                deal.id, approval.target_stage, reason=f"{decision} {approval.kind}",
                expected_version=deal.version, actor=actor, approval_id=approval.id,
            )
        except VersionConflict as exc:
            # The deal changed between our read and the move: undo the claim and say so.
            self.approvals.update(approval.model_copy(update={"version": decided.version}), decided.version)
            raise StaleApproval("the deal changed while this approval was being decided") from exc
        title, assignee = TASK_ON_ENTRY[approval.target_stage]
        self.tasks.create(title, assignee=assignee, source="orchestrator", deal_id=deal.id)
        return decided

    def _claim(self, approval: Approval, changes: dict) -> Approval:
        try:
            return self.approvals.update(approval.model_copy(update=changes), approval.version)
        except VersionConflict as exc:
            raise AlreadyDecided(f"approval {approval.id} was decided by someone else") from exc

    # --- the owner's manual move ---

    def move_stage(
        self, deal_id: str, stage: Stage, *, reason: str, expected_version: int, actor: str = "kushaan",
    ) -> Deal:
        return self.deals.move_stage(
            deal_id, stage, reason=reason, expected_version=expected_version, actor=actor,
        )


def _recheck(approval: Approval, body: str, deal: Deal) -> list[Check]:
    """House rules on the edited text. Price-limit checks depend on the numbers, not the text,
    so the ones computed when the draft was made are kept."""
    fresh = run_checks(approval.kind, body, deal, None)
    rules = {c.rule for c in fresh}
    return fresh + [c for c in approval.checks if c.rule not in rules]


def _prompt(deal: Deal, kind: str, instructions: str | None, analysis: Analysis | None) -> str:
    lines = [
        f"Kind: {kind}",
        f"Deal: {deal.address} ({deal.state})",
        f"Stage: {deal.stage.value}",
        f"Exit: {deal.exit_type.value}",
    ]
    if deal.seller_name:
        lines.append(f"Seller: {deal.seller_name}")
    if deal.motivation:
        lines.append(f"Motivation: {deal.motivation}")
    if deal.notes:
        lines += ["", "## Deal notes", deal.notes]
    if analysis is not None:
        lines += ["", "## Computed analysis", "These figures are final. Do not recompute or change them.",
                  "", render(analysis)]
    if instructions:
        lines += ["", "## Kushaan's instructions and notes", instructions]
    lines += ["", f"Produce the {kind} for this deal."]
    return "\n".join(lines)
