import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from facility_rating_app.database.database import create_sqlite_engine, initialize_database, session_factory
from facility_rating_app.database.models import Equipment, EquipmentRating, Facility, FacilityEquipment
from facility_rating_app.database.repositories.facility_repository import FacilityRepository
from facility_rating_app.database.seed import seed_demo_data
from facility_rating_app.services.rating_engine import RatingEngine


@pytest.fixture
def sessions(tmp_path):
    engine = create_sqlite_engine(tmp_path / "test.sqlite3")
    initialize_database(engine)
    initialize_database(engine)
    yield session_factory(engine)
    engine.dispose()


def test_seed_persistence_repository_and_idempotency(sessions) -> None:
    with sessions.begin() as session:
        assert seed_demo_data(session)
    with sessions.begin() as session:
        assert not seed_demo_data(session)
        assert session.scalar(select(func.count()).select_from(Equipment)) == 15
        assert session.scalar(select(func.count()).select_from(Facility)) == 3
        assert session.scalar(select(func.count()).select_from(EquipmentRating)) == 2280
        matrices = FacilityRepository(session).rating_matrices(1)
    results = RatingEngine().calculate(matrices)
    assert len(results) == 152
    assert all(result.facility_rating is not None for result in results)


@pytest.mark.parametrize("violation", ["code", "rating", "assignment", "foreign_key", "blank_name"])
def test_database_constraints(sessions, violation: str) -> None:
    with sessions.begin() as session:
        seed_demo_data(session)
    with pytest.raises(IntegrityError), sessions.begin() as session:
        if violation == "code":
            session.add(Equipment(equipment_name="Duplicate", equipment_type="Bus", equipment_code="DEMO-CB-01"))
        elif violation == "rating":
            session.add(EquipmentRating(equipment_id=1, temperature_f=130, condition="NORMAL", rating_value=10))
        elif violation == "assignment":
            session.add(FacilityEquipment(facility_id=1, equipment_id=1))
        elif violation == "foreign_key":
            session.add(FacilityEquipment(facility_id=999, equipment_id=1))
        else:
            session.execute(Facility.__table__.insert().values(facility_name="  ", substation_name="Test"))


def test_assigned_equipment_cannot_be_deleted(sessions) -> None:
    with sessions.begin() as session:
        seed_demo_data(session)
    with pytest.raises(IntegrityError), sessions.begin() as session:
        session.delete(session.get(Equipment, 1))
    with sessions() as session:
        assert session.get(Equipment, 1) is not None


def test_facility_deletion_keeps_repository_equipment(sessions) -> None:
    with sessions.begin() as session:
        seed_demo_data(session)
    with sessions.begin() as session:
        session.delete(session.get(Facility, 1))
    with sessions() as session:
        assert session.scalar(select(func.count()).select_from(Equipment)) == 15
        assert session.scalar(select(func.count()).select_from(FacilityEquipment)) == 10


def test_empty_and_unknown_facilities(sessions) -> None:
    with sessions.begin() as session:
        facility = Facility(facility_name="Draft", substation_name="Test")
        session.add(facility)
    with sessions() as session:
        repository = FacilityRepository(session)
        assert repository.rating_matrices(facility.id) == ()
        with pytest.raises(ValueError, match="does not exist"):
            repository.rating_matrices(999)


@pytest.mark.parametrize("field,value", [
    ("temperature_f", "130.00001"), ("temperature_f", "1000000"),
    ("rating_value", "1200.0000001"), ("rating_value", "999999999999.999999"),
    ("rating_value", "NaN"), ("rating_value", "Infinity"), ("rating_value", -1),
])
def test_lossy_or_invalid_numeric_storage_rejected(field, value) -> None:
    with pytest.raises(ValueError):
        EquipmentRating(**{field: value})


@pytest.mark.parametrize("model,field,value", [
    (Equipment, "equipment_name", "\t"), (Equipment, "equipment_type", "\n"),
    (Equipment, "equipment_code", " CB-01 "), (Equipment, "rating_unit", "kA"),
    (Facility, "facility_name", ""), (Facility, "substation_name", "\n"),
    (Facility, "facility_code", " "), (EquipmentRating, "condition", "NORMAL "),
])
def test_text_validation(model, field, value) -> None:
    with pytest.raises(ValueError):
        model(**{field: value})


def test_decimal_ratings_preserve_limiters_after_roundtrip(sessions) -> None:
    from decimal import Decimal
    with sessions.begin() as session:
        facility = Facility(facility_name="Precision", substation_name="Test")
        for index, value in enumerate(["1200.000001", "1200.000002", "1200.000001"]):
            item = Equipment(equipment_name=f"E{index}", equipment_type="Bus", ratings=[
                EquipmentRating(temperature_f="72.1234", condition="NORMAL", rating_value=value)
            ])
            facility.equipment_links.append(FacilityEquipment(equipment=item))
        session.add(facility)
    with sessions() as session:
        matrices = FacilityRepository(session).rating_matrices(facility.id)
    result, = RatingEngine([Decimal("72.1234")], ["NORMAL"]).calculate(matrices)
    assert result.facility_rating == Decimal("1200.000001")
    assert [ref.name for ref in result.limiting_equipment] == ["E0", "E2"]


def test_shared_equipment_and_unlink_preserve_other_facility(sessions) -> None:
    with sessions.begin() as session:
        seed_demo_data(session)
        second = session.get(Facility, 2)
        second.equipment_links.append(FacilityEquipment(equipment=session.get(Equipment, 1)))
    with sessions.begin() as session:
        first = session.get(Facility, 1)
        first.equipment_links.remove(next(link for link in first.equipment_links if link.equipment_id == 1))
    with sessions() as session:
        assert session.get(Equipment, 1) is not None
        assert len(FacilityRepository(session).rating_matrices(1)) == 4
        assert len(FacilityRepository(session).rating_matrices(2)) == 6


def test_delete_unassigned_equipment_cascades_ratings(sessions) -> None:
    with sessions.begin() as session:
        item = Equipment(equipment_name="Unassigned", equipment_type="Bus", ratings=[
            EquipmentRating(temperature_f=130, condition="NORMAL", rating_value=10)
        ])
        session.add(item)
    with sessions.begin() as session:
        session.delete(session.get(Equipment, item.id))
    with sessions() as session:
        assert session.scalar(select(func.count()).select_from(EquipmentRating)) == 0


def test_seed_rolls_back_as_one_transaction(sessions) -> None:
    with pytest.raises(RuntimeError), sessions.begin() as session:
        seed_demo_data(session)
        raise RuntimeError("Abort")
    with sessions() as session:
        for model in (Equipment, EquipmentRating, Facility, FacilityEquipment):
            assert session.scalar(select(func.count()).select_from(model)) == 0


def test_typed_bulk_insert_cannot_bypass_numeric_guard(sessions) -> None:
    from sqlalchemy.exc import StatementError
    with sessions.begin() as session:
        session.add(Equipment(equipment_name="Bus", equipment_type="Bus"))
    with pytest.raises(StatementError, match="without rounding"), sessions.begin() as session:
        session.execute(EquipmentRating.__table__.insert().values(
            equipment_id=1, temperature_f=130, condition="NORMAL", rating_value="1200.0000001"
        ))


def test_delete_restriction_with_relationships_loaded(sessions) -> None:
    with sessions.begin() as session:
        seed_demo_data(session)
    with pytest.raises(IntegrityError), sessions.begin() as session:
        item = session.get(Equipment, 1)
        assert item.facility_links
        assert item.ratings
        session.delete(item)
    with sessions() as session:
        assert len(session.get(Equipment, 1).ratings) == 152
