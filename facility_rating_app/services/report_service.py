"""Report preparation from validated immutable snapshots; never uses live equipment."""
from dataclasses import dataclass
import json
from decimal import Decimal, Context, localcontext
from facility_rating_app.config.constants import DISCLAIMER
from facility_rating_app.models.calculation import CalculationRun
from facility_rating_app.models.scenario import SavedScenario
from facility_rating_app.models.rating import EquipmentReference
from facility_rating_app.config.constants import GUIDE_CONDITIONS, CONDITION_LABELS
from facility_rating_app.models.rating_profiles import amps_to_mva
from facility_rating_app.models.rating_profiles import convert_matrix
from facility_rating_app.models.source_metadata import REPORT_FIELDS, report_values
from facility_rating_app.config.constants import DEFAULT_TEMPERATURES


@dataclass(frozen=True)
class Report:
    title: str
    metadata: tuple[tuple[str, object], ...]
    headers: tuple[str, ...]
    rows: tuple[tuple[object, ...], ...]
    column_groups: tuple[str, ...] = ()


def references(items: tuple[EquipmentReference, ...]) -> str:
    return '; '.join(f'{item.label} [#{item.id}]' for item in items)


def calculation_report(run: CalculationRun, kind: str = 'Calculation results') -> Report:
    facility = run.inputs.facility
    unit = run.results[0].rating_unit
    metadata = (('Calculation ID', run.id), ('Calculated UTC', run.calculated_at.isoformat()),
                ('Facility', facility.name), ('Substation', facility.substation), ('Voltage kV', facility.voltage),
                ('Equipment count', len(run.inputs.equipment)), ('Status', run.status.value), ('Notes', run.notes),
                ('Disclaimer', DISCLAIMER))
    if kind == 'Equipment rating matrix':
        if any(r.condition not in GUIDE_CONDITIONS for item in run.inputs.equipment for r in item.ratings):
            raise ValueError('Equipment rating matrix requires day/night ratings; legacy conditions cannot be inferred.')
        points = tuple((t, c) for period in ('DAY', 'NIGHT') for t in DEFAULT_TEMPERATURES
                       for c in GUIDE_CONDITIONS if c.endswith(period))
        source_keys = sorted({k for item in run.inputs.equipment for k, _ in item.source_metadata
                              if k not in {label for label, _ in REPORT_FIELDS}})
        extra_headers = ('Matrix rating unit', 'Source matrix unit', 'Equipment name', 'Description',
                         'Conductor Type', *(f'Source: {key}' for key in source_keys), 'Source Metadata')
        headers = tuple(label for label, _ in REPORT_FIELDS) + extra_headers + tuple(
            f'{t}F {CONDITION_LABELS[c]}' for t, c in points)
        rows = []
        for item in run.inputs.equipment:
            if any(r.temperature_f not in DEFAULT_TEMPERATURES for r in item.ratings):
                raise ValueError('Equipment rating matrix supports -55F to 130F in 5F increments.')
            ratings = {(r.temperature_f, r.condition): r.rating_value for r in
                       convert_matrix(item.ratings, item.rating_unit, 'MVA', item.voltage)}
            source = dict(item.source_metadata)
            rows.append(report_values(item) + ('MVA', item.rating_unit, item.name, item.description,
                        item.conductor_type, *(source.get(k) for k in source_keys), json.dumps(item.source_metadata)) +
                        tuple(ratings.get(point) for point in points))
        metadata += (('Rating unit', 'MVA'), ('Conversion precision', 'Nearest whole number'),
                     ('Missing values', 'Blank cells are unavailable; Celsius blocks excluded.'))
        groups = ('',) * (len(REPORT_FIELDS) + len(extra_headers)) + tuple(f'{t}F' for t, _ in points)
        return Report(kind, metadata, headers, tuple(rows), groups)
    elif kind == 'Final facility rating format':
        if not any(condition in GUIDE_CONDITIONS for condition in run.conditions):
            raise ValueError('This report requires a day/night guide calculation. Legacy conditions cannot be inferred as day/night ratings.')
        metadata += (('Rating unit', 'MVA'), ('Conversion precision', 'Nearest whole number'),
                     ('Missing values', 'Blank cells are unavailable.'))
        headers = ('Temperature °F',) + tuple(CONDITION_LABELS[c] for c in GUIDE_CONDITIONS)
        points = {(r.temperature_f, r.condition): r for r in run.results}
        def value(t, c):
            point = points.get((t, c))
            if point is None or point.facility_rating is None:
                return None
            with localcontext(Context(prec=50)):
                result = point.facility_rating if unit == 'MVA' else amps_to_mva(point.facility_rating, facility.voltage)
                return result
        seasons = {95: ' (Summer)', 60: ' (Light Load)', 50: ' (Winter)'}
        rows = tuple((f'{t:g}F{seasons.get(t, "")}',) + tuple(value(t, c) for c in GUIDE_CONDITIONS)
                     for t in run.temperatures)
    elif kind == 'Facility equipment':
        headers = ('ID', 'Name', 'Code', 'Equipment category', 'Type', 'Voltage kV', 'Capacity A', 'Manufacturer', 'Model', 'Installation date', 'Description')
        rows = tuple((r.id, r.name, r.code, r.category, r.equipment_type, r.voltage, r.capacity, r.manufacturer,
                      r.model, r.installation_date.isoformat() if r.installation_date else None, r.description) for r in run.inputs.equipment)
    elif kind == 'Facility rating table':
        headers = ('Temperature °F',) + tuple(label for c in run.conditions for label in (f'{c} {unit}', f'{c} limiter', f'{c} missing equipment'))
        points = {(r.temperature_f, r.condition): r for r in run.results}
        rows = tuple((t,) + tuple(value for c in run.conditions for value in (
            points[t, c].facility_rating, references(points[t, c].limiting_equipment), references(points[t, c].missing_equipment)))
            for t in run.temperatures)
    elif kind == 'Calculation results':
        headers = ('Temperature °F', 'Condition', f'Rating {unit}', 'Limiter', 'Missing equipment', 'Status', 'Warnings')
        rows = tuple((r.temperature_f, r.condition, r.facility_rating, references(r.limiting_equipment),
                      references(r.missing_equipment), r.status.value, '; '.join(r.warnings)) for r in run.results)
    else:
        raise ValueError('Choose a supported calculation report type.')
    return Report(kind, metadata, headers, rows)


def scenario_report(saved: SavedScenario) -> Report:
    scenario = saved.scenario
    facility = scenario.inputs.facility
    metadata = (('Scenario ID', saved.id), ('Saved UTC', saved.created_at.isoformat()), ('State', saved.status),
                ('Facility', facility.name), ('Substation', facility.substation), ('Changes', '; '.join(c.label for c in scenario.changes)), ('Before calculation ID', saved.before_calculation_id),
                ('After calculation ID', saved.after_calculation_id), ('Insights', '\n'.join(scenario.insights)), ('Disclaimer', DISCLAIMER))
    unit = scenario.points[0].current.rating_unit
    headers = ('Temperature °F', 'Condition', f'Current {unit}', f'Proposed {unit}', f'Difference {unit}', '% Change',
               'Current limiter', 'Proposed limiter', 'Current missing', 'Proposed missing', 'Current status', 'Proposed status')
    rows = tuple((p.current.temperature_f, p.current.condition, p.current.facility_rating, p.proposed.facility_rating,
                  p.difference, p.percentage, references(p.current.limiting_equipment), references(p.proposed.limiting_equipment),
                  references(p.current.missing_equipment), references(p.proposed.missing_equipment),
                  p.current.status.value, p.proposed.status.value) for p in scenario.points)
    return Report('Scenario comparison', metadata, headers, rows)
