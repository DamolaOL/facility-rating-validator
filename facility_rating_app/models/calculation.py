"""Immutable, Qt-free inputs, history summaries, and saved calculation runs."""
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from facility_rating_app.models.catalog import EquipmentData, FacilityData
from facility_rating_app.models.rating import CalculationStatus, RatingResult


@dataclass(frozen=True)
class CalculationInput:
    facility: FacilityData
    equipment: tuple[EquipmentData, ...]


@dataclass(frozen=True)
class CalculationSummary:
    id: int
    calculated_at: datetime
    status: CalculationStatus
    equipment_count: int
    notes: str


@dataclass(frozen=True)
class CalculationRun:
    id: int
    calculated_at: datetime
    status: CalculationStatus
    notes: str
    inputs: CalculationInput
    temperatures: tuple[Decimal, ...]
    conditions: tuple[str, ...]
    results: tuple[RatingResult, ...]
