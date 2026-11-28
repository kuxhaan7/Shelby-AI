"""The Handbook pipeline: stage order, what each agent output may do, and entry tasks."""

from shelby.KushEstates.models import Stage

STAGES: list[Stage] = [s for s in Stage if s is not Stage.DEAD]


def next_stage(stage: Stage) -> Stage | None:
    if stage not in STAGES:
        return None
    i = STAGES.index(stage)
    return STAGES[i + 1] if i + 1 < len(STAGES) else None


# agent output kind -> (stage it runs in, stage an approval moves the deal to, or None)
KIND_RULES: dict[str, tuple[Stage, Stage | None]] = {
    "call_script": (Stage.LEAD, None),
    "call_summary": (Stage.LEAD, Stage.ANALYSIS),
    "deal_analysis": (Stage.ANALYSIS, Stage.OFFER),
    "offer": (Stage.OFFER, Stage.CONTRACT),
}

# stage -> (task title, assignee) created when a deal enters the stage
TASK_ON_ENTRY: dict[Stage, tuple[str, str]] = {
    Stage.LEAD: ("Call the seller and log the call summary", "kushaan"),
    Stage.ANALYSIS: ("Paste comps and repairs, then run the deal analysis", "kushaan"),
    Stage.OFFER: ("Review the offer draft and send it to the seller", "kushaan"),
    Stage.CONTRACT: ("Get the purchase contract signed", "kushaan"),
    Stage.OPEN_TITLE: ("Open title with the title company", "kushaan"),
    Stage.MARKETING: ("Market the deal to the buyers list", "kushaan"),
    Stage.SHOWINGS: ("Schedule and run buyer showings", "kushaan"),
    Stage.ASSIGNMENT: ("Sign the assignment with the chosen buyer", "kushaan"),
    Stage.TITLE_CLEARANCE: ("Follow up with title until it is clear to close", "kushaan"),
    Stage.CLOSING: ("Attend closing and confirm the fee is paid", "kushaan"),
    Stage.POST_CLOSE: ("Record the final numbers and ask for a review", "kushaan"),
    Stage.DEAD: ("Note why the deal died and what to learn from it", "kushaan"),
}
