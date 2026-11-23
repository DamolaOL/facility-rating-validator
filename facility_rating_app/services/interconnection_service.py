"""Screen selected facilities against a large-load request using catalog ratings."""
from dataclasses import dataclass
from decimal import Decimal, DecimalException

from facility_rating_app.database.repositories.equipment_repository import EquipmentRepository
from facility_rating_app.database.repositories.facility_repository import FacilityRepository
from facility_rating_app.models.catalog import EquipmentData, FacilityData
from facility_rating_app.models.rating import finite_decimal
from facility_rating_app.models.rating_profiles import amps_to_mva, equipment_kind, ratio
from facility_rating_app.services.common import transaction
from facility_rating_app.services.equipment_service import equipment_data
from facility_rating_app.services.facility_service import facility_data


@dataclass(frozen=True)
class ScreeningRow:
    facility: FacilityData
    equipment: EquipmentData
    rating_mva: Decimal | None
    status: str
    replacements: tuple[tuple[EquipmentData, Decimal], ...] = ()


def required_mva(*, planner_mva=None, maximum_mw=None, data_center_mw=0,
                 other_load_mw=0, existing_mw=0, power_factor="0.98") -> Decimal:
    try:
        if planner_mva is not None:
            demand = finite_decimal(planner_mva, "Study requirement (MVA)", nonnegative=True)
        else:
            factor = finite_decimal(power_factor, "Power factor")
            if not 0 < factor <= 1:
                raise ValueError("Power factor must be greater than zero and at most 1.")
            if maximum_mw is not None:
                total = finite_decimal(maximum_mw, "Maximum facility output (MW)", nonnegative=True)
            else:
                new_load = (
                    finite_decimal(data_center_mw, "Data center request (MW)", nonnegative=True)
                    + finite_decimal(other_load_mw, "Other large load request (MW)", nonnegative=True)
                )
                if new_load <= 0:
                    raise ValueError("Enter a new load greater than zero.")
                total = new_load + finite_decimal(existing_mw, "Existing load (MW)", nonnegative=True)
            demand = total / factor
    except DecimalException as exc:
        raise ValueError("Load exceeds the supported calculation range.") from exc
    if demand <= 0:
        raise ValueError("The load requirement must be greater than zero.")
    return demand


def rating_at(item: EquipmentData, temperature: Decimal, condition: str) -> Decimal | None:
    ratings = {row.condition: row.rating_value for row in item.ratings if row.temperature_f == temperature}
    conditions = ("NORMAL", "NORMAL_DAY") if condition == "NORMAL" else (condition,)
    for key in conditions:
        if key in ratings:
            value = ratings[key]
            if value is None or item.rating_unit == "MVA":
                return value
            if item.voltage is None or item.voltage <= 0:
                return None
            return amps_to_mva(value, item.voltage, round_to_whole=False)
    return None


class InterconnectionService:
    def __init__(self, factory) -> None:
        self.factory = factory

    def screen(self, facility_ids, demand: Decimal, temperature: Decimal,
               condition: str) -> tuple[ScreeningRow, ...]:
        if not facility_ids:
            raise ValueError("Select at least one impacted facility.")
        demand = required_mva(planner_mva=demand)
        temperature = finite_decimal(temperature, "Rating temperature")
        with transaction(self.factory) as session:
            repository = FacilityRepository(session)
            facilities = [facility_data(repository.get(identifier)) for identifier in dict.fromkeys(facility_ids)]
            catalog = {item.id: equipment_data(item) for item in EquipmentRepository(session).list_equipment()}

        ratings = {identifier: rating_at(item, temperature, condition) for identifier, item in catalog.items()}
        rows = []
        for facility in facilities:
            for identifier in facility.equipment_ids:
                item = catalog[identifier]
                rating = ratings[identifier]
                if rating is None:
                    rows.append(ScreeningRow(facility, item, None, "Rating unavailable"))
                elif rating >= demand:
                    rows.append(ScreeningRow(facility, item, rating, "Meets requirement"))
                else:
                    voltage = item.voltage or facility.voltage
                    replacements = tuple(sorted(
                        (
                            (candidate, candidate_rating)
                            for candidate in catalog.values()
                            if candidate.id not in facility.equipment_ids
                            and voltage is not None and voltage > 0 and candidate.voltage == voltage
                            and equipment_kind(candidate.equipment_type) == equipment_kind(item.equipment_type)
                            and (not item.tap_ratio or ratio(candidate.tap_ratio) == ratio(item.tap_ratio))
                            and (candidate_rating := ratings[candidate.id]) is not None
                            and candidate_rating >= demand
                        ),
                        key=lambda option: (option[1], option[0].name.casefold(), option[0].id),
                    ))
                    rows.append(ScreeningRow(facility, item, rating, "Below requirement", replacements))
        return tuple(rows)
