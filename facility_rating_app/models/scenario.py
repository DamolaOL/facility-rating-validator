"""Detached scenario snapshots; previewing never changes persisted assignments."""
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from facility_rating_app.models.calculation import CalculationInput
from facility_rating_app.models.catalog import EquipmentData, record_id
from facility_rating_app.models.rating import RatingResult


@dataclass(frozen=True)
class ScenarioPoint:
    current: RatingResult
    proposed: RatingResult
    difference: Decimal | None
    percentage: Decimal | None


@dataclass(frozen=True)
class ScenarioChange:
    old_id: int
    replacement: EquipmentData | None = None

    @property
    def label(self) -> str:
        return (f"Replace #{self.old_id} with #{self.replacement.id}" if self.replacement is not None
                else f"Remove #{self.old_id}")


def changed_equipment(items: tuple[EquipmentData, ...], changes: tuple[ScenarioChange, ...]) -> tuple[EquipmentData, ...]:
    if not changes:
        raise ValueError("Add at least one replacement or removal.")
    assigned = {item.id for item in items}
    affected, replacements = set(), set()
    for change in changes:
        old = record_id(change.old_id)
        if old not in assigned:
            raise ValueError("The equipment to change is not assigned to this facility.")
        if old in affected:
            raise ValueError("An equipment item can be changed only once per scenario.")
        affected.add(old)
        if change.replacement is not None:
            new = record_id(change.replacement.id)
            if new in assigned or new in replacements:
                raise ValueError("Each replacement must be distinct and not already assigned to this facility.")
            replacements.add(new)
    changes_by_id = {change.old_id: change.replacement for change in changes}
    proposed = tuple(changes_by_id.get(item.id, item) for item in items)
    proposed = tuple(item for item in proposed if item is not None)
    if not proposed:
        raise ValueError("A scenario must leave at least one equipment item in the facility.")
    return proposed


@dataclass(frozen=True)
class Scenario:
    inputs: CalculationInput
    changes: tuple[ScenarioChange, ...]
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
