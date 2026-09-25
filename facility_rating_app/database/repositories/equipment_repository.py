from facility_rating_app.models.catalog import record_id
from decimal import Decimal
from sqlalchemy import or_, select
from sqlalchemy.orm import Session, selectinload
from facility_rating_app.database.models import Equipment


class EquipmentRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def list_equipment(self, search: str = "", equipment_type: str | None = None,
                       voltage: Decimal | None = None) -> list[Equipment]:
        query = select(Equipment).options(selectinload(Equipment.ratings))
        if search.strip():
            query = query.where(or_(Equipment.equipment_name.icontains(search.strip(), autoescape=True),
                                    Equipment.equipment_code.icontains(search.strip(), autoescape=True)))
        if equipment_type is not None:
            query = query.where(Equipment.equipment_type == equipment_type)
        if voltage is not None:
            query = query.where(Equipment.voltage_level == voltage)
        return list(self.session.scalars(query.order_by(Equipment.equipment_name, Equipment.id)))

    def get(self, identifier: int) -> Equipment:
        item = self.session.get(Equipment, record_id(identifier))
        if item is None:
            raise ValueError("Equipment no longer exists. Refresh the list.")
        return item


    def codes(self) -> set[str]:
        return set(self.session.scalars(select(Equipment.equipment_code).where(Equipment.equipment_code.is_not(None))))
