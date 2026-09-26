"""Failures reproduced while reviewing the guide implementation."""
from dataclasses import replace
from decimal import Decimal, localcontext

import pytest
from sqlalchemy import event

from test_guide_workflow import context, utility_workbook, content
from facility_rating_app.database.models import EquipmentProfile, ReplacementScenario
from facility_rating_app.models.catalog import EquipmentData, FacilityData
from facility_rating_app.services.excel_service import read_sheet, SheetData, ExcelService, auto_mapping
from facility_rating_app.models.rating_profiles import ratio, relay_ratings, convert_matrix
from facility_rating_app.models.rating import RatingValue
from facility_rating_app.services.scenario_service import ScenarioService


def test_wide_import_does_not_drop_equipment_without_position():
    book = utility_workbook()
    book.active['B6'] = None
    with pytest.raises(ValueError, match='[Pp]osition'):
        read_sheet(content(book), 'Excel Export')


def test_wide_import_rejects_duplicate_metadata_headers():
    book = utility_workbook()
    book.active['X4'] = 'Voltage kV'
    book.active['X5'] = 345
    with pytest.raises(ValueError, match='[Dd]uplicate'):
        read_sheet(content(book), 'Excel Export')


@pytest.mark.parametrize('title', ['A Facility Ratings Report', 'Facility ratings (A) / (MVA)'])
def test_wide_import_requires_unambiguous_units(title):
    book = utility_workbook()
    book.active['A1'] = title
    with pytest.raises(ValueError, match='units'):
        read_sheet(content(book), 'Excel Export')


def test_fractional_specification_round_trip_is_exact(context):
    equipment = context[0]
    item = EquipmentData('CT', 'Current Transformer', voltage=Decimal(138), max_ratio='3000:5',
                         tap_ratio='2000:5', rating_factor=1.1)
    identifier = equipment.save(item)
    assert equipment.get(identifier).rating_factor == Decimal('1.1')
    assert [row.id for row in equipment.find_matches(replace(item, rating_factor=Decimal('1.1')))] == [identifier]


@pytest.mark.parametrize('change', [dict(conductor_type=123), dict(conductor_type='   '),
                                    dict(rating_unit=[]), dict(matrix_profile=[]), dict(capacity=Decimal(-1))])
def test_specification_lookup_rejects_invalid_fields(context, change):
    item = EquipmentData('Conductor', 'Conductor', voltage=Decimal(138), conductor_type='4in AL')
    with pytest.raises(ValueError):
        context[0].find_matches(replace(item, **change))


def test_ratio_normalization_does_not_depend_on_decimal_context():
    with localcontext() as ctx:
        ctx.prec = 3
        assert ratio('123456789.00:5.0') == '123456789:5'


def test_relay_overflow_is_a_validation_error():
    with pytest.raises(ValueError):
        relay_ratings(EquipmentData('Trip', 'RelayTrip', voltage=Decimal(138), relay_mva=Decimal('1e100')))


def test_saved_scenario_rejects_different_before_after_units(context):
    equipment, facilities, calculations, _ = context
    old = equipment.save(relay_ratings(EquipmentData('Old', 'RelayTrip', voltage=Decimal(138), relay_mva=Decimal(100))))
    new = equipment.save(relay_ratings(EquipmentData('New', 'RelayTrip', voltage=Decimal(138), relay_mva=Decimal(200))))
    facility = facilities.save(FacilityData('Line', 'Station', equipment_ids=(old,)))
    service = ScenarioService(calculations)
    identifier = service.save_preview(service.preview(facility, old, new))
    with equipment.factory.begin() as session:
        record = session.get(ReplacementScenario, identifier)
        snapshot = dict(record.snapshot)
        snapshot['proposed_results'] = [{**row, 'rating_unit': 'A'} for row in snapshot['proposed_results']]
        record.snapshot = snapshot
    with pytest.raises(ValueError, match='invalid'):
        service.get_history(identifier)


def test_equipment_profile_is_deleted_with_equipment(context):
    equipment = context[0]
    identifier = equipment.save(EquipmentData('Removable', 'Bus', rating_unit='MVA', matrix_profile='guide'))
    equipment.delete(identifier)
    with equipment.factory() as session:
        assert session.get(EquipmentProfile, identifier) is None


def test_invalid_profile_edit_rolls_back_existing_unit_and_ratings(context):
    equipment = context[0]
    original = relay_ratings(EquipmentData('Relay', 'RelayTrip', voltage=Decimal(138), relay_mva=Decimal(100)))
    identifier = equipment.save(original)
    saved = equipment.get(identifier)
    with pytest.raises(ValueError):
        equipment.save(replace(saved, rating_unit='A', rating_factor=Decimal(-1)))
    assert equipment.get(identifier) == saved


def test_normalized_import_inherits_explicit_unit_across_group_rows(context):
    sheet = SheetData(('Equipment Name', 'Equipment Type', 'Temperature', 'Rating: NORMAL_DAY', 'Rating Unit', 'Matrix Profile'),
                      (('Bus', 'Bus', 130, 100, 'MVA', 'guide'), ('Bus', 'Bus', 125, 110, None, None)), 2)
    plan = ExcelService(context[0]).validate(sheet, auto_mapping(sheet))
    assert not plan.errors
    assert len(plan.equipment) == 1
    assert plan.equipment[0].rating_unit == 'MVA'
    assert plan.equipment[0].matrix_profile == 'guide'
    assert len(plan.equipment[0].ratings) == 2


@pytest.mark.parametrize('field', ['Rating Unit', 'Matrix Profile'])
def test_zero_unit_or_profile_is_not_silently_defaulted(context, field):
    sheet = SheetData(('Equipment Name', 'Equipment Type', field), (('Bus', 'Bus', 0),), 2)
    plan = ExcelService(context[0]).validate(sheet, auto_mapping(sheet))
    assert plan.errors


def test_ct_lookup_rejects_whitespace_only_required_ratio(context):
    with pytest.raises(ValueError, match='tap ratio'):
        context[0].find_matches(EquipmentData('CT', 'Current Transformer', voltage=Decimal(138),
            max_ratio='3000:5', tap_ratio='   ', rating_factor=Decimal('1.5')))


def test_matrix_conversion_overflow_is_a_validation_error():
    rows = (RatingValue(Decimal(130), 'NORMAL', Decimal('1e100')),)
    with pytest.raises(ValueError):
        convert_matrix(rows, 'A', 'MVA', 138)


def test_profile_reads_are_batched(context):
    equipment, _, _, engine = context
    for number in range(6):
        equipment.save(EquipmentData(f'Item {number}', 'Bus', rating_unit='MVA'))
    queries = []
    def capture(connection, cursor, statement, parameters, execution_context, many):
        if statement.startswith('SELECT') and 'equipment_profile' in statement:
            queries.append(statement)
    event.listen(engine, 'before_cursor_execute', capture)
    try:
        assert len(equipment.list_equipment()) == 6
    finally:
        event.remove(engine, 'before_cursor_execute', capture)
    assert len(queries) == 1


def test_model_validation_imports_no_services_database_or_gui():
    import subprocess
    import sys
    result = subprocess.run([sys.executable, '-c',
        'import sys; import facility_rating_app.models.calculation_validation; '
        'assert not any(name.startswith(("facility_rating_app.services", "facility_rating_app.database", '
        '"facility_rating_app.gui", "PySide6", "sqlalchemy")) for name in sys.modules)'],
        text=True, capture_output=True)
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize('kind, expected', [('OilBreaker', 'breaker'), ('BushingCT', 'ct'),
    ('TubularBus', 'conductor'), ('RectangularBus', 'conductor'), ('ConductorOvhd', 'conductor')])
def test_report_equipment_types_use_specification_rules(kind, expected):
    from facility_rating_app.models.rating_profiles import equipment_kind, validate_profile
    assert equipment_kind(kind) == expected
    with pytest.raises(ValueError, match='Required specifications'):
        validate_profile(EquipmentData('Position', kind, voltage=Decimal(138)), require_specs=True)


@pytest.mark.parametrize('category', [123, '', '  ', ' BREAKER'])
def test_engine_rejects_invalid_category(category):
    from facility_rating_app.models.rating import EquipmentReference, EquipmentMatrix
    from facility_rating_app.services.rating_engine import RatingEngine
    with pytest.raises(ValueError, match='category'):
        RatingEngine().calculate((EquipmentMatrix(EquipmentReference(1, 'Breaker', category=category), ()),))


def test_scenario_category_survives_save_and_apply(context):
    equipment, facilities, calculations, _ = context
    old = equipment.save(relay_ratings(EquipmentData('Old', 'RelayTrip', category='LOAD RELAY',
        voltage=Decimal(138), relay_mva=Decimal(100))))
    new = equipment.save(relay_ratings(EquipmentData('New', 'RelayTrip', category='NEW RELAY',
        voltage=Decimal(138), relay_mva=Decimal(200))))
    facility = facilities.save(FacilityData('Line', 'Station', equipment_ids=(old,)))
    service = ScenarioService(calculations)
    preview = service.preview(facility, old, new)
    saved = service.get_history(service.save_preview(preview))
    assert saved.scenario == preview
    assert saved.scenario.points[0].current.limiting_equipment[0].category == 'LOAD RELAY'
    assert saved.scenario.points[0].proposed.limiting_equipment[0].category == 'NEW RELAY'
    applied = service.apply(preview)
    assert applied.inputs.facility.equipment_ids == (new,)
    assert calculations.get(applied.id) == applied
    assert applied.results[0].limiting_equipment[0].category == 'NEW RELAY'
