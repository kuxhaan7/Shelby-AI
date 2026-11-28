"""KushEstates settings model (the store comes later)."""

from pydantic import BaseModel, Field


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
