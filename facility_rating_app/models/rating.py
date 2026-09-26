from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from enum import StrEnum


class RatingValidationError(ValueError):
    """Invalid equipment data or calculation dimensions."""


def finite_decimal(value: object, label: str, *, nonnegative: bool = False) -> Decimal:
    if isinstance(value, bool):
        raise RatingValidationError(f"{label} must be numeric.")
    try:
        result = Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise RatingValidationError(f"{label} must be numeric.") from None
    if not result.is_finite() or (nonnegative and result < 0):
        raise RatingValidationError(f"{label} must be finite" + (" and nonnegative." if nonnegative else "."))
    return result


def required_text(value: object, label: str) -> str:
    """Reject blank or whitespace-padded identifiers instead of silently normalizing them."""
    if not isinstance(value, str) or not value.strip() or value != value.strip():
        raise RatingValidationError(f"{label} must be nonblank text without surrounding whitespace.")
    return value


@dataclass(frozen=True)
class EquipmentReference:
    id: int
    name: str
    code: str | None = None
    category: str | None = None

    @property
    def label(self) -> str:
        identity = self.code or self.name
        return f"{identity} ({self.category})" if self.category and self.category != identity else identity


@dataclass(frozen=True)
class RatingValue:
    temperature_f: Decimal
    condition: str
    rating_value: Decimal | None


@dataclass(frozen=True)
class EquipmentMatrix:
    equipment: EquipmentReference
    ratings: tuple[RatingValue, ...]
    rating_unit: str = "A"


class CalculationStatus(StrEnum):
    COMPLETE = "COMPLETE"
    INCOMPLETE = "INCOMPLETE"


@dataclass(frozen=True)
class RatingResult:
    temperature_f: Decimal
    condition: str
    facility_rating: Decimal | None
    limiting_equipment: tuple[EquipmentReference, ...]
    missing_equipment: tuple[EquipmentReference, ...]
    status: CalculationStatus
    warnings: tuple[str, ...] = ()
    rating_unit: str = "A"
