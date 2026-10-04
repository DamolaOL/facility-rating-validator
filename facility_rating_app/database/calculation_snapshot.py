"""Serialize exact snapshot values without importing Qt or reading live records."""
from dataclasses import asdict
from datetime import date
from decimal import Decimal
from typing import Any
from facility_rating_app.models.catalog import EquipmentData, FacilityData
from facility_rating_app.models.calculation import CalculationInput
from facility_rating_app.models.rating import RatingValue, finite_decimal


def json_value(value: Any) -> Any:
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, dict):
        return {key: json_value(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [json_value(item) for item in value]
    return value


def encode_inputs(inputs: CalculationInput) -> dict:
    return {"version": 1, **json_value(asdict(inputs))}


def decode_inputs(snapshot: dict) -> CalculationInput:
    if snapshot.get("version") != 1:
        raise ValueError("Unsupported calculation snapshot version.")
    facility = dict(snapshot["facility"])
    facility["voltage"] = Decimal(facility["voltage"]) if facility["voltage"] is not None else None
    facility["equipment_ids"] = tuple(facility["equipment_ids"])
    equipment = []
    for stored in snapshot["equipment"]:
        item = dict(stored)
        item.pop('relay_ld_mva', None)  # Read snapshots from the previous local build.
        item.setdefault("rating_unit", "A")  # Historical snapshots predate explicit units.
        from facility_rating_app.models.source_metadata import metadata_pairs
        if 'source_metadata' in item:
            item['source_metadata'] = metadata_pairs(item['source_metadata'])
        for field in ("voltage", "capacity"):
            item[field] = Decimal(item[field]) if item[field] is not None else None
        for field in ("rating_factor", "relay_mva"):
            if item.get(field) is not None:
                item[field] = finite_decimal(item[field], field, nonnegative=True)
        item["installation_date"] = date.fromisoformat(item["installation_date"]) if item["installation_date"] else None
        item["ratings"] = tuple(RatingValue(Decimal(row["temperature_f"]), row["condition"],
            Decimal(row["rating_value"]) if row["rating_value"] is not None else None) for row in item["ratings"])
        equipment.append(EquipmentData(**item))
    return CalculationInput(FacilityData(**facility), tuple(equipment))
