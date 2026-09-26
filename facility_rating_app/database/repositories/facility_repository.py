from facility_rating_app.models.catalog import record_id
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from facility_rating_app.database.models import Equipment, Facility, FacilityEquipment
from facility_rating_app.models.rating import EquipmentMatrix, EquipmentReference, RatingValue


class FacilityRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def list_facilities(self) -> list[Facility]:
        return list(self.session.scalars(select(Facility).options(selectinload(Facility.equipment_links)).order_by(Facility.id)))

    def get(self, identifier: int) -> Facility:
        facility = self.session.get(Facility, record_id(identifier))
        if facility is None:
            raise ValueError("Facility no longer exists. Refresh the list.")
        return facility

    def get_with_equipment(self, facility_id: int) -> Facility:
        facility = self.session.scalar(
            select(Facility).where(Facility.id == record_id(facility_id)).options(
                selectinload(Facility.equipment_links)
                .selectinload(FacilityEquipment.equipment).selectinload(Equipment.ratings)
            )
        )
        if facility is None:
            raise ValueError(f"Facility {facility_id} does not exist.")
        return facility

    def rating_matrices(self, facility_id: int) -> tuple[EquipmentMatrix, ...]:
        facility = self.get_with_equipment(facility_id)
        return tuple(
            EquipmentMatrix(
                EquipmentReference(link.equipment.id, link.equipment.equipment_name, link.equipment.equipment_code,
                                   link.equipment.profile.values.get("category") if link.equipment.profile else None),
                tuple(RatingValue(row.temperature_f, row.condition, row.rating_value)
                      for row in link.equipment.ratings),
                link.equipment.rating_unit,
            )
            for link in sorted(facility.equipment_links, key=lambda link: link.equipment_id)
        )
