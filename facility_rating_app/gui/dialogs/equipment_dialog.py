from datetime import date
from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QFormLayout,
    QLabel, QLineEdit, QTabWidget, QVBoxLayout, QWidget, QPushButton, QScrollArea)
from facility_rating_app.config.constants import GUIDE_CONDITIONS
from facility_rating_app.models.rating_profiles import relay_ratings, convert_matrix, equipment_kind
from facility_rating_app.models.catalog import EquipmentData
from facility_rating_app.services.equipment_service import EquipmentService
from facility_rating_app.gui.widgets.common import display, optional_number
from facility_rating_app.gui.widgets.rating_grid import RatingGrid


class EquipmentDialog(QDialog):
    def __init__(self, service: EquipmentService, data: EquipmentData | None = None,
                 readonly: bool = False, parent=None) -> None:
        super().__init__(parent)
        self.service, self.data = service, data
        self.saved_id: int | None = None
        self.setWindowTitle("View equipment" if readonly else ("Edit equipment" if data else "Add equipment"))
        self.resize(760, 640)
        layout = QVBoxLayout(self)
        tabs = QTabWidget()
        layout.addWidget(tabs)
        details = QWidget()
        form = QFormLayout(details)
        self.fields = {}
        labels = [("name", "Equipment name *"), ("code", "Equipment code"), ("category", "Equipment category"), ("location", "Location"),
                  ('position', 'Position'), ('cascade_id', 'Cascade equipment ID'),
                  ("voltage", "Voltage (kV)"), ("capacity", "Current capacity (A)"),
                  ("manufacturer", "Manufacturer"), ("model", "Model"),
                  ("description", "Description"), ("installation_date", "Installation date (YYYY-MM-DD)")]
        labels += [("max_ratio", "CT maximum ratio (e.g. 3000:5)"), ("tap_ratio", "CT tap ratio (e.g. 2000:5)"),
                   ("rating_factor", "CT rating factor"), ("conductor_type", "Conductor type / size"),
                   ("relay_mva", "RelayTrip rating (MVA)")]
        for key, label in labels:
            field = QLineEdit(display(getattr(data, key, None)))
            field.setReadOnly(readonly)
            self.fields[key] = field
            form.addRow(label, field)
        self.equipment_type = QComboBox()
        self.equipment_type.setEditable(True)
        self.equipment_type.addItems(["Circuit Breaker", "Disconnect Switch", "Bus", "Bus Tie", "Conductor", "Current Transformer", "Line Trap", "RelayThermal", "RelayTrip", "Circuit Switcher", "Other"])
        if data:
            self.equipment_type.setCurrentText(data.equipment_type)
        self.equipment_type.setEnabled(not readonly)
        form.insertRow(2, "Equipment type *", self.equipment_type)
        self.unit = QComboBox()
        self.unit.addItems(["A", "MVA"])
        self.unit.setCurrentText(data.rating_unit if data else "MVA")
        self.unit.setEnabled(not readonly)
        form.addRow("Matrix rating unit", self.unit)
        details_scroll = QScrollArea()
        details_scroll.setWidgetResizable(True)
        details_scroll.setWidget(details)
        tabs.addTab(details_scroll, "Details")
        if data and data.source_metadata:
            from PySide6.QtWidgets import QPlainTextEdit
            source = QPlainTextEdit()
            source.setReadOnly(True)
            source.setPlainText('\n'.join(f'{key}: {value}' for key, value in data.source_metadata))
            tabs.addTab(source, 'Source information')
        rating_page = QWidget()
        rating_layout = QVBoxLayout(rating_page)
        info = QLabel("Select cells to copy or paste Excel values using Cmd/Ctrl+C and Cmd/Ctrl+V, or right-click. Undo with Cmd/Ctrl+Z. Blank pasted cells clear values. Paste follows the displayed columns and unit. Blank ratings remain missing. Changing units converts entered ratings using the voltage, rounded to the nearest whole number.")
        info.setWordWrap(True)
        rating_layout.addWidget(info)
        self.grid = RatingGrid(data.ratings if data else (), readonly, unit=self.unit.currentText())
        self.grid.status.connect(lambda message: self.error.setText(message))
        rating_layout.addWidget(self.grid)
        self.grid_unit = self.unit.currentText()
        self.conversion_source = self.grid.ratings()
        self.conversion_unit = self.grid_unit
        self.rendered_ratings = self.conversion_source
        def rebuild(*_):
            try:
                ratings = self.grid.ratings()
                # Repeated unit toggles must not compound whole-number rounding.
                # An actual edit establishes a new source in the displayed unit.
                source, source_unit = (self.conversion_source, self.conversion_unit)
                if ratings != self.rendered_ratings:
                    source, source_unit = ratings, self.grid_unit
                ratings = convert_matrix(source, source_unit, self.unit.currentText(),
                                         optional_number(self.fields["voltage"].text()))
                grid = RatingGrid(ratings, readonly, conditions=GUIDE_CONDITIONS,
                                  unit=self.unit.currentText())
                grid.status.connect(lambda message: self.error.setText(message))
                rating_layout.replaceWidget(self.grid, grid)
                self.grid.deleteLater()
                self.grid = grid
                self.grid_unit = self.unit.currentText()
                self.conversion_source, self.conversion_unit = source, source_unit
                self.rendered_ratings = grid.ratings()
            except ValueError as exc:
                self.unit.blockSignals(True)
                self.unit.setCurrentText(self.grid_unit)
                self.unit.blockSignals(False)
                self.error.setText(str(exc))
        self.unit.currentTextChanged.connect(rebuild)
        generate = QPushButton("Generate relay matrix from specifications")
        generate.setEnabled(not readonly)
        def generate_relay():
            try:
                item = relay_ratings(self.form_data())
                self.unit.blockSignals(True)
                self.unit.setCurrentText("MVA")
                self.unit.blockSignals(False)
                grid = RatingGrid(item.ratings, unit="MVA")
                grid.status.connect(lambda message: self.error.setText(message))
                rating_layout.replaceWidget(self.grid, grid)
                self.grid.deleteLater()
                self.grid = grid
                self.grid_unit = "MVA"
                self.conversion_source = self.rendered_ratings = grid.ratings()
                self.conversion_unit = "MVA"
                self.error.setText("Relay matrix generated in MVA. Review and save. Converted values are rounded to the nearest whole number.")
            except ValueError as exc:
                self.error.setText(str(exc))
        generate.clicked.connect(generate_relay)
        rating_layout.addWidget(generate)
        def type_fields():
            kind = equipment_kind(self.equipment_type.currentText())
            for field in ("max_ratio", "tap_ratio", "rating_factor"):
                form.setRowVisible(self.fields[field], kind == "ct")
            form.setRowVisible(self.fields["conductor_type"], kind == "conductor")
            form.setRowVisible(self.fields["relay_mva"], kind == "relaytrip")
            generate.setVisible(kind in {"relaythermal", "relaytrip"})
        self.equipment_type.currentTextChanged.connect(type_fields)
        type_fields()
        tabs.addTab(rating_page, "Rating matrix")
        self.error = QLabel()
        self.error.setWordWrap(True)
        self.error.setStyleSheet("color: #b42318;")
        layout.addWidget(self.error)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close if readonly else
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.rejected.connect(self.reject)
        if not readonly:
            buttons.accepted.connect(self.save)
        layout.addWidget(buttons)

    def form_data(self) -> EquipmentData:
        values = {key: field.text().strip() for key, field in self.fields.items()}
        return EquipmentData(name=values["name"], equipment_type=self.equipment_type.currentText().strip(),
                position=values['position'] or None, cascade_id=values['cascade_id'] or None,
                source_metadata=self.data.source_metadata if self.data else (),
                location=values["location"] or None, category=values["category"] or None, code=values["code"] or None, voltage=optional_number(values["voltage"]),
                capacity=optional_number(values["capacity"]), manufacturer=values["manufacturer"] or None,
                model=values["model"] or None, description=values["description"] or None,
                installation_date=date.fromisoformat(values["installation_date"]) if values["installation_date"] else None,
                ratings=self.grid.ratings(), id=self.data.id if self.data else None, rating_unit=self.unit.currentText(),
                max_ratio=values["max_ratio"] or None, tap_ratio=values["tap_ratio"] or None,
                rating_factor=optional_number(values["rating_factor"]), conductor_type=values["conductor_type"] or None,
                relay_mva=optional_number(values["relay_mva"]), matrix_profile=("guide" if any(r.condition in GUIDE_CONDITIONS for r in self.grid.ratings())
                    else self.data.matrix_profile if self.data else "guide"))

    def save(self) -> None:
        try:
            data = self.form_data()
            self.saved_id = self.service.save(data)
        except ValueError as exc:
            self.error.setText(str(exc))
            return
        self.accept()
