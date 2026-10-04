from PySide6.QtCore import Signal, Qt
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QLineEdit, QPushButton, QTableWidget, QVBoxLayout, QWidget, QMessageBox
from facility_rating_app.gui.dialogs.facility_dialog import FacilityDialog
from facility_rating_app.gui.widgets.common import configure_table, populate, selected_id
from facility_rating_app.services.equipment_service import EquipmentService
from facility_rating_app.services.facility_service import FacilityService


class FacilitiesPage(QWidget):
    dashboard_requested = Signal(int)
    facility_deleted = Signal(int)

    def __init__(self, service: FacilityService, equipment: EquipmentService, parent=None) -> None:
        super().__init__(parent)
        self.service, self.equipment = service, equipment
        self.records = []
        self.can_delete = lambda: True
        layout = QVBoxLayout(self)
        title = QLabel("Facilities")
        title.setObjectName("pageTitle")
        layout.addWidget(title)
        layout.addWidget(QLabel("Create facilities and assign equipment from the repository."))
        toolbar = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search facility or substation…")
        self.search.textChanged.connect(self.filter_rows)
        toolbar.addWidget(self.search)
        self.add_button = QPushButton("+ New facility")
        self.add_button.clicked.connect(lambda: self.open_dialog())
        toolbar.addWidget(self.add_button)
        layout.addLayout(toolbar)
        self.table = QTableWidget()
        configure_table(self.table, ["Facility", "Substation", "Code", "Voltage (kV)", "Equipment count"])
        layout.addWidget(self.table)
        actions = QHBoxLayout()
        self.edit_button = QPushButton("Open / edit facility")
        self.edit_button.setEnabled(False)
        self.edit_button.clicked.connect(lambda: self.open_dialog(selected_id(self.table)))
        self.table.itemSelectionChanged.connect(lambda: self.edit_button.setEnabled(selected_id(self.table) is not None))
        self.table.itemDoubleClicked.connect(lambda _: self.open_dialog(selected_id(self.table)))
        self.rating_button = QPushButton("Ratings / dashboard")
        self.rating_button.setEnabled(False)
        self.rating_button.clicked.connect(self.open_dashboard)
        self.table.itemSelectionChanged.connect(lambda: self.rating_button.setEnabled(selected_id(self.table) is not None))
        actions.addWidget(self.rating_button)
        actions.addWidget(self.edit_button)
        self.delete_button = QPushButton('Delete facility…')
        self.delete_button.setEnabled(False)
        self.delete_button.clicked.connect(self.delete_selected)
        self.table.itemSelectionChanged.connect(lambda: self.delete_button.setEnabled(selected_id(self.table) is not None))
        actions.addWidget(self.delete_button)
        actions.addStretch()
        refresh = QPushButton("Refresh")
        refresh.clicked.connect(self.refresh)
        actions.addWidget(refresh)
        layout.addLayout(actions)
        self.message = QLabel()
        self.message.setWordWrap(True)
        layout.addWidget(self.message)

    def refresh(self) -> None:
        try:
            self.records = self.service.list_facilities()
            self.filter_rows()
        except ValueError as exc:
            self.message.setText(str(exc))

    def filter_rows(self) -> None:
        search = self.search.text().casefold().strip()
        records = [r for r in self.records if search in f"{r.name} {r.substation} {r.code or ''}".casefold()]
        populate(self.table, [(r.id, [r.name, r.substation, r.code, r.voltage, len(r.equipment_ids)]) for r in records])
        self.message.setText(f"{len(records)} facilities" if records else "No matching facilities found.")

    def open_dialog(self, identifier: int | None = None) -> None:
        try:
            data = self.service.get(identifier) if identifier is not None else None
            dialog = FacilityDialog(self.service, self.equipment.list_equipment(), data, self, equipment_service=self.equipment)
            if dialog.exec() == QDialog.DialogCode.Accepted:
                self.refresh()
                self.message.setText("Facility saved successfully.")
        except ValueError as exc:
            self.message.setText(str(exc))


    def open_dashboard(self) -> None:
        identifier = selected_id(self.table)
        if identifier is not None:
            self.dashboard_requested.emit(identifier)

    def delete_selected(self) -> None:
        identifier = selected_id(self.table)
        if identifier is None:
            return
        if not self.can_delete():
            self.message.setText('Wait for running calculations, scenarios, or report operations to finish before deleting a facility.')
            return
        try:
            preview = self.service.deletion_preview(identifier)
            record = preview.facility
            confirmation = QMessageBox(self)
            confirmation.setWindowTitle('Delete facility')
            confirmation.setIcon(QMessageBox.Icon.Warning)
            confirmation.setTextFormat(Qt.TextFormat.PlainText)
            confirmation.setText(f'Permanently delete "{record.name}" (facility #{identifier})?')
            confirmation.setInformativeText(
                f'This deletes {len(preview.calculations)} saved calculations and all their results, '
                f'{len(preview.scenarios)} saved/applied scenarios, and {len(record.equipment_ids)} equipment assignments. '
                'Equipment and its ratings remain in the catalog. This cannot be undone.')
            confirmation.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
            confirmation.setDefaultButton(QMessageBox.StandardButton.No)
            confirmation.setEscapeButton(QMessageBox.StandardButton.No)
            if confirmation.exec() != QMessageBox.StandardButton.Yes:
                return
            if not self.can_delete():
                self.message.setText('An operation started while confirming. Wait for it to finish and try again.')
                return
            self.service.delete(identifier, expected=preview)
            self.refresh()
            self.facility_deleted.emit(identifier)
            self.message.setText('Facility and all its saved calculations and scenarios deleted. Equipment remains in the catalog.')
        except ValueError as exc:
            self.message.setText(str(exc))
