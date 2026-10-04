"""Detached, Qt-free records shared by services and presentation clients."""
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from facility_rating_app.models.rating import RatingValue


@dataclass(frozen=True)
class EquipmentData:
    name: str
    equipment_type: str
    code: str | None = None
    voltage: Decimal | None = None
    capacity: Decimal | None = None
    manufacturer: str | None = None
    model: str | None = None
    description: str | None = None
    installation_date: date | None = None
    ratings: tuple[RatingValue, ...] = ()
    id: int | None = None
    # Legacy programmatic callers use amps; user entry/import boundaries default to MVA.
    rating_unit: str = "A"
    max_ratio: str | None = None
    tap_ratio: str | None = None
    rating_factor: Decimal | None = None
    conductor_type: str | None = None
    relay_mva: Decimal | None = None
    matrix_profile: str = "legacy"
    category: str | None = None
    location: str | None = None
    position: str | None = None
    cascade_id: str | None = None
    source_metadata: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class FacilityData:
    name: str
    substation: str = ''
    voltage: Decimal | None = None
    code: str | None = None
    description: str | None = None
    equipment_ids: tuple[int, ...] = ()
    id: int | None = None


def record_id(value: object) -> int:
    """Validate persisted identities before SQLite can coerce bool/string/float values."""
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValueError("Record ID must be a positive integer.")
    return value
