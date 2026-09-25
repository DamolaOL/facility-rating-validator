"""Guard SQLite's numeric conversion so persistence cannot silently change ratings."""
from decimal import Decimal
from typing import Any

from sqlalchemy import Numeric, Text
from sqlalchemy.engine import Dialect
from sqlalchemy.types import TypeDecorator

from facility_rating_app.models.rating import RatingValidationError, finite_decimal


def storage_decimal(value: object, precision: int, scale: int) -> Decimal:
    result = finite_decimal(value, "Stored numeric value")
    if abs(result) >= Decimal(10) ** (precision - scale):
        raise RatingValidationError("Numeric value exceeds the supported storage range.")
    # SQLite Numeric binds through float and SQLAlchemy reads at the declared scale.
    # Reject a lossy conversion instead of changing a temperature key or a limiter.
    if Decimal(format(float(result), f".{scale}f")) != result:
        raise RatingValidationError(
            f"Numeric value cannot be stored without rounding (maximum {scale} decimal places)."
        )
    return result


class ValidatedNumeric(TypeDecorator[Decimal]):
    impl = Numeric
    cache_ok = True

    def __init__(self, precision: int, scale: int) -> None:
        super().__init__(precision=precision, scale=scale)
        self.precision = precision
        self.scale = scale

    def process_bind_param(self, value: Any, dialect: Dialect) -> Decimal | None:
        return None if value is None else storage_decimal(value, self.precision, self.scale)


class DecimalText(TypeDecorator[Decimal]):
    """Exact decimal storage for immutable results, independent of SQLite float affinity."""
    impl = Text
    cache_ok = True

    def process_bind_param(self, value: Any, dialect: Dialect) -> str | None:
        if value is None:
            return None
        number = finite_decimal(value, "Calculation value")
        if number == 0:
            return "0"
        text = format(number, "f")
        return text.rstrip("0").rstrip(".") if "." in text else text

    def process_result_value(self, value: str | None, dialect: Dialect) -> Decimal | None:
        return None if value is None else finite_decimal(value, "Saved calculation value")
