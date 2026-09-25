from dataclasses import replace
from decimal import Decimal
import pytest
from facility_rating_app.database.database import create_sqlite_engine, initialize_database, session_factory
from facility_rating_app.models.catalog import EquipmentData, FacilityData
from facility_rating_app.models.rating import RatingValue
from facility_rating_app.services.equipment_service import EquipmentService
from facility_rating_app.services.facility_service import FacilityService


@pytest.fixture
def services(tmp_path):
    engine = create_sqlite_engine(tmp_path / "catalog.sqlite3")
    initialize_database(engine)
    factory = session_factory(engine)
    yield EquipmentService(factory), FacilityService(factory)
    engine.dispose()


def test_equipment_crud_and_rating_replacement(services):
    equipment, _ = services
    identifier = equipment.save(EquipmentData("Breaker", "Circuit Breaker", "CB-1", Decimal(138),
        ratings=(RatingValue(Decimal(130), "NORMAL", Decimal(1000)),)))
    saved = equipment.get(identifier)
    assert saved.ratings[0].rating_value == 1000
    equipment.save(replace(saved, name="Updated", ratings=(RatingValue(Decimal(130), "NORMAL", Decimal(1200)),)))
    assert equipment.get(identifier).ratings[0].rating_value == 1200
    equipment.save(replace(equipment.get(identifier), ratings=()))
    assert equipment.get(identifier).ratings == ()
    equipment.delete(identifier)
    assert equipment.list_equipment() == []


def test_search_filters_are_combined_and_literal(services):
    equipment, _ = services
    equipment.save(EquipmentData("Bus 100%", "Bus", "B-1", Decimal(138)))
    equipment.save(EquipmentData("Bus 1000", "Bus", "B-2", Decimal(230)))
    equipment.save(EquipmentData("Breaker", "Breaker", "CB-1", Decimal(138)))
    assert len(equipment.list_equipment("bus", "Bus", Decimal(138))) == 1
    assert len(equipment.list_equipment("%")) == 1
    assert len(equipment.list_equipment("cb-1")) == 1


def test_failed_edit_rolls_back_metadata_and_ratings(services):
    equipment, _ = services
    first = equipment.save(EquipmentData("First", "Bus", "A", ratings=(RatingValue(Decimal(130), "NORMAL", Decimal(10)),)))
    equipment.save(EquipmentData("Second", "Bus", "B"))
    with pytest.raises(ValueError):
        equipment.save(replace(equipment.get(first), name="Changed", code="B", ratings=()))
    assert equipment.get(first).name == "First"
    assert len(equipment.get(first).ratings) == 1


def test_facility_create_edit_and_assigned_deletion_restriction(services):
    equipment, facilities = services
    ids = tuple(equipment.save(EquipmentData(f"Bus {i}", "Bus")) for i in range(3))
    identifier = facilities.save(FacilityData("Line", "Station", equipment_ids=ids[:2]))
    saved = facilities.get(identifier)
    assert set(saved.equipment_ids) == set(ids[:2])
    with pytest.raises(ValueError, match="belongs to a facility"):
        equipment.delete(ids[0])
    facilities.save(replace(saved, name="Updated line", voltage=Decimal(138), equipment_ids=ids[1:]))
    assert set(facilities.get(identifier).equipment_ids) == set(ids[1:])
    equipment.delete(ids[0])
    assert len(facilities.list_facilities()) == 1


@pytest.mark.parametrize("ids", [(), (999,), (1, 1)])
def test_invalid_facility_assignments(services, ids):
    equipment, facilities = services
    equipment.save(EquipmentData("Bus", "Bus"))
    with pytest.raises(ValueError):
        facilities.save(FacilityData("Line", "Station", equipment_ids=ids))
    assert facilities.list_facilities() == []


def test_blank_facility_and_bad_equipment_do_not_persist(services):
    equipment, facilities = services
    identifier = equipment.save(EquipmentData("Bus", "Bus"))
    with pytest.raises(ValueError):
        facilities.save(FacilityData("", "Station", equipment_ids=(identifier,)))
    with pytest.raises(ValueError):
        equipment.save(EquipmentData("Invalid", "Bus", voltage=Decimal(-1)))
    assert len(equipment.list_equipment()) == 1
    assert facilities.list_facilities() == []


def test_invalid_rating_edit_preserves_original_matrix(services):
    equipment, _ = services
    identifier = equipment.save(EquipmentData("Bus", "Bus", ratings=(RatingValue(Decimal(130), "NORMAL", Decimal(100)),)))
    original = equipment.get(identifier)
    with pytest.raises(ValueError):
        equipment.save(replace(original, name="Changed", ratings=(RatingValue(Decimal(130), "NORMAL", Decimal(-1)),)))
    assert equipment.get(identifier) == original


def test_facility_failed_edit_preserves_assignments(services):
    equipment, facilities = services
    identifier = equipment.save(EquipmentData("Bus", "Bus"))
    facility_id = facilities.save(FacilityData("Line", "Station", equipment_ids=(identifier,)))
    original = facilities.get(facility_id)
    with pytest.raises(ValueError):
        facilities.save(replace(original, name="Changed", equipment_ids=(999,)))
    assert facilities.get(facility_id) == original


def test_rating_only_and_assignment_only_edits_update_timestamps(services):
    from datetime import datetime
    from facility_rating_app.database.models import Equipment, Facility
    equipment, facilities = services
    first = equipment.save(EquipmentData("First", "Bus"))
    second = equipment.save(EquipmentData("Second", "Bus"))
    facility_id = facilities.save(FacilityData("Line", "Station", equipment_ids=(first,)))
    baseline = datetime(2000, 1, 1)
    with equipment.factory.begin() as session:
        session.get(Equipment, first).updated_at = baseline
        session.get(Facility, facility_id).updated_at = baseline
    equipment.save(replace(equipment.get(first), ratings=(RatingValue(Decimal(130), "NORMAL", Decimal(10)),)))
    facilities.save(replace(facilities.get(facility_id), equipment_ids=(first, second)))
    with equipment.factory() as session:
        assert session.get(Equipment, first).updated_at > baseline
        assert session.get(Facility, facility_id).updated_at > baseline


@pytest.mark.parametrize("identifier", [True, "1", 1.0, 0, -1])
def test_record_ids_are_strict_before_lookup_or_delete(services, identifier):
    equipment, facilities = services
    equipment.save(EquipmentData("Bus", "Bus"))
    with pytest.raises(ValueError, match="ID"):
        equipment.delete(identifier)
    assert len(equipment.list_equipment()) == 1
    with pytest.raises(ValueError, match="ID"):
        facilities.save(FacilityData("Line", "Station", equipment_ids=(identifier,)))


def test_missing_rating_still_validates_temperature(services):
    equipment, _ = services
    with pytest.raises(ValueError, match="rounding"):
        equipment.save(EquipmentData("Bus", "Bus", ratings=(RatingValue(Decimal("130.00001"), "NORMAL", None),)))
    assert equipment.list_equipment() == []


def test_metadata_edit_preserves_rating_record_identity(services):
    from facility_rating_app.database.models import Equipment
    equipment, _ = services
    # Ensure row replacement cannot accidentally reuse the same SQLite rowid.
    first = equipment.save(EquipmentData("First", "Bus", ratings=(RatingValue(Decimal(130), "NORMAL", Decimal(10)),)))
    equipment.save(EquipmentData("Second", "Bus", ratings=(RatingValue(Decimal(130), "NORMAL", Decimal(20)),)))
    with equipment.factory() as session:
        before = session.get(Equipment, first).ratings[0].id
    equipment.save(replace(equipment.get(first), description="Updated metadata"))
    with equipment.factory() as session:
        assert session.get(Equipment, first).ratings[0].id == before


def test_catalog_edits_feed_existing_engine_without_changing_its_rules(services):
    from facility_rating_app.database.repositories.facility_repository import FacilityRepository
    from facility_rating_app.services.rating_engine import RatingEngine
    equipment, facilities = services
    ratings = (RatingValue(Decimal(130), "NORMAL", Decimal(100)),)
    first = equipment.save(EquipmentData("First", "Bus", ratings=ratings))
    second = equipment.save(EquipmentData("Second", "Bus", ratings=ratings))
    facility_id = facilities.save(FacilityData("Line", "Station", equipment_ids=(first, second)))

    def calculate():
        with equipment.factory() as session:
            matrices = FacilityRepository(session).rating_matrices(facility_id)
        return RatingEngine([130], ["NORMAL"]).calculate(matrices)[0]

    assert {item.id for item in calculate().limiting_equipment} == {first, second}
    equipment.save(replace(equipment.get(first), ratings=(RatingValue(Decimal(130), "NORMAL", Decimal(200)),)))
    assert [item.id for item in calculate().limiting_equipment] == [second]
    facilities.save(replace(facilities.get(facility_id), equipment_ids=(first,)))
    assert calculate().facility_rating == 200
    equipment.save(replace(equipment.get(first), ratings=()))
    assert calculate().facility_rating is None
    assert [item.id for item in calculate().missing_equipment] == [first]
