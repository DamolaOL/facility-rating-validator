from collections.abc import Callable
from PySide6.QtCore import Signal
from PySide6.QtWidgets import QWidget, QHBoxLayout, QPushButton, QFileDialog, QDialog, QMessageBox
from facility_rating_app.services.report_service import Report
from facility_rating_app.services.report_export import export_report
from facility_rating_app.gui.dialogs.operation_dialog import OperationDialog


class ReportExportButtons(QWidget):
    exported = Signal(str)

    def __init__(self, provider: Callable[[], Report | None], preferences=None, parent=None) -> None:
        super().__init__(parent)
        self.provider, self.preferences = provider, preferences
        bar = QHBoxLayout(self)
        bar.setContentsMargins(0, 0, 0, 0)
        for label, suffix in (('Export Excel…', 'xlsx'), ('Export CSV…', 'csv')):
            button = QPushButton(label)
            button.clicked.connect(lambda checked=False, ext=suffix: self.export(ext))
            bar.addWidget(button)

    def export(self, suffix: str) -> None:
        report = self.provider()
        if report is None:
            QMessageBox.information(self, 'No report selected', 'Load saved results before exporting.')
            return
        directory = self.preferences.current.export_directory if self.preferences else ''
        picker = QFileDialog(self, 'Export ' + report.title, directory)
        picker.setAcceptMode(QFileDialog.AcceptMode.AcceptSave)
        picker.setNameFilter(f'{suffix.upper()} (*.{suffix})')
        picker.setDefaultSuffix(suffix)
        picker.selectFile('report.' + suffix)
        if picker.exec() != QDialog.DialogCode.Accepted:
            return
        path = picker.selectedFiles()[0]
        dialog = OperationDialog(lambda: export_report(report, path), self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.exported.emit(f"Report exported successfully to {path}")
