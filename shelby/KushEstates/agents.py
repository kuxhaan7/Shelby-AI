"""Agent definitions: each agent's role prompt, model, tools and the deal stages it works in.

Phase 1 agents have no outbound tools: a definition may only list tools from SAFE_TOOLS.
Definitions live in the `agents` table, one row per name per workspace.
"""

import logging
import uuid
from pathlib import Path

from pydantic import BaseModel, Field, ValidationError, field_validator
from sqlalchemy import (
    Column, DateTime, Engine, Integer, MetaData, String, Table, UniqueConstraint, select,
)
from sqlalchemy.dialects.postgresql import JSONB, insert
from sqlalchemy.sql import func

from shelby.KushEstates.models import Stage
from shelby.KushEstates.repo import NotFound

log = logging.getLogger(__name__)

SAFE_TOOLS = frozenset({"search_documents", "calculate", "get_current_time", "web_search"})

_PROMPTS = Path(__file__).resolve().parent / "prompts"


class AgentDefinition(BaseModel):
    name: str = Field(min_length=1)
    role_prompt: str = Field(min_length=1)
    model: str | None = None
    allowed_tools: list[str]
    stages: list[Stage]

    @field_validator("allowed_tools")
    @classmethod
    def _only_safe_tools(cls, tools: list[str]) -> list[str]:
        unsafe = sorted(set(tools) - SAFE_TOOLS)
        if unsafe:
            raise ValueError(f"tools not allowed for an agent: {', '.join(unsafe)}")
        return tools


def _prompt(name: str) -> str:
    return (_PROMPTS / f"{name}.md").read_text(encoding="utf-8")


DEFAULT_AGENTS: dict[str, AgentDefinition] = {
    "acquisitions": AgentDefinition(
        name="acquisitions",
        role_prompt=_prompt("acquisitions"),
        allowed_tools=sorted(SAFE_TOOLS),
        stages=[Stage.LEAD, Stage.ANALYSIS, Stage.OFFER],
    ),
}

agents_table = Table(
    "agents",
    MetaData(),
    Column("id", String(32), primary_key=True),
    Column("workspace", String, nullable=False),
    Column("version", Integer, nullable=False),
    Column("data", JSONB, nullable=False),
    Column("created_at", DateTime(timezone=True), server_default=func.now(), nullable=False),
    Column("updated_at", DateTime(timezone=True), server_default=func.now(), nullable=False),
    Column("name", String, nullable=False),
    UniqueConstraint("workspace", "name", name="uq_agents_workspace_name"),
)
_t = agents_table.c


class AgentRegistry:
    def __init__(self, engine: Engine, workspace: str = "kushestates"):
        self.engine = engine
        self.workspace = workspace

    def _insert(self, definition: AgentDefinition):
        return insert(agents_table).values(
            id=uuid.uuid4().hex, workspace=self.workspace, version=1, name=definition.name,
            data=definition.model_dump(mode="json"),
        )

    def ensure_defaults(self) -> None:
        """Insert any default agent that has no row yet. An existing row is never overwritten."""
        with self.engine.begin() as conn:
            for definition in DEFAULT_AGENTS.values():
                conn.execute(self._insert(definition).on_conflict_do_nothing(
                    index_elements=["workspace", "name"]
                ))

    def get(self, name: str) -> AgentDefinition:
        stmt = select(_t.data).where(_t.workspace == self.workspace, _t.name == name)
        with self.engine.connect() as conn:
            data = conn.execute(stmt).scalar_one_or_none()
        if data is None:
            raise NotFound(name)
        return AgentDefinition.model_validate(data)

    def put(self, definition: AgentDefinition) -> AgentDefinition:
        """Create or replace the agent by name. Validated again here, so a definition built
        without validation (model_construct) cannot slip a forbidden tool in."""
        checked = AgentDefinition.model_validate(dict(definition))
        stmt = self._insert(checked)
        stmt = stmt.on_conflict_do_update(
            index_elements=["workspace", "name"],
            set_={"data": stmt.excluded.data, "version": agents_table.c.version + 1, "updated_at": func.now()},
        )
        with self.engine.begin() as conn:
            conn.execute(stmt)
        return self.get(checked.name)

    def list(self) -> list[AgentDefinition]:
        """Every valid agent, by name. A stored row that no longer validates is skipped."""
        stmt = select(_t.name, _t.data).where(_t.workspace == self.workspace).order_by(_t.name)
        with self.engine.connect() as conn:
            rows = conn.execute(stmt).all()
        out: list[AgentDefinition] = []
        for name, data in rows:
            try:
                out.append(AgentDefinition.model_validate(data))
            except ValidationError:
                log.warning("skipping agent %r: stored definition no longer validates", name)
        return out
