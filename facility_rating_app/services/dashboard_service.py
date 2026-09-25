"""Deterministic display aggregates; all engineering results come from RatingEngine."""
from collections import Counter
from decimal import Decimal
from facility_rating_app.models.calculation import CalculationRun
from facility_rating_app.models.rating import CalculationStatus


def profile_segments(run: CalculationRun) -> dict[str, list[list[tuple[Decimal, Decimal]]]]:
    """Break lines at incomplete points rather than interpolating across missing data."""
    profiles = {}
    by_point = {(r.temperature_f, r.condition): r for r in run.results}
    for condition in run.conditions:
        segments, segment = [], []
        for temperature in sorted(run.temperatures):
            result = by_point[(temperature, condition)]
            if result.status == CalculationStatus.COMPLETE and result.facility_rating is not None:
                segment.append((temperature, result.facility_rating))
            elif segment:
                segments.append(segment)
                segment = []
        if segment:
            segments.append(segment)
        profiles[condition] = segments
    return profiles


def limiting_distribution(run: CalculationRun) -> tuple[tuple[str, int], ...]:
    counts = Counter(ref.id for result in run.results if result.status == CalculationStatus.COMPLETE
                     for ref in result.limiting_equipment)
    references = {ref.id: ref for result in run.results for ref in result.limiting_equipment}
    return tuple((f"{references[key].code or references[key].name} [#{key}]", count)
                 for key, count in sorted(counts.items(), key=lambda pair: (-pair[1], pair[0])))


def equipment_composition(run: CalculationRun) -> tuple[tuple[str, int], ...]:
    return tuple(sorted(Counter(item.equipment_type for item in run.inputs.equipment).items()))
