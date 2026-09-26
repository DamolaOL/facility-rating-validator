from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QComboBox, QDialog, QHBoxLayout, QLabel, QLineEdit, QPushButton,
    QPlainTextEdit, QProgressBar, QScrollArea, QTableWidget, QVBoxLayout, QWidget, QGridLayout)
from facility_rating_app.config.constants import DEFAULT_CONDITIONS
from facility_rating_app.models.calculation import CalculationRun, CalculationInput
from facility_rating_app.models.rating import CalculationStatus
from facility_rating_app.services.calculation_service import CalculationService
from facility_rating_app.services.equipment_service import EquipmentService
from facility_rating_app.services.facility_service import FacilityService
from facility_rating_app.services.dashboard_service import equipment_composition
from facility_rating_app.gui.calculation_worker import CalculationWorker
from facility_rating_app.gui.dialogs.facility_dialog import FacilityDialog
from facility_rating_app.gui.widgets.common import configure_table, display, populate, rating_display
from facility_rating_app.gui.widgets.metric_card import MetricCard
from facility_rating_app.gui.widgets.report_export_buttons import ReportExportButtons
from facility_rating_app.services.report_service import calculation_report
from facility_rating_app.gui.widgets.rating_chart import RatingChart
from facility_rating_app.gui.widgets.rating_results_table import RatingResultsTable, CONDITION_LABELS


def plain_label(text: str = "") -> QLabel:
    label = QLabel(text)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    return label


class FacilityDetailPage(QWidget):
    def __init__(self, calculations: CalculationService, facilities: FacilityService,
                 equipment: EquipmentService, parent=None) -> None:
        super().__init__(parent)
        self.calculations, self.facilities, self.equipment = calculations, facilities, equipment
        self.worker: CalculationWorker | None = None
        self.run: CalculationRun | None = None
        self.last_calculated = "Never"
        self.preferred_reference = None
        self.preferences = None
        layout = QVBoxLayout(self)
        title = plain_label("Calculate facility rating")
        title.setObjectName("pageTitle")
        layout.addWidget(title)
        toolbar = QHBoxLayout()
        self.facility_selector = QComboBox()
        self.facility_selector.setMinimumWidth(250)
        toolbar.addWidget(self.facility_selector, 1)
        self.refresh_button = QPushButton("Refresh")
        self.refresh_button.clicked.connect(self.refresh)
        toolbar.addWidget(self.refresh_button)
        self.edit_button = QPushButton("Edit facility / equipment")
        self.edit_button.clicked.connect(self.edit_facility)
        toolbar.addWidget(self.edit_button)
        self.calculate_button = QPushButton("Calculate and save")
        self.calculate_button.clicked.connect(self.calculate)
        toolbar.addWidget(self.calculate_button)
        layout.addLayout(toolbar)
        self.notes = QLineEdit()
        self.notes.setPlaceholderText("Optional notes for the next calculation")
        layout.addWidget(self.notes)
        history_row = QHBoxLayout()
        history_row.addWidget(QLabel("Saved calculations"))
        self.history = QComboBox()
        history_row.addWidget(self.history, 1)
        layout.addLayout(history_row)
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.hide()
        layout.addWidget(self.progress)
        self.message = plain_label()
        layout.addWidget(self.message)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        content = QWidget()
        body = QVBoxLayout(content)
        self.metadata = plain_label("Select a facility to review its equipment and run a calculation.")
        self.metadata.setStyleSheet("font-size: 15px; font-weight: 600;")
        body.addWidget(self.metadata)
        self.snapshot_notice = plain_label()
        body.addWidget(self.snapshot_notice)
        self.equipment_toggle = QPushButton("Show / hide assigned equipment")
        self.equipment_toggle.clicked.connect(lambda: self.equipment_table.setVisible(not self.equipment_table.isVisible()))
        equipment_actions = QHBoxLayout()
        equipment_actions.addWidget(self.equipment_toggle)
        self.review_button = QPushButton("Review current equipment")
        self.review_button.clicked.connect(self.review_current)
        equipment_actions.addWidget(self.review_button)
        body.addLayout(equipment_actions)
        self.equipment_table = QTableWidget()
        configure_table(self.equipment_table, ["Equipment", "Code", "Equipment category", "Type", "Voltage (kV)", "Rating records"])
        self.equipment_table.setFixedHeight(165)
        body.addWidget(self.equipment_table)
        self.results_panel = QWidget()
        results_layout = QVBoxLayout(self.results_panel)
        results_layout.setContentsMargins(0, 0, 0, 0)
        reference_row = QHBoxLayout()
        reference_row.addWidget(QLabel("Reference temperature (°F)"))
        self.reference = QComboBox()
        reference_row.addWidget(self.reference)
        reference_row.addStretch()
        results_layout.addLayout(reference_row)
        cards = QGridLayout()
        self.cards_layout = cards
        self.cards = {}
        for condition in DEFAULT_CONDITIONS:
            card = MetricCard(CONDITION_LABELS[condition])
            self.cards[condition] = card
            cards.addWidget(card, 0, len(self.cards) - 1)
        results_layout.addLayout(cards)
        charts = QHBoxLayout()
        self.profile, self.distribution = RatingChart(), RatingChart()
        charts.addWidget(self.profile, 1)
        charts.addWidget(self.distribution, 1)
        results_layout.addLayout(charts)
        self.composition = plain_label()
        results_layout.addWidget(self.composition)
        results_layout.addWidget(plain_label("Incomplete points are omitted from charts. Every co-limiter is counted once per complete point; totals may exceed the number of points."))
        results_layout.addWidget(QLabel("Detailed facility rating table"))
        self.table = RatingResultsTable()
        results_layout.addWidget(self.table)
        self.report_exports = ReportExportButtons(lambda: calculation_report(self.run, 'Facility rating table') if self.run else None)
        results_layout.addWidget(self.report_exports)
        self.report_exports.exported.connect(self.message.setText)
        self.warnings = QPlainTextEdit()
        self.warnings.setReadOnly(True)
        self.warnings.setMaximumHeight(130)
        results_layout.addWidget(self.warnings)
        body.addWidget(self.results_panel)
        self.results_panel.hide()
        body.addStretch()
        scroll.setWidget(content)
        layout.addWidget(scroll, 1)
        self.facility_selector.currentIndexChanged.connect(self.facility_changed)
        self.history.currentIndexChanged.connect(self.history_changed)
        self.reference.currentIndexChanged.connect(self.update_cards)
        self.set_busy(False)

    @property
    def busy(self) -> bool:
        return self.worker is not None

    def set_busy(self, busy: bool) -> None:
        for widget in (self.facility_selector, self.refresh_button, self.notes, self.history, self.review_button):
            widget.setEnabled(not busy)
        selected = self.facility_selector.currentData() is not None
        self.calculate_button.setEnabled(not busy and selected)
        self.edit_button.setEnabled(not busy and selected)
        self.progress.setVisible(busy)

    def refresh(self) -> None:
        if self.busy:
            return
        selected = self.facility_selector.currentData()
        try:
            facilities = self.facilities.list_facilities()
            self.facility_selector.blockSignals(True)
            self.facility_selector.clear()
            for facility in facilities:
                self.facility_selector.addItem(f"{facility.name} — {facility.substation}", facility.id)
            self.facility_selector.setCurrentIndex(max(0, self.facility_selector.findData(selected)))
            self.facility_selector.blockSignals(False)
            self.facility_changed()
        except ValueError as exc:
            self.message.setText(str(exc))
        self.set_busy(False)

    def open_facility(self, identifier: int) -> None:
        if self.busy:
            self.message.setText("A calculation is running. Wait for it to finish before selecting another facility.")
            return
        self.refresh()
        self.facility_selector.setCurrentIndex(self.facility_selector.findData(identifier))

    def show_inputs(self, inputs: CalculationInput) -> None:
        facility = inputs.facility
        voltage = f"{display(facility.voltage)} kV" if facility.voltage is not None else "Not specified"
        self.metadata.setText(f"{facility.name} · {facility.substation}\nVoltage: {voltage} · Equipment: {len(inputs.equipment)} · Last calculated: {self.last_calculated}")
        populate(self.equipment_table, [(item.id, [item.name, item.code, item.category, item.equipment_type, item.voltage, len(item.ratings)]) for item in inputs.equipment])

    def clear_display(self) -> None:
        """Do not leave another run's data visible when selection/loading changes."""
        self.run = None
        self.results_panel.hide()
        self.snapshot_notice.clear()
        self.metadata.setText("No calculation loaded. Review current equipment or select a saved run.")
        self.equipment_table.setRowCount(0)
        self.table.setRowCount(0)
        self.warnings.clear()

    def facility_changed(self) -> None:
        self.clear_display()
        self.message.clear()
        identifier = self.facility_selector.currentData()
        self.last_calculated = "Never"
        self.history.blockSignals(True)
        self.history.clear()
        self.history.blockSignals(False)
        if identifier is None:
            self.metadata.setText("No facilities yet. Create one on the Facilities page.")
            self.equipment_table.setRowCount(0)
            self.set_busy(False)
            return
        try:
            self.load_history()
            if self.run is None:
                self.show_inputs(self.calculations.preview(identifier))
                self.equipment_table.show()
                self.snapshot_notice.setText("Current equipment. Review the assignments, then calculate and save.")
        except ValueError as exc:
            self.message.setText(str(exc))
        self.set_busy(False)

    def load_history(self, select_id: int | None = None) -> None:
        summaries = self.calculations.list_history(self.facility_selector.currentData())
        self.last_calculated = summaries[0].calculated_at.strftime("%Y-%m-%d %H:%M:%S UTC") if summaries else "Never"
        self.history.blockSignals(True)
        self.history.clear()
        if not summaries:
            self.history.addItem("No saved calculations", None)
        for summary in summaries:
            self.history.addItem(f"#{summary.id} · {summary.calculated_at:%Y-%m-%d %H:%M:%S} UTC · {summary.status.value} · {summary.equipment_count} equipment", summary.id)
        self.history.setCurrentIndex(max(0, self.history.findData(select_id)))
        self.history.blockSignals(False)
        self.history_changed()

    def history_changed(self) -> None:
        self.clear_display()
        identifier = self.history.currentData()
        if identifier is not None:
            try:
                self.show_run(self.calculations.get(identifier))
            except ValueError as exc:
                self.message.setText(str(exc))

    def show_run(self, run: CalculationRun) -> None:
        self.run = run
        if tuple(self.cards) != run.conditions:
            while self.cards_layout.count():
                previous = self.cards_layout.takeAt(0).widget()
                previous.hide()
                previous.deleteLater()
            self.cards = {}
            for index, condition in enumerate(run.conditions):
                card = MetricCard(CONDITION_LABELS.get(condition, condition))
                self.cards[condition] = card
                self.cards_layout.addWidget(card, index // 5, index % 5)
                self.cards_layout.setColumnStretch(index % 5, 1)
        self.show_inputs(run.inputs)
        self.equipment_table.hide()
        self.snapshot_notice.setText(f"Saved snapshot #{run.id} · {run.calculated_at:%Y-%m-%d %H:%M:%S} UTC · {run.status.value}\n"
            "Equipment and ratings shown belong to this run. Recalculate to include later edits."
            + (f"\nNotes: {run.notes}" if run.notes else ""))
        self.reference.blockSignals(True)
        previous = self.reference.currentData()
        if previous is None:
            previous = self.preferred_reference
        self.report_exports.preferences = self.preferences
        self.reference.clear()
        for temperature in run.temperatures:
            self.reference.addItem(display(temperature), temperature)
        self.reference.setCurrentIndex(max(0, self.reference.findData(previous)))
        self.reference.blockSignals(False)
        self.update_cards()
        self.profile.show_profile(run)
        self.distribution.show_distribution(run)
        self.composition.setText("Equipment composition: " + " · ".join(f"{kind}: {count}" for kind, count in equipment_composition(run)))
        self.table.show_run(run)
        warnings = [warning for result in run.results for warning in result.warnings]
        self.warnings.setPlainText("\n".join(warnings))
        self.warnings.setVisible(bool(warnings))
        incomplete = sum(result.status == CalculationStatus.INCOMPLETE for result in run.results)
        self.message.setText(f"Saved run: {len(run.results) - incomplete}/{len(run.results)} complete operating points."
                             + (f" WARNING: {incomplete} incomplete points; missing equipment is identified in the table and warnings below." if incomplete else ""))
        self.results_panel.show()

    def update_cards(self) -> None:
        if self.run is None:
            return
        temperature = self.reference.currentData()
        points = {r.condition: r for r in self.run.results if r.temperature_f == temperature}
        for condition, card in self.cards.items():
            result = points.get(condition)
            card.setToolTip("")
            if result is None:
                card.value.setText("Not evaluated")
                card.detail.clear()
            elif result.facility_rating is None:
                card.value.setText("Incomplete")
                card.detail.setText("Missing: " + ", ".join(ref.label for ref in result.missing_equipment))
                card.setToolTip("\n".join(result.warnings))
            else:
                card.value.setText(f"{rating_display(result.facility_rating)} {result.rating_unit}")
                card.detail.setText(f"at {display(temperature)} °F\n" + ", ".join(ref.label for ref in result.limiting_equipment))
                card.setToolTip(f"Exact rating: {result.facility_rating} {result.rating_unit}")

    def calculate(self) -> None:
        identifier = self.facility_selector.currentData()
        if self.busy or identifier is None:
            return
        self.worker = CalculationWorker(self.calculations, identifier, self.notes.text(), self)
        self.worker.completed.connect(self.calculation_completed)
        self.worker.failed.connect(self.message.setText)
        self.worker.finished.connect(self.calculation_finished)
        self.set_busy(True)
        self.message.setText("Calculating and saving every operating point…")
        self.worker.start()

    def calculation_completed(self, run: CalculationRun) -> None:
        self.notes.clear()
        self.last_calculated = run.calculated_at.strftime("%Y-%m-%d %H:%M:%S UTC")
        try:
            self.load_history(run.id)
        except ValueError as exc:
            self.history.blockSignals(True)
            self.history.clear()
            self.history.addItem(f"#{run.id} · saved; refresh history to see all runs", run.id)
            self.history.blockSignals(False)
            self.show_run(run)
            self.message.setText(f"Run #{run.id} was saved, but history could not refresh: {exc}")

    def calculation_finished(self) -> None:
        worker = self.worker
        self.worker = None
        self.set_busy(False)
        if worker is not None:
            worker.deleteLater()

    def edit_facility(self) -> None:
        identifier = self.facility_selector.currentData()
        if identifier is None or self.busy:
            return
        try:
            dialog = FacilityDialog(self.facilities, self.equipment.list_equipment(), self.facilities.get(identifier), self, equipment_service=self.equipment)
            if dialog.exec() == QDialog.DialogCode.Accepted:
                self.refresh()
                self.message.setText("Facility saved. Calculate again to capture the updated equipment; existing history is unchanged.")
        except ValueError as exc:
            self.message.setText(str(exc))


    def review_current(self) -> None:
        identifier = self.facility_selector.currentData()
        if identifier is None or self.busy:
            return
        try:
            inputs = self.calculations.preview(identifier)
            self.run = None
            self.results_panel.hide()
            self.history.blockSignals(True)
            self.history.setCurrentIndex(-1)
            self.history.blockSignals(False)
            self.show_inputs(inputs)
            self.equipment_table.show()
            self.snapshot_notice.setText("Current equipment assignments. Calculate and save to create a new snapshot.")
            self.message.clear()
        except ValueError as exc:
            self.message.setText(str(exc))
