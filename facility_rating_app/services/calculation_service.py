"""Orchestrate the existing engine and atomically save independent historical snapshots."""
from dataclasses import asdict
import logging
from sqlalchemy.orm import Session, sessionmaker
from facility_rating_app.database.models import FacilityCalculation, FacilityCalculationResult
from facility_rating_app.database.calculation_snapshot import encode_inputs
from facility_rating_app.database.repositories.calculation_repository import CalculationRepository, calculation_run
from facility_rating_app.database.repositories.facility_repository import FacilityRepository
from facility_rating_app.models.calculation import CalculationInput, CalculationRun, CalculationSummary
from facility_rating_app.models.rating import CalculationStatus
from facility_rating_app.services.common import transaction
from facility_rating_app.services.equipment_service import equipment_data
from facility_rating_app.services.facility_service import facility_data
from facility_rating_app.services.rating_engine import RatingEngine
from facility_rating_app.config.constants import GUIDE_CONDITIONS
from facility_rating_app.models.rating_profiles import matrices


class CalculationService:
    def __init__(self, factory: sessionmaker[Session], engine: RatingEngine | None = None) -> None:
        self.factory = factory
        self.engine = engine if engine is not None else RatingEngine()
        self.custom_engine = engine is not None

    def engine_for(self, items) -> RatingEngine:
        if self.custom_engine:
            return self.engine
        guide = any(item.matrix_profile == "guide" or any(r.condition in GUIDE_CONDITIONS for r in item.ratings) for item in items)
        conditions = GUIDE_CONDITIONS if guide else self.engine.conditions
        unit = "MVA" if guide or any(item.rating_unit == "MVA" for item in items) else "A"
        return RatingEngine(self.engine.temperatures, conditions, unit)

    @staticmethod
    def _inputs(repository: FacilityRepository, facility_id: int) -> CalculationInput:
        facility = repository.get_with_equipment(facility_id)
        return CalculationInput(facility_data(facility), tuple(
            equipment_data(link.equipment) for link in sorted(facility.equipment_links, key=lambda link: link.equipment_id)))

    def inputs_in_session(self, session: Session, facility_id: int) -> CalculationInput:
        return self._inputs(FacilityRepository(session), facility_id)

    def preview(self, facility_id: int) -> CalculationInput:
        with transaction(self.factory) as session:
            repository = FacilityRepository(session)
            return self._inputs(repository, facility_id)

    def calculate(self, facility_id: int, notes: str = "") -> CalculationRun:
        if not isinstance(notes, str):
            raise ValueError("Calculation notes must be text.")
        with transaction(self.factory) as session:
            return self.calculate_in_session(session, facility_id, notes)

    def calculate_in_session(self, session: Session, facility_id: int, notes: str = "", engine: RatingEngine | None = None) -> CalculationRun:
        """Participate in an existing transaction, including atomic replacement applies."""
        if not isinstance(notes, str):
            raise ValueError("Calculation notes must be text.")
        repository = FacilityRepository(session)
        inputs = self._inputs(repository, facility_id)
        engine = engine or self.engine_for(inputs.equipment)
        results = engine.calculate(matrices(inputs.equipment, engine.rating_unit))
        status = (CalculationStatus.COMPLETE if all(r.status == CalculationStatus.COMPLETE for r in results)
                  else CalculationStatus.INCOMPLETE)
        record = FacilityCalculation(facility_id=facility_id, notes=notes.strip(), status=status.value,
            input_snapshot=encode_inputs(inputs), temperatures=[str(t) for t in engine.temperatures],
            conditions=list(engine.conditions), results=[FacilityCalculationResult(
                temperature_f=r.temperature_f, condition=r.condition, facility_rating=r.facility_rating,
                status=r.status.value, limiting_equipment=[asdict(ref) for ref in r.limiting_equipment],
                missing_equipment=[asdict(ref) for ref in r.missing_equipment], warnings=list(r.warnings),
                rating_unit=r.rating_unit) for r in results])
        session.add(record)
        session.flush()
        run = calculation_run(record)
        logging.getLogger(__name__).info("Prepared calculation #%s for facility #%s: %s", run.id, facility_id, run.status.value)
        return run

    def get(self, identifier: int) -> CalculationRun:
        with transaction(self.factory) as session:
            return calculation_run(CalculationRepository(session).get(identifier))

    def list_history(self, facility_id: int) -> tuple[CalculationSummary, ...]:
        with transaction(self.factory) as session:
            return CalculationRepository(session).list_history(facility_id)
