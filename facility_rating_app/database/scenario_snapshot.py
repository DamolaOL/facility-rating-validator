"""Versioned scenario snapshots, validated without recalculating engineering ratings."""
from dataclasses import asdict, replace
from decimal import Decimal
from datetime import datetime
from facility_rating_app.models.catalog import record_id
from facility_rating_app.database.calculation_snapshot import encode_inputs, decode_inputs, json_value
from facility_rating_app.models.calculation import CalculationInput, CalculationRun
from facility_rating_app.models.calculation_validation import validate_saved_run
from facility_rating_app.models.rating import CalculationStatus, RatingResult, EquipmentReference
from facility_rating_app.models.scenario import Scenario, ScenarioChange, changed_equipment


def proposed_inputs(scenario: Scenario) -> CalculationInput:
    items = changed_equipment(scenario.inputs.equipment, scenario.changes)
    facility = replace(scenario.inputs.facility, equipment_ids=tuple(item.id for item in items))
    return CalculationInput(facility, items)


def encode_scenario(scenario: Scenario) -> dict:
    identity = {"version": 2, "changes": [
        {"old_id": c.old_id, "replacement_id": c.replacement.id if c.replacement is not None else None}
        for c in scenario.changes]}
    if len(scenario.changes) == 1 and scenario.changes[0].replacement is not None:
        change = scenario.changes[0]
        identity = {"version": 1, "old_id": change.old_id, "replacement_id": change.replacement.id}
    return {**identity,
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
        CalculationInput, tuple[ScenarioChange, ...], tuple[Decimal, ...], tuple[str, ...],
        tuple[RatingResult, ...], tuple[RatingResult, ...]]:
    if type(snapshot.get('version')) is not int or snapshot['version'] not in (1, 2):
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
    updated = {item.id: item for item in proposed.equipment}
    rows = ([{"old_id": snapshot['old_id'], "replacement_id": snapshot['replacement_id']}]
            if snapshot['version'] == 1 else snapshot['changes'])
    changes = []
    for row in rows:
        old = record_id(row['old_id'])
        replacement_id = row['replacement_id']
        if snapshot['version'] == 1:
            record_id(replacement_id)
        if replacement_id is not None:
            record_id(replacement_id)
            if replacement_id not in updated:
                raise ValueError('Replacement missing from proposed snapshot.')
        changes.append(ScenarioChange(old, updated[replacement_id] if replacement_id is not None else None))
    changes = tuple(sorted(changes, key=lambda c: c.old_id))
    expected = changed_equipment(current.equipment, changes)
    if {item.id: item for item in expected} != updated:
        raise ValueError('Proposed equipment does not match the scenario changes.')
    if replace(current.facility, equipment_ids=proposed.facility.equipment_ids) != proposed.facility:
        raise ValueError('Facility metadata changed in scenario snapshot.')
    after_by_key = {(r.temperature_f, r.condition): r for r in after}
    after = tuple(after_by_key[(r.temperature_f, r.condition)] for r in before)
    return current, changes, temperatures, conditions, before, after
