"""KushEstates settings: the model and its Postgres-backed store."""

import logging
import math
from typing import Annotated

from pydantic import BaseModel, Field, ValidationError, field_validator
from sqlalchemy import Column, Engine, MetaData, String, Table, select
from sqlalchemy.dialects.postgresql import JSONB, insert


Rate = Annotated[float, Field(gt=0, le=1, allow_inf_nan=False)]
Fraction = Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]
Name = Annotated[str, Field(min_length=1, max_length=100)]
_LEVELS = {"light", "medium", "heavy"}

log = logging.getLogger(__name__)


class EstatesSettings(BaseModel):
    flip_rate: Rate = 0.70
    rental_rate: Rate = 0.80
    repair_buffer: Fraction = 0.10
    stress_pct: Fraction = 0.04
    default_assignment_fee: Annotated[float, Field(ge=0, allow_inf_nan=False)] | None = None
    repair_ranges: dict[str, tuple[float, float]] = Field(
        default_factory=lambda: {"light": (10, 20), "medium": (25, 35), "heavy": (40, 60)}
    )
    agent_models: dict[Name, Name] = Field(default_factory=dict)

    @field_validator("repair_ranges")
    @classmethod
    def _valid_ranges(cls, v):
        if set(v) != _LEVELS:
            raise ValueError("repair_ranges needs exactly light, medium and heavy")
        for level, (lo, hi) in v.items():
            if not (math.isfinite(lo) and math.isfinite(hi) and 0 <= lo <= hi):
                raise ValueError(f"repair_ranges[{level}] must be finite with 0 <= low <= high")
        return v


settings_table = Table(
    "estates_settings",
    MetaData(),
    Column("workspace", String, primary_key=True),
    Column("data", JSONB, nullable=False),
)


class SettingsStore:
    """One settings row per workspace. Missing or invalid stored data yields the defaults."""

    def __init__(self, engine: Engine, workspace: str = "kushestates"):
        self.engine = engine
        self.workspace = workspace

    def get(self) -> EstatesSettings:
        stmt = select(settings_table.c.data).where(settings_table.c.workspace == self.workspace)
        with self.engine.connect() as conn:
            data = conn.execute(stmt).scalar_one_or_none()
        if data is None:
            return EstatesSettings()
        try:
            return EstatesSettings.model_validate(data)
        except ValidationError as exc:
            log.warning("stored settings for %s are invalid; using the defaults: %s",
                        self.workspace, exc.errors(include_url=False, include_input=False))
            return EstatesSettings()

    def put(self, settings: EstatesSettings) -> EstatesSettings:
        data = settings.model_dump(mode="json")
        stmt = insert(settings_table).values(workspace=self.workspace, data=data)
        stmt = stmt.on_conflict_do_update(index_elements=["workspace"], set_={"data": data})
        with self.engine.begin() as conn:
            conn.execute(stmt)
        return self.get()
