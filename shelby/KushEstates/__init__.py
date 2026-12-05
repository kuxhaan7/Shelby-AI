"""KushEstates: the real-estate wholesaling workspace. Nothing here connects at import."""

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:  # the stores import SQLAlchemy tables; keep the package import light
    from sqlalchemy import Engine

    from shelby.KushEstates.agents import AgentRegistry
    from shelby.KushEstates.approvals import ApprovalStore
    from shelby.KushEstates.deals import DealStore
    from shelby.KushEstates.ledger import Ledger
    from shelby.KushEstates.orchestrator import Orchestrator
    from shelby.KushEstates.sellers import SellerStore
    from shelby.KushEstates.settings import SettingsStore
    from shelby.KushEstates.tasks import TaskStore


@dataclass(frozen=True)
class Estates:
    """Every KushEstates store and the orchestrator, built over one engine."""

    deals: "DealStore"
    tasks: "TaskStore"
    approvals: "ApprovalStore"
    settings: "SettingsStore"
    agents: "AgentRegistry"
    ledger: "Ledger"
    orchestrator: "Orchestrator"
    sellers: "SellerStore"

    @classmethod
    def open(cls, engine: "Engine") -> "Estates":
        """Build the container and make sure the default agents exist (an edited one is kept)."""
        from shelby.KushEstates.agents import AgentRegistry
        from shelby.KushEstates.approvals import ApprovalStore
        from shelby.KushEstates.deals import DealStore
        from shelby.KushEstates.ledger import Ledger
        from shelby.KushEstates.orchestrator import Orchestrator
        from shelby.KushEstates.sellers import SellerStore
        from shelby.KushEstates.settings import SettingsStore
        from shelby.KushEstates.tasks import TaskStore

        deals, tasks, approvals = DealStore(engine), TaskStore(engine), ApprovalStore(engine)
        settings, agents, ledger = SettingsStore(engine), AgentRegistry(engine), Ledger(engine)
        agents.ensure_defaults()
        orchestrator = Orchestrator(deals, tasks, approvals, settings, agents, ledger)
        return cls(deals, tasks, approvals, settings, agents, ledger, orchestrator, SellerStore(engine))
