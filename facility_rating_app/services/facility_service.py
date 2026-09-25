from sqlalchemy.orm import Session, sessionmaker
from facility_rating_app.database.models import Facility, FacilityEquipment, utc_now
from facility_rating_app.database.repositories.facility_repository import FacilityRepository
from facility_rating_app.database.repositories.equipment_repository import EquipmentRepository
from facility_rating_app.models.catalog import FacilityData, record_id
from facility_rating_app.services.common import transaction, ServiceError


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

    def get(self, identifier: int) -> FacilityData:
        with transaction(self.factory) as session:
            return facility_data(FacilityRepository(session).get(identifier))

    def save(self, data: FacilityData) -> int:
        if not data.equipment_ids:
            raise ServiceError("Select at least one equipment record for this facility.")
        for identifier in data.equipment_ids:
            record_id(identifier)
        if len(set(data.equipment_ids)) != len(data.equipment_ids):
            raise ServiceError("Equipment cannot be assigned more than once.")
        with transaction(self.factory) as session:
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
