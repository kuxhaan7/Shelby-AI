"""KushEstates settings: the model and its Postgres-backed store."""

from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import Column, Engine, MetaData, String, Table, select
from sqlalchemy.dialects.postgresql import JSONB, insert


class EstatesSettings(BaseModel):
    flip_rate: float = 0.70
    rental_rate: float = 0.80
    repair_buffer: float = 0.10
    stress_pct: float = 0.04
    default_assignment_fee: float | None = None
    repair_ranges: dict[str, tuple[float, float]] = Field(
        default_factory=lambda: {"light": (10, 20), "medium": (25, 35), "heavy": (40, 60)}
    )
    agent_models: dict[str, str] = Field(default_factory=dict)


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
        except ValidationError:
            return EstatesSettings()

    def put(self, settings: EstatesSettings) -> EstatesSettings:
        data = settings.model_dump(mode="json")
        stmt = insert(settings_table).values(workspace=self.workspace, data=data)
        stmt = stmt.on_conflict_do_update(index_elements=["workspace"], set_={"data": data})
        with self.engine.begin() as conn:
            conn.execute(stmt)
        return self.get()
