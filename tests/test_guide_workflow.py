from dataclasses import replace
from decimal import Decimal
from io import BytesIO

import pytest
from openpyxl import Workbook, load_workbook
from sqlalchemy import text

from facility_rating_app.config.constants import GUIDE_CONDITIONS, CONDITION_LABELS
from facility_rating_app.database.database import create_sqlite_engine, initialize_database, session_factory
from facility_rating_app.database.calculation_snapshot import encode_inputs, decode_inputs
from facility_rating_app.models.catalog import EquipmentData, FacilityData
from facility_rating_app.models.rating import RatingValue
from facility_rating_app.services.equipment_service import EquipmentService
from facility_rating_app.services.facility_service import FacilityService
from facility_rating_app.services.calculation_service import CalculationService
from facility_rating_app.services.scenario_service import ScenarioService
from facility_rating_app.services.excel_service import ExcelService, read_sheet, auto_mapping
from facility_rating_app.models.rating_profiles import relay_ratings, amps_to_mva
from facility_rating_app.services.report_service import calculation_report
from facility_rating_app.services.report_export import export_report


@pytest.fixture
def context(tmp_path):
    engine = create_sqlite_engine(tmp_path / 'guide.sqlite3')
    initialize_database(engine)
    factory = session_factory(engine)
    yield EquipmentService(factory), FacilityService(factory), CalculationService(factory), engine
    engine.dispose()


def utility_workbook():
    book = Workbook()
    sheet = book.active
    sheet.title = 'Excel Export'
    sheet['A1'] = 'Approved Facility Ratings Report (MVA)'
    sheet['A2'] = 'Test facility'
    for col, label in enumerate(('Location', 'Position', 'Equip Type', 'Voltage kV', 'Max Ratio', 'Tap Ratio', 'CT Rating Factor'), 1):
        sheet.cell(4, col, label)
    conditions = [c for c in GUIDE_CONDITIONS if 'STE_2H' not in c]
    for col, (temp, condition) in enumerate(((t, c) for t in (130, 125) for c in conditions), 8):
        sheet.cell(3, col, f'{temp}F')
        sheet.cell(4, col, CONDITION_LABELS[condition])
        sheet.cell(5, col, 100 if condition.endswith('DAY') else 200)
        sheet.cell(6, col, 80 if condition.endswith('DAY') else 180)
    for row in (5, 6):
        for col, value in enumerate(('Station', 'Same position', 'BreakerBushingCT', 138, '2000:5\'', '1200:5', 1.5), 1):
            sheet.cell(row, col, value)
    sheet.cell(6, 23).value = None
    return book


def content(book):
    buffer = BytesIO()
    book.save(buffer)
    return buffer.getvalue()


def import_utility(equipment, book=None):
    data = read_sheet(content(book or utility_workbook()), 'Excel Export')
    service = ExcelService(equipment)
    plan = service.validate(data, auto_mapping(data))
    assert not plan.errors
    return service.insert(plan), plan, data


def test_wide_import_preserves_day_night_identity_and_missing_values(context):
    equipment, facilities, calculations, _ = context
    ids, plan, data = import_utility(equipment)
    assert len(ids) == 2  # Distinct source rows must not merge same-position equipment.
    assert data.source_rows == (5, 5, 6, 6)
    assert len(plan.warnings) == 1  # One absent source cell.
    first = equipment.get(ids[0])
    assert first.rating_unit == 'MVA'
    assert first.max_ratio == '2000:5'
    facility = facilities.save(FacilityData('Line', 'Station', equipment_ids=ids))
    run = calculations.calculate(facility)
    assert run.conditions == GUIDE_CONDITIONS
    assert len(run.results) == 304
    points = {(r.temperature_f, r.condition): r for r in run.results}
    assert points[130, 'NORMAL_DAY'].facility_rating == 80
    assert points[130, 'NORMAL_NIGHT'].facility_rating == 180
    assert not any('STE_2H' in c for c in run.conditions)
    assert points[125, 'LD_15M_NIGHT'].missing_equipment[0].id == ids[1]
    assert calculations.get(run.id) == run


@pytest.mark.parametrize('unit', ['A', 'MVA'])
def test_category_report_with_seasonal_headers_and_explicit_units(context, unit):
    book = utility_workbook()
    sheet = book.active
    sheet['A1'] = 'Approved Ratings report'
    sheet['B4'] = 'Equip Category'
    sheet['A6'] = 'Other station'
    sheet['D4'] = 'VoltageKV'
    for cell in sheet[3]:
        if cell.value:
            cell.value = cell.value.replace('130F', '95F (Summer)').replace('125F', '60F (Light Load)')
    source = content(book)
    default_data = read_sheet(source, sheet.title)
    assert default_data.rows[0][default_data.headers.index('Rating Unit')] == 'MVA'
    data = read_sheet(source, sheet.title, rating_unit=unit)
    service = ExcelService(context[0])
    plan = service.validate(data, auto_mapping(data))
    assert not plan.errors
    assert len(plan.equipment) == 2
    assert plan.equipment[0].name == 'Same position'
    assert plan.equipment[0].category == 'Same position'
    assert plan.equipment[0].rating_unit == unit
    assert plan.equipment[0].voltage == 138
    assert {r.temperature_f for r in plan.equipment[0].ratings} == {95, 60}
    assert len(plan.warnings) == 1
    ids = service.insert(plan)
    assert len(ids) == 2
    facility = context[1].save(FacilityData('Category test', 'Station', equipment_ids=ids))
    run = context[2].calculate(facility)
    point = next(r for r in run.results if r.temperature_f == 95 and r.condition == 'NORMAL_DAY')
    assert point.limiting_equipment[0].category == 'Same position'
    assert context[2].get(run.id) == run
    assert any('Same position' in row[3] for row in calculation_report(run).rows)


def test_conversion_rounds_results_without_rounding_factor():
    from facility_rating_app.models.rating_profiles import convert_matrix
    rows = (RatingValue(Decimal(130), 'NORMAL', Decimal(1000)),)
    assert amps_to_mva(1000, 138) == 239
    assert amps_to_mva(1003, 138) == 240
    assert convert_matrix(rows, 'A', 'MVA', 138)[0].rating_value == 239
    reverse = (RatingValue(Decimal(130), 'NORMAL', Decimal(239)),)
    assert convert_matrix(reverse, 'MVA', 'A', 138)[0].rating_value == 1000
    assert convert_matrix(rows, 'A', 'A', 138) == rows


def test_explicit_unit_cannot_override_conflicting_title():
    with pytest.raises(ValueError, match='conflicts'):
        read_sheet(content(utility_workbook()), 'Excel Export', rating_unit='A')


def test_retired_two_hour_columns_are_excluded(context):
    book = utility_workbook()
    book.active['X3'] = '130F'
    book.active['X4'] = 'STE (2Hr) Day'
    book.active['X5'] = 1
    _, plan, data = import_utility(context[0], book)
    assert not any('STE_2H' in header for header in data.headers)
    assert not any('STE_2H' in r.condition for item in plan.equipment for r in item.ratings)


def test_category_is_distinct_from_name_and_code_in_saved_results(context):
    equipment, facilities, calculations, _ = context
    identifier = equipment.save(EquipmentData('Position 1', 'OilBreaker', code='BR-01', category='BREAKER',
        voltage=Decimal(138), matrix_profile='guide',
        ratings=(RatingValue(Decimal(130), 'NORMAL_DAY', Decimal(1000)),)))
    facility = facilities.save(FacilityData('Category facility', 'Station', equipment_ids=(identifier,)))
    run = calculations.calculate(facility)
    ref = run.results[0].limiting_equipment[0]
    assert ref.label == 'BR-01 (BREAKER)'
    assert 'BR-01 (BREAKER)' in calculation_report(run).rows[0][3]
    assert calculations.get(run.id) == run


@pytest.mark.parametrize('problem', ['formula', 'duplicate', 'unit', 'condition'])
def test_wide_import_rejects_ambiguous_sources(context, problem):
    book = utility_workbook()
    sheet = book.active
    if problem == 'formula':
        sheet['H5'] = '=1+2'
    elif problem == 'duplicate':
        sheet['I4'] = sheet['H4'].value
    elif problem == 'unit':
        sheet['A1'] = 'Ratings (MVA) and (A)'
    else:
        sheet['H4'] = 'Unknown duration'
    with pytest.raises(ValueError):
        read_sheet(content(book), 'Excel Export')
    assert context[0].list_equipment() == []


def test_guide_export_round_trip_preserves_specs_units_and_profiles(context, tmp_path):
    equipment, _, _, _ = context
    ids, _, _ = import_utility(equipment)
    source = equipment.get(ids[0])
    path = tmp_path / 'roundtrip.xlsx'
    service = ExcelService(equipment)
    service.export(str(path), [source])
    sheet = read_sheet(path.read_bytes(), 'Equipment')
    plan = service.validate(sheet, auto_mapping(sheet))
    assert not plan.errors
    restored = plan.equipment[0]
    assert replace(source, id=None, ratings=tuple(sorted(source.ratings, key=lambda r: (r.temperature_f, r.condition)))) == replace(
        restored, ratings=tuple(sorted(restored.ratings, key=lambda r: (r.temperature_f, r.condition))))


def test_relay_generation_uses_supplied_rules(context):
    equipment = context[0]
    thermal = relay_ratings(EquipmentData('Thermal', 'RelayThermal', voltage=Decimal(138), capacity=Decimal(2000)))
    assert len(thermal.ratings) == 304
    assert thermal.rating_unit == 'MVA'
    assert thermal.ratings[0].rating_value == Decimal('478')
    assert {r.rating_value for r in thermal.ratings} == {Decimal(478)}
    trip = relay_ratings(EquipmentData('Trip', 'RelayTrip', voltage=Decimal(138), relay_mva=Decimal(500)))
    assert all(r.rating_value == 500 for r in trip.ratings)
    assert equipment.get(equipment.save(trip)).relay_mva == 500
    with pytest.raises(ValueError, match='Required specifications'):
        relay_ratings(EquipmentData('Thermal', 'RelayThermal'))
    with pytest.raises(ValueError, match='positive'):
        relay_ratings(EquipmentData('Thermal', 'RelayThermal', voltage=Decimal(0), capacity=Decimal(2000)))


def test_spec_matching_requires_exact_ct_parameters_and_supports_type_aliases(context):
    equipment = context[0]
    base = EquipmentData('CT', 'BreakerBushingCT', voltage=Decimal(138), max_ratio='3000:5',
                         tap_ratio='2000:5', rating_factor=Decimal('1.5'))
    wanted = equipment.save(base)
    equipment.save(replace(base, name='Different tap', tap_ratio='1200:5'))
    matches = equipment.find_matches(replace(base, equipment_type='Current Transformer', max_ratio='3000.0:5'))
    assert [item.id for item in matches] == [wanted]
    with pytest.raises(ValueError, match='tap ratio'):
        equipment.find_matches(replace(base, tap_ratio=None))
    line = EquipmentData('Trap', 'LineTrap', voltage=Decimal(138), capacity=Decimal(3000))
    wanted = equipment.save(line)
    equipment.save(replace(line, capacity=Decimal(2000)))
    assert [item.id for item in equipment.find_matches(replace(line, equipment_type='Line Trap'))] == [wanted]


def test_mixed_unit_scenario_keeps_preview_apply_and_history_consistent(context):
    equipment, facilities, calculations, _ = context
    old = equipment.save(EquipmentData('A source', 'LineTrap', voltage=Decimal(138), matrix_profile='guide',
        ratings=tuple(RatingValue(Decimal(130), c, Decimal(1000)) for c in GUIDE_CONDITIONS)))
    new = equipment.save(relay_ratings(EquipmentData('MVA source', 'RelayTrip', voltage=Decimal(138), relay_mva=Decimal(300))))
    facility = facilities.save(FacilityData('Mixed', 'Station', equipment_ids=(old,)))
    service = ScenarioService(calculations)
    preview = service.preview(facility, old, new)
    assert preview.points[0].current.rating_unit == 'MVA'
    assert preview.points[0].current.facility_rating == amps_to_mva(1000, 138)
    saved = service.save_preview(preview)
    assert service.get_history(saved).scenario == preview
    after = service.apply(preview)
    assert after.results == tuple(p.proposed for p in preview.points)
    before = calculations.get(calculations.list_history(facility)[1].id)
    assert before.results == tuple(p.current for p in preview.points)
    equipment.save(replace(equipment.get(new), relay_mva=Decimal(400)))
    assert service.get_history(saved).scenario == preview


def test_missing_voltage_blocks_mixed_unit_conversion(context):
    equipment, facilities, calculations, _ = context
    ids = (equipment.save(EquipmentData('A source', 'Bus')),
           equipment.save(EquipmentData('MVA source', 'Bus', rating_unit='MVA')))
    facility = facilities.save(FacilityData('Mixed', 'Station', equipment_ids=ids))
    with pytest.raises(ValueError, match='voltage'):
        calculations.calculate(facility)
    assert calculations.list_history(facility) == ()


def test_final_report_layout_has_eight_conditions(context, tmp_path):
    equipment, facilities, calculations, _ = context
    ids, _, _ = import_utility(equipment)
    facility = facilities.save(FacilityData('Test facility', 'Station', equipment_ids=ids))
    run = calculations.calculate(facility)
    report = calculation_report(run, 'Final facility rating format')
    assert len(report.rows) == 38 and len(report.headers) == 9
    assert report.rows[0][1:4] == (Decimal(80), Decimal(80), Decimal(80))
    path = tmp_path / 'final.xlsx'
    export_report(report, str(path))
    book = load_workbook(path)
    sheet = book['Final Facility Rating']
    assert sheet['B2'].value == 'Test facility'
    assert sheet['C3'].value == 'Norm Day'
    assert sheet['J3'].value == 'LD (15Min) Night'
    assert sheet['E4'].value == 80
    assert sheet['B11'].value == '95F (Summer)'
    assert sheet['B18'].value == '60F (Light Load)'
    assert sheet['B20'].value == '50F (Winter)'
    assert sheet['B41'].value == '-55F'
    assert sheet.freeze_panes == 'C4'
    book.close()


def test_additive_database_upgrade_and_old_snapshot_defaults(context):
    equipment, facilities, calculations, engine = context
    old = equipment.save(EquipmentData('Legacy', 'Bus', ratings=(RatingValue(Decimal(130), 'NORMAL', Decimal(1200)),)))
    with engine.begin() as connection:
        connection.execute(text('DROP TABLE equipment_profile'))
    initialize_database(engine)
    assert equipment.get(old).rating_unit == 'A'
    facility = facilities.save(FacilityData('Old', 'Station', equipment_ids=(old,)))
    run = calculations.calculate(facility)
    assert len(run.results) == 152 and run.results[0].facility_rating == 1200
    encoded = encode_inputs(run.inputs)
    for field in ('rating_unit', 'max_ratio', 'tap_ratio', 'rating_factor', 'conductor_type', 'relay_mva', 'matrix_profile', 'category'):
        encoded['equipment'][0].pop(field)
    assert decode_inputs(encoded) == run.inputs


def test_empty_guide_profile_still_evaluates_eight_conditions(context):
    equipment, facilities, calculations, _ = context
    identifier = equipment.save(EquipmentData('Missing', 'LineTrap', matrix_profile='guide', rating_unit='MVA'))
    facility = facilities.save(FacilityData('Line', 'Station', equipment_ids=(identifier,)))
    run = calculations.calculate(facility)
    assert len(run.results) == 304
    assert all(point.facility_rating is None for point in run.results)


def test_guide_amp_source_uses_equipment_voltage_and_no_legacy_condition_mapping(context):
    equipment, facilities, calculations, _ = context
    guide = equipment.save(EquipmentData('Amp guide', 'LineTrap', voltage=Decimal(138), matrix_profile='guide',
        ratings=(RatingValue(Decimal(130), 'NORMAL_DAY', Decimal(1000)),)))
    facility = facilities.save(FacilityData('Line', 'Station', voltage=Decimal(345), equipment_ids=(guide,)))
    run = calculations.calculate(facility)
    assert run.results[0].rating_unit == 'MVA'
    assert run.results[0].facility_rating == amps_to_mva(1000, 138)
    legacy = equipment.save(EquipmentData('Legacy', 'LineTrap', voltage=Decimal(138),
        ratings=(RatingValue(Decimal(130), 'NORMAL', Decimal(1000)),)))
    facilities.save(replace(facilities.get(facility), equipment_ids=(guide, legacy)))
    assert calculations.calculate(facility).results[0].facility_rating is None
    facilities.save(replace(facilities.get(facility), equipment_ids=(legacy,)))
    with pytest.raises(ValueError, match='day/night'):
        calculation_report(calculations.calculate(facility), 'Final facility rating format')
