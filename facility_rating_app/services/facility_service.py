from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy import delete, text, select
from dataclasses import dataclass, replace
from datetime import datetime
from facility_rating_app.database.models import Facility, FacilityEquipment, FacilityCalculation, ReplacementScenario, utc_now
from facility_rating_app.database.repositories.facility_repository import FacilityRepository
from facility_rating_app.database.repositories.equipment_repository import EquipmentRepository
from facility_rating_app.models.catalog import FacilityData, record_id
from facility_rating_app.services.common import transaction, ServiceError


@dataclass(frozen=True)
class ReviewedFacility:
    facility: FacilityData
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class FacilityDeletionPreview:
    facility: FacilityData
    created_at: datetime
    updated_at: datetime
    calculations: tuple[tuple[int, datetime], ...]
    scenarios: tuple[tuple[int, datetime], ...]


def facility_data(item: Facility) -> FacilityData:
    return FacilityData(item.facility_name, item.substation_name, item.voltage_level,
                        item.facility_code, item.description,
                        tuple(link.equipment_id for link in item.equipment_links), item.id)


class FacilityService:
    def __init__(self, factory: sessionmaker[Session]) -> None:
        self.factory = factory

    def list_facilities(self) -> list[FacilityData]:
        with transaction(self.factory) as session:
            return [facility_data(item) for item in FacilityRepository(session).list_facilities()]

    def list_for_review(self) -> tuple[ReviewedFacility, ...]:
        with transaction(self.factory) as session:
            return tuple(ReviewedFacility(facility_data(item), item.created_at, item.updated_at)
                         for item in FacilityRepository(session).list_facilities())

    def get(self, identifier: int) -> FacilityData:
        with transaction(self.factory) as session:
            return facility_data(FacilityRepository(session).get(identifier))

    @staticmethod
    def _deletion_preview(session: Session, facility: Facility) -> FacilityDeletionPreview:
        calculations = session.execute(select(FacilityCalculation.id, FacilityCalculation.calculated_at)
            .where(FacilityCalculation.facility_id == facility.id).order_by(FacilityCalculation.id))
        scenarios = session.execute(select(ReplacementScenario.id, ReplacementScenario.created_at)
            .where(ReplacementScenario.facility_id == facility.id).order_by(ReplacementScenario.id))
        data = facility_data(facility)
        data = replace(data, equipment_ids=tuple(sorted(data.equipment_ids)))
        return FacilityDeletionPreview(data, facility.created_at, facility.updated_at,
                                       tuple(tuple(row) for row in calculations), tuple(tuple(row) for row in scenarios))

    def deletion_preview(self, identifier: int) -> FacilityDeletionPreview:
        with transaction(self.factory) as session:
            return self._deletion_preview(session, FacilityRepository(session).get(identifier))

    def delete(self, identifier: int, *, expected: FacilityDeletionPreview | None = None) -> None:
        """Delete a facility and its history atomically; retain catalog equipment."""
        record_id(identifier)
        with transaction(self.factory) as session:
            # Lock before reading so another writer cannot add history during deletion.
            session.execute(text('UPDATE facility SET id = id WHERE 0'))
            facility = FacilityRepository(session).get(identifier)
            if expected is not None and self._deletion_preview(session, facility) != expected:
                raise ServiceError('Facility or saved history changed. Review the facility and confirm deletion again.')
            session.execute(delete(ReplacementScenario).where(ReplacementScenario.facility_id == identifier))
            # Result rows cascade from their calculation; explicit history deletion
            # is necessary because the legacy facility FK uses SET NULL.
            session.execute(delete(FacilityCalculation).where(FacilityCalculation.facility_id == identifier))
            session.delete(facility)
            session.flush()

    def save(self, data: FacilityData) -> int:
        with transaction(self.factory) as session:
            return self.save_in_session(session, data)

    @staticmethod
    def save_in_session(session: Session, data: FacilityData) -> int:
        if not data.equipment_ids:
            raise ServiceError("Select at least one equipment record for this facility.")
        for identifier in data.equipment_ids:
            record_id(identifier)
        if len(set(data.equipment_ids)) != len(data.equipment_ids):
            raise ServiceError("Equipment cannot be assigned more than once.")
        item = FacilityRepository(session).get(data.id) if data.id is not None else Facility()
        item.facility_name, item.substation_name = data.name, data.substation
        item.facility_code, item.voltage_level, item.description = data.code, data.voltage, data.description
        item.updated_at = utc_now()
        repository = EquipmentRepository(session)
        equipment = {identifier: repository.get(identifier) for identifier in data.equipment_ids}
        item.equipment_links[:] = [link for link in item.equipment_links if link.equipment_id in equipment]
        existing = {link.equipment_id for link in item.equipment_links}
        for identifier, record in equipment.items():
            if identifier not in existing:
                item.equipment_links.append(FacilityEquipment(equipment=record))
        session.add(item)
        session.flush()
        return item.id
