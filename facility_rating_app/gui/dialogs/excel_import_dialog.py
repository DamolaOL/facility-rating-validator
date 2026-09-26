"""An explicit, value-only import workflow; database work lives in services."""
from collections.abc import Callable

from facility_rating_app.gui.operation_worker import OperationWorker
from PySide6.QtGui import QPixmap
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QWizard, QWizardPage, QVBoxLayout, QHBoxLayout, QLabel,
    QPushButton, QLineEdit, QFileDialog, QComboBox, QSpinBox, QTableWidget,
    QTableWidgetItem, QFormLayout, QScrollArea, QWidget, QTextEdit, QCheckBox, QProgressBar)

from facility_rating_app.services.excel_service import (ExcelService, FIELDS, ImportPlan,
    SheetData, auto_mapping, read_workbook, read_sheet)
from facility_rating_app.services.equipment_service import EquipmentService


class ImportPage(QWizardPage):
    def __init__(self, title: str, complete: Callable[[], bool]) -> None:
        super().__init__()
        self.setTitle(title)
        self.complete = complete

    def isComplete(self) -> bool:
        return self.complete()


class ExcelImportDialog(QWizard):
    def __init__(self, equipment: EquipmentService, parent=None) -> None:
        super().__init__(parent)
        self.service = ExcelService(equipment)
        self.content: bytes | None = None
        self.sheet_data: SheetData | None = None
        self.plan: ImportPlan | None = None
        self.imported_ids: tuple[int, ...] = ()
        self.worker: OperationWorker | None = None
        self.pending_accept = False
        self.mapping: dict[str, QComboBox] = {}
        self.setWizardStyle(QWizard.WizardStyle.ModernStyle)
        # Explicit artwork avoids Qt's macOS bundle lookup in offscreen/CLI launches.
        for role in (QWizard.WizardPixmap.BackgroundPixmap,):
            artwork = QPixmap(1, 1)
            artwork.fill(Qt.GlobalColor.transparent)
            self.setPixmap(role, artwork)
        self.setWindowTitle("Import equipment from Excel")
        self.resize(1000, 740)
        self.setButtonText(QWizard.WizardButton.FinishButton, "Import equipment")
        self.setOption(QWizard.WizardOption.NoBackButtonOnStartPage)
        self.file_page = ImportPage("1. Select workbook", lambda: self.content is not None and not self.busy)
        layout = QVBoxLayout(self.file_page)
        layout.addWidget(QLabel("Import equipment and supplied ratings. Matching Location + Equipment Category + Equipment Type records are skipped if identical; changes require review."))
        self.path = QLineEdit()
        self.path.setReadOnly(True)
        layout.addWidget(self.path)
        browse = QPushButton("Select Excel file…")
        browse.clicked.connect(self.browse)
        layout.addWidget(browse)
        layout.addStretch()
        self.addPage(self.file_page)
        self.sheet_page = ImportPage("2. Select sheet and preview", lambda: self.sheet_data is not None and not self.busy)
        layout = QVBoxLayout(self.sheet_page)
        bar = QHBoxLayout()
        self.sheet = QComboBox()
        self.header_row = QSpinBox()
        self.header_row.setRange(1, 1000000)
        self.rating_unit = QComboBox()
        self.rating_unit.addItem("From report title", None)
        self.rating_unit.addItem("A (amperes)", "A")
        self.rating_unit.addItem("MVA", "MVA")
        reload = QPushButton("Load preview")
        reload.clicked.connect(self.load_preview)
        for widget in (QLabel("Sheet"), self.sheet, QLabel("Header row"), self.header_row, reload):
            bar.addWidget(widget)
        layout.addLayout(bar)
        unit_bar = QHBoxLayout()
        unit_bar.addWidget(QLabel("Utility report rating unit (required if absent from title)"))
        unit_bar.addWidget(self.rating_unit)
        layout.addLayout(unit_bar)
        self.preview = QTableWidget()
        self.preview.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        layout.addWidget(self.preview)
        layout.addWidget(QLabel("Preview shows the first 50 rows. Utility exports are detected automatically and expanded by temperature. Validation checks every row."))
        self.sheet.currentIndexChanged.connect(self.invalidate_sheet)
        self.header_row.valueChanged.connect(self.invalidate_sheet)
        self.rating_unit.currentIndexChanged.connect(self.invalidate_sheet)
        self.addPage(self.sheet_page)
        self.mapping_page = ImportPage("3. Map columns", lambda: not self.busy)
        layout = QVBoxLayout(self.mapping_page)
        layout.addWidget(QLabel("Map Name and Type. Map Temperature and rating columns to import matrices. Leave unrelated columns ignored."))
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        self.mapping_widget = QWidget()
        self.mapping_form = QFormLayout(self.mapping_widget)
        scroll.setWidget(self.mapping_widget)
        layout.addWidget(scroll)
        self.addPage(self.mapping_page)
        self.review_page = ImportPage("4. Validate and confirm", lambda: bool(self.plan and not self.plan.errors and self.confirm.isChecked() and not self.busy))
        layout = QVBoxLayout(self.review_page)
        self.report = QTextEdit()
        self.report.setReadOnly(True)
        layout.addWidget(self.report)
        self.confirm = QCheckBox("I have reviewed the validation results and confirm inserting these new equipment records.")
        self.confirm.toggled.connect(self.review_page.completeChanged)
        layout.addWidget(self.confirm)
        self.addPage(self.review_page)
        self.progress_bars: list[QProgressBar] = []
        self.status_labels: list[QLabel] = []
        for index in self.pageIds():
            progress = QProgressBar()
            progress.setRange(0, 0)
            progress.hide()
            self.page(index).layout().addWidget(progress)
            self.progress_bars.append(progress)
            label = QLabel()
            label.setWordWrap(True)
            label.setTextFormat(Qt.TextFormat.PlainText)
            self.page(index).layout().addWidget(label)
            self.status_labels.append(label)
        self.currentIdChanged.connect(self.page_changed)

    def set_status(self, text: str) -> None:
        for label in self.status_labels:
            label.setText(text)

    @property
    def busy(self) -> bool:
        return self.worker is not None

    def start_job(self, operation: Callable[[], object], callback: Callable[[object], None]) -> None:
        if self.busy:
            return
        self.set_status("Working…")
        for progress in self.progress_bars:
            progress.show()
        self.worker = OperationWorker(operation, self)
        for index in self.pageIds():
            self.page(index).setEnabled(False)
        for button in (QWizard.WizardButton.BackButton, QWizard.WizardButton.NextButton, QWizard.WizardButton.FinishButton, QWizard.WizardButton.CancelButton):
            self.button(button).setEnabled(False)
        self.worker.completed.connect(callback)
        self.worker.failed.connect(self.set_status)
        self.worker.finished.connect(self.job_finished)
        self.worker.start()

    def job_finished(self) -> None:
        worker, self.worker = self.worker, None
        worker.deleteLater()
        for progress in self.progress_bars:
            progress.hide()
        for index in self.pageIds():
            self.page(index).setEnabled(True)
        self.button(QWizard.WizardButton.CancelButton).setEnabled(True)
        self.button(QWizard.WizardButton.BackButton).setEnabled(self.currentId() > 0)
        self.currentPage().completeChanged.emit()
        if self.pending_accept:
            super().accept()

    def browse(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Select equipment workbook", "", "Excel workbooks (*.xlsx *.xlsm)")
        if path:
            self.load_file(path)

    def load_file(self, path: str) -> None:
        if self.busy:
            return
        self.content = None
        self.rating_unit.setCurrentIndex(0)
        self.path.clear()
        self.invalidate_sheet()
        self.file_page.completeChanged.emit()
        def loaded(result: object) -> None:
            self.content, names = result
            self.path.setText(path)
            self.sheet.clear()
            self.sheet.addItems(names)
            self.set_status("Workbook loaded. Continue to select a sheet.")
        self.start_job(lambda: read_workbook(path), loaded)

    def invalidate_sheet(self, *_: object) -> None:
        self.sheet_data, self.plan = None, None
        self.mapping.clear()
        self.preview.setRowCount(0)
        self.confirm.setChecked(False)
        self.sheet_page.completeChanged.emit()

    def load_preview(self) -> None:
        if self.content is None or self.busy:
            return
        self.invalidate_sheet()
        content, name, header = self.content, self.sheet.currentText(), self.header_row.value()
        def loaded(result: object) -> None:
            self.sheet_data = result
            self.preview.setColumnCount(len(result.headers))
            self.preview.setHorizontalHeaderLabels(result.headers)
            self.preview.setRowCount(min(50, len(result.rows)))
            for row, values in enumerate(result.rows[:50]):
                for column, value in enumerate(values):
                    item = QTableWidgetItem("" if value is None else str(value))
                    item.setToolTip(item.text())
                    self.preview.setItem(row, column, item)
            self.preview.setVerticalHeaderLabels([str(result.source_rows[row] if result.source_rows else result.first_row + row) for row in range(self.preview.rowCount())])
            self.preview.resizeColumnsToContents()
            self.set_status(f"{len(result.rows)} source rows. Continue to column mapping.")
        unit = self.rating_unit.currentData()
        self.start_job(lambda: read_sheet(content, name, header, unit), loaded)

    def mapping_values(self) -> dict[str, int]:
        return {key: combo.currentData() for key, combo in self.mapping.items() if combo.currentData() is not None}

    def page_changed(self, index: int) -> None:
        # Approval is tied to the current review, never to a previous mapping.
        self.plan = None
        self.confirm.setChecked(False)
        if index == 2 and self.sheet_data is not None and not self.mapping:
            while self.mapping_form.rowCount():
                self.mapping_form.removeRow(0)
            self.mapping.clear()
            automatic = auto_mapping(self.sheet_data)
            fields = dict(FIELDS)
            fields.update({key: key for key in automatic if key.startswith("rating:")})
            for key, label in fields.items():
                combo = QComboBox()
                combo.addItem("Ignore", None)
                for column, header in enumerate(self.sheet_data.headers):
                    combo.addItem(f"Column {column + 1}: {header or '(blank header)'}", column)
                combo.setCurrentIndex(combo.findData(automatic[key]) if key in automatic else 0)
                self.mapping[key] = combo
                self.mapping_form.addRow(label, combo)
        elif index == 3 and self.sheet_data is not None:
            self.plan = None
            self.confirm.setChecked(False)
            self.report.setPlainText("Validating all rows…")
            sheet, mapping = self.sheet_data, self.mapping_values()
            self.start_job(lambda: self.service.validate(sheet, mapping), self.show_plan)

    def show_plan(self, plan: ImportPlan) -> None:
        self.plan = plan
        lines = [f"{len(plan.equipment)} equipment records; {sum(len(item.ratings) for item in plan.equipment)} supplied rating values.",
                 f"{len(plan.skipped)} existing records skipped; {len(plan.errors)} errors; {len(plan.warnings)} warnings.",
                 "Repeat-import matching requires Location, Equipment Category and Equipment Type. Missing identity fields cannot be matched automatically."]
        lines.extend(plan.errors)
        lines.extend(plan.warnings)
        self.report.setPlainText("\n".join(lines))
        self.set_status("Fix errors using Back, or confirm to import." if plan.errors else "Validation complete. Review and confirm.")

    def accept(self) -> None:
        if self.currentId() != 3 or self.busy or not self.plan or self.plan.errors or not self.confirm.isChecked():
            return
        plan = self.plan
        def inserted(ids: tuple[int, ...]) -> None:
            self.imported_ids = ids
            self.pending_accept = True
        self.start_job(lambda: self.service.insert(plan), inserted)

    def reject(self) -> None:
        if not self.busy:
            super().reject()

    def closeEvent(self, event) -> None:
        if self.busy:
            event.ignore()
        else:
            super().closeEvent(event)
