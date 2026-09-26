from decimal import Decimal
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHeaderView, QTableWidget, QTableWidgetItem
from facility_rating_app.config.constants import DEFAULT_CONDITIONS, DEFAULT_TEMPERATURES, GUIDE_CONDITIONS, CONDITION_LABELS
from facility_rating_app.models.rating import RatingValue, finite_decimal
from facility_rating_app.gui.widgets.common import display


class RatingGrid(QTableWidget):
    """Matrix editor: blank cells represent missing data, never zero."""
    def __init__(self, ratings: tuple[RatingValue, ...] = (), readonly: bool = False, parent=None,
                 conditions=None, unit="A") -> None:
        super().__init__(parent)
        self.temperatures = sorted(set(map(Decimal, DEFAULT_TEMPERATURES)) | {r.temperature_f for r in ratings}, reverse=True)
        defaults = conditions or (GUIDE_CONDITIONS if any(r.condition in GUIDE_CONDITIONS for r in ratings) else DEFAULT_CONDITIONS)
        retired = {"STE_2H_DAY", "STE_2H_NIGHT"}
        # Retired conditions are not editable, but an unrelated metadata edit
        # must not destroy previously supplied values.
        self.retired_ratings = tuple(r for r in ratings if r.condition in retired)
        self.conditions = [c for c in defaults if c not in retired] + sorted(
            {r.condition for r in ratings} - set(defaults) - retired)
        self.setRowCount(len(self.temperatures))
        self.setColumnCount(len(self.conditions))
        self.setHorizontalHeaderLabels([f"{CONDITION_LABELS.get(c, c)} ({unit})" for c in self.conditions])
        self.setVerticalHeaderLabels([f"{display(t)} °F" for t in self.temperatures])
        self.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        for column in range(len(self.conditions)):
            self.setColumnWidth(column, 145)
        values = {(r.temperature_f, r.condition): r.rating_value for r in ratings}
        for row, temperature in enumerate(self.temperatures):
            for column, condition in enumerate(self.conditions):
                item = QTableWidgetItem(display(values.get((temperature, condition))))
                if readonly:
                    item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                self.setItem(row, column, item)
        self.setMinimumHeight(240)
        self.setAlternatingRowColors(True)

    def ratings(self) -> tuple[RatingValue, ...]:
        result = []
        for row, temperature in enumerate(self.temperatures):
            for column, condition in enumerate(self.conditions):
                value = self.item(row, column).text().strip()
                if value:
                    result.append(RatingValue(temperature, condition,
                        finite_decimal(value, f"{display(temperature)}°F / {condition}", nonnegative=True)))
        return tuple(result) + self.retired_ratings
