import logging
from PySide6.QtCore import QThread, Signal
from facility_rating_app.services.calculation_service import CalculationService


class CalculationWorker(QThread):
    completed = Signal(object)
    failed = Signal(str)

    def __init__(self, service: CalculationService, facility_id: int, notes: str, parent=None) -> None:
        super().__init__(parent)
        self.service, self.facility_id, self.notes = service, facility_id, notes

    def run(self) -> None:
        try:
            # Service opens and closes its own transaction in this thread.
            self.completed.emit(self.service.calculate(self.facility_id, self.notes))
        except ValueError as exc:
            self.failed.emit(str(exc))
        except Exception:
            logging.getLogger(__name__).exception("Calculation worker failed")
            self.failed.emit("Calculation failed. No successful result was reported; check the log and refresh history before retrying.")
