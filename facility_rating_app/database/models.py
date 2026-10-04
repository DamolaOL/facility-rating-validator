"""Normalized SQLAlchemy persistence models. Timestamps are UTC (naive in SQLite)."""
from datetime import date, datetime, timezone
from decimal import Decimal

from sqlalchemy import CheckConstraint, Date, DateTime, ForeignKey, JSON, String, Text, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship, validates

from facility_rating_app.models.rating import finite_decimal, required_text
from facility_rating_app.database.types import ValidatedNumeric, storage_decimal, DecimalText


def utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Base(DeclarativeBase):
    pass


class Timestamps:
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, onupdate=utc_now)


class Equipment(Timestamps, Base):
    __tablename__ = "equipment"
    __table_args__ = (
        CheckConstraint("length(trim(equipment_name)) > 0"),
        CheckConstraint("length(trim(equipment_type)) > 0"),
        CheckConstraint("equipment_code IS NULL OR length(trim(equipment_code)) > 0"),
        CheckConstraint("voltage_level IS NULL OR voltage_level >= 0"),
        CheckConstraint("current_capacity IS NULL OR current_capacity >= 0"),
        CheckConstraint("rating_unit = 'A'"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    equipment_name: Mapped[str] = mapped_column(String(200), index=True)
    equipment_code: Mapped[str | None] = mapped_column(String(100), unique=True)
    equipment_type: Mapped[str] = mapped_column(String(100), index=True)
    voltage_level: Mapped[Decimal | None] = mapped_column(ValidatedNumeric(14, 4), index=True)
    current_capacity: Mapped[Decimal | None] = mapped_column(ValidatedNumeric(14, 4))
    legacy_rating_unit: Mapped[str] = mapped_column("rating_unit", String(20), default="A")
    manufacturer: Mapped[str | None] = mapped_column(String(200))
    model: Mapped[str | None] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(Text)
    installation_date: Mapped[date | None] = mapped_column(Date)
    ratings: Mapped[list["EquipmentRating"]] = relationship(back_populates="equipment", cascade="all, delete-orphan")
    facility_links: Mapped[list["FacilityEquipment"]] = relationship(back_populates="equipment", passive_deletes="all")
    profile: Mapped["EquipmentProfile | None"] = relationship(
        cascade="all, delete-orphan", uselist=False, single_parent=True, lazy="selectin")

    @validates("equipment_name", "equipment_type", "equipment_code")
    def validate_text(self, key: str, value: object) -> str | None:
        if key == "equipment_code" and value is None:
            return None
        return required_text(value, key)

    @property
    def rating_unit(self) -> str:
        return self.profile.values.get("rating_unit", "A") if self.profile else (self.legacy_rating_unit or "A")

    @rating_unit.setter
    def rating_unit(self, value: str) -> None:
        if value not in ("A", "MVA"):
            raise ValueError("Rating unit must be A or MVA.")
        if self.profile is None:
            self.profile = EquipmentProfile(values={"rating_unit": value})
        else:
            self.profile.values = {**self.profile.values, "rating_unit": value}

    @validates("voltage_level", "current_capacity")
    def validate_numeric(self, key: str, value: object) -> Decimal | None:
        return None if value is None else storage_decimal(finite_decimal(value, key, nonnegative=True), 14, 4)


class EquipmentProfile(Base):
    """Additive extension: old databases and their amp-only records stay intact.

    This profile owns the effective matrix unit when present. The original
    equipment.rating_unit column remains the legacy storage compatibility field.
    """
    __tablename__ = "equipment_profile"
    equipment_id: Mapped[int] = mapped_column(ForeignKey("equipment.id", ondelete="CASCADE"), primary_key=True)
    values: Mapped[dict] = mapped_column(JSON)


class EquipmentRating(Base):
    __tablename__ = "equipment_rating"
    __table_args__ = (
        UniqueConstraint("equipment_id", "temperature_f", "condition"),
        CheckConstraint("rating_value >= 0"),
        CheckConstraint("length(trim(condition)) > 0"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    equipment_id: Mapped[int] = mapped_column(ForeignKey("equipment.id", ondelete="CASCADE"), index=True)
    temperature_f: Mapped[Decimal] = mapped_column(ValidatedNumeric(10, 4))
    condition: Mapped[str] = mapped_column(String(50))
    rating_value: Mapped[Decimal] = mapped_column(ValidatedNumeric(18, 6))
    equipment: Mapped[Equipment] = relationship(back_populates="ratings")

    @validates("temperature_f", "rating_value")
    def validate_numeric(self, key: str, value: object) -> Decimal:
        number = finite_decimal(value, key, nonnegative=key == "rating_value")
        return storage_decimal(number, 18, 6) if key == "rating_value" else storage_decimal(number, 10, 4)

    @validates("condition")
    def validate_condition(self, key: str, value: object) -> str:
        return required_text(value, key)


class Facility(Timestamps, Base):
    __tablename__ = "facility"
    __table_args__ = (
        CheckConstraint("length(trim(facility_name)) > 0"),
        CheckConstraint("voltage_level IS NULL OR voltage_level >= 0"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    facility_name: Mapped[str] = mapped_column(String(200), index=True)
    facility_code: Mapped[str | None] = mapped_column(String(100), unique=True)
    substation_name: Mapped[str] = mapped_column(String(200), index=True, default='')
    voltage_level: Mapped[Decimal | None] = mapped_column(ValidatedNumeric(14, 4))
    description: Mapped[str | None] = mapped_column(Text)
    equipment_links: Mapped[list["FacilityEquipment"]] = relationship(back_populates="facility", cascade="all, delete-orphan")

    @validates("facility_name", "substation_name", "facility_code")
    def validate_text(self, key: str, value: object) -> str | None:
        if key == 'substation_name' and (value is None or isinstance(value, str) and not value.strip()):
            return ''
        if key == "facility_code" and value is None:
            return None
        return required_text(value, key)

    @validates("voltage_level")
    def validate_voltage(self, key: str, value: object) -> Decimal | None:
        return None if value is None else storage_decimal(finite_decimal(value, key, nonnegative=True), 14, 4)


class FacilityEquipment(Base):
    __tablename__ = "facility_equipment"
    __table_args__ = (UniqueConstraint("facility_id", "equipment_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    facility_id: Mapped[int] = mapped_column(ForeignKey("facility.id", ondelete="CASCADE"), index=True)
    equipment_id: Mapped[int] = mapped_column(ForeignKey("equipment.id", ondelete="RESTRICT"), index=True)
    added_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)
    facility: Mapped[Facility] = relationship(back_populates="equipment_links")
    equipment: Mapped[Equipment] = relationship(back_populates="facility_links")


class FacilityCalculation(Base):
    """Saved run; snapshots remain valid even if live records are edited or deleted."""
    __tablename__ = "facility_calculation"
    __table_args__ = (CheckConstraint("status IN ('COMPLETE', 'INCOMPLETE')"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    facility_id: Mapped[int | None] = mapped_column(ForeignKey("facility.id", ondelete="SET NULL"), index=True)
    calculated_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, index=True)
    notes: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(20))
    input_snapshot: Mapped[dict] = mapped_column(JSON)
    temperatures: Mapped[list] = mapped_column(JSON)
    conditions: Mapped[list] = mapped_column(JSON)
    results: Mapped[list["FacilityCalculationResult"]] = relationship(
        back_populates="calculation", cascade="all, delete-orphan", order_by="FacilityCalculationResult.id")


class FacilityCalculationResult(Base):
    __tablename__ = "facility_calculation_result"
    __table_args__ = (
        UniqueConstraint("calculation_id", "temperature_f", "condition"),
        CheckConstraint("(status = 'COMPLETE' AND facility_rating IS NOT NULL) OR "
                        "(status = 'INCOMPLETE' AND facility_rating IS NULL)"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    calculation_id: Mapped[int] = mapped_column(ForeignKey("facility_calculation.id", ondelete="CASCADE"), index=True)
    temperature_f: Mapped[Decimal] = mapped_column(DecimalText())
    condition: Mapped[str] = mapped_column(String(50))
    facility_rating: Mapped[Decimal | None] = mapped_column(DecimalText())
    status: Mapped[str] = mapped_column(String(20))
    # Snapshot every co-limiter and missing reference; no mutable equipment joins.
    limiting_equipment: Mapped[list] = mapped_column(JSON)
    missing_equipment: Mapped[list] = mapped_column(JSON)
    warnings: Mapped[list] = mapped_column(JSON)
    rating_unit: Mapped[str] = mapped_column(String(20), default="A")
    calculation: Mapped[FacilityCalculation] = relationship(back_populates="results")


class ReplacementScenario(Base):
    """Independent scenario snapshot with optional links to applied calculation runs."""
    __tablename__ = "replacement_scenario"
    __table_args__ = (CheckConstraint("status IN ('SAVED', 'APPLIED')"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    facility_id: Mapped[int | None] = mapped_column(ForeignKey("facility.id", ondelete="SET NULL"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, index=True)
    status: Mapped[str] = mapped_column(String(20))
    snapshot: Mapped[dict] = mapped_column(JSON)
    before_calculation_id: Mapped[int | None] = mapped_column(ForeignKey("facility_calculation.id", ondelete="SET NULL"))
    after_calculation_id: Mapped[int | None] = mapped_column(ForeignKey("facility_calculation.id", ondelete="SET NULL"))
