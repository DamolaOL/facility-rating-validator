from decimal import Decimal, Context, localcontext
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QAbstractItemView, QHeaderView, QTableWidget, QTableWidgetItem
from facility_rating_app.models.rating import finite_decimal


def optional_number(text: str) -> Decimal | None:
    return None if not text.strip() else finite_decimal(text.strip(), "Value", nonnegative=True)


def display(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, Decimal):
        return format(value, "f").rstrip("0").rstrip(".") if "." in format(value, "f") else str(value)
    return str(value)


def rating_display(value: Decimal) -> str:
    """Keep calculation cells readable; their stored values and tooltips stay exact."""
    with localcontext(Context(prec=50)):
        return display(value.quantize(Decimal('0.000001')))


class CatalogCell(QTableWidgetItem):
    """Keep display formatting separate from numeric sort order."""
    def __init__(self, value: object) -> None:
        super().__init__(display(value))
        self.value = value
        self.setToolTip(display(value))

    def __lt__(self, other: QTableWidgetItem) -> bool:
        if isinstance(other, CatalogCell):
            if self.value is None or other.value is None:
                return self.value is None and other.value is not None
            if isinstance(self.value, (int, Decimal)) and isinstance(other.value, (int, Decimal)):
                return self.value < other.value
        return self.text().casefold() < other.text().casefold()


def configure_table(table: QTableWidget, headers: list[str]) -> None:
    table.setColumnCount(len(headers))
    table.setHorizontalHeaderLabels(headers)
    table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    table.setAlternatingRowColors(True)
    table.verticalHeader().hide()
    table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)


def populate(table: QTableWidget, rows: list[tuple[int, list[object]]]) -> None:
    previous = selected_id(table)
    table.clearSelection()
    table.setCurrentCell(-1, -1)
    table.setSortingEnabled(False)
    table.setRowCount(len(rows))
    for row, (identifier, values) in enumerate(rows):
        for column, value in enumerate(values):
            item = CatalogCell(value)
            item.setData(Qt.ItemDataRole.UserRole, identifier)
            table.setItem(row, column, item)
    table.setSortingEnabled(True)
    if previous is not None:
        for row in range(table.rowCount()):
            if table.item(row, 0).data(Qt.ItemDataRole.UserRole) == previous:
                table.setCurrentCell(row, 0)
                table.selectRow(row)
                break


def selected_id(table: QTableWidget) -> int | None:
    selected = table.selectionModel().selectedRows()
    if not selected:
        return None
    item = table.item(selected[0].row(), 0)
    return item.data(Qt.ItemDataRole.UserRole) if item is not None else None


def make_searchable(combo) -> None:
    """Search an existing-record combo without allowing uncommitted free text as an ID."""
    from PySide6.QtWidgets import QComboBox, QCompleter
    combo.setEditable(True)
    combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
    combo.completer().setFilterMode(Qt.MatchFlag.MatchContains)
    combo.completer().setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
    combo.completer().setCompletionMode(QCompleter.CompletionMode.PopupCompletion)


def selected_combo_id(combo) -> int | None:
    index = combo.currentIndex()
    if index < 0 or combo.currentText() != combo.itemText(index):
        return None
    return combo.currentData()
