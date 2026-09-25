from dataclasses import replace
from decimal import Decimal as D
import pytest
from facility_rating_app.database.database import create_sqlite_engine, initialize_database, session_factory
from facility_rating_app.models.catalog import EquipmentData, FacilityData
from facility_rating_app.models.rating import RatingValue
from facility_rating_app.services.equipment_service import EquipmentService
from facility_rating_app.services.facility_service import FacilityService
from facility_rating_app.services.calculation_service import CalculationService
from facility_rating_app.services.rating_engine import RatingEngine
from facility_rating_app.services.scenario_service import ScenarioService


@pytest.fixture
def context(tmp_path):
    engine = create_sqlite_engine(tmp_path / 'scenario.db')
    initialize_database(engine)
    factory = session_factory(engine)
    equipment, facilities = EquipmentService(factory), FacilityService(factory)
    calculations = CalculationService(factory, RatingEngine(temperatures=(90, 100), conditions=('NORMAL', 'LTE')))
    def create(name, values):
        return equipment.save(EquipmentData(name, 'Bus', ratings=tuple(RatingValue(D(t), c, None if v is None else D(v))
            for (t, c), v in zip(((90, 'NORMAL'), (90, 'LTE'), (100, 'NORMAL'), (100, 'LTE')), values))))
    old = create('Old', (100, 100, 0, None))
    other = create('Other', (150, 100, 20, 50))
    new = create('New', (200, 100, 10, 70))
    facility = facilities.save(FacilityData('Facility', 'Station', equipment_ids=(old, other)))
    yield equipment, facilities, calculations, ScenarioService(calculations), facility, old, other, new
    engine.dispose()


def test_preview_is_read_only_and_preserves_missing_zero_and_ties(context):
    equipment, facilities, calculations, service, facility, old, other, new = context
    scenario = service.preview(facility, old, new)
    first, tied, zero, missing = scenario.points
    assert (first.current.facility_rating, first.proposed.facility_rating, first.difference, first.percentage) == (100,150,50,50)
    assert [ref.id for ref in first.proposed.limiting_equipment] == [other]
    assert {ref.id for ref in tied.current.limiting_equipment} == {old, other}
    assert {ref.id for ref in tied.proposed.limiting_equipment} == {new, other}
    assert tied.difference == 0
    assert zero.difference == 10 and zero.percentage is None
    assert missing.difference is None and missing.percentage is None
    assert any('2 of 4' in line for line in scenario.insights)
    assert set(facilities.get(facility).equipment_ids) == {old, other}
    assert calculations.list_history(facility) == ()


def test_apply_preserves_old_history_and_equipment_and_saves_pair(context):
    equipment, facilities, calculations, service, facility, old, other, new = context
    original = calculations.calculate(facility)
    scenario = service.preview(facility, old, new)
    applied = service.apply(scenario)
    assert set(facilities.get(facility).equipment_ids) == {other, new}
    assert equipment.get(old).id == old
    assert calculations.get(original.id) == original
    assert len(calculations.list_history(facility)) == 3
    for actual, expected in zip(applied.results, (point.proposed for point in scenario.points), strict=True):
        assert (actual.temperature_f, actual.condition, actual.facility_rating, actual.status) == (
            expected.temperature_f, expected.condition, expected.facility_rating, expected.status)
        assert {ref.id for ref in actual.limiting_equipment} == {ref.id for ref in expected.limiting_equipment}
        assert {ref.id for ref in actual.missing_equipment} == {ref.id for ref in expected.missing_equipment}
    assert calculations.get(applied.id) == applied
    with pytest.raises(ValueError):
        service.apply(scenario)


@pytest.mark.parametrize('change', ['replacement', 'assigned', 'facility', 'grid'])
def test_stale_scenarios_cannot_apply(context, change):
    equipment, facilities, calculations, service, facility, old, other, new = context
    scenario = service.preview(facility, old, new)
    if change in ('replacement', 'assigned'):
        item = equipment.get(new if change == 'replacement' else other)
        equipment.save(replace(item, description='Changed after preview'))
    elif change == 'facility':
        facilities.save(replace(facilities.get(facility), name='Changed'))
    else:
        calculations.engine = RatingEngine(temperatures=(90,), conditions=('NORMAL',))
    with pytest.raises(ValueError, match='changed'):
        service.apply(scenario)
    assert set(facilities.get(facility).equipment_ids) == {old, other}
    assert not calculations.list_history(facility)


def test_new_calculation_failure_rolls_back_assignment_and_before_snapshot(context, monkeypatch):
    equipment, facilities, calculations, service, facility, old, other, new = context
    scenario = service.preview(facility, old, new)
    original = calculations.calculate_in_session
    calls = []
    def fail_after_change(session, identifier, notes='', engine=None):
        calls.append(notes)
        if len(calls) == 2:
            raise ValueError('Injected failure')
        return original(session, identifier, notes, engine)
    monkeypatch.setattr(calculations, 'calculate_in_session', fail_after_change)
    with pytest.raises(ValueError, match='Injected'):
        service.apply(scenario)
    assert set(facilities.get(facility).equipment_ids) == {old, other}
    assert not calculations.list_history(facility)


@pytest.mark.parametrize('old_index,new_index', [(5,5), (5,6), (7,5)])
def test_invalid_assignment_replacements_rejected(context, old_index, new_index):
    service, facility = context[3], context[4]
    with pytest.raises(ValueError):
        service.preview(facility, context[old_index], context[new_index])


def test_decrease_and_tampered_preview(context):
    equipment, facilities, calculations, service, facility, old, other, new = context
    item = equipment.get(new)
    equipment.save(replace(item, ratings=tuple(replace(row, rating_value=D(1)) for row in item.ratings)))
    scenario = service.preview(facility, old, new)
    assert scenario.points[0].difference == -99
    assert scenario.points[0].percentage == -99
    with pytest.raises(ValueError, match='changed'):
        service.apply(replace(scenario, points=()))


def test_comparison_precision_is_independent_of_decimal_context():
    from decimal import localcontext
    from facility_rating_app.services.scenario_service import comparison_changes
    expected = comparison_changes(D(3), D(4))
    with localcontext() as ctx:
        ctx.prec = 2
        assert comparison_changes(D(3), D(4)) == expected
        assert comparison_changes(D('123456789.123456'), D('123456789.123457'))[0] == D('.000001')


def test_preview_and_apply_across_decimal_contexts(context):
    from decimal import localcontext
    equipment, facilities, calculations, service, facility, old, other, new = context
    for identifier, value in ((old, 3), (new, 4)):
        item = equipment.get(identifier)
        equipment.save(replace(item, ratings=tuple(replace(row, rating_value=D(value)) for row in item.ratings)))
    expected = service.preview(facility, old, new)
    with localcontext() as ctx:
        ctx.prec = 8
        scenario = service.preview(facility, old, new)
    assert scenario == expected
    service.apply(scenario)


def test_replacement_creates_fresh_assignment_and_preserves_other_links(context):
    from datetime import datetime
    from sqlalchemy import select
    from facility_rating_app.database.models import FacilityEquipment
    equipment, facilities, calculations, service, facility, old, other, new = context
    factory = equipment.factory
    with factory.begin() as session:
        links = list(session.scalars(select(FacilityEquipment).where(FacilityEquipment.facility_id == facility)))
        original = next(link for link in links if link.equipment_id == old)
        original.added_at = datetime(2000, 1, 1)
        original_id = original.id
        other_id = next(link.id for link in links if link.equipment_id == other)
    service.apply(service.preview(facility, old, new))
    with factory() as session:
        links = list(session.scalars(select(FacilityEquipment).where(FacilityEquipment.facility_id == facility)))
        replacement = next(link for link in links if link.equipment_id == new)
        assert replacement.id != original_id
        assert replacement.added_at > datetime(2000, 1, 1)
        assert next(link.id for link in links if link.equipment_id == other) == other_id
        assert all(link.equipment_id != old for link in links)


def test_transactional_calculation_validates_notes(context):
    calculations, facility = context[2], context[4]
    with calculations.factory.begin() as session:
        with pytest.raises(ValueError, match='notes must be text'):
            calculations.calculate_in_session(session, facility, None)
    assert not calculations.list_history(facility)


def test_deleted_old_equipment_does_not_change_historical_calculations(context):
    equipment, facilities, calculations, service, facility, old, other, new = context
    before = calculations.calculate(facility)
    applied = service.apply(service.preview(facility, old, new))
    equipment.delete(old)
    assert calculations.get(before.id) == before
    assert calculations.get(applied.id) == applied
    assert {item.id for item in calculations.get(before.id).inputs.equipment} == {old, other}


def test_scenario_business_logic_imports_without_qt():
    import subprocess
    import sys
    result = subprocess.run([sys.executable, '-c',
        'import sys; from facility_rating_app.services.scenario_service import ScenarioService; '
        'assert not any(name.startswith("PySide6") for name in sys.modules)'], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
