from sqlalchemy import event, select, func
from dataclasses import replace
import pytest
from test_scenario_service import context
from facility_rating_app.models.catalog import FacilityData
from facility_rating_app.database.models import Facility, FacilityEquipment, FacilityCalculation, FacilityCalculationResult, ReplacementScenario


def populate_history(context):
    equipment, facilities, calculations, scenarios, fid, old, other, new = context
    calculations.calculate(fid)
    preview = scenarios.preview(fid, old, new)
    scenarios.save_preview(preview)
    scenarios.apply(preview)
    second = facilities.save(FacilityData('Other facility', 'Station', equipment_ids=(other,)))
    preserved_run = calculations.calculate(second)
    preserved_scenario = scenarios.save_preview(scenarios.preview_changes(second, ((other, old),)))
    return second, preserved_run, preserved_scenario


def test_delete_removes_only_target_history_and_assignments(context):
    second, preserved_run, preserved_scenario = populate_history(context)
    equipment, facilities, calculations, scenarios, fid, *_ = context
    catalog = equipment.list_equipment()
    facilities.delete(fid)
    assert [f.id for f in facilities.list_facilities()] == [second]
    assert equipment.list_equipment() == catalog
    assert calculations.get(preserved_run.id) == preserved_run
    assert scenarios.get_history(preserved_scenario).id == preserved_scenario
    with facilities.factory() as session:
        assert session.scalar(select(func.count()).select_from(FacilityCalculation)) == 1
        assert session.scalar(select(func.count()).select_from(FacilityCalculationResult)) == len(preserved_run.results)
        assert session.scalar(select(func.count()).select_from(ReplacementScenario)) == 1
        assert session.scalar(select(func.count()).select_from(FacilityEquipment)) == 1
    with pytest.raises(ValueError, match='no longer exists'):
        facilities.delete(fid)


def test_delete_rolls_back_history_and_links_on_failure(context):
    populate_history(context)
    equipment, facilities, calculations, scenarios, fid, *_ = context
    original = facilities.get(fid)
    runs = calculations.list_history(fid)
    def fail(*_):
        raise ValueError('Injected deletion failure')
    event.listen(Facility, 'before_delete', fail)
    try:
        with pytest.raises(ValueError, match='Injected'):
            facilities.delete(fid)
    finally:
        event.remove(Facility, 'before_delete', fail)
    assert facilities.get(fid) == original
    assert calculations.list_history(fid) == runs
    with facilities.factory() as session:
        assert session.scalar(select(func.count()).select_from(ReplacementScenario).where(ReplacementScenario.facility_id == fid)) == 2


@pytest.mark.parametrize('identifier', [True, 0, -1, '1', 1.0, None])
def test_delete_rejects_invalid_ids(context, identifier):
    facilities = context[1]
    before = facilities.list_facilities()
    with pytest.raises(ValueError, match='positive integer'):
        facilities.delete(identifier)
    assert facilities.list_facilities() == before


@pytest.mark.parametrize('change', ['rename', 'assignment', 'calculation', 'scenario', 'recreated'])
def test_stale_confirmation_cannot_delete_changed_facility(context, change):
    equipment, facilities, calculations, scenarios, fid, old, other, new = context
    preview = facilities.deletion_preview(fid)
    if change == 'rename':
        facilities.save(replace(preview.facility, name='Changed name'))
    elif change == 'assignment':
        facilities.save(replace(preview.facility, equipment_ids=(other,)))
    elif change == 'calculation':
        calculations.calculate(fid)
    elif change == 'scenario':
        scenarios.save_preview(scenarios.preview(fid, old, new))
    else:
        facilities.delete(fid)
        recreated = facilities.save(replace(preview.facility, id=None))
        assert recreated == fid  # SQLite can reuse a deleted highest row ID.
    before = facilities.deletion_preview(fid)
    with pytest.raises(ValueError, match='confirm deletion again'):
        facilities.delete(fid, expected=preview)
    assert facilities.deletion_preview(fid) == before


def test_reviewed_delete_counts_and_success(context):
    populate_history(context)
    facilities, fid = context[1], context[4]
    preview = facilities.deletion_preview(fid)
    assert len(preview.calculations) == 3
    assert len(preview.scenarios) == 2
    assert len(preview.facility.equipment_ids) == 2
    facilities.delete(fid, expected=preview)
    assert all(item.id != fid for item in facilities.list_facilities())


def test_concurrent_writer_cannot_change_facility_during_delete(context):
    import sqlite3
    facilities, fid = context[1], context[4]
    attempted = []
    def concurrent_write(*_):
        with sqlite3.connect(facilities.factory.kw['bind'].url.database, timeout=0) as connection:
            with pytest.raises(sqlite3.OperationalError, match='locked'):
                connection.execute('UPDATE facility SET facility_name=? WHERE id=?', ('Concurrent edit', fid))
            attempted.append(True)
    event.listen(Facility, 'before_delete', concurrent_write)
    try:
        facilities.delete(fid, expected=facilities.deletion_preview(fid))
    finally:
        event.remove(Facility, 'before_delete', concurrent_write)
    assert attempted == [True]
