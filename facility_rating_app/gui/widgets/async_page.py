"""Shared lifetime and progress handling for read-only history/report loading."""
from collections.abc import Callable
from PySide6.QtCore import Signal, Qt
from PySide6.QtWidgets import QWidget, QProgressBar, QLabel
from facility_rating_app.gui.operation_worker import OperationWorker


class AsyncPage(QWidget):
    completed = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.worker: OperationWorker | None = None
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.hide()
        self.message = QLabel()
        self.message.setWordWrap(True)
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        self.controls: list[QWidget] = []

    @property
    def busy(self) -> bool:
        return self.worker is not None

    def run_task(self, operation: Callable[[], object], callback: Callable[[object], None]) -> None:
        if self.busy:
            return
        self.message.setText('Loading…')
        self.progress.show()
        for widget in self.controls:
            widget.setEnabled(False)
        self.worker = OperationWorker(operation, self)
        self.worker.completed.connect(callback)
        self.worker.failed.connect(self.message.setText)
        self.worker.finished.connect(self.task_finished)
        self.worker.start()

    def task_finished(self) -> None:
        worker, self.worker = self.worker, None
        worker.deleteLater()
        self.progress.hide()
        for widget in self.controls:
            widget.setEnabled(True)
        self.completed.emit()
