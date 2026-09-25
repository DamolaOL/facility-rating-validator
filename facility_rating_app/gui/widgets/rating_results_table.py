from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHeaderView, QTableWidget
from facility_rating_app.models.calculation import CalculationRun
from facility_rating_app.gui.widgets.common import CatalogCell, configure_table, rating_display

from facility_rating_app.config.constants import CONDITION_LABELS


class RatingResultsTable(QTableWidget):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setMinimumHeight(340)

    def show_run(self, run: CalculationRun) -> None:
        self.setSortingEnabled(False)
        headers = ["Temperature (°F)"]
        for condition in run.conditions:
            label = CONDITION_LABELS.get(condition, condition)
            headers.extend([f"{label} ({run.results[0].rating_unit})", f"{label} Limiter"])
        configure_table(self, headers)
        self.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.setRowCount(len(run.temperatures))
        by_point = {(r.temperature_f, r.condition): r for r in run.results}
        for row, temperature in enumerate(run.temperatures):
            self.setItem(row, 0, CatalogCell(temperature))
            for index, condition in enumerate(run.conditions):
                result = by_point[(temperature, condition)]
                rating = CatalogCell(result.facility_rating)
                if result.facility_rating is None:
                    rating.setText("Incomplete")
                else:
                    rating.setText(rating_display(result.facility_rating))
                missing = ", ".join(ref.code or ref.name for ref in result.missing_equipment)
                names = ", ".join(ref.code or ref.name for ref in result.limiting_equipment)
                limiter = CatalogCell("Missing: " + missing if missing else names)
                details = "\n".join(result.warnings) if result.warnings else "\n".join(
                    f"{ref.name} ({ref.code or 'no code'}, ID {ref.id})" for ref in result.limiting_equipment)
                rating.setToolTip(f"Exact rating: {result.facility_rating} {result.rating_unit}\n{details}")
                limiter.setToolTip(details)
                self.setItem(row, index * 2 + 1, rating)
                self.setItem(row, index * 2 + 2, limiter)
        self.setColumnWidth(0, 135)
        for column in range(1, len(headers)):
            self.setColumnWidth(column, 115 if column % 2 else 190)
        self.setSortingEnabled(True)
        self.sortItems(0, Qt.SortOrder.DescendingOrder)
