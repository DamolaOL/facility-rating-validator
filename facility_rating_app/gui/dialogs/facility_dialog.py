from PySide6.QtWidgets import QDialog, QDialogButtonBox, QFormLayout, QLabel, QLineEdit, QVBoxLayout, QHBoxLayout, QPushButton
from facility_rating_app.models.catalog import FacilityData, EquipmentData
from facility_rating_app.services.equipment_service import EquipmentService
from facility_rating_app.gui.dialogs.equipment_dialog import EquipmentDialog
from facility_rating_app.gui.dialogs.excel_import_dialog import ExcelImportDialog
from facility_rating_app.services.facility_service import FacilityService
from facility_rating_app.gui.widgets.common import display, optional_number
from facility_rating_app.gui.widgets.equipment_selector import EquipmentSelector


class FacilityDialog(QDialog):
    def __init__(self, service: FacilityService, equipment: list[EquipmentData],
                 data: FacilityData | None = None, parent=None, *, equipment_service: EquipmentService | None = None) -> None:
        super().__init__(parent)
        self.service, self.data = service, data
        self.equipment_service = equipment_service
        self.setWindowTitle("Edit facility" if data else "Create facility")
        self.resize(760, 650)
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.fields = {}
        for key, label in [("name", "Facility name *"), ("substation", "Substation (optional)"),
                           ("voltage", "Voltage (kV, optional)"), ("code", "Facility code"), ("description", "Description")]:
            field = QLineEdit(display(getattr(data, key, None)))
            self.fields[key] = field
            form.addRow(label, field)
        layout.addLayout(form)
        layout.addWidget(QLabel("Select the equipment belonging to this facility *"))
        self.selector = EquipmentSelector(equipment, data.equipment_ids if data else ())
        layout.addWidget(self.selector)
        actions = QHBoxLayout()
        self.add_equipment_button = QPushButton("+ Add equipment")
        self.import_equipment_button = QPushButton("Import Excel…")
        for button in (self.add_equipment_button, self.import_equipment_button):
            button.setEnabled(equipment_service is not None)
            actions.addWidget(button)
        self.add_equipment_button.clicked.connect(self.add_equipment)
        self.import_equipment_button.clicked.connect(self.import_equipment)
        layout.addLayout(actions)
        self.notice = QLabel()
        self.notice.setStyleSheet("color: #16704a;")
        layout.addWidget(self.notice)
        self.error = QLabel()
        self.error.setStyleSheet("color: #b42318;")
        self.error.setWordWrap(True)
        layout.addWidget(self.error)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.save)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def save(self) -> None:
        values = {key: field.text().strip() for key, field in self.fields.items()}
        try:
            self.service.save(FacilityData(values["name"], values["substation"],
                optional_number(values["voltage"]), values["code"] or None, values["description"] or None,
                self.selector.selected_ids(), self.data.id if self.data else None))
        except ValueError as exc:
            self.error.setText(str(exc))
            return
        self.accept()

    def refresh_equipment(self, new_ids: tuple[int, ...]) -> None:
        selected = tuple(dict.fromkeys((*self.selector.selected_ids(), *new_ids)))
        self.selector.set_equipment(self.equipment_service.list_equipment(), selected)
        self.error.clear()
        self.notice.setText(f"Added {len(new_ids)} equipment records. They are selected above.")

    def add_equipment(self) -> None:
        if self.equipment_service is None:
            return
        dialog = EquipmentDialog(self.equipment_service, parent=self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            try:
                self.refresh_equipment((dialog.saved_id,))
            except ValueError as exc:
                self.error.setText(str(exc))

    def import_equipment(self) -> None:
        if self.equipment_service is None:
            return
        dialog = ExcelImportDialog(self.equipment_service, self, allow_facility_creation=False)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            try:
                self.refresh_equipment(dialog.assigned_ids)
            except ValueError as exc:
                self.error.setText(str(exc))
