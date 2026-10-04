from dataclasses import replace
from decimal import Decimal
import sqlite3
import pytest
from sqlalchemy import CheckConstraint, MetaData, select, func
from sqlalchemy.schema import CreateTable
from test_excel_service import service
from test_replica_import import workbook, read
from facility_rating_app.services.excel_service import auto_mapping
from facility_rating_app.services.facility_service import FacilityService
from facility_rating_app.services.calculation_service import CalculationService
from facility_rating_app.services.scenario_service import ScenarioService
from facility_rating_app.models.catalog import EquipmentData, FacilityData
from facility_rating_app.database.models import Facility, FacilityCalculation, ReplacementScenario
from facility_rating_app.database.database import initialize_database


def plan(service):
    sheet = read(workbook())
    return service.validate(sheet, auto_mapping(sheet))


def reviewed_target(facilities, fid):
    return next(item for item in facilities.list_for_review() if item.facility.id == fid)


def test_report_creates_facility_with_all_imported_equipment(service):
    reviewed = plan(service)
    assert reviewed.facility_name == 'Test facility'
    result = service.insert_facility(reviewed, reviewed.facility_name)
    facility = FacilityService(service.equipment.factory).get(result.facility_id)
    assert facility.name == 'Test facility' and facility.substation == ''
    assert facility.voltage == Decimal(138)
    assert len(facility.equipment_ids) == 3
    assert set(facility.equipment_ids) == set(result.equipment_ids) == set(result.created_ids)
    calculations = CalculationService(service.equipment.factory)
    run = calculations.calculate(facility.id)
    assert calculations.get(run.id).inputs.facility.substation == ''
    scenario_service = ScenarioService(calculations)
    preview = scenario_service.preview_changes(facility.id, ((facility.equipment_ids[0], None),))
    assert scenario_service.get_history(scenario_service.save_preview(preview)).scenario == preview


def test_reimport_requires_explicit_choice_and_reuses_equipment(service):
    first = service.insert_facility(plan(service), 'Test facility')
    repeated = plan(service)
    assert len(repeated.skipped) == 3
    with pytest.raises(ValueError, match='already exists'):
        service.insert_facility(repeated, 'test facility')
    facilities = FacilityService(service.equipment.factory)
    target = reviewed_target(facilities, first.facility_id)
    result = service.insert_facility(repeated, target.facility.name, target=target)
    assert result.facility_id == first.facility_id and not result.created_ids
    assert set(result.equipment_ids) == set(first.equipment_ids)
    separate = service.insert_facility(repeated, 'Test facility', separate=True)
    assert separate.facility_id != first.facility_id and not separate.created_ids
    assert len(facilities.list_facilities()) == 2


def test_facility_failure_rolls_back_new_equipment(service, monkeypatch):
    def fail(*args):
        raise ValueError('Facility save failed')
    monkeypatch.setattr(FacilityService, 'save_in_session', fail)
    with pytest.raises(ValueError, match='Facility save failed'):
        service.insert_facility(plan(service), 'Test facility')
    assert not service.equipment.list_equipment()
    assert not FacilityService(service.equipment.factory).list_facilities()


def test_update_replaces_assignments_but_preserves_old_catalog_and_history(service):
    facilities = FacilityService(service.equipment.factory)
    old = service.equipment.save(EquipmentData('Previous', 'Bus'))
    fid = facilities.save(FacilityData('Existing', equipment_ids=(old,)))
    calculations = CalculationService(service.equipment.factory)
    run = calculations.calculate(fid)
    target = reviewed_target(facilities, fid)
    result = service.insert_facility(plan(service), target.facility.name, target=target)
    assert set(facilities.get(fid).equipment_ids) == set(result.equipment_ids)
    assert old not in result.equipment_ids and service.equipment.get(old).id == old
    assert calculations.get(run.id) == run


def test_stale_target_blocks_and_rolls_back_equipment(service):
    facilities = FacilityService(service.equipment.factory)
    old = service.equipment.save(EquipmentData('Previous', 'Bus'))
    fid = facilities.save(FacilityData('Existing', equipment_ids=(old,)))
    target = reviewed_target(facilities, fid)
    facilities.save(replace(target.facility, name='Renamed elsewhere'))
    with pytest.raises(ValueError, match='changed during review'):
        service.insert_facility(plan(service), target.facility.name, target=target)
    assert len(service.equipment.list_equipment()) == 1
    assert facilities.get(fid).equipment_ids == (old,)


def test_migration_preserves_links_calculations_scenarios_and_indexes(service):
    # Reconstruct the old facility schema around populated data, then upgrade it.
    first = service.insert_facility(plan(service), 'Legacy', 'Station')
    calculations = CalculationService(service.equipment.factory)
    run = calculations.calculate(first.facility_id)
    scenarios = ScenarioService(calculations)
    sid = scenarios.save_preview(scenarios.preview_changes(first.facility_id, ((first.equipment_ids[0], None),)))
    engine = service.equipment.factory.kw['bind']
    install_legacy_schema(engine)
    initialize_database(engine)
    initialize_database(engine)
    assert calculations.get(run.id) == run
    assert scenarios.get_history(sid).id == sid
    facilities = FacilityService(service.equipment.factory)
    original = facilities.get(first.facility_id)
    assert set(original.equipment_ids) == set(first.equipment_ids)
    facilities.save(replace(original, substation=''))
    assert facilities.get(first.facility_id).substation == ''
    with engine.connect() as connection:
        assert connection.exec_driver_sql('PRAGMA foreign_keys').scalar() == 1
        assert not connection.exec_driver_sql('PRAGMA foreign_key_check').all()
        assert connection.exec_driver_sql("SELECT COUNT(*) FROM sqlite_master WHERE type='index' AND name='ix_facility_substation_name'").scalar() == 1


def test_concurrently_imported_matches_are_returned_for_assignment(service):
    pending = plan(service)
    ids = service.insert(pending)
    created, assigned = service.insert_with_assignments(pending)
    assert not created and set(assigned) == set(ids)


def test_existing_name_error_rolls_back_new_equipment(service):
    facilities = FacilityService(service.equipment.factory)
    eid = service.equipment.save(EquipmentData('Old', 'Bus'))
    fid = facilities.save(FacilityData('Test facility', equipment_ids=(eid,)))
    with pytest.raises(ValueError, match='already exists'):
        service.insert_facility(plan(service), 'Test facility')
    assert [item.id for item in service.equipment.list_equipment()] == [eid]
    assert facilities.get(fid).equipment_ids == (eid,)


def install_legacy_schema(engine):
    old = Facility.__table__.to_metadata(MetaData(), name='legacy_facility')
    old.append_constraint(CheckConstraint('length(trim(substation_name)) > 0'))
    columns = ', '.join('"' + c.name + '"' for c in old.columns)
    engine.dispose()
    with sqlite3.connect(engine.url.database) as connection:
        indexes = connection.execute("SELECT sql FROM sqlite_master WHERE tbl_name='facility' AND type='index' AND sql IS NOT NULL").fetchall()
        connection.execute(str(CreateTable(old).compile(dialect=engine.dialect)))
        connection.execute(f'INSERT INTO legacy_facility ({columns}) SELECT {columns} FROM facility')
        connection.execute('DROP TABLE facility')
        connection.execute('ALTER TABLE legacy_facility RENAME TO facility')
        for (sql,) in indexes:
            connection.execute(sql)


@pytest.mark.parametrize('change', ['recreate', 'restore'])
def test_review_revision_blocks_recreated_or_restored_facility(service, change):
    facilities = FacilityService(service.equipment.factory)
    eid = service.equipment.save(EquipmentData('Previous', 'Bus'))
    fid = facilities.save(FacilityData('Existing', equipment_ids=(eid,)))
    target = reviewed_target(facilities, fid)
    if change == 'recreate':
        facilities.delete(fid)
        assert facilities.save(replace(target.facility, id=None)) == fid
    else:
        facilities.save(replace(target.facility, name='Temporary name'))
        facilities.save(target.facility)
    assert facilities.get(fid) == target.facility
    with pytest.raises(ValueError, match='changed during review'):
        service.insert_facility(plan(service), target.facility.name, target=target)
    assert [item.id for item in service.equipment.list_equipment()] == [eid]


@pytest.mark.parametrize('kwargs', [
    {'separate': 'yes'}, {'target': FacilityData('Wrong type')},
    {'substation': 123}, {'substation': None},
])
def test_invalid_facility_import_options_write_nothing(service, kwargs):
    with pytest.raises(ValueError):
        service.insert_facility(plan(service), 'Test facility', **kwargs)
    assert not service.equipment.list_equipment()
    assert not FacilityService(service.equipment.factory).list_facilities()


def test_existing_and_separate_actions_are_mutually_exclusive(service):
    facilities = FacilityService(service.equipment.factory)
    first = service.insert_facility(plan(service), 'Existing')
    target = reviewed_target(facilities, first.facility_id)
    with pytest.raises(ValueError, match='not both'):
        service.insert_facility(plan(service), 'Existing', target=target, separate=True)
    assert len(facilities.list_facilities()) == 1


def test_failed_migration_rolls_back_table_replacement(service, monkeypatch):
    from facility_rating_app.database import migrations
    first = service.insert_facility(plan(service), 'Legacy', 'Station')
    engine = service.equipment.factory.kw['bind']
    install_legacy_schema(engine)
    original_raw_connection = engine.raw_connection

    class ConnectionProxy:
        def __init__(self, connection):
            object.__setattr__(self, 'connection', connection)

        def __getattr__(self, name):
            return getattr(self.connection, name)

        def __setattr__(self, name, value):
            setattr(self.connection, name, value)

        def execute(self, statement, *args):
            if statement == 'ALTER TABLE facility_optional_substation RENAME TO facility':
                raise RuntimeError('Injected failure after dropping old table')
            return self.connection.execute(statement, *args)

    class RawProxy:
        def __init__(self):
            self.raw = original_raw_connection()
            self.driver_connection = ConnectionProxy(self.raw.driver_connection)

        def __getattr__(self, name):
            return getattr(self.raw, name)

        def close(self):
            self.raw.close()

    with monkeypatch.context() as patch:
        patch.setattr(engine, 'raw_connection', RawProxy)
        with pytest.raises(RuntimeError, match='Injected failure'):
            migrations.optional_substation(engine)
    with engine.connect() as connection:
        assert connection.exec_driver_sql('PRAGMA foreign_keys').scalar() == 1
        assert not connection.exec_driver_sql('PRAGMA foreign_key_check').all()
        schema = connection.exec_driver_sql("SELECT sql FROM sqlite_master WHERE name='facility'").scalar()
        assert 'length(trim(substation_name)) > 0' in schema
        assert connection.exec_driver_sql("SELECT name FROM sqlite_master WHERE name='facility_optional_substation'").scalar() is None
    facility = FacilityService(service.equipment.factory).get(first.facility_id)
    assert facility.substation == 'Station'
    assert set(facility.equipment_ids) == set(first.equipment_ids)
    initialize_database(engine)
    assert FacilityService(service.equipment.factory).get(first.facility_id) == facility
