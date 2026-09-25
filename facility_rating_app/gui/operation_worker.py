"""Background operations with queued results and predictable error reporting."""
from collections.abc import Callable
import logging
from PySide6.QtCore import QThread, Signal


class OperationWorker(QThread):
    completed = Signal(object)
    failed = Signal(str)

    def __init__(self, operation: Callable[[], object], parent=None) -> None:
        super().__init__(parent)
        self.operation = operation

    def run(self) -> None:
        try:
            self.completed.emit(self.operation())
        except (ValueError, OSError) as exc:
            self.failed.emit(str(exc))
        except Exception:
            logging.exception("Background operation failed")
            self.failed.emit("The Background operation failed. Check the workbook and file access, then retry.")


