"""Select a repository replacement using the guide's equipment-specific keys."""
from PySide6.QtWidgets import QDialog, QVBoxLayout, QFormLayout, QLineEdit, QLabel, QPushButton, QComboBox
from facility_rating_app.gui.widgets.common import optional_number, display
from facility_rating_app.models.rating_profiles import equipment_kind, relay_ratings
from facility_rating_app.models.catalog import EquipmentData


class SpecificationDialog(QDialog):
    def __init__(self, service, old, excluded=(), parent=None):
        super().__init__(parent)
        self.selected_id = None
        self.setWindowTitle("Find replacement by specifications")
        self.resize(580, 430)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(f"Replace {old.name} — {old.equipment_type}"))
        form = QFormLayout()
        layout.addLayout(form)
        kind = equipment_kind(old.equipment_type)
        fields = {"ct": ("voltage", "max_ratio", "tap_ratio", "rating_factor"),
                  "conductor": ("voltage", "conductor_type"),
                  "relaytrip": ("voltage", "relay_mva")}.get(kind, ("voltage", "capacity"))
        labels = {"voltage": "Voltage (kV)", "capacity": "Continuous current (A)",
                  "max_ratio": "Maximum ratio", "tap_ratio": "Tap ratio", "rating_factor": "Rating factor",
                  "conductor_type": "Conductor type / size", "relay_mva": "Trip rating (MVA)"}
        self.fields = {}
        for key in fields:
            edit = QLineEdit(display(getattr(old, key)))
            self.fields[key] = edit
            form.addRow(labels[key], edit)
        self.matches = QComboBox()
        self.message = QLabel("Enter the proposed specifications and find matching supplied ratings.")
        self.message.setWordWrap(True)
        search = QPushButton("Find matching ratings")
        choose = QPushButton("Use selected replacement")
        choose.setEnabled(False)
        layout.addWidget(search)
        layout.addWidget(self.matches)
        layout.addWidget(choose)
        layout.addWidget(self.message)
        def invalidate():
            self.matches.clear()
            choose.setEnabled(False)
        for edit in self.fields.values():
            edit.textChanged.connect(invalidate)
        def specifications():
            values = {key: edit.text().strip() or None for key, edit in self.fields.items()}
            for key in ("voltage", "capacity", "rating_factor", "relay_mva"):
                if key in values:
                    values[key] = optional_number(values[key] or "")
            # The new unit occupies the same position, but has no inherited asset history.
            return EquipmentData(name=old.name, equipment_type=old.equipment_type, category=old.category, location=old.location, **values)
        def find():
            invalidate()
            try:
                matches = [item for item in service.find_matches(specifications()) if item.id not in excluded and item.ratings]
                for item in matches:
                    self.matches.addItem(f"{item.name} — {item.equipment_type} · {len(item.ratings)} ratings ({item.rating_unit}) [#{item.id}]", item.id)
                choose.setEnabled(bool(matches))
                self.message.setText(f"{len(matches)} matches. Select the intended record." if matches else
                                     "No matching supplied ratings found. Add or import a repository record, then search again.")
            except ValueError as exc:
                self.message.setText(str(exc))
        def use():
            if self.matches.currentData() is not None:
                self.selected_id = self.matches.currentData()
                self.accept()
        search.clicked.connect(find)
        choose.clicked.connect(use)
        if kind in {"relaythermal", "relaytrip"}:
            generate = QPushButton("Create replacement using relay rule")
            layout.addWidget(generate)
            def create_relay():
                try:
                    self.selected_id = service.save(relay_ratings(specifications()))
                    self.accept()
                except ValueError as exc:
                    self.message.setText(str(exc))
            generate.clicked.connect(create_relay)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        layout.addWidget(cancel)
