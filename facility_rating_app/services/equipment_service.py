from decimal import Decimal
from sqlalchemy.orm import Session, sessionmaker
from facility_rating_app.database.models import Equipment, EquipmentRating, EquipmentProfile, utc_now
from facility_rating_app.models.rating_profiles import PROFILE_FIELDS, validate_profile, normalize_profile, equipment_kind, ratio
from facility_rating_app.database.repositories.equipment_repository import EquipmentRepository
from facility_rating_app.database.types import storage_decimal
from facility_rating_app.models.catalog import EquipmentData
from facility_rating_app.models.rating import RatingValue, finite_decimal, required_text
from facility_rating_app.services.common import transaction, ServiceError


def equipment_data(item: Equipment) -> EquipmentData:
    if item.profile and (not isinstance(item.profile.values, dict) or set(item.profile.values) - (set(PROFILE_FIELDS) | {'relay_ld_mva'})):
        raise ServiceError(f"Equipment #{item.id} has an invalid specification profile.")
    profile = dict(item.profile.values) if item.profile else {}
    # Retire the optional LD generation setting without changing stored ratings.
    profile.pop('relay_ld_mva', None)
    profile.setdefault("rating_unit", "A")  # Existing amp-only records retain their meaning.
    from facility_rating_app.models.source_metadata import metadata_pairs
    if 'source_metadata' in profile:
        profile['source_metadata'] = metadata_pairs(profile['source_metadata'])
    for field in ("rating_factor", "relay_mva"):
        if profile.get(field) is not None:
            profile[field] = finite_decimal(profile[field], field, nonnegative=True)
    data = EquipmentData(item.equipment_name, item.equipment_type, item.equipment_code,
        item.voltage_level, item.current_capacity, item.manufacturer, item.model, item.description,
        item.installation_date, tuple(RatingValue(r.temperature_f, r.condition, r.rating_value)
                                     for r in item.ratings), item.id, **profile)
    validate_profile(data)
    return data


class EquipmentService:
    def __init__(self, factory: sessionmaker[Session]) -> None:
        self.factory = factory

    def list_equipment(self, search: str = "", equipment_type: str | None = None,
                       voltage: Decimal | None = None) -> list[EquipmentData]:
        with transaction(self.factory) as session:
            return [equipment_data(item) for item in EquipmentRepository(session).list_equipment(search, equipment_type, voltage)]

    def get(self, identifier: int) -> EquipmentData:
        with transaction(self.factory) as session:
            return equipment_data(EquipmentRepository(session).get(identifier))

    def find_matches(self, specifications: EquipmentData) -> list[EquipmentData]:
        validate_profile(specifications, require_specs=True)
        specifications = normalize_profile(specifications)
        kind = equipment_kind(specifications.equipment_type)
        fields = ["voltage", "capacity", "max_ratio", "tap_ratio", "rating_factor", "conductor_type", "relay_mva"]
        def matches(item):
            if equipment_kind(item.equipment_type) != kind:
                return False
            for field in fields:
                requested, actual = getattr(specifications, field), getattr(item, field)
                if requested is None or requested == "":
                    continue
                if field in {"max_ratio", "tap_ratio"}:
                    requested, actual = ratio(requested), ratio(actual)
                if field == "conductor_type":
                    requested = requested.strip().casefold()
                    actual = actual.strip().casefold() if actual else actual
                if requested != actual:
                    return False
            return True
        return [item for item in self.list_equipment() if matches(item)]

    def save(self, data: EquipmentData) -> int:
        with transaction(self.factory) as session:
            return self._save(session, data)

    def insert_many(self, items: tuple[EquipmentData, ...]) -> tuple[int, ...]:
        """Insert a validated batch atomically; imports never overwrite live equipment."""
        if not items or any(item.id is not None for item in items):
            raise ServiceError("Import must contain new equipment records only.")
        with transaction(self.factory) as session:
            return tuple(self._save(session, item) for item in items)

    def import_many(self, items: tuple[EquipmentData, ...]) -> tuple[int, ...]:
        """Recheck identity in the write transaction, including skipped records."""
        with transaction(self.factory) as session:
            created, _ = self.import_in_session(session, items)
            return created

    def import_in_session(self, session: Session, items: tuple[EquipmentData, ...]) -> tuple[tuple[int, ...], tuple[int, ...]]:
        from facility_rating_app.models.import_identity import classify_import
        from sqlalchemy import text
        if not items or any(item.id is not None for item in items):
            raise ServiceError("Import must contain new equipment records only.")
        session.execute(text("UPDATE equipment SET id = id WHERE 0"))
        existing = [equipment_data(item) for item in EquipmentRepository(session).list_equipment()]
        new, skipped, errors = classify_import(items, existing)
        if errors:
            raise ServiceError("\n".join(errors))
        created = tuple(self._save(session, item) for item in new)
        return created, created + tuple(item.id for item in skipped)

    def existing_codes(self) -> set[str]:
        with transaction(self.factory) as session:
            return EquipmentRepository(session).codes()

    @staticmethod
    def _save(session: Session, data: EquipmentData) -> int:
        data = normalize_profile(data)
        item = EquipmentRepository(session).get(data.id) if data.id is not None else Equipment()
        item.equipment_name, item.equipment_type = data.name, data.equipment_type
        item.equipment_code, item.voltage_level, item.current_capacity = data.code, data.voltage, data.capacity
        item.manufacturer, item.model, item.description = data.manufacturer, data.model, data.description
        item.installation_date = data.installation_date
        profile = {key: str(getattr(data, key)) if isinstance(getattr(data, key), Decimal) else getattr(data, key)
                   for key in PROFILE_FIELDS}
        if item.profile is None:
            item.profile = EquipmentProfile(values=profile)
        else:
            item.profile.values = profile
        item.updated_at = utc_now()
        rows = []
        seen = set()
        for row in data.ratings:
            key = (storage_decimal(finite_decimal(row.temperature_f, "Temperature"), 10, 4), required_text(row.condition, "Condition"))
            if key in seen:
                raise ServiceError("Duplicate temperature/condition rating.")
            seen.add(key)
            if row.rating_value is not None:
                rows.append(EquipmentRating(temperature_f=key[0], condition=key[1], rating_value=row.rating_value))
        session.add(item)
        # Reconcile by operating point; metadata edits must not churn rating identities.
        existing = {(row.temperature_f, row.condition): row for row in item.ratings}
        desired = {(row.temperature_f, row.condition): row for row in rows}
        item.ratings[:] = [row for key, row in existing.items() if key in desired]
        for key, row in desired.items():
            if key in existing:
                existing[key].rating_value = row.rating_value
            else:
                item.ratings.append(row)
        session.flush()
        return item.id


    def delete(self, identifier: int) -> None:
        with transaction(self.factory) as session:
            item = EquipmentRepository(session).get(identifier)
            if item.facility_links:
                raise ServiceError("This equipment belongs to a facility. Remove those assignments before deleting it.")
            session.delete(item)
