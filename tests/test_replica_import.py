"""Synthetic utility-report regressions; no customer workbook is checked in."""
from dataclasses import replace
from decimal import Decimal
from io import BytesIO
import pytest
from openpyxl import Workbook, load_workbook
from test_excel_service import service
from facility_rating_app.models.catalog import EquipmentData, FacilityData
from facility_rating_app.models.source_metadata import REPORT_FIELDS
from facility_rating_app.models.import_identity import classify_import
from facility_rating_app.models.rating_profiles import relay_ratings
from facility_rating_app.config.constants import GUIDE_CONDITIONS, CONDITION_LABELS
from facility_rating_app.services.excel_service import read_sheet, auto_mapping
from facility_rating_app.services.facility_service import FacilityService
from facility_rating_app.services.calculation_service import CalculationService
from facility_rating_app.services.report_service import calculation_report
from facility_rating_app.services.report_export import export_report


def workbook():
    book = Workbook()
    sheet = book.active
    sheet.title = 'Replica'
    sheet['A1'] = 'Equipment ratings (MVA)'
    sheet['A3'] = 'Printed 2026-10-01'
    sheet['A5'] = 'Test facility'
    for col, (label, _) in enumerate(REPORT_FIELDS, 1):
        sheet.cell(6, col, label)
    for row, model, asset in ((7, 'Bus A', 123.0), (8, 'Bus B', None), (9, 'Bus C', None)):
        values = {'Location': 'Station', 'Equip Category': 'BUS', 'Position': 'Bus 1',
                  'Equip Type': 'TubularBus', 'Model': model, 'Cascade Equip Id': asset,
                  'Nameplate Verified': 'Yes', 'Rating Standard': 'Standard A', 'Sequence': row - 6,
                  'Voltage kV': 138, 'LOAD Notes': '=literal note'}
        for col, (label, _) in enumerate(REPORT_FIELDS, 1):
            cell = sheet.cell(row, col, values.get(label))
            if isinstance(cell.value, str):
                cell.data_type = 's'
    points = [(t, c) for t in ('35C (95F) Summer', '130F', '95F (Summer)', '-55F') for c in GUIDE_CONDITIONS]
    for col, (t, c) in enumerate(points, len(REPORT_FIELDS) + 1):
        sheet.cell(5, col, t)
        sheet.cell(6, col, CONDITION_LABELS[c])
        for row in range(7, 10):
            sheet.cell(row, col, '=1/0' if t.startswith('35C') else (0 if row == 8 else 459))
    return book


def read(book):
    stream = BytesIO()
    book.save(stream)
    return read_sheet(stream.getvalue(), book.active.title)


def validate(service, book):
    data = read(book)
    return service.validate(data, auto_mapping(data))


def test_celsius_ignored_metadata_retained_repeat_import_safe(service, tmp_path):
    book = workbook()
    plan = validate(service, book)
    assert not plan.errors and not plan.warnings
    assert len(plan.equipment) == 3
    assert all(len(item.ratings) == 24 for item in plan.equipment)
    assert plan.equipment[0].cascade_id == '123'
    assert dict(plan.equipment[0].source_metadata)['LOAD Notes'] == '=literal note'
    assert all(r.rating_value == 0 for r in plan.equipment[1].ratings)
    ids = service.insert(plan)
    again = validate(service, book)
    assert not again.errors and len(again.skipped) == 3
    assert service.insert(again) == ()
    book.active['A3'] = 'Printed 2026-10-02'
    assert len(validate(service, book).skipped) == 3
    path = tmp_path / 'normalized.xlsx'
    service.export(str(path), service.equipment.list_equipment())
    sheet = read_sheet(path.read_bytes(), 'Equipment')
    result = service.validate(sheet, auto_mapping(sheet))
    assert not result.errors and len(result.skipped) == 3
    assert len(ids) == 3


def test_ids_match_changed_descriptions_but_conflicting_ids_block():
    old = EquipmentData('Old', 'Bus', code='001', cascade_id='C1', id=1)
    new = replace(old, id=None, name='Changed')
    assert 'differs' in classify_import((new,), (old,))[2][0]
    other = replace(old, id=2, code='002', cascade_id='C2')
    crossed = replace(old, id=None, code='002')
    assert 'multiple existing' in classify_import((crossed,), (old, other))[2][0]
    old = replace(old, location='Station A', category='BUS')
    moved = replace(old, id=None, location='Station B')
    assert 'differs' in classify_import((moved,), (old,))[2][0]


def test_duplicate_and_ambiguous_fallback_blocks(service):
    book = workbook()
    book.active['F9'] = 'Bus B'
    assert any('duplicate' in error for error in validate(service, book).errors)
    legacy = EquipmentData('BUS', 'TubularBus', location='Station', category='BUS')
    service.equipment.save(legacy)
    assert validate(service, workbook()).errors


def test_formula_in_retained_metadata_rejected(service):
    book = workbook()
    book.active['N7'] = '=1+1'
    with pytest.raises(ValueError, match='N7'):
        validate(service, book)


def test_invalid_source_json_is_validation_error(service):
    from facility_rating_app.services.excel_service import SheetData
    data = SheetData(('Equipment Name', 'Equipment Type', 'Source Metadata'), (('A', 'Bus', '{}'),), 2)
    assert service.validate(data, auto_mapping(data)).errors


def test_matrix_report_uses_snapshot_and_roundtrips_metadata(service, tmp_path):
    ids = service.insert(validate(service, workbook()))
    facilities = FacilityService(service.equipment.factory)
    fid = facilities.save(FacilityData('Test facility', 'Station', equipment_ids=ids))
    calculations = CalculationService(service.equipment.factory)
    run = calculations.calculate(fid)
    original = run.inputs.equipment[0]
    service.equipment.save(replace(original, source_metadata=(('Rating Standard', 'Changed'),)))
    saved = calculations.get(run.id)
    assert saved.inputs.equipment[0].source_metadata == original.source_metadata
    report = calculation_report(saved, 'Equipment rating matrix')
    assert len(report.rows) == 3
    assert sum(bool(v) for v in report.column_groups) == 304
    assert report.rows[0][13] == 'Standard A'
    path = tmp_path / 'matrix.xlsx'
    export_report(report, str(path))
    book = load_workbook(path)
    sheet = book['Equipment Rating Matrix']
    assert sheet['A1'].value.endswith('(MVA)')
    assert sheet['AO7'].value == '=literal note' and sheet['AO7'].data_type == 's'
    assert sheet.freeze_panes.endswith('7')
    imported = read_sheet(path.read_bytes(), sheet.title)
    book.close()
    # Compare values independently of the intentional live edit above.
    plan = service.validate(imported, auto_mapping(imported))
    restored = plan.source[0]
    assert restored.position == original.position and restored.cascade_id == original.cascade_id
    assert restored.source_metadata == original.source_metadata
    assert restored.ratings == original.ratings


def test_thermal_generates_same_rating_for_all_conditions():
    item = EquipmentData('Relay', 'RelayThermal', voltage=Decimal(138), capacity=Decimal(1920))
    result = relay_ratings(item)
    assert len(result.ratings) == 304
    assert result.rating_unit == 'MVA'
    assert {r.rating_value for r in result.ratings} == {Decimal(459)}


def test_removal_scenario_preserves_source_information(service):
    from facility_rating_app.services.scenario_service import ScenarioService
    ids = service.insert(validate(service, workbook()))
    facilities = FacilityService(service.equipment.factory)
    fid = facilities.save(FacilityData('Test facility', 'Station', equipment_ids=ids))
    scenarios = ScenarioService(CalculationService(service.equipment.factory))
    scenario = scenarios.preview_changes(fid, ((ids[0], None),))
    identifier = scenarios.save_preview(scenario)
    restored = scenarios.get_history(identifier).scenario
    assert restored.inputs.equipment == scenario.inputs.equipment
    assert restored.changes[0].replacement is None


@pytest.mark.parametrize('unit, expected', [(None, 'MVA'), ('', 'MVA'), ('A', 'A'), ('MVA', 'MVA')])
def test_normal_import_defaults_only_unspecified_unit(service, unit, expected):
    from facility_rating_app.services.excel_service import SheetData
    data = SheetData(('Equipment Name', 'Equipment Type', 'Rating Unit', 'Temperature', 'Normal'),
                     (('Relay', 'RelayThermal', unit, 130, 459),), 2)
    plan = service.validate(data, auto_mapping(data))
    assert not plan.errors
    saved = service.equipment.get(service.insert(plan)[0])
    assert saved.rating_unit == expected
    assert saved.ratings[0].rating_value == 459


def test_wide_source_unit_overrides_mva_fallback(service):
    book = workbook()
    book.active['A1'] = 'A Facility Ratings Report'
    # Leading article "A" is not an amp unit label.
    assert validate(service, book).equipment[0].rating_unit == 'MVA'
    column = book.active.max_column + 1
    book.active.cell(6, column, 'Matrix rating unit')
    for row in range(7, 10):
        book.active.cell(row, column, 'A')
    plan = validate(service, book)
    assert not plan.errors
    assert all(item.rating_unit == 'A' for item in plan.equipment)


def test_retired_ld_setting_does_not_break_existing_data_or_snapshots(service):
    from facility_rating_app.database.models import Equipment
    from facility_rating_app.database.calculation_snapshot import encode_inputs, decode_inputs
    from facility_rating_app.models.calculation import CalculationInput
    item = relay_ratings(EquipmentData('Relay', 'RelayThermal', voltage=Decimal(138), capacity=Decimal(1920)))
    # A supplied LD curve from an older build must survive reverting generation.
    item = replace(item, ratings=tuple(replace(r, rating_value=Decimal(574)) if r.condition.startswith('LD_') else r for r in item.ratings))
    identifier = service.equipment.save(item)
    with service.equipment.factory.begin() as session:
        stored = session.get(Equipment, identifier)
        stored.profile.values = {**stored.profile.values, 'relay_ld_mva': '574'}
    restored = service.equipment.get(identifier)
    assert restored.ratings == item.ratings
    inputs = CalculationInput(FacilityData('Facility', 'Station', equipment_ids=(identifier,)), (restored,))
    snapshot = encode_inputs(inputs)
    snapshot['equipment'][0]['relay_ld_mva'] = '574'
    assert decode_inputs(snapshot) == inputs


@pytest.mark.parametrize('incoming_model, existing_model', [(None, 'Bus A'), ('Bus A', None)])
def test_missing_model_is_ambiguous_not_a_new_asset(incoming_model, existing_model):
    base = EquipmentData('Bus 1', 'TubularBus', location='Station', category='BUS', position='Bus 1')
    incoming = replace(base, model=incoming_model)
    existing = replace(base, id=1, model=existing_model)
    new, _, errors = classify_import((incoming,), (existing,))
    assert not new and errors


@pytest.mark.parametrize('value', [0, False, 'kVA'])
def test_wide_invalid_explicit_unit_cannot_fall_back(service, value):
    book = workbook()
    column = book.active.max_column + 1
    book.active.cell(6, column, 'Matrix rating unit')
    book.active.cell(7, column, value)
    with pytest.raises(ValueError, match='unit'):
        validate(service, book)


@pytest.mark.parametrize('temperature', ['131F', '129F', '-60F'])
def test_wide_unsupported_grid_is_rejected(service, temperature):
    book = workbook()
    book.active.cell(5, len(REPORT_FIELDS) + len(GUIDE_CONDITIONS) + 1, temperature)
    with pytest.raises(ValueError, match='5F increments'):
        validate(service, book)


def test_matrix_export_preserves_custom_source_fields_and_header_collisions(service, tmp_path):
    plan = validate(service, workbook())
    extra = (('Owner', 'Engineering'), ('MODEL', 'Source label'), ('Description', 'Original description'))
    item = replace(plan.equipment[0], source_metadata=tuple(sorted((*plan.equipment[0].source_metadata, *extra))))
    identifier = service.equipment.save(item)
    fid = FacilityService(service.equipment.factory).save(FacilityData('Facility', 'Station', equipment_ids=(identifier,)))
    run = CalculationService(service.equipment.factory).calculate(fid)
    report = calculation_report(run, 'Equipment rating matrix')
    path = tmp_path / 'custom.xlsx'
    export_report(report, str(path))
    book = load_workbook(path)
    sheet = book['Equipment Rating Matrix']
    column = next(cell for cell in sheet[6] if cell.value == 'Source Metadata')
    assert sheet.column_dimensions[column.column_letter].hidden
    book.close()
    data = read_sheet(path.read_bytes(), 'Equipment Rating Matrix')
    result = service.validate(data, auto_mapping(data))
    assert not result.errors and len(result.skipped) == 1
    assert result.source[0].source_metadata == item.source_metadata


def test_repeat_import_does_not_ignore_custom_fields_named_source():
    old = EquipmentData('Bus', 'Bus', cascade_id='001', id=1,
                        source_metadata=(('Source approval status', 'Pending'),))
    incoming = replace(old, id=None, source_metadata=(('Source approval status', 'Approved'),))
    new, skipped, errors = classify_import((incoming,), (old,))
    assert not new and not skipped and 'differs' in errors[0]
