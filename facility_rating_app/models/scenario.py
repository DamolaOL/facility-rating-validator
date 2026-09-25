"""Detached scenario snapshots; previewing never changes persisted assignments."""
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from facility_rating_app.models.calculation import CalculationInput
from facility_rating_app.models.catalog import EquipmentData
from facility_rating_app.models.rating import RatingResult


@dataclass(frozen=True)
class ScenarioPoint:
    current: RatingResult
    proposed: RatingResult
    difference: Decimal | None
    percentage: Decimal | None


@dataclass(frozen=True)
class Scenario:
    inputs: CalculationInput
    old_id: int
    replacement: EquipmentData
    temperatures: tuple[Decimal, ...]
    conditions: tuple[str, ...]
    points: tuple[ScenarioPoint, ...]
    insights: tuple[str, ...]


@dataclass(frozen=True)
class SavedScenario:
    id: int
    created_at: datetime
    status: str
    scenario: Scenario
    before_calculation_id: int | None = None
    after_calculation_id: int | None = None
