from decimal import Decimal

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QPushButton, QSpinBox, QStackedWidget, QTableWidget,
    QVBoxLayout, QWidget,
)

from facility_rating_app.config.constants import CONDITION_LABELS, DEFAULT_CONDITIONS, GUIDE_CONDITIONS
from facility_rating_app.gui.widgets.common import configure_table, populate, selected_id
from facility_rating_app.services.interconnection_service import required_mva


def equipment_label(item):
    return f"{item.name} ({item.code or f'#{item.id}'})"


class InterconnectionPage(QWidget):
    def __init__(self, facilities, screening) -> None:
        super().__init__()
        self.facilities = facilities
        self.screening = screening
        self.rows = ()
        layout = QVBoxLayout(self)
        title = QLabel("Large Load Interconnection Request")
        title.setObjectName("pageTitle")
        layout.addWidget(title)

        inputs = QHBoxLayout()
        layout.addLayout(inputs)
        request = QFormLayout()
        inputs.addLayout(request, 2)
        self.mode = QComboBox()
        self.mode.addItems(["New and existing load (MW)", "Maximum facility output (MW)", "Planner study value (MVA)"])
        request.addRow("Request input", self.mode)
        self.amounts = QStackedWidget()
        request.addRow(self.amounts)
        self.data_center = QLineEdit()
        self.other_load = QLineEdit()
        self.existing_load = QLineEdit()
        self.maximum_output = QLineEdit()
        self.planner_value = QLineEdit()
        for fields in (
            (("Data center request (MW)", self.data_center), ("Other large load (MW)", self.other_load),
             ("Existing path load (MW)", self.existing_load)),
            (("Maximum facility output (MW)", self.maximum_output),),
            (("Study requirement (MVA)", self.planner_value),),
        ):
            page = QWidget()
            form = QFormLayout(page)
            form.setContentsMargins(0, 0, 0, 0)
            for label, field in fields:
                form.addRow(label, field)
            self.amounts.addWidget(page)
        self.power_factor = QLineEdit("0.98")
        request.addRow("Power factor", self.power_factor)
        self.temperature = QSpinBox()
        self.temperature.setRange(-55, 130)
        self.temperature.setValue(95)
        self.temperature.setSuffix(" °F")
        request.addRow("Rating temperature", self.temperature)
        self.condition = QComboBox()
        for condition in (*DEFAULT_CONDITIONS, *GUIDE_CONDITIONS):
            label = CONDITION_LABELS[condition]
            if condition == "NORMAL":
                label = "Normal (day where specified)"
            elif condition == "STE":
                label = "STE / SSTE (legacy)"
            elif condition == "LTE":
                label = "LTE (legacy)"
            elif condition in ("STE_30M_DAY", "STE_30M_NIGHT"):
                period = "day" if condition.endswith("_DAY") else "night"
                label = f"STE / SSTE (30 min) {period}"
            self.condition.addItem(label, condition)
        request.addRow("Rating condition", self.condition)

        selection = QVBoxLayout()
        inputs.addLayout(selection, 1)
        selection.addWidget(QLabel("Impacted facilities"))
        self.facility_list = QListWidget()
        selection.addWidget(self.facility_list)
        self.run_button = QPushButton("Check equipment")
        layout.addWidget(self.run_button)
        self.message = QLabel()
        self.message.setWordWrap(True)
        layout.addWidget(self.message)
        self.results = QTableWidget()
        configure_table(self.results, ["Facility", "Equipment", "Rating (MVA)", "Status", "Catalog options"])
        layout.addWidget(self.results, 3)
        layout.addWidget(QLabel("Possible replacements for selected equipment"))
        self.replacements = QListWidget()
        layout.addWidget(self.replacements, 1)

        self.run_button.clicked.connect(self.run_screen)
        self.mode.currentIndexChanged.connect(self.change_mode)
        self.results.itemSelectionChanged.connect(self.show_replacements)
        self.facility_list.itemChanged.connect(self.clear_results)
        self.condition.currentIndexChanged.connect(self.clear_results)
        self.temperature.valueChanged.connect(self.clear_results)
        for field in (self.data_center, self.other_load, self.existing_load,
                      self.maximum_output, self.planner_value, self.power_factor):
            field.textChanged.connect(self.clear_results)

    def change_mode(self, index):
        self.amounts.setCurrentIndex(index)
        self.power_factor.setEnabled(index != 2)
        self.clear_results()

    def checked_ids(self):
        return [item.data(Qt.ItemDataRole.UserRole)
                for index in range(self.facility_list.count())
                if (item := self.facility_list.item(index)).checkState() == Qt.CheckState.Checked]

    def refresh(self):
        checked = set(self.checked_ids())
        self.clear_results()
        self.facility_list.clear()
        try:
            facilities = self.facilities.list_facilities()
        except ValueError as exc:
            self.message.setText(str(exc))
            return
        for facility in facilities:
            label = f"{facility.name} ({facility.code or f'#{facility.id}'})"
            item = QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole, facility.id)
            item.setCheckState(Qt.CheckState.Checked if facility.id in checked else Qt.CheckState.Unchecked)
            self.facility_list.addItem(item)
        if not facilities:
            self.message.setText("Add a facility with equipment before screening a request.")

    def clear_results(self):
        self.rows = ()
        self.results.setRowCount(0)
        self.replacements.clear()
        self.message.clear()

    def run_screen(self):
        self.clear_results()
        try:
            mode = self.mode.currentIndex()
            if mode == 2:
                demand = required_mva(planner_mva=self.planner_value.text())
            elif mode == 1:
                demand = required_mva(maximum_mw=self.maximum_output.text(), power_factor=self.power_factor.text())
            else:
                demand = required_mva(
                    data_center_mw=self.data_center.text().strip() or 0,
                    other_load_mw=self.other_load.text().strip() or 0,
                    existing_mw=self.existing_load.text().strip() or 0,
                    power_factor=self.power_factor.text(),
                )
            self.rows = self.screening.screen(self.checked_ids(), demand, self.temperature.value(),
                                              self.condition.currentData())
        except ValueError as exc:
            self.message.setText(str(exc))
            return

        below = sum(row.status == "Below requirement" for row in self.rows)
        unavailable = sum(row.rating_mva is None for row in self.rows)
        self.message.setText(
            f"Required load {demand:.10g} MVA · {below} below requirement · {unavailable} ratings unavailable")
        populate(self.results, [
            (index, [f"{row.facility.name} ({row.facility.code or f'#{row.facility.id}'})",
                     equipment_label(row.equipment),
                     Decimal(f"{row.rating_mva:.10g}") if row.rating_mva is not None else None,
                     row.status, len(row.replacements) if row.status == "Below requirement" else None])
            for index, row in enumerate(self.rows)
        ])
        if self.rows:
            self.results.selectRow(0)

    def show_replacements(self):
        self.replacements.clear()
        index = selected_id(self.results)
        if index is None or not self.rows:
            return
        row = self.rows[index]
        for candidate, rating in row.replacements:
            self.replacements.addItem(f"{equipment_label(candidate)} · {rating:.10g} MVA")
        if row.status == "Below requirement" and not row.replacements:
            self.replacements.addItem("No matching catalog option meets this requirement.")
