import logging
from decimal import Decimal, DecimalException
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload
from facility_rating_app.database.models import FacilityCalculation
from facility_rating_app.database.calculation_snapshot import decode_inputs
from facility_rating_app.models.calculation_validation import validate_saved_run
from facility_rating_app.models.catalog import record_id
from facility_rating_app.models.calculation import CalculationRun, CalculationSummary
from facility_rating_app.models.rating import CalculationStatus, EquipmentReference, RatingResult


def _decode_run(record: FacilityCalculation) -> CalculationRun:
    return CalculationRun(record.id, record.calculated_at, CalculationStatus(record.status), record.notes,
        decode_inputs(record.input_snapshot), tuple(Decimal(t) for t in record.temperatures),
        tuple(record.conditions), tuple(RatingResult(row.temperature_f, row.condition, row.facility_rating,
            tuple(EquipmentReference(**ref) for ref in row.limiting_equipment),
            tuple(EquipmentReference(**ref) for ref in row.missing_equipment),
            CalculationStatus(row.status), tuple(row.warnings), row.rating_unit) for row in record.results))


def calculation_run(record: FacilityCalculation) -> CalculationRun:
    try:
        run = _decode_run(record)
        validate_saved_run(run)
        return run
    except (ValueError, KeyError, TypeError, AttributeError, DecimalException) as exc:
        logging.getLogger(__name__).exception("Invalid calculation history #%s", record.id)
        raise ValueError(f"Saved calculation #{record.id} is incomplete or invalid and cannot be displayed.") from exc


class CalculationRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def get(self, identifier: int) -> FacilityCalculation:
        record = self.session.scalar(select(FacilityCalculation).where(FacilityCalculation.id == record_id(identifier))
                                     .options(selectinload(FacilityCalculation.results)))
        if record is None:
            raise ValueError("Calculation does not exist.")
        return record

    def list_history(self, facility_id: int) -> tuple[CalculationSummary, ...]:
        records = self.session.scalars(select(FacilityCalculation)
            .where(FacilityCalculation.facility_id == record_id(facility_id))
            .order_by(FacilityCalculation.calculated_at.desc(), FacilityCalculation.id.desc()))
        summaries = []
        for record in records:
            try:
                snapshot = record.input_snapshot
                if snapshot.get("version") != 1 or not isinstance(snapshot["equipment"], list):
                    raise ValueError("Invalid snapshot header.")
                summaries.append(CalculationSummary(record.id, record.calculated_at, CalculationStatus(record.status),
                    len(snapshot["equipment"]), record.notes))
            except (ValueError, KeyError, TypeError, AttributeError) as exc:
                logging.getLogger(__name__).exception("Invalid calculation history header #%s", record.id)
                raise ValueError(f"Saved calculation #{record.id} has invalid history metadata.") from exc
        return tuple(summaries)
