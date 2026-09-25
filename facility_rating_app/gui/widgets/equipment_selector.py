from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QLineEdit, QListWidget, QListWidgetItem, QVBoxLayout, QWidget
from facility_rating_app.models.catalog import EquipmentData


class EquipmentSelector(QWidget):
    """Check multiple records; filtering preserves checked selections."""
    def __init__(self, equipment: list[EquipmentData], selected: tuple[int, ...] = (), parent=None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search equipment by name, code or type…")
        layout.addWidget(self.search)
        self.list = QListWidget()
        layout.addWidget(self.list)
        self.summary = QLabel()
        layout.addWidget(self.summary)
        self.set_equipment(equipment, selected)
        self.search.textChanged.connect(self.filter)
        self.list.itemChanged.connect(self.update_summary)
        self.update_summary()

    def set_equipment(self, equipment: list[EquipmentData], selected: tuple[int, ...]) -> None:
        self.list.blockSignals(True)
        self.list.clear()
        for record in equipment:
            item = QListWidgetItem(f"{record.name} | {record.code or 'No code'} | {record.equipment_type}")
            item.setData(Qt.ItemDataRole.UserRole, record.id)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if record.id in selected else Qt.CheckState.Unchecked)
            self.list.addItem(item)
        self.list.blockSignals(False)
        self.search.clear()
        self.filter("")

    def selected_ids(self) -> tuple[int, ...]:
        return tuple(self.list.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.list.count())
                     if self.list.item(i).checkState() == Qt.CheckState.Checked)

    def filter(self, text: str) -> None:
        for index in range(self.list.count()):
            item = self.list.item(index)
            item.setHidden(text.casefold() not in item.text().casefold())
        self.update_summary()

    def update_summary(self) -> None:
        visible = sum(not self.list.item(i).isHidden() for i in range(self.list.count()))
        self.summary.setText(f"{len(self.selected_ids())} selected · {visible} matching equipment" if visible else
                             f"No matching equipment found. {len(self.selected_ids())} selected.")
