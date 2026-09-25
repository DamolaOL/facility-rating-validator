"""Versioned scenario snapshots, validated without recalculating engineering ratings."""
from dataclasses import asdict, replace
from decimal import Decimal
from datetime import datetime
from facility_rating_app.models.catalog import EquipmentData, record_id
from facility_rating_app.database.calculation_snapshot import encode_inputs, decode_inputs, json_value
from facility_rating_app.models.calculation import CalculationInput, CalculationRun
from facility_rating_app.models.calculation_validation import validate_saved_run
from facility_rating_app.models.rating import CalculationStatus, RatingResult, EquipmentReference
from facility_rating_app.models.scenario import Scenario


def proposed_inputs(scenario: Scenario) -> CalculationInput:
    items = tuple(scenario.replacement if item.id == scenario.old_id else item for item in scenario.inputs.equipment)
    facility = replace(scenario.inputs.facility, equipment_ids=tuple(item.id for item in items))
    return CalculationInput(facility, items)


def encode_scenario(scenario: Scenario) -> dict:
    return {"version": 1, "old_id": scenario.old_id, "replacement_id": scenario.replacement.id,
            "current": encode_inputs(scenario.inputs), "proposed": encode_inputs(proposed_inputs(scenario)),
            "temperatures": [str(t) for t in scenario.temperatures], "conditions": list(scenario.conditions),
            "current_results": [json_value(asdict(p.current)) for p in scenario.points],
            "proposed_results": [json_value(asdict(p.proposed)) for p in scenario.points]}


def decode_result(row: dict) -> RatingResult:
    return RatingResult(Decimal(row['temperature_f']), row['condition'],
        Decimal(row['facility_rating']) if row['facility_rating'] is not None else None,
        tuple(EquipmentReference(**ref) for ref in row['limiting_equipment']),
        tuple(EquipmentReference(**ref) for ref in row['missing_equipment']), CalculationStatus(row['status']),
        tuple(row['warnings']), row['rating_unit'])


def decode_scenario_parts(snapshot: dict, identifier: int, created_at: datetime) -> tuple[
        CalculationInput, int, EquipmentData, tuple[Decimal, ...], tuple[str, ...],
        tuple[RatingResult, ...], tuple[RatingResult, ...]]:
    if snapshot.get('version') != 1:
        raise ValueError('Unsupported scenario snapshot version.')
    current, proposed = decode_inputs(snapshot['current']), decode_inputs(snapshot['proposed'])
    temperatures = tuple(Decimal(t) for t in snapshot['temperatures'])
    conditions = tuple(snapshot['conditions'])
    before = tuple(decode_result(row) for row in snapshot['current_results'])
    after = tuple(decode_result(row) for row in snapshot['proposed_results'])
    for inputs, results in ((current, before), (proposed, after)):
        status = CalculationStatus.COMPLETE if all(r.status == CalculationStatus.COMPLETE for r in results) else CalculationStatus.INCOMPLETE
        validate_saved_run(CalculationRun(identifier, created_at, status, '', inputs, temperatures, conditions, results))
    if before[0].rating_unit != after[0].rating_unit:
        raise ValueError('Current and proposed scenario results use different rating units.')
    old, replacement_id = record_id(snapshot['old_id']), record_id(snapshot['replacement_id'])
    original = {item.id: item for item in current.equipment}
    updated = {item.id: item for item in proposed.equipment}
    if old not in original or replacement_id in original or set(updated) != (set(original) - {old}) | {replacement_id}:
        raise ValueError('Invalid replacement assignment snapshot.')
    if any(updated[key] != item for key, item in original.items() if key != old):
        raise ValueError('Unrelated equipment changed in scenario snapshot.')
    if replace(current.facility, equipment_ids=proposed.facility.equipment_ids) != proposed.facility:
        raise ValueError('Facility metadata changed in scenario snapshot.')
    after_by_key = {(r.temperature_f, r.condition): r for r in after}
    after = tuple(after_by_key[(r.temperature_f, r.condition)] for r in before)
    return current, old, updated[replacement_id], temperatures, conditions, before, after
