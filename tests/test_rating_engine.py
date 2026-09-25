from decimal import Decimal

import pytest

from facility_rating_app.config.constants import DEFAULT_TEMPERATURES
from facility_rating_app.models.rating import (
    CalculationStatus, EquipmentMatrix, EquipmentReference, RatingValue, RatingValidationError,
)
from facility_rating_app.services.rating_engine import RatingEngine


def matrix(identifier: int, rows: list[tuple], unit: str = "A") -> EquipmentMatrix:
    return EquipmentMatrix(EquipmentReference(identifier, f"Equipment {identifier}", f"E-{identifier}"),
                           tuple(RatingValue(*row) for row in rows), unit)


def test_minimum_and_limiter() -> None:
    result, = RatingEngine([130], ["NORMAL"]).calculate([
        matrix(i, [(130, "NORMAL", value)]) for i, value in enumerate([1500, 1200, 1800])
    ])
    assert result.facility_rating == Decimal("1200")
    assert [item.id for item in result.limiting_equipment] == [1]
    assert result.status == CalculationStatus.COMPLETE


def test_each_temperature_and_condition_is_independent() -> None:
    engine = RatingEngine([130, -55], ["NORMAL", "LTE"])
    a = matrix(1, [(130, "NORMAL", 100), (130, "LTE", 400), (-55, "NORMAL", 500), (-55, "LTE", 600)])
    b = matrix(2, [(130, "NORMAL", 200), (130, "LTE", 300), (-55, "NORMAL", 400), (-55, "LTE", 700)])
    results = engine.calculate([a, b])
    assert [r.facility_rating for r in results] == [100, 300, 400, 600]
    assert [r.limiting_equipment[0].id for r in results] == [1, 2, 2, 1]


@pytest.mark.parametrize("rows", [[], [(130, "NORMAL", None)]])
def test_missing_data_is_explicit_and_never_partial(rows: list[tuple]) -> None:
    result, = RatingEngine([130], ["NORMAL"]).calculate([
        matrix(1, [(130, "NORMAL", 100)]), matrix(2, rows), matrix(3, [])
    ])
    assert result.status == CalculationStatus.INCOMPLETE
    assert result.facility_rating is None
    assert result.limiting_equipment == ()
    assert [item.id for item in result.missing_equipment] == [2, 3]
    assert "130°F / NORMAL" in result.warnings[0]
    assert "E-2, E-3" in result.warnings[0]


def test_ties_return_every_colimiter() -> None:
    result, = RatingEngine([130], ["NORMAL"]).calculate([
        matrix(i, [(130, "NORMAL", value)]) for i, value in enumerate([1200, 1200, 1500])
    ])
    assert [item.id for item in result.limiting_equipment] == [0, 1]


def test_single_equipment_and_zero_are_valid() -> None:
    result, = RatingEngine([-55], ["NORMAL"]).calculate([matrix(1, [(-55, "NORMAL", 0)])])
    assert result.facility_rating == 0
    assert result.status == CalculationStatus.COMPLETE


def test_empty_facility_rejected() -> None:
    with pytest.raises(RatingValidationError, match="at least one"):
        RatingEngine().calculate([])


def test_default_grid_and_configurable_dimensions() -> None:
    assert len(DEFAULT_TEMPERATURES) == 38
    results = RatingEngine().calculate([matrix(1, [])])
    assert len(results) == 152
    assert results[0].temperature_f == 130
    assert results[-1].temperature_f == -55
    result, = RatingEngine([72.5], ["CUSTOM"]).calculate([matrix(1, [(72.5, "CUSTOM", "123.456")])])
    assert result.facility_rating == Decimal("123.456")


@pytest.mark.parametrize("value", [-1, "bad", float("nan"), float("inf"), True])
def test_invalid_ratings_rejected(value: object) -> None:
    with pytest.raises(RatingValidationError):
        RatingEngine().calculate([matrix(1, [(130, "NORMAL", value)])])


@pytest.mark.parametrize("temperatures,conditions", [([], ["NORMAL"]), ([130, 130], ["NORMAL"]),
    ([float("nan")], ["NORMAL"]), (["bad"], ["NORMAL"]), ([130], []), ([130], [""]),
    ([130], ["NORMAL", "NORMAL"])])
def test_invalid_dimensions_rejected(temperatures: list, conditions: list) -> None:
    with pytest.raises(RatingValidationError):
        RatingEngine(temperatures, conditions)


def test_duplicate_ratings_and_assignments_rejected() -> None:
    with pytest.raises(RatingValidationError, match="Duplicate rating"):
        RatingEngine().calculate([matrix(1, [(130, "NORMAL", 10), (130, "NORMAL", 20)])])
    with pytest.raises(RatingValidationError, match="Duplicate equipment"):
        RatingEngine().calculate([matrix(1, []), matrix(1, [])])


def test_units_are_not_silently_mixed() -> None:
    with pytest.raises(RatingValidationError, match="units"):
        RatingEngine().calculate([matrix(1, [], "kA")])


@pytest.mark.parametrize("replacement,expected", [(1500, 1200), (900, 900)])
def test_replacement_equipment_set_without_scenario_workflow(replacement: int, expected: int) -> None:
    engine = RatingEngine([130], ["NORMAL"])
    unchanged = matrix(1, [(130, "NORMAL", 1200)])
    current = (unchanged, matrix(2, [(130, "NORMAL", 900)]))
    proposed = (unchanged, matrix(3, [(130, "NORMAL", replacement)]))
    assert engine.calculate(current)[0].facility_rating == 900
    assert engine.calculate(proposed)[0].facility_rating == expected
    assert engine.calculate(current)[0].facility_rating == 900


def test_missing_point_does_not_invalidate_complete_point() -> None:
    results = RatingEngine([130, 125], ["NORMAL"]).calculate([matrix(1, [(130, "NORMAL", 10)])])
    assert [r.status for r in results] == [CalculationStatus.COMPLETE, CalculationStatus.INCOMPLETE]


@pytest.mark.parametrize("temperatures,conditions", [("130", ["NORMAL"]), ([130], "NORMAL"), ([130], ["NORMAL "])])
def test_ambiguous_dimensions_rejected(temperatures, conditions) -> None:
    with pytest.raises(RatingValidationError):
        RatingEngine(temperatures, conditions)


@pytest.mark.parametrize("identifier,name", [(None, "Breaker"), (True, "Breaker"), (1, "\t")])
def test_invalid_equipment_identity_rejected(identifier, name) -> None:
    with pytest.raises(RatingValidationError):
        RatingEngine().calculate([EquipmentMatrix(EquipmentReference(identifier, name), ())])


def test_nonlimiting_replacement_produces_no_improvement() -> None:
    engine = RatingEngine([130], ["NORMAL"])
    unchanged = matrix(1, [(130, "NORMAL", 500)])
    current = engine.calculate([unchanged, matrix(2, [(130, "NORMAL", 1000)])])
    proposed = engine.calculate([unchanged, matrix(3, [(130, "NORMAL", 2000)])])
    assert current == proposed


def test_input_order_does_not_change_rating_or_colimiter_set() -> None:
    engine = RatingEngine([130], ["NORMAL"])
    equipment = [matrix(i, [(130, "NORMAL", 10)]) for i in range(3)]
    forward, = engine.calculate(equipment)
    backward, = engine.calculate(reversed(equipment))
    assert forward.facility_rating == backward.facility_rating
    assert set(forward.limiting_equipment) == set(backward.limiting_equipment)
