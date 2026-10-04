"""Replacement presentation; all calculation and persistence live in services."""
from decimal import Decimal, Context, localcontext
from collections.abc import Callable
from PySide6.QtCore import Signal, Qt
from PySide6.QtCharts import QChart
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel,
    QComboBox, QPushButton, QTableWidget, QListWidget, QMessageBox, QDialog, QSplitter, QPlainTextEdit, QProgressBar, QGridLayout)
from facility_rating_app.gui.operation_worker import OperationWorker
from facility_rating_app.gui.widgets.common import configure_table, populate, make_searchable, selected_combo_id, rating_display
from facility_rating_app.gui.widgets.scenario_chart import ScenarioChart
from facility_rating_app.gui.dialogs.equipment_dialog import EquipmentDialog
from facility_rating_app.gui.dialogs.excel_import_dialog import ExcelImportDialog
from facility_rating_app.gui.dialogs.specification_dialog import SpecificationDialog
from facility_rating_app.models.scenario import Scenario
from facility_rating_app.services.scenario_service import ScenarioService
from facility_rating_app.services.equipment_service import EquipmentService
from facility_rating_app.services.facility_service import FacilityService


class ScenarioPage(QWidget):
    applied = Signal(int)

    def __init__(self, service: ScenarioService, equipment: EquipmentService, facilities: FacilityService, parent=None) -> None:
        super().__init__(parent)
        self.service, self.equipment, self.facilities = service, equipment, facilities
        self.scenario: Scenario | None = None
        self.worker: OperationWorker | None = None
        self.applied_id: int | None = None
        self.archived_id: int | None = None
        self.pending_changes = []
        self.loaded_facility = None
        layout = QVBoxLayout(self)
        title = QLabel("Scenario analysis")
        title.setObjectName("pageTitle")
        layout.addWidget(title)
        self.controls = QWidget()
        form = QHBoxLayout(self.controls)
        self.facility, self.old, self.replacement = QComboBox(), QComboBox(), QComboBox()
        for label, combo in (("Facility", self.facility), ("Existing equipment", self.old), ("Replacement equipment", self.replacement)):
            column = QVBoxLayout()
            column.addWidget(QLabel(label))
            combo.setMinimumWidth(100)
            combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            column.addWidget(combo)
            form.addLayout(column, 1)
        self.operation = QComboBox()
        self.operation.addItems(["Replace", "Remove"])
        form.addWidget(self.operation)
        layout.addWidget(self.controls)
        self.change_list = QListWidget()
        self.change_list.setMaximumHeight(110)
        layout.addWidget(QLabel("Scenario changes (add each change, then calculate)"))
        layout.addWidget(self.change_list)
        self.actions = QWidget()
        actions = QGridLayout(self.actions)
        self.queue_button = QPushButton("Add change")
        self.remove_change_button = QPushButton("Remove selected change")
        self.calculate_button = QPushButton("Calculate scenario")
        self.apply_button = QPushButton("Apply scenario")
        self.discard_button = QPushButton("Discard Scenario")
        self.add_button = QPushButton("Add equipment…")
        self.import_button = QPushButton("Import Excel…")
        self.save_button = QPushButton("Save scenario")
        self.spec_button = QPushButton("Find by specifications…")
        self.spec_button.clicked.connect(self.find_specifications)
        for index, button in enumerate((self.queue_button, self.remove_change_button, self.spec_button, self.calculate_button, self.apply_button, self.discard_button, self.save_button, self.add_button, self.import_button)):
            actions.addWidget(button, index // 4, index % 4)
        layout.addWidget(self.actions)
        self.condition = QComboBox()
        self.condition.addItems(service.calculations.engine.conditions)
        layout.addWidget(self.condition)
        split = QSplitter(Qt.Orientation.Vertical)
        self.chart = ScenarioChart()
        self.chart.setMinimumHeight(260)
        split.addWidget(self.chart)
        self.table = QTableWidget()
        self.table.setMinimumHeight(100)
        configure_table(self.table, ["Temperature °F", "Condition", "Current A", "Proposed A", "Difference A", "% Change", "Current limiter", "Proposed limiter"])
        split.addWidget(self.table)
        layout.addWidget(split, 1)
        self.insights = QPlainTextEdit()
        self.insights.setReadOnly(True)
        self.insights.setMaximumHeight(90)
        layout.addWidget(self.insights)
        self.message = QLabel("Calculate a preview before applying. Saved assignments remain unchanged until you confirm.")
        self.message.setWordWrap(True)
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.message)
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.hide()
        layout.addWidget(self.progress)
        self.facility.currentIndexChanged.connect(self.load_equipment)
        for combo in (self.old, self.replacement):
            make_searchable(combo)
            combo.editTextChanged.connect(self.invalidate)
        self.old.currentIndexChanged.connect(self.invalidate)
        self.replacement.currentIndexChanged.connect(self.invalidate)
        self.condition.currentTextChanged.connect(self.render_chart)
        self.calculate_button.clicked.connect(self.calculate)
        self.apply_button.clicked.connect(self.apply_replacement)
        self.discard_button.clicked.connect(self.discard)
        self.add_button.clicked.connect(self.add_equipment)
        self.import_button.clicked.connect(self.import_equipment)
        self.save_button.clicked.connect(self.save_scenario)
        self.operation.currentIndexChanged.connect(self.operation_changed)
        self.queue_button.clicked.connect(self.add_change)
        self.remove_change_button.clicked.connect(self.remove_change)
        self.invalidate()

    def operation_changed(self):
        removing = self.operation.currentText() == "Remove"
        self.replacement.setEnabled(not removing)
        self.spec_button.setEnabled(not removing)
        self.invalidate()

    def selected_change(self):
        old = selected_combo_id(self.old)
        new = selected_combo_id(self.replacement) if self.operation.currentText() == "Replace" else None
        if old is None or (self.operation.currentText() == "Replace" and new is None):
            raise ValueError("Select a facility, existing equipment and, for a replacement, unassigned replacement equipment.")
        return old, new

    def add_change(self):
        if self.busy:
            return
        try:
            old, new = self.selected_change()
            if any(previous == old for previous, _ in self.pending_changes):
                raise ValueError("This equipment already has a scenario change. Remove that change first.")
            if new is not None and any(replacement == new for _, replacement in self.pending_changes):
                raise ValueError("This replacement is already used by another change.")
            self.pending_changes.append((old, new))
            label = (f"Replace {self.old.currentText()} with {self.replacement.currentText()}" if new is not None
                     else f"Remove {self.old.currentText()}")
            self.change_list.addItem(label)
            self.invalidate()
            self.message.setText(f"{len(self.pending_changes)} changes queued. Add another change or calculate.")
        except ValueError as exc:
            self.message.setText(str(exc))

    def remove_change(self):
        if self.busy:
            return
        row = self.change_list.currentRow()
        if row >= 0:
            self.pending_changes.pop(row)
            self.change_list.takeItem(row)
            self.invalidate()

    @staticmethod
    def change_labels(requests, equipment):
        def label(identifier):
            item = equipment.get(identifier)
            return (f"{item.code or item.name} — {item.equipment_type} [#{identifier}]"
                    if item is not None else f"Unavailable equipment [#{identifier}]")
        return [f"Replace {label(old)} with {label(new)}" if new is not None else f"Remove {label(old)}"
                for old, new in requests]

    def refresh_change_labels(self, equipment):
        selected = self.change_list.currentRow()
        self.change_list.clear()
        self.change_list.addItems(self.change_labels(self.pending_changes, equipment))
        self.change_list.setCurrentRow(selected)

    @property
    def busy(self) -> bool:
        return self.worker is not None

    def refresh(self) -> None:
        if self.busy:
            return
        try:
            selected = self.facility.currentData()
            self.facility.blockSignals(True)
            self.facility.clear()
            for item in self.facilities.list_facilities():
                self.facility.addItem(f"{item.name} — {item.substation}", item.id)
            self.facility.setCurrentIndex(max(0, self.facility.findData(selected)))
        except ValueError as exc:
            self.message.setText(str(exc))
        finally:
            self.facility.blockSignals(False)
        self.load_equipment()

    def load_equipment(self, *_: object) -> None:
        if self.loaded_facility != self.facility.currentData():
            self.pending_changes.clear()
            self.change_list.clear()
            self.loaded_facility = self.facility.currentData()
        self.invalidate()
        previous_old, previous_new = self.old.currentData(), self.replacement.currentData()
        self.old.clear()
        self.replacement.clear()
        if self.facility.currentData() is None:
            return
        try:
            facility = self.facilities.get(self.facility.currentData())
            items = self.equipment.list_equipment()
            self.refresh_change_labels({item.id: item for item in items})
            for item in items:
                combo = self.old if item.id in facility.equipment_ids else self.replacement
                combo.addItem(f"{item.code or item.name} — {item.equipment_type} [#{item.id}]", item.id)
            for combo, selected in ((self.old, previous_old), (self.replacement, previous_new)):
                combo.setCurrentIndex(max(0, combo.findData(selected)))
        except ValueError as exc:
            self.message.setText(str(exc))

    def invalidate(self, *_: object) -> None:
        self.scenario = None
        self.archived_id = None
        self.save_button.setEnabled(False)
        self.apply_button.setEnabled(False)
        self.table.setRowCount(0)
        self.insights.clear()
        self.chart.replace(QChart())

    def find_specifications(self):
        old_id = selected_combo_id(self.old)
        if old_id is None or self.facility.currentData() is None:
            self.message.setText("Select the facility and existing equipment first.")
            return
        try:
            facility = self.facilities.get(self.facility.currentData())
            dialog = SpecificationDialog(self.equipment, self.equipment.get(old_id), facility.equipment_ids, self)
            if dialog.exec() == QDialog.DialogCode.Accepted:
                self.load_equipment()
                self.replacement.setCurrentIndex(self.replacement.findData(dialog.selected_id))
        except ValueError as exc:
            self.message.setText(str(exc))

    def discard(self) -> None:
        if not self.busy:
            self.pending_changes.clear()
            self.change_list.clear()
            self.invalidate()
            self.message.setText("Scenario discarded. Saved facility assignments are unchanged.")

    def start_job(self, operation: Callable[[], object], callback: Callable[[object], None]) -> None:
        if self.busy:
            return
        self.controls.setEnabled(False)
        self.actions.setEnabled(False)
        self.message.setText("Working…")
        self.progress.show()
        self.worker = OperationWorker(operation, self)
        self.worker.completed.connect(callback)
        self.worker.failed.connect(self.operation_failed)
        self.worker.finished.connect(self.finished)
        self.worker.start()

    def operation_failed(self, message: str) -> None:
        # A failed apply (especially stale data) requires a new review before retry.
        self.scenario = None
        self.archived_id = None
        self.save_button.setEnabled(False)
        self.apply_button.setEnabled(False)
        self.message.setText(message)

    def finished(self) -> None:
        worker, self.worker = self.worker, None
        worker.deleteLater()
        self.progress.hide()
        self.controls.setEnabled(True)
        self.actions.setEnabled(True)
        self.apply_button.setEnabled(self.scenario is not None)
        self.save_button.setEnabled(self.scenario is not None and self.archived_id is None)
        if self.applied_id is not None:
            identifier, self.applied_id = self.applied_id, None
            self.pending_changes.clear()
            self.change_list.clear()
            self.load_equipment()
            self.applied.emit(identifier)

    def calculate(self) -> None:
        if self.busy:
            return
        self.invalidate()
        try:
            facility_id = self.facility.currentData()
            if facility_id is None:
                raise ValueError("Select a facility first.")
            requests = tuple(self.pending_changes) or (self.selected_change(),)
        except ValueError as exc:
            self.message.setText(str(exc))
            return
        self.start_job(lambda: self.service.preview_changes(facility_id, requests), self.show_scenario)

    def show_scenario(self, scenario: Scenario) -> None:
        self.scenario = scenario
        reviewed_equipment = {item.id: item for item in scenario.inputs.equipment}
        reviewed_equipment.update({c.replacement.id: c.replacement for c in scenario.changes if c.replacement is not None})
        self.refresh_change_labels(reviewed_equipment)
        unit = scenario.points[0].current.rating_unit
        self.table.setHorizontalHeaderLabels(["Temperature °F", "Condition", f"Current {unit}", f"Proposed {unit}",
                                             f"Difference {unit}", "% Change", "Current limiter", "Proposed limiter"])
        selected = self.condition.currentText()
        self.condition.blockSignals(True)
        self.condition.clear()
        self.condition.addItems(scenario.conditions)
        self.condition.setCurrentIndex(max(0, self.condition.findText(selected)))
        self.condition.blockSignals(False)
        def percentage(value: Decimal | None) -> Decimal | str:
            with localcontext(Context(prec=40)):
                return value.quantize(Decimal('.01')) if value is not None else "N/A"
        def limiters(result) -> str:
            if result.facility_rating is None:
                return "Missing: " + ", ".join(f"{r.label} [#{r.id}]" for r in result.missing_equipment)
            return ", ".join(f"{r.label} [#{r.id}]" for r in result.limiting_equipment)
        populate(self.table, [(index, [p.current.temperature_f, p.current.condition,
            p.current.facility_rating if p.current.facility_rating is not None else "Missing",
            p.proposed.facility_rating if p.proposed.facility_rating is not None else "Missing", p.difference,
            percentage(p.percentage),
            limiters(p.current), limiters(p.proposed)]) for index, p in enumerate(scenario.points)])
        for row in range(self.table.rowCount()):
            for column in (2, 3, 4):
                cell = self.table.item(row, column)
                if isinstance(cell.value, Decimal):
                    cell.setText(rating_display(cell.value))
        self.insights.setPlainText("\n".join(scenario.insights))
        self.message.setText("Preview only. Difference = proposed − current. N/A means missing data or a zero current rating.")
        self.render_chart()

    def render_chart(self, *_: object) -> None:
        if self.scenario is not None:
            self.chart.show_scenario(self.scenario, self.condition.currentText())

    def apply_replacement(self) -> None:
        if self.busy or self.scenario is None:
            return
        scenario = self.scenario
        equipment = {item.id: item for item in scenario.inputs.equipment}
        equipment.update({c.replacement.id: c.replacement for c in scenario.changes if c.replacement is not None})
        requests = tuple((c.old_id, c.replacement.id if c.replacement is not None else None) for c in scenario.changes)
        text = (f"Apply these changes to {scenario.inputs.facility.name}?\n"
                + "\n".join(self.change_labels(requests, equipment)) + "\n" +
                "This changes the saved assignment and saves before/after calculations. Existing history is preserved.")
        if QMessageBox.question(self, "Apply scenario", text, QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            return
        def applied(run) -> None:
            self.message.setText(f"Scenario applied. Calculation #{run.id} saved.")
            self.applied_id = scenario.inputs.facility.id
        self.start_job(lambda: self.service.apply(scenario), applied)

    def add_equipment(self) -> None:
        dialog = EquipmentDialog(self.equipment, parent=self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.load_equipment()
            self.replacement.setCurrentIndex(self.replacement.findData(dialog.saved_id))

    def import_equipment(self) -> None:
        dialog = ExcelImportDialog(self.equipment, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.load_equipment()
            if dialog.imported_ids:
                self.replacement.setCurrentIndex(self.replacement.findData(dialog.imported_ids[0]))

    def save_scenario(self) -> None:
        if self.busy or self.scenario is None or self.archived_id is not None:
            return
        scenario = self.scenario
        def saved(identifier: int) -> None:
            self.archived_id = identifier
            self.message.setText(f"Scenario #{identifier} saved to History. Facility assignments are unchanged.")
        self.start_job(lambda: self.service.save_preview(scenario), saved)
