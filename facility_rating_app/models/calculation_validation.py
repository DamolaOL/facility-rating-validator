"""Validate saved history structure without recalculating historical engineering results."""
from facility_rating_app.models.calculation import CalculationRun
from facility_rating_app.models.catalog import record_id
from facility_rating_app.models.rating import CalculationStatus, EquipmentReference, finite_decimal, required_text
from facility_rating_app.models.rating_profiles import validate_profile


def validate_saved_run(run: CalculationRun) -> None:
    record_id(run.id)
    facility = run.inputs.facility
    record_id(facility.id)
    required_text(facility.name, "Facility name")
    if not isinstance(facility.substation, str):
        raise ValueError('Substation must be text or blank.')
    if facility.substation:
        required_text(facility.substation, 'Substation')
    if facility.voltage is not None:
        finite_decimal(facility.voltage, "Voltage", nonnegative=True)
    temperatures = tuple(finite_decimal(t, "Temperature") for t in run.temperatures)
    conditions = tuple(required_text(c, "Condition") for c in run.conditions)
    if not temperatures or len(set(temperatures)) != len(temperatures):
        raise ValueError("Invalid temperature dimensions.")
    if not conditions or len(set(conditions)) != len(conditions):
        raise ValueError("Invalid condition dimensions.")
    equipment = {}
    for item in run.inputs.equipment:
        validate_profile(item)
        identifier = record_id(item.id)
        if identifier in equipment:
            raise ValueError("Duplicate snapshot equipment.")
        required_text(item.name, "Equipment name")
        required_text(item.equipment_type, "Equipment type")
        if item.code is not None:
            required_text(item.code, "Equipment code")
        for value in (item.voltage, item.capacity):
            if value is not None:
                finite_decimal(value, "Equipment value", nonnegative=True)
        equipment[identifier] = EquipmentReference(identifier, item.name, item.code, item.category)
        keys = set()
        for rating in item.ratings:
            key = (finite_decimal(rating.temperature_f, "Temperature"), required_text(rating.condition, "Condition"))
            if key in keys:
                raise ValueError("Duplicate snapshot rating.")
            keys.add(key)
            if rating.rating_value is not None:
                finite_decimal(rating.rating_value, "Rating", nonnegative=True)
    assignments = tuple(record_id(identifier) for identifier in facility.equipment_ids)
    if not equipment or len(assignments) != len(equipment) or set(assignments) != set(equipment):
        raise ValueError("Snapshot assignments do not match equipment.")
    expected = {(t, c) for t in temperatures for c in conditions}
    actual = [(r.temperature_f, r.condition) for r in run.results]
    if len(actual) != len(expected) or set(actual) != expected:
        raise ValueError("Saved results do not cover the configured grid exactly once.")
    unit = run.results[0].rating_unit
    for item in run.inputs.equipment:
        if item.rating_unit != unit:
            if unit != "MVA" or item.rating_unit != "A" or item.voltage is None or item.voltage <= 0:
                raise ValueError("Saved input units cannot be converted to the result unit.")
    for result in run.results:
        if result.rating_unit not in {"A", "MVA"}:
            raise ValueError("Unsupported saved rating unit.")
        if result.rating_unit != run.results[0].rating_unit:
            raise ValueError("Inconsistent saved rating units.")
        for references in (result.limiting_equipment, result.missing_equipment):
            for ref in references:
                record_id(ref.id)
            if len({ref.id for ref in references}) != len(references):
                raise ValueError("Duplicate saved equipment reference.")
            if any(equipment.get(ref.id) != ref for ref in references):
                raise ValueError("Result reference does not match the equipment snapshot.")
        if any(not isinstance(warning, str) or not warning.strip() for warning in result.warnings):
            raise ValueError("Invalid saved warning.")
        if result.status == CalculationStatus.COMPLETE:
            finite_decimal(result.facility_rating, "Rating", nonnegative=True)
            if not result.limiting_equipment or result.missing_equipment or result.warnings:
                raise ValueError("Inconsistent complete result.")
        elif result.status == CalculationStatus.INCOMPLETE:
            if result.facility_rating is not None or result.limiting_equipment or not result.missing_equipment or not result.warnings:
                raise ValueError("Inconsistent incomplete result.")
        else:
            raise ValueError("Unknown result status.")
    complete = all(result.status == CalculationStatus.COMPLETE for result in run.results)
    if (run.status == CalculationStatus.COMPLETE) != complete:
        raise ValueError("Run status does not match its results.")
