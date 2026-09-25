"""Load explicitly fictional stored matrices; never derive engineering ratings."""
import json
from importlib.resources import files

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from facility_rating_app.config.constants import DEMO_NOTICE
from facility_rating_app.database.models import Equipment, EquipmentRating, Facility, FacilityEquipment


def seed_demo_data(session: Session) -> bool:
    """Seed an empty database once, in the caller's transaction; never alter existing data."""
    if session.scalar(select(func.count()).select_from(Equipment)) or session.scalar(select(func.count()).select_from(Facility)):
        return False
    data = json.loads(files("facility_rating_app.resources").joinpath("demo_ratings.json").read_text())
    equipment = []
    for item in data["equipment"]:
        record = Equipment(
            equipment_name=item["name"], equipment_code=item["code"], equipment_type=item["type"],
            voltage_level=138, current_capacity=item["capacity"], description=DEMO_NOTICE,
            ratings=[EquipmentRating(temperature_f=row[0], condition=row[1], rating_value=row[2])
                     for row in item["ratings"]],
        )
        session.add(record)
        equipment.append(record)
    for index in range(3):
        session.add(Facility(
            facility_name=f"DEMO Line {1764 + index} XY", facility_code=f"DEMO-F-{index + 1}",
            substation_name="DEMO YZ Substation", voltage_level=138, description=DEMO_NOTICE,
            equipment_links=[FacilityEquipment(equipment=item) for item in equipment[index * 5:(index + 1) * 5]],
        ))
    session.flush()
    return True
