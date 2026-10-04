from dataclasses import replace
from datetime import date
from decimal import Decimal as D

import pytest
from openpyxl import Workbook, load_workbook

from facility_rating_app.database.database import create_sqlite_engine, initialize_database, session_factory
from facility_rating_app.models.catalog import EquipmentData
from facility_rating_app.models.rating import RatingValue
from facility_rating_app.services.equipment_service import EquipmentService
from facility_rating_app.services.excel_service import ExcelService, auto_mapping, read_workbook, read_sheet


@pytest.fixture
def service(tmp_path):
    engine = create_sqlite_engine(tmp_path / 'excel.db')
    initialize_database(engine)
    yield ExcelService(EquipmentService(session_factory(engine)))
    engine.dispose()


def sheet(tmp_path, rows, headers=None):
    book = Workbook()
    book.active.append(headers or ['Equipment Name', 'Equipment Type', 'Equipment Code', 'Temperature', 'Normal', 'LTE'])
    for row in rows:
        book.active.append(row)
    path = tmp_path / 'input.xlsx'
    book.save(path)
    book.close()
    content, names = read_workbook(str(path))
    return read_sheet(content, names[0])


def test_grouping_missing_zero_and_no_insert_until_confirmation(service, tmp_path):
    data = sheet(tmp_path, [['Bus', 'Bus', '001', 90, 0, None], ['Bus', 'Bus', '001', 100, 800, 900]])
    plan = service.validate(data, auto_mapping(data))
    assert not plan.errors
    assert len(plan.equipment) == 1
    assert plan.equipment[0].code == '001'
    assert len(plan.equipment[0].ratings) == 3
    assert plan.equipment[0].ratings[0].rating_value == 0
    assert plan.warnings
    assert not service.equipment.list_equipment()
    ids = service.insert(plan)
    assert len(ids) == 1
    assert len(service.equipment.get(ids[0]).ratings) == 3


@pytest.mark.parametrize('rows, message', [
    ([['Bus', 'Bus', 'A', 90, -1]], 'nonnegative'),
    ([['Bus', 'Bus', 'A', 90, 'NaN']], 'finite'),
    ([['Bus', 'Bus', 'A', 90, 'Infinity']], 'finite'),
    ([['Bus', 'Bus', 'A', None, 20]], 'temperature'),
    ([['Bus', 'Bus', 'A', 90, 10], ['Bus', 'Bus', 'A', 90, 11]], 'Duplicate'),
    ([['Bus', 'Bus', 'A', 90, 10], ['Other', 'Bus', 'A', 95, 11]], 'Conflicting'),
    ([['Bus', None, 'A', 90, 10]], 'required'),
    ([['Bus', 'Bus', 'A', 90, '=1+2']], 'Formula'),
    ([['Bus', 'Bus', 'A', 90, '1.0000001']], 'rounding'),
])
def test_invalid_rows_block_entire_import(service, tmp_path, rows, message):
    data = sheet(tmp_path, rows)
    plan = service.validate(data, auto_mapping(data))
    assert plan.errors and any(message.casefold() in e.casefold() for e in plan.errors), plan.errors
    assert any('Row 2' in e or 'Row 3' in e for e in plan.errors)
    with pytest.raises(ValueError):
        service.insert(plan)
    assert not service.equipment.list_equipment()


def test_reordered_columns_and_unrelated_formulas(service, tmp_path):
    data = sheet(tmp_path, [['=SUM(1,2)', 'NA', 100, 'Bus', '001', 80]],
                 ['Ignore me', 'Equipment Name', 'Normal', 'Equipment Type', 'Equipment Code', 'Temperature'])
    plan = service.validate(data, auto_mapping(data))
    assert not plan.errors
    assert plan.equipment[0].name == 'NA'
    assert plan.equipment[0].ratings[0].rating_value == 100


def test_mapping_validation(service, tmp_path):
    data = sheet(tmp_path, [['Bus', 'Bus']])
    assert service.validate(data, {}).errors
    assert service.validate(data, {'name': 0, 'equipment_type': 0}).errors
    assert service.validate(data, {'name': 0, 'equipment_type': 999}).errors


def test_atomic_import_race_rolls_back_all(service, tmp_path):
    data = sheet(tmp_path, [['First', 'Bus', 'A'], ['Second', 'Bus', 'B']])
    plan = service.validate(data, auto_mapping(data))
    assert not plan.errors
    service.equipment.save(EquipmentData('Existing', 'Bus', 'B'))
    with pytest.raises(ValueError):
        service.insert(plan)
    assert [r.code for r in service.equipment.list_equipment()] == ['B']
    assert service.validate(data, auto_mapping(data)).errors


def test_export_roundtrip_metadata_ratings_and_literal_formulas(service, tmp_path):
    records = [EquipmentData('=literal', 'Bus', '001', D('138.5'), D('123.25'), 'NA', 'Model', 'Description',
                            date(2020, 1, 2), (RatingValue(D(90), 'NORMAL', D('1234567890.123456')),
                                              RatingValue(D(90), 'CUSTOM', D(0)))),
               EquipmentData('Same', 'Bus'), EquipmentData('Same', 'Bus')]
    path = tmp_path / 'export.xlsx'
    service.export(str(path), records)
    book = load_workbook(path)
    assert book['Equipment']['A2'].data_type == 's'
    assert book['Equipment']['G2'].value == '1234567890.123456'
    assert book['Equipment'].freeze_panes == 'A2'
    book.close()
    content, names = read_workbook(str(path))
    data = read_sheet(content, names[0])
    plan = service.validate(data, auto_mapping(data))
    assert not plan.errors, plan.errors
    assert len(plan.equipment) == 3
    for actual, expected in zip(plan.equipment, records):
        assert replace(actual, ratings=()) == replace(expected, ratings=())
        assert set(actual.ratings) == set(expected.ratings)
    service.insert(plan)


def test_template_has_no_fake_equipment(service, tmp_path):
    path = tmp_path / 'template.xlsx'
    service.export(str(path))
    content, names = read_workbook(str(path))
    assert names == ('Equipment', 'Instructions')
    data = read_sheet(content, 'Equipment')
    assert not data.rows
    assert 'NORMAL' in auto_mapping(data)
    assert service.validate(data, auto_mapping(data)).errors


def test_header_offset_and_workbook_snapshot(service, tmp_path):
    book = Workbook()
    book.create_sheet('Data')
    book['Data'].append(['Report metadata'])
    book['Data'].append(['Equipment Name', 'Equipment Type'])
    book['Data'].append(['Bus', None])
    path = tmp_path / 'offset.xlsx'
    book.save(path)
    book.close()
    content, names = read_workbook(str(path))
    path.unlink()
    data = read_sheet(content, names[1], 2)
    assert 'Row 3' in service.validate(data, auto_mapping(data)).errors[0]


def test_bad_workbook_and_legacy_extension(tmp_path):
    path = tmp_path / 'bad.xlsx'
    path.write_text('invalid')
    with pytest.raises(ValueError, match='Cannot read'):
        read_workbook(str(path))
    with pytest.raises(ValueError, match='legacy'):
        read_workbook(str(tmp_path / 'file.xls'))


def test_custom_condition_named_like_metadata_roundtrips(service, tmp_path):
    path = tmp_path / 'custom.xlsx'
    item = EquipmentData('Bus', 'Bus', ratings=(RatingValue(D(80), 'name', D(42)),))
    service.export(str(path), [item])
    content, _ = read_workbook(str(path))
    data = read_sheet(content, 'Equipment')
    plan = service.validate(data, auto_mapping(data))
    assert not plan.errors
    assert plan.equipment == (item,)


def test_duplicate_condition_alias_is_reported_before_insert(service, tmp_path):
    data = sheet(tmp_path, [['Bus', 'Bus', 80, 10, 11]],
                 ['Equipment Name', 'Equipment Type', 'Temperature', 'Normal', 'Rating: NORMAL'])
    assert 'more than once' in service.validate(data, auto_mapping(data)).errors[0]


def test_validation_checks_rows_beyond_preview(service, tmp_path):
    data = sheet(tmp_path, [[f'Bus {i}', 'Bus', f'C{i}', 80, 10] for i in range(60)] +
                 [['Bad', 'Bus', 'BAD', 80, -1]])
    plan = service.validate(data, auto_mapping(data))
    assert any('Row 62' in error for error in plan.errors)
    assert not service.equipment.list_equipment()


def test_incorrect_cached_dimensions_do_not_truncate_import(service, tmp_path):
    from io import BytesIO
    from zipfile import ZipFile, ZIP_DEFLATED
    import re
    path = tmp_path / 'dimensions.xlsx'
    service.export(str(path), [EquipmentData('Bus', 'Bus', ratings=(RatingValue(D(90), 'NORMAL', D(123)),)),
                               EquipmentData('Second', 'Bus')])
    original = path.read_bytes()
    rewritten = BytesIO()
    with ZipFile(BytesIO(original)) as source, ZipFile(rewritten, 'w', ZIP_DEFLATED) as target:
        for entry in source.infolist():
            content = source.read(entry.filename)
            if entry.filename == 'xl/worksheets/sheet1.xml':
                content = re.sub(rb'<dimension ref="[^"]+"', b'<dimension ref="A1:A1"', content)
            target.writestr(entry, content)
    data = read_sheet(rewritten.getvalue(), 'Equipment')
    plan = service.validate(data, auto_mapping(data))
    assert not plan.errors
    assert len(plan.equipment) == 2
    assert plan.equipment[0].ratings[0].rating_value == 123


@pytest.mark.parametrize('installed', [date(1899, 12, 31), date(1900, 1, 1), date(1800, 1, 1)])
def test_installation_date_roundtrip(service, tmp_path, installed):
    path = tmp_path / 'dates.xlsx'
    service.export(str(path), [EquipmentData('Bus', 'Bus', installation_date=installed)])
    content, _ = read_workbook(str(path))
    data = read_sheet(content, 'Equipment')
    plan = service.validate(data, auto_mapping(data))
    assert not plan.errors, plan.errors
    assert plan.equipment[0].installation_date == installed


def test_validation_rejects_condition_whitespace_before_insert(service, tmp_path):
    data = sheet(tmp_path, [['Bus', 'Bus', 'A', 90, 10]])
    mapping = auto_mapping(data)
    mapping['rating: CUSTOM '] = mapping.pop('NORMAL')
    assert service.validate(data, mapping).errors


def test_export_failure_preserves_existing_destination(service, tmp_path):
    path = tmp_path / 'existing.xlsx'
    path.write_bytes(b'existing workbook')
    with pytest.raises(ValueError, match='character cell limit'):
        service.export(str(path), [EquipmentData('Bus', 'Bus', description='a' * 32768)])
    assert path.read_bytes() == b'existing workbook'


def test_imported_ratings_flow_through_facility_calculation_and_history(service, tmp_path):
    from facility_rating_app.models.catalog import FacilityData
    from facility_rating_app.services.facility_service import FacilityService
    from facility_rating_app.services.calculation_service import CalculationService
    from facility_rating_app.services.rating_engine import RatingEngine
    data = sheet(tmp_path, [['First', 'Bus', 'A', 90, 0, 100], ['Second', 'Bus', 'B', 90, 0, None]])
    ids = service.insert(service.validate(data, auto_mapping(data)))
    factory = service.equipment.factory
    facility = FacilityService(factory).save(FacilityData('Facility', 'Station', equipment_ids=ids))
    calculations = CalculationService(factory, RatingEngine(temperatures=(D(90),), conditions=('NORMAL', 'LTE'), rating_unit='MVA'))
    run = calculations.calculate(facility)
    normal, lte = run.results
    assert normal.rating_unit == 'MVA'
    assert normal.facility_rating == 0
    assert {ref.id for ref in normal.limiting_equipment} == set(ids)
    assert lte.facility_rating is None
    assert [ref.id for ref in lte.missing_equipment] == [ids[1]]
    assert calculations.get(run.id) == run
