from decimal import Decimal
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QVBoxLayout, QHBoxLayout, QLabel, QComboBox, QPushButton, QTableWidget, QHeaderView, QPlainTextEdit
from facility_rating_app.gui.widgets.async_page import AsyncPage
from facility_rating_app.gui.widgets.common import configure_table, populate
from facility_rating_app.gui.widgets.report_export_buttons import ReportExportButtons
from facility_rating_app.services.history_service import HistoryService
from facility_rating_app.services.report_service import calculation_report, scenario_report, Report


class ReportsPage(AsyncPage):
    def __init__(self, calculations, scenarios, history: HistoryService, preferences=None, parent=None) -> None:
        super().__init__(parent)
        self.calculations, self.scenarios, self.history_service = calculations, scenarios, history
        self.report: Report | None = None
        layout = QVBoxLayout(self)
        title = QLabel('Reports from saved snapshots')
        title.setObjectName('pageTitle')
        layout.addWidget(title)
        bar = QHBoxLayout()
        self.kind, self.source = QComboBox(), QComboBox()
        self.kind.addItems(['Calculation results', 'Facility rating table', 'Final facility rating format', 'Facility equipment', 'Equipment rating matrix', 'Scenario comparison'])
        load = QPushButton('Load report')
        refresh = QPushButton('Refresh history')
        for widget in (self.kind, self.source, load, refresh):
            bar.addWidget(widget)
        layout.addLayout(bar)
        self.metadata = QLabel()
        self.metadata.setWordWrap(True)
        self.metadata.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.metadata)
        self.details = QPlainTextEdit()
        self.details.setReadOnly(True)
        self.details.setMaximumHeight(90)
        self.details.hide()
        layout.addWidget(self.details)
        self.table = QTableWidget()
        layout.addWidget(self.table, 1)
        self.exports = ReportExportButtons(lambda: self.report, preferences)
        layout.addWidget(self.exports)
        self.exports.exported.connect(self.message.setText)
        layout.addWidget(self.progress)
        layout.addWidget(self.message)
        self.controls = [self.kind, self.source, load, refresh, self.exports]
        self.kind.currentIndexChanged.connect(self.refresh)
        self.source.currentIndexChanged.connect(self.clear_report)
        load.clicked.connect(self.load_selected)
        refresh.clicked.connect(self.refresh)

    def clear_report(self, *_: object) -> None:
        self.report = None
        self.table.setRowCount(0)
        self.metadata.clear()
        self.details.clear()
        self.details.hide()

    def refresh(self, *_: object) -> None:
        if self.busy:
            return
        self.clear_report()
        kind = self.kind.currentText()
        previous = self.source.currentData()
        def loaded(entries) -> None:
            self.source.clear()
            for entry in entries:
                self.source.addItem(f'#{entry.id} · {entry.facility} · {entry.created_at:%Y-%m-%d %H:%M} · {entry.status}', entry.id)
            self.source.setCurrentIndex(max(0, self.source.findData(previous)))
            self.message.setText('Choose a saved record and load its report.' if entries else 'No saved records yet. Calculate a facility or save a scenario first.')
        self.run_task(self.history_service.list_scenarios if kind == 'Scenario comparison' else self.history_service.list_calculations, loaded)

    def load_selected(self) -> None:
        identifier = self.source.currentData()
        if identifier is None:
            self.message.setText('Choose a saved record first.')
            return
        self.load_report(identifier, self.kind.currentText())

    def open_history(self, source: str, identifier: int) -> None:
        if self.busy:
            self.message.setText('A report is loading. Wait for it to finish, then reopen the history record.')
            return
        kind = 'Scenario comparison' if source == 'scenario' else 'Calculation results'
        self.kind.blockSignals(True)
        self.kind.setCurrentText(kind)
        self.kind.blockSignals(False)
        self.source.clear()
        self.source.addItem(f'Saved {source} #{identifier}', identifier)
        self.load_report(identifier, kind)

    def load_report(self, identifier: int, kind: str) -> None:
        if self.busy:
            return
        self.clear_report()
        self.run_task(lambda: scenario_report(self.scenarios.get_history(identifier)) if kind == 'Scenario comparison'
                      else calculation_report(self.calculations.get(identifier), kind), self.show_report)

    def show_report(self, report: Report) -> None:
        self.report = report
        self.metadata.setText(' · '.join(f'{key}: {value if value is not None else "Not applicable"}' for key, value in report.metadata if key not in {'Disclaimer', 'Insights', 'Notes'}))
        configure_table(self.table, list(report.headers))
        for column, header in enumerate(report.headers):
            self.table.setColumnHidden(column, header == 'Source Metadata')
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        populate(self.table, [(index, list(row)) for index, row in enumerate(report.rows)])
        for column, header in enumerate(report.headers):
            if header == '% Change':
                for row in range(self.table.rowCount()):
                    cell = self.table.item(row, column)
                    cell.setText(f'{cell.value:.2f}%' if isinstance(cell.value, Decimal) else 'N/A')
        details = '\n'.join(f'{key}: {value}' for key, value in report.metadata if key in {'Insights', 'Notes'} and value)
        self.details.setPlainText(details)
        self.details.setVisible(bool(details))
        self.table.resizeColumnsToContents()
        for column in range(self.table.columnCount()):
            self.table.setColumnWidth(column, min(260, self.table.columnWidth(column)))
        self.message.setText(f'{len(report.rows)} saved rows. Blank values mean missing data or undefined change; zeros remain zero. CSV includes snapshot metadata on every row.')
