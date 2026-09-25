from collections.abc import Callable
from PySide6.QtWidgets import QDialog, QVBoxLayout, QLabel, QDialogButtonBox, QProgressBar
from facility_rating_app.gui.operation_worker import OperationWorker


class OperationDialog(QDialog):
    """Keep a modal owner alive until the background export has fully stopped."""
    def __init__(self, operation: Callable[[], object], parent=None, *, title: str = "Export report") -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(500, 160)
        self.success = False
        layout = QVBoxLayout(self)
        self.message = QLabel("Working…")
        self.message.setWordWrap(True)
        layout.addWidget(self.message)
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        layout.addWidget(self.progress)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        self.buttons.setEnabled(False)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)
        self.worker = OperationWorker(operation, self)
        self.worker.completed.connect(self.completed)
        self.worker.failed.connect(self.message.setText)
        self.worker.finished.connect(self.finished_export)
        self.worker.start()

    def completed(self, _: object) -> None:
        self.success = True
        self.message.setText("Operation completed successfully.")

    def finished_export(self) -> None:
        worker, self.worker = self.worker, None
        worker.deleteLater()
        self.buttons.setEnabled(True)
        self.progress.hide()
        if self.success:
            self.accept()

    def reject(self) -> None:
        if self.worker is None:
            super().reject()

    def closeEvent(self, event) -> None:
        if self.worker is not None:
            event.ignore()
        else:
            super().closeEvent(event)
