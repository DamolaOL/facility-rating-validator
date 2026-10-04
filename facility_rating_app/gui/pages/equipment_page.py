from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (QComboBox, QDialog, QHBoxLayout, QLabel, QLineEdit,
    QMessageBox, QFileDialog, QPushButton, QTableWidget, QVBoxLayout, QWidget)
from facility_rating_app.gui.dialogs.excel_import_dialog import ExcelImportDialog
from facility_rating_app.gui.dialogs.excel_export_dialog import ExcelExportDialog
from facility_rating_app.services.excel_service import ExcelService
from facility_rating_app.gui.dialogs.equipment_dialog import EquipmentDialog
from facility_rating_app.gui.widgets.common import configure_table, display, populate, selected_id
from facility_rating_app.services.equipment_service import EquipmentService


class EquipmentPage(QWidget):
    def __init__(self, service: EquipmentService, parent=None) -> None:
        super().__init__(parent)
        self.service = service
        self.preferences = None
        layout = QVBoxLayout(self)
        title = QLabel("Equipment repository")
        title.setObjectName("pageTitle")
        layout.addWidget(title)
        layout.addWidget(QLabel("Manage equipment and supplied rating matrices."))
        toolbar = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search name or code…")
        self.type_filter, self.voltage_filter = QComboBox(), QComboBox()
        self.type_filter.setMinimumWidth(170)
        self.voltage_filter.setMinimumWidth(140)
        toolbar.addWidget(self.search, 1)
        toolbar.addWidget(self.type_filter)
        toolbar.addWidget(self.voltage_filter)
        self.add_button = QPushButton("+ Add equipment")
        self.add_button.clicked.connect(lambda: self.open_dialog())
        toolbar.addWidget(self.add_button)
        layout.addLayout(toolbar)
        excel_actions = QHBoxLayout()
        for label, handler in [("Import Excel…", self.import_excel),
                               ("Export Equipment Template…", lambda: self.export_excel(template=True)),
                               ("Export filtered equipment…", self.export_excel)]:
            button = QPushButton(label)
            button.clicked.connect(handler)
            excel_actions.addWidget(button)
        layout.addLayout(excel_actions)
        self.table = QTableWidget()
        configure_table(self.table, ["Name", "Code", "Type", "Voltage (kV)", "Capacity (A)", "Rating records"])
        layout.addWidget(self.table)
        actions = QHBoxLayout()
        self.view_button = QPushButton("View details / ratings")
        self.edit_button = QPushButton("Edit equipment")
        self.delete_button = QPushButton("Delete equipment")
        for button in (self.view_button, self.edit_button, self.delete_button):
            actions.addWidget(button)
        actions.addStretch()
        refresh = QPushButton("Refresh")
        refresh.clicked.connect(self.refresh)
        actions.addWidget(refresh)
        layout.addLayout(actions)
        self.message = QLabel()
        self.message.setWordWrap(True)
        layout.addWidget(self.message)
        self.view_button.clicked.connect(lambda: self.open_dialog(selected_id(self.table), True))
        self.edit_button.clicked.connect(lambda: self.open_dialog(selected_id(self.table)))
        self.delete_button.clicked.connect(self.delete_selected)
        self.table.itemDoubleClicked.connect(lambda _: self.open_dialog(selected_id(self.table), True))
        self.table.itemSelectionChanged.connect(self.update_actions)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(200)
        self.timer.timeout.connect(self.load_rows)
        self.search.textChanged.connect(lambda: self.timer.start())
        self.type_filter.currentIndexChanged.connect(self.load_rows)
        self.voltage_filter.currentIndexChanged.connect(self.load_rows)
        self.update_actions()

    def update_actions(self) -> None:
        enabled = selected_id(self.table) is not None
        for button in (self.view_button, self.edit_button, self.delete_button):
            button.setEnabled(enabled)

    def refresh(self) -> None:
        try:
            all_items = self.service.list_equipment()
            for combo, choices, label in [
                (self.type_filter, sorted({r.equipment_type for r in all_items}), "All types"),
                (self.voltage_filter, sorted({r.voltage for r in all_items if r.voltage is not None}), "All voltages (kV)")]:
                current = combo.currentData()
                combo.blockSignals(True)
                combo.clear()
                combo.addItem(label, None)
                for value in choices:
                    combo.addItem(display(value), value)
                combo.setCurrentIndex(max(0, combo.findData(current)))
                combo.blockSignals(False)
            self.load_rows()
        except ValueError as exc:
            self.message.setText(str(exc))

    def load_rows(self) -> None:
        try:
            records = self.service.list_equipment(self.search.text(), self.type_filter.currentData(), self.voltage_filter.currentData())
            populate(self.table, [(r.id, [r.name, r.code, r.equipment_type, r.voltage, r.capacity, len(r.ratings)]) for r in records])
            self.message.setText(f"{len(records)} equipment records" if records else "No matching equipment found.")
            self.update_actions()
        except ValueError as exc:
            self.message.setText(str(exc))

    def open_dialog(self, identifier: int | None = None, readonly: bool = False) -> None:
        try:
            data = self.service.get(identifier) if identifier is not None else None
            dialog = EquipmentDialog(self.service, data, readonly, self)
            if dialog.exec() == QDialog.DialogCode.Accepted:
                self.refresh()
                self.message.setText("Equipment saved successfully.")
        except ValueError as exc:
            self.message.setText(str(exc))

    def delete_selected(self) -> None:
        identifier = selected_id(self.table)
        if identifier is None:
            return
        try:
            record = self.service.get(identifier)
            answer = QMessageBox.question(self, "Delete equipment", f'Delete "{record.name}" and all its ratings?',
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
            if answer != QMessageBox.StandardButton.Yes:
                return
            self.service.delete(identifier)
            self.refresh()
            self.message.setText("Equipment deleted successfully.")
        except ValueError as exc:
            self.message.setText(str(exc))

    def import_excel(self) -> None:
        dialog = ExcelImportDialog(self.service, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.refresh()
            self.message.setText(f"Imported {len(dialog.imported_ids)} equipment records successfully.")
            if dialog.facility_id is not None:
                self.message.setText(f'Imported {len(dialog.imported_ids)} new records and assigned {len(dialog.assigned_ids)} equipment records to facility #{dialog.facility_id}. Open Facilities to view it.')

    def export_excel(self, checked: bool = False, *, template: bool = False) -> None:
        directory = self.preferences.current.export_directory if self.preferences else ''
        picker = QFileDialog(self, "Export equipment template" if template else "Export filtered equipment", directory)
        picker.setAcceptMode(QFileDialog.AcceptMode.AcceptSave)
        picker.setNameFilter("Excel workbook (*.xlsx)")
        picker.setDefaultSuffix("xlsx")
        picker.selectFile("equipment_template.xlsx" if template else "equipment.xlsx")
        if picker.exec() != QDialog.DialogCode.Accepted:
            return
        path = picker.selectedFiles()[0]
        search, kind, voltage = self.search.text(), self.type_filter.currentData(), self.voltage_filter.currentData()
        def export() -> None:
            records = None if template else self.service.list_equipment(search, kind, voltage)
            ExcelService(self.service).export(path, records)
        dialog = ExcelExportDialog(export, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.message.setText(f"Excel workbook exported to {path}")
