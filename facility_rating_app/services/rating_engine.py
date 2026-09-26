"""Pure Python minimum-rating calculation; no Qt, ORM, or engineering formulas."""
from collections.abc import Iterable
from decimal import Decimal

from facility_rating_app.config.constants import DEFAULT_CONDITIONS, DEFAULT_TEMPERATURES
from facility_rating_app.models.rating import (
    CalculationStatus, EquipmentMatrix, RatingResult, RatingValidationError, finite_decimal, required_text,
)


class RatingEngine:
    def __init__(
        self,
        temperatures: Iterable[Decimal | int | float] = DEFAULT_TEMPERATURES,
        conditions: Iterable[str] = DEFAULT_CONDITIONS,
        rating_unit: str = "A",
    ) -> None:
        if isinstance(temperatures, (str, bytes)) or isinstance(conditions, (str, bytes)):
            raise RatingValidationError("Temperatures and conditions must be collections, not a single string.")
        self.temperatures = tuple(finite_decimal(t, "Temperature") for t in temperatures)
        self.conditions = tuple(required_text(c, "Condition") for c in conditions)
        if rating_unit not in {"A", "MVA"}:
            raise RatingValidationError("Unsupported rating units.")
        self.rating_unit = rating_unit
        if not self.temperatures or len(set(self.temperatures)) != len(self.temperatures):
            raise RatingValidationError("Temperatures must be nonempty and unique.")
        if (not self.conditions or any(not isinstance(c, str) or not c.strip() for c in self.conditions)
                or len(set(self.conditions)) != len(self.conditions)):
            raise RatingValidationError("Conditions must be nonempty, named, and unique.")

    def calculate(self, equipment_list: Iterable[EquipmentMatrix]) -> tuple[RatingResult, ...]:
        """Return every requested point; missing input never produces a partial minimum.

        Empty facilities and invalid/duplicate data raise RatingValidationError.
        An absent row or explicit None means missing data. Zero is a valid rating.
        """
        equipment = tuple(equipment_list)
        if not equipment:
            raise RatingValidationError("A facility must contain at least one equipment item.")
        for item in equipment:
            ref = item.equipment
            if isinstance(ref.id, bool) or not isinstance(ref.id, int) or ref.id < 0:
                raise RatingValidationError("Equipment ID must be a nonnegative integer.")
            required_text(ref.name, "Equipment name")
            if ref.code is not None:
                required_text(ref.code, "Equipment code")
            if ref.category is not None:
                required_text(ref.category, "Equipment category")
        ids = [item.equipment.id for item in equipment]
        if len(set(ids)) != len(ids):
            raise RatingValidationError("Duplicate equipment assignment.")
        if any(item.rating_unit != self.rating_unit for item in equipment):
            raise RatingValidationError("Rating units must match the engine; convert other units explicitly.")
        matrices: list[dict[tuple[Decimal, str], Decimal | None]] = []
        for item in equipment:
            matrix: dict[tuple[Decimal, str], Decimal | None] = {}
            for row in item.ratings:
                temperature = finite_decimal(row.temperature_f, "Temperature")
                required_text(row.condition, "Rating condition")
                key = (temperature, row.condition)
                if key in matrix:
                    raise RatingValidationError(f"Duplicate rating for {item.equipment.name}: {key}.")
                matrix[key] = (None if row.rating_value is None else
                               finite_decimal(row.rating_value, "Rating", nonnegative=True))
            matrices.append(matrix)
        results = []
        for temperature in self.temperatures:
            for condition in self.conditions:
                values = [matrix.get((temperature, condition)) for matrix in matrices]
                missing = tuple(item.equipment for item, value in zip(equipment, values) if value is None)
                if missing:
                    names = ", ".join(ref.label for ref in missing)
                    warning = (f"Facility rating cannot be confidently calculated at {temperature}°F / "
                               f"{condition} because ratings are missing for: {names}.")
                    results.append(RatingResult(temperature, condition, None, (), missing,
                                                CalculationStatus.INCOMPLETE, (warning,), self.rating_unit))
                else:
                    minimum = min(value for value in values if value is not None)
                    limiters = tuple(item.equipment for item, value in zip(equipment, values) if value == minimum)
                    results.append(RatingResult(temperature, condition, minimum, limiters, (),
                                                CalculationStatus.COMPLETE, (), self.rating_unit))
        return tuple(results)
