from dataclasses import replace
from decimal import Decimal
import pytest
from test_excel_service import service
from facility_rating_app.models.catalog import EquipmentData, FacilityData
from facility_rating_app.models.rating import RatingValue
from facility_rating_app.models.import_identity import classify_import
from facility_rating_app.services.excel_service import SheetData, auto_mapping
from facility_rating_app.services.facility_service import FacilityService


def source(location='Station', rating=100):
    return SheetData(('Equipment Name', 'Equipment Type', 'Equipment Category', 'Location', 'Temperature', 'Normal'),
                     (('Breaker', 'OilBreaker', 'BREAKER', location, 130, rating),), 2)


def plan(service, data=None):
    data = data or source()
    return service.validate(data, auto_mapping(data))


def test_reimport_skips_existing_without_changing_assignments(service):
    ids = service.insert(plan(service))
    facilities = FacilityService(service.equipment.factory)
    fid = facilities.save(FacilityData('Line', 'Station', equipment_ids=ids))
    again = plan(service)
    assert not again.errors and not again.equipment
    assert len(again.skipped) == 1
    assert service.insert(again) == ()
    assert len(service.equipment.list_equipment()) == 1
    assert facilities.get(fid).equipment_ids == ids


def test_changed_match_blocks_batch(service):
    service.insert(plan(service))
    changed = plan(service, source(rating=200))
    assert changed.errors and 'differs' in changed.errors[0]
    with pytest.raises(ValueError):
        service.insert(changed)
    assert service.equipment.list_equipment()[0].ratings[0].rating_value == 100


def test_identity_normalizes_case_and_spaces_but_separates_locations(service):
    service.insert(plan(service))
    assert len(plan(service, source('  STATION  ')).skipped) == 1
    assert len(service.insert(plan(service, source('Other station')))) == 1


def test_commit_rechecks_matching_records(service):
    pending = plan(service)
    service.insert(plan(service))
    assert service.insert(pending) == ()
    skipped = plan(service)
    existing = service.equipment.list_equipment()[0]
    service.equipment.save(replace(existing, capacity=Decimal(2000)))
    with pytest.raises(ValueError, match='differs'):
        service.insert(skipped)


def test_existing_duplicates_are_ambiguous(service):
    service.insert(plan(service))
    item = service.equipment.list_equipment()[0]
    service.equipment.save(replace(item, id=None))
    result = plan(service)
    assert any('multiple existing' in error for error in result.errors)


def test_old_utility_import_is_recognized_without_rewriting(service):
    old = EquipmentData('BREAKER', 'OilBreaker', description='Station',
        ratings=(RatingValue(Decimal(130), 'NORMAL', Decimal(100)),))
    service.equipment.save(old)
    incoming = replace(old, location='Station', category='BREAKER')
    new, skipped, errors = classify_import((incoming,), service.equipment.list_equipment())
    assert not new and not errors and len(skipped) == 1


def test_missing_location_does_not_collapse_unrelated_records():
    item = EquipmentData('Breaker', 'OilBreaker', category='BREAKER')
    new, skipped, errors = classify_import((item,), (replace(item, id=1),))
    assert new == (item,) and not skipped and not errors


def test_same_name_at_different_locations_remains_separate(service):
    data = source()
    second = source('Other station')
    data = replace(data, rows=data.rows + second.rows)
    result = plan(service, data)
    assert not result.errors and len(result.equipment) == 2


def test_duplicate_source_identity_is_not_inserted_twice():
    item = EquipmentData('Breaker', 'OilBreaker', category='BREAKER', location='Station')
    new, skipped, errors = classify_import((item, replace(item, name='Other')), ())
    assert errors and 'duplicate Location' in errors[0]


def test_location_and_category_survive_export_roundtrip(service, tmp_path):
    ids = service.insert(plan(service))
    record = service.equipment.get(ids[0])
    path = tmp_path / 'roundtrip.xlsx'
    service.export(str(path), [record])
    from facility_rating_app.services.excel_service import read_workbook, read_sheet
    content, sheets = read_workbook(str(path))
    again = plan(service, read_sheet(content, sheets[0]))
    assert not again.errors and len(again.skipped) == 1
