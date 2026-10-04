"""Independent before/after calculations and transactional, stale-safe application."""
from dataclasses import replace
import logging
from decimal import DecimalException
from decimal import Decimal, Context, localcontext
from sqlalchemy.orm import Session
from facility_rating_app.models.calculation import CalculationRun
from facility_rating_app.models.catalog import EquipmentData, record_id
from facility_rating_app.models.scenario import Scenario, ScenarioPoint, SavedScenario, ScenarioChange, changed_equipment
from facility_rating_app.database.models import FacilityEquipment, ReplacementScenario, utc_now
from facility_rating_app.database.scenario_snapshot import encode_scenario, decode_scenario_parts
from facility_rating_app.database.repositories.facility_repository import FacilityRepository
from facility_rating_app.database.repositories.equipment_repository import EquipmentRepository
from facility_rating_app.services.calculation_service import CalculationService
from facility_rating_app.services.equipment_service import equipment_data
from facility_rating_app.services.common import transaction, ServiceError
from facility_rating_app.models.rating_profiles import matrices


def canonical(item: EquipmentData) -> EquipmentData:
    return replace(item, ratings=tuple(sorted(item.ratings, key=lambda r: (r.temperature_f, r.condition))))


def comparison_changes(current: Decimal | None, proposed: Decimal | None) -> tuple[Decimal | None, Decimal | None]:
    """Use a fixed context so thread/caller Decimal settings cannot change a preview."""
    if current is None or proposed is None:
        return None, None
    # Stored ratings have at most 18 digits. This preserves their exact difference
    # and provides stable precision for nonterminating percentage ratios.
    with localcontext(Context(prec=40)):
        difference = proposed - current
        percentage = None if current == 0 else difference / current * Decimal(100)
    return difference, percentage


def scenario_insights(points: tuple[ScenarioPoint, ...], old_ids: tuple[int, ...]) -> tuple[str, ...]:
    improved = sum(p.difference is not None and p.difference > 0 for p in points)
    unchanged = sum(p.difference == 0 for p in points)
    decreased = sum(p.difference is not None and p.difference < 0 for p in points)
    missing = sum(p.difference is None for p in points)
    lines = [f"Rating improved at {improved} of {len(points)} operating points.",
             f"Rating unchanged at {unchanged} operating points; decreased at {decreased}."]
    if missing:
        lines.append(f"{missing} operating points cannot be compared because current or proposed ratings are missing.")
    old_limited = sum(any(ref.id in old_ids for ref in p.current.limiting_equipment) for p in points)
    if old_limited:
        lines.append(f"The changed equipment limits {old_limited} current operating points and is absent from the proposed facility.")
    new_limiters: dict[str, int] = {}
    for point in points:
        if point.difference is None:
            continue
        before = {ref.id for ref in point.current.limiting_equipment}
        for ref in point.proposed.limiting_equipment:
            if ref.id not in before:
                label = f"{ref.label} [#{ref.id}]"
                new_limiters[label] = new_limiters.get(label, 0) + 1
    lines.extend(f"{name} becomes limiting at {count} comparable operating points (including ties)."
                 for name, count in sorted(new_limiters.items()))
    if any(p.current.facility_rating == 0 and p.proposed.facility_rating is not None for p in points):
        lines.append("Percentage change is undefined where the current rating is zero.")
    return tuple(lines)


class ScenarioService:
    def __init__(self, calculations: CalculationService) -> None:
        self.calculations = calculations
        self.factory = calculations.factory

    def _preview(self, session: Session, facility_id: int, requests: tuple[tuple[int, int | None], ...]) -> Scenario:
        record_id(facility_id)
        if not isinstance(requests, (tuple, list)) or not requests:
            raise ServiceError("Provide a nonempty list of scenario changes.")
        for request in requests:
            if not isinstance(request, (tuple, list)) or len(request) != 2:
                raise ServiceError("Each scenario change needs an existing equipment ID and a replacement ID or None for removal.")
            record_id(request[0])
            if request[1] is not None:
                record_id(request[1])
        inputs = self.calculations.inputs_in_session(session, facility_id)
        inputs = replace(inputs, equipment=tuple(canonical(item) for item in inputs.equipment))
        changes = []
        for old_id, replacement_id in requests:
            record_id(old_id)
            replacement = None
            if replacement_id is not None:
                record_id(replacement_id)
                replacement = canonical(equipment_data(EquipmentRepository(session).get(replacement_id)))
            changes.append(ScenarioChange(old_id, replacement))
        changes = tuple(sorted(changes, key=lambda change: change.old_id))
        proposed = changed_equipment(inputs.equipment, changes)
        engine = self.calculations.engine_for((*inputs.equipment, *proposed))
        current_results = engine.calculate(matrices(inputs.equipment, engine.rating_unit))
        proposed_results = engine.calculate(matrices(proposed, engine.rating_unit))
        points = []
        for current, after in zip(current_results, proposed_results, strict=True):
            difference, percentage = comparison_changes(current.facility_rating, after.facility_rating)
            points.append(ScenarioPoint(current, after, difference, percentage))
        result = tuple(points)
        return Scenario(inputs, changes, engine.temperatures, engine.conditions, result, scenario_insights(result, tuple(c.old_id for c in changes)))

    def preview(self, facility_id: int, old_id: int, replacement_id: int) -> Scenario:
        return self.preview_changes(facility_id, ((old_id, replacement_id),))

    def preview_changes(self, facility_id: int, requests: tuple[tuple[int, int | None], ...]) -> Scenario:
        with transaction(self.factory) as session:
            return self._preview(session, facility_id, requests)

    @staticmethod
    def requests(scenario):
        return tuple((c.old_id, c.replacement.id if c.replacement is not None else None) for c in scenario.changes)

    def apply(self, scenario: Scenario) -> CalculationRun:
        """Caller confirms first. Both historical snapshots and the link change are atomic."""
        with transaction(self.factory) as session:
            fresh = self._preview(session, scenario.inputs.facility.id, self.requests(scenario))
            if fresh != scenario:
                raise ServiceError("Facility, equipment, or rating data changed. Calculate and review the scenario again.")
            label = "; ".join(c.label for c in scenario.changes)
            engine = self.calculations.engine_for((*fresh.inputs.equipment, *changed_equipment(fresh.inputs.equipment, fresh.changes)))
            before = self.calculations.calculate_in_session(session, scenario.inputs.facility.id, label + " — before", engine)
            facility = FacilityRepository(session).get_with_equipment(scenario.inputs.facility.id)
            affected = {c.old_id for c in fresh.changes}
            facility.equipment_links[:] = [link for link in facility.equipment_links if link.equipment_id not in affected]
            for change in fresh.changes:
                if change.replacement is not None:
                    facility.equipment_links.append(FacilityEquipment(
                        equipment=EquipmentRepository(session).get(change.replacement.id)))
            facility.updated_at = utc_now()
            session.flush()
            after = self.calculations.calculate_in_session(session, facility.id, label + " — applied", engine)
            session.add(ReplacementScenario(facility_id=facility.id, status="APPLIED", snapshot=encode_scenario(fresh),
                before_calculation_id=before.id, after_calculation_id=after.id))
            session.flush()
            logging.getLogger(__name__).info("Prepared replacement for facility #%s; calculation #%s", facility.id, after.id)
            return after

    def save_preview(self, scenario: Scenario) -> int:
        """Explicitly archive a reviewed preview without changing facility or calculation history."""
        with transaction(self.factory) as session:
            fresh = self._preview(session, scenario.inputs.facility.id, self.requests(scenario))
            if fresh != scenario:
                raise ServiceError("Scenario inputs changed. Calculate again before saving.")
            record = ReplacementScenario(facility_id=scenario.inputs.facility.id, status="SAVED", snapshot=encode_scenario(scenario))
            session.add(record)
            session.flush()
            logging.getLogger(__name__).info("Prepared scenario #%s for saving", record.id)
            return record.id

    def get_history(self, identifier: int) -> SavedScenario:
        with transaction(self.factory) as session:
            record = session.get(ReplacementScenario, record_id(identifier))
            if record is None:
                raise ServiceError("Saved scenario no longer exists.")
            try:
                parts = decode_scenario_parts(record.snapshot, record.id, record.created_at)
                inputs, changes, temperatures, conditions, before, after = parts
                points = tuple(ScenarioPoint(a, b, *comparison_changes(a.facility_rating, b.facility_rating))
                               for a, b in zip(before, after, strict=True))
                scenario = Scenario(inputs, changes, temperatures, conditions, points, scenario_insights(points, tuple(c.old_id for c in changes)))
                if record.status not in {"SAVED", "APPLIED"}:
                    raise ValueError("Invalid scenario state.")
                return SavedScenario(record.id, record.created_at, record.status, scenario,
                                     record.before_calculation_id, record.after_calculation_id)
            except (ValueError, KeyError, TypeError, AttributeError, DecimalException) as exc:
                logging.getLogger(__name__).exception("Invalid saved scenario #%s", identifier)
                raise ServiceError(f"Saved scenario #{identifier} is invalid and cannot be opened.") from exc
