from dataclasses import replace
from decimal import Decimal
import pytest
from sqlalchemy import func, select
from facility_rating_app.database.database import create_sqlite_engine, initialize_database, session_factory
from facility_rating_app.database.models import Facility, Equipment, FacilityCalculation, FacilityCalculationResult
from facility_rating_app.models.catalog import EquipmentData, FacilityData
from facility_rating_app.models.rating import RatingValue, CalculationStatus
from facility_rating_app.services.equipment_service import EquipmentService
from facility_rating_app.services.facility_service import FacilityService
from facility_rating_app.services.calculation_service import CalculationService
from facility_rating_app.services.rating_engine import RatingEngine
from facility_rating_app.services.dashboard_service import profile_segments, limiting_distribution, equipment_composition


@pytest.fixture
def catalog(tmp_path):
    engine = create_sqlite_engine(tmp_path / "calculations.sqlite3")
    initialize_database(engine)
    factory = session_factory(engine)
    yield factory, EquipmentService(factory), FacilityService(factory)
    engine.dispose()


def create_facility(catalog, ratings_a=None, ratings_b=None):
    factory, equipment, facilities = catalog
    default = (RatingValue(Decimal(130), "NORMAL", Decimal(1200)),)
    a = equipment.save(EquipmentData("Bus", "Bus", "BUS", ratings=default if ratings_a is None else ratings_a))
    b = equipment.save(EquipmentData("Switch", "Disconnect Switch", "DS", ratings=default if ratings_b is None else ratings_b))
    identifier = facilities.save(FacilityData("Line", "Station", Decimal(138), equipment_ids=(a, b)))
    return identifier, a, b


def test_save_all_default_points_and_reload_with_missing_and_ties(catalog):
    identifier, a, b = create_facility(catalog)
    service = CalculationService(catalog[0])
    run = service.calculate(identifier, "First run")
    assert len(run.results) == 152
    assert run.status == CalculationStatus.INCOMPLETE
    first = run.results[0]
    assert first.facility_rating == 1200
    assert {ref.id for ref in first.limiting_equipment} == {a, b}
    assert run.results[1].facility_rating is None
    assert {ref.id for ref in run.results[1].missing_equipment} == {a, b}
    assert run.results[1].warnings
    assert CalculationService(catalog[0]).get(run.id) == run
    summary, = service.list_history(identifier)
    assert summary.id == run.id and summary.equipment_count == 2
    assert summary.notes == "First run"


def test_history_survives_live_edits_unlinking_and_deletion(catalog):
    factory, equipment, facilities = catalog
    identifier, a, b = create_facility(catalog)
    service = CalculationService(factory, RatingEngine([130], ["NORMAL"]))
    old = service.calculate(identifier)
    equipment.save(replace(equipment.get(a), name="Changed name", ratings=(RatingValue(Decimal(130), "NORMAL", Decimal(2000)),)))
    facilities.save(replace(facilities.get(identifier), name="Changed facility", equipment_ids=(a,)))
    equipment.delete(b)
    new = service.calculate(identifier)
    assert new.results[0].facility_rating == 2000
    assert service.get(old.id) == old
    assert [summary.id for summary in service.list_history(identifier)] == [new.id, old.id]
    with factory.begin() as session:
        session.delete(session.get(Facility, identifier))
    equipment.delete(a)
    assert service.get(old.id) == old
    assert service.get(new.id) == new
    with factory() as session:
        assert session.get(FacilityCalculation, old.id).facility_id is None


def test_invalid_and_empty_facility_do_not_save_partial_history(catalog):
    factory = catalog[0]
    with factory.begin() as session:
        facility = Facility(facility_name="Draft", substation_name="Station")
        session.add(facility)
    service = CalculationService(factory)
    for identifier in (facility.id, 999):
        with pytest.raises(ValueError):
            service.calculate(identifier)
    with factory() as session:
        assert session.scalar(select(func.count()).select_from(FacilityCalculation)) == 0
        assert session.scalar(select(func.count()).select_from(FacilityCalculationResult)) == 0


def test_run_is_atomic_when_snapshot_conversion_fails(catalog, monkeypatch):
    import facility_rating_app.services.calculation_service as module
    identifier, _, _ = create_facility(catalog)
    def fail(record):
        raise ValueError("Simulated failure after flush")
    monkeypatch.setattr(module, "calculation_run", fail)
    with pytest.raises(ValueError, match="Simulated"):
        CalculationService(catalog[0]).calculate(identifier)
    with catalog[0]() as session:
        assert session.scalar(select(func.count()).select_from(FacilityCalculation)) == 0
        assert session.scalar(select(func.count()).select_from(FacilityCalculationResult)) == 0


def test_custom_dimensions_zero_and_chart_gaps(catalog):
    rows = (RatingValue(Decimal(130), "NORMAL", Decimal(0)), RatingValue(Decimal(120), "NORMAL", Decimal(20)))
    identifier, _, _ = create_facility(catalog, rows, rows)
    service = CalculationService(catalog[0], RatingEngine([130, 125, 120], ["NORMAL"]))
    run = service.calculate(identifier)
    assert run.results[0].facility_rating == 0
    assert profile_segments(run) == {"NORMAL": [[(Decimal(120), Decimal(20))], [(Decimal(130), Decimal(0))]]}
    assert [count for _, count in limiting_distribution(run)] == [2, 2]
    assert equipment_composition(run) == (("Bus", 1), ("Disconnect Switch", 1))


def test_complete_demo_run_has_all_conditions(catalog):
    from facility_rating_app.database.seed import seed_demo_data
    with catalog[0].begin() as session:
        seed_demo_data(session)
    run = CalculationService(catalog[0]).calculate(1)
    assert run.status == CalculationStatus.COMPLETE
    assert len(run.results) == 152
    assert all(r.facility_rating is not None for r in run.results)
    assert set(profile_segments(run)) == {"NORMAL", "LTE", "STE", "LOAD_DUMP"}
    assert all(len(segments) == 1 and len(segments[0]) == 38 for segments in profile_segments(run).values())


def test_additive_initialization_preserves_catalog(catalog):
    identifier, _, _ = create_facility(catalog)
    factory = catalog[0]
    initialize_database(factory.kw["bind"])
    initialize_database(factory.kw["bind"])
    assert catalog[2].get(identifier).name == "Line"
    assert CalculationService(factory).calculate(identifier).id is not None


def test_exact_decimal_snapshot_dates_and_custom_temperature(catalog):
    from datetime import date
    factory, equipment, facilities = catalog
    ratings = (RatingValue(Decimal("-12.1234"), "CUSTOM", Decimal("1200.000001")),)
    identifier, a, _ = create_facility(catalog, ratings, ratings)
    equipment.save(replace(equipment.get(a), installation_date=date(2020, 2, 29), capacity=Decimal("2000.1234")))
    service = CalculationService(factory, RatingEngine([Decimal("-12.1234"), Decimal("72.1234567")], ["CUSTOM"]))
    run = service.calculate(identifier)
    assert service.get(run.id) == run
    assert run.results[0].facility_rating == Decimal("1200.000001")
    assert run.results[1].temperature_f == Decimal("72.1234567")
    assert run.inputs.equipment[0].installation_date == date(2020, 2, 29)
    assert run.inputs.equipment[0].capacity == Decimal("2000.1234")


def test_upgrade_from_phase2_tables_is_additive(tmp_path):
    from facility_rating_app.database.models import Base, EquipmentRating, FacilityEquipment
    from facility_rating_app.database.seed import seed_demo_data
    engine = create_sqlite_engine(tmp_path / "phase2.sqlite3")
    try:
        Base.metadata.create_all(engine, tables=[model.__table__ for model in (Equipment, EquipmentRating, Facility, FacilityEquipment)])
        factory = session_factory(engine)
        with factory.begin() as session:
            seed_demo_data(session)
        initialize_database(engine)
        run = CalculationService(factory).calculate(1)
        assert len(run.results) == 152
        with factory() as session:
            assert session.scalar(select(func.count()).select_from(Equipment)) == 15
            assert session.scalar(select(func.count()).select_from(Facility)) == 3
    finally:
        engine.dispose()


def test_preview_reads_one_consistent_database_snapshot(catalog):
    import sqlite3
    from sqlalchemy import event
    factory = catalog[0]
    identifier, _, _ = create_facility(catalog)
    engine = factory.kw["bind"]
    with sqlite3.connect(engine.url.database, isolation_level=None) as connection:
        connection.execute("PRAGMA journal_mode=WAL")
    changed = False
    def concurrent_edit(connection, cursor, statement, parameters, context, executemany):
        nonlocal changed
        if not changed and "FROM equipment " in statement:
            changed = True
            with sqlite3.connect(engine.url.database, isolation_level=None) as writer:
                writer.execute("UPDATE equipment SET equipment_name = 'Edited concurrently'")
                writer.execute("UPDATE equipment_rating SET rating_value = 1500")
    event.listen(engine, "after_cursor_execute", concurrent_edit)
    try:
        preview = CalculationService(factory).preview(identifier)
    finally:
        event.remove(engine, "after_cursor_execute", concurrent_edit)
    assert changed
    assert preview.equipment[0].name == "Bus"
    assert preview.equipment[0].ratings[0].rating_value == 1200


@pytest.mark.parametrize("corruption", ["missing_point", "missing_snapshot", "duplicate_limiter", "wrong_status", "unknown_limiter"])
def test_damaged_history_is_rejected_before_rendering(catalog, corruption):
    factory = catalog[0]
    identifier, _, _ = create_facility(catalog)
    service = CalculationService(factory, RatingEngine([130], ["NORMAL"]))
    run = service.calculate(identifier)
    with factory.begin() as session:
        record = session.get(FacilityCalculation, run.id)
        if corruption == "missing_point":
            record.results.clear()
        elif corruption == "missing_snapshot":
            record.input_snapshot = {"version": 1}
        elif corruption == "duplicate_limiter":
            row = record.results[0]
            row.limiting_equipment = [row.limiting_equipment[0]] * 2
        elif corruption == "wrong_status":
            record.status = "INCOMPLETE"
        else:
            record.results[0].limiting_equipment = [{"id": 999, "name": "Missing", "code": None}]
    with pytest.raises(ValueError, match="Saved calculation"):
        service.get(run.id)


def test_concurrent_write_conflict_does_not_save_a_mixed_run(catalog):
    import sqlite3
    from sqlalchemy import event
    factory = catalog[0]
    identifier, _, _ = create_facility(catalog)
    engine = factory.kw["bind"]
    with sqlite3.connect(engine.url.database, isolation_level=None) as connection:
        connection.execute("PRAGMA journal_mode=WAL")
    changed = False
    def concurrent_edit(connection, cursor, statement, parameters, context, executemany):
        nonlocal changed
        if not changed and "FROM equipment " in statement:
            changed = True
            with sqlite3.connect(engine.url.database, isolation_level=None) as writer:
                writer.execute("UPDATE equipment_rating SET rating_value = 1500")
    event.listen(engine, "after_cursor_execute", concurrent_edit)
    service = CalculationService(factory, RatingEngine([130], ["NORMAL"]))
    try:
        with pytest.raises(ValueError, match="database operation failed"):
            service.calculate(identifier)
    finally:
        event.remove(engine, "after_cursor_execute", concurrent_edit)
    assert changed
    with factory() as session:
        assert session.scalar(select(func.count()).select_from(FacilityCalculation)) == 0
        assert session.scalar(select(func.count()).select_from(FacilityCalculationResult)) == 0
    # A subsequent user retry sees the committed input consistently and succeeds.
    assert service.calculate(identifier).results[0].facility_rating == 1500


def test_invalid_history_header_has_readable_error(catalog):
    identifier, _, _ = create_facility(catalog)
    service = CalculationService(catalog[0])
    run = service.calculate(identifier)
    with catalog[0].begin() as session:
        session.get(FacilityCalculation, run.id).input_snapshot = {"version": 1}
    with pytest.raises(ValueError, match="Saved calculation.*invalid history metadata"):
        service.list_history(identifier)
