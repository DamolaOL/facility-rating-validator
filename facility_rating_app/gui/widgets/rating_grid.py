import csv
import io
from decimal import Decimal
from PySide6.QtCore import Qt, Signal, QEvent
from PySide6.QtGui import QAction, QKeySequence, QUndoCommand, QUndoStack
from PySide6.QtWidgets import QApplication, QHeaderView, QTableWidget, QTableWidgetItem, QLineEdit, QMenu, QStyledItemDelegate
from facility_rating_app.config.constants import DEFAULT_CONDITIONS, DEFAULT_TEMPERATURES, GUIDE_CONDITIONS, CONDITION_LABELS
from facility_rating_app.models.rating import RatingValue, finite_decimal
from facility_rating_app.gui.widgets.common import display


class RatingCellEditor(QLineEdit):
    """Keep clipboard ranges out of the single-line text editor."""
    paste_requested = Signal()

    def keyPressEvent(self, event):
        if event.matches(QKeySequence.StandardKey.Paste):
            self.paste_requested.emit()
            event.accept()
        else:
            super().keyPressEvent(event)

    def contextMenuEvent(self, event):
        menu = QMenu(self)
        for label, callback in (("Undo text edit", self.undo), ("Redo text edit", self.redo),
                                ("Cut text", self.cut), ("Copy text", self.copy),
                                ("Paste cells", self.paste_requested.emit), ("Select all text", self.selectAll)):
            menu.addAction(label, callback)
        self.menu_open = True
        try:
            menu.exec(event.globalPos())
        finally:
            self.menu_open = False


class RatingCellDelegate(QStyledItemDelegate):
    def eventFilter(self, editor, event):
        if event.type() == QEvent.Type.FocusOut and getattr(editor, "menu_open", False):
            return False
        return super().eventFilter(editor, event)

    def createEditor(self, parent, option, index):
        editor = RatingCellEditor(parent)
        editor.paste_requested.connect(self.paste_from_editor)
        return editor

    def paste_from_editor(self):
        editor = self.sender()
        # Keep an invalid paste and any pending text untouched. A successful
        # range paste replaces the cell directly; do not recommit stale text.
        if self.parent().paste_cells():
            self.closeEditor.emit(editor, QStyledItemDelegate.EndEditHint.RevertModelCache)



class CellEdit(QUndoCommand):
    def __init__(self, grid, changes, label):
        super().__init__(label)
        self.grid, self.changes = grid, changes

    def apply(self, undo):
        self.grid.applying_edit = True
        try:
            for row, column, before, after in self.changes:
                value = before if undo else after
                self.grid.item(row, column).setText(value)
                self.grid.cell_text[(row, column)] = value
        finally:
            self.grid.applying_edit = False

    def redo(self):
        self.apply(False)

    def undo(self):
        self.apply(True)


class RatingGrid(QTableWidget):
    """Matrix editor: blank cells represent missing data, never zero."""
    status = Signal(str)

    def __init__(self, ratings: tuple[RatingValue, ...] = (), readonly: bool = False, parent=None,
                 conditions=None, unit="A") -> None:
        super().__init__(parent)
        self.temperatures = sorted(set(map(Decimal, DEFAULT_TEMPERATURES)) | {r.temperature_f for r in ratings}, reverse=True)
        defaults = conditions or GUIDE_CONDITIONS
        retired = {"STE_2H_DAY", "STE_2H_NIGHT", *DEFAULT_CONDITIONS}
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
        self.setItemDelegate(RatingCellDelegate(self))
        self.readonly = readonly
        self.applying_edit = False
        self.cell_text = {(row, column): self.item(row, column).text()
                          for row in range(self.rowCount()) for column in range(self.columnCount())}
        self.undo_stack = QUndoStack(self)
        self.itemChanged.connect(self.cell_edited)
        self.setSelectionMode(QTableWidget.SelectionMode.ContiguousSelection)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.ActionsContextMenu)
        self.copy_action = QAction("Copy cells", self)
        self.copy_action.setShortcuts(QKeySequence.StandardKey.Copy)
        self.copy_action.triggered.connect(self.copy_cells)
        self.paste_action = QAction("Paste cells", self)
        self.paste_action.setShortcuts(QKeySequence.StandardKey.Paste)
        self.paste_action.setEnabled(not readonly)
        self.paste_action.triggered.connect(self.paste_cells)
        self.undo_action = self.undo_stack.createUndoAction(self, "Undo")
        self.undo_action.setShortcuts(QKeySequence.StandardKey.Undo)
        self.redo_action = self.undo_stack.createRedoAction(self, "Redo")
        self.redo_action.setShortcuts(QKeySequence.StandardKey.Redo)
        for action in (self.copy_action, self.paste_action, self.undo_action, self.redo_action):
            action.setShortcutContext(Qt.ShortcutContext.WidgetShortcut)
            self.addAction(action)
        self.setMinimumHeight(240)
        self.setAlternatingRowColors(True)

    def cell_edited(self, item):
        if self.applying_edit or self.readonly:
            return
        key = (item.row(), item.column())
        before, after = self.cell_text[key], item.text()
        if before != after:
            self.undo_stack.push(CellEdit(self, [(*key, before, after)], "Edit rating"))

    def copy_cells(self):
        ranges = self.selectedRanges()
        if not ranges:
            return
        if len(ranges) != 1:
            self.status.emit("Select one rectangular range to copy.")
            return
        selection = ranges[0]
        output = io.StringIO()
        writer = csv.writer(output, delimiter='\t', lineterminator='\n')
        for row in range(selection.topRow(), selection.bottomRow() + 1):
            writer.writerow([self.item(row, col).text()
                             for col in range(selection.leftColumn(), selection.rightColumn() + 1)])
        QApplication.clipboard().setText(output.getvalue())
        self.status.emit("")

    def paste_cells(self):
        if self.readonly:
            return False
        try:
            self.paste_text(QApplication.clipboard().text())
        except ValueError as exc:
            self.status.emit(str(exc))
            return False
        else:
            self.status.emit("")
            return True

    def paste_text(self, text):
        """Validate the entire TSV rectangle before applying one undoable edit."""
        if self.readonly:
            raise ValueError("This rating matrix is read-only.")
        row, column = self.currentRow(), self.currentColumn()
        if row < 0 or column < 0:
            raise ValueError("Select the starting cell before pasting.")
        try:
            values = list(csv.reader(io.StringIO(text), delimiter='\t', strict=True))
        except csv.Error:
            raise ValueError("The clipboard does not contain a valid cell range.") from None
        if not values:
            raise ValueError("The clipboard is empty.")
        values = [record or [''] for record in values]
        width = len(values[0])
        if any(len(record) != width for record in values):
            raise ValueError("Paste one rectangular range with the same number of columns in each row.")
        if row + len(values) > self.rowCount() or column + width > self.columnCount():
            raise ValueError("The pasted range extends beyond the rating matrix. Select a different starting cell or copy a smaller range.")
        changes = []
        for offset, record in enumerate(values):
            for index, raw in enumerate(record):
                value = raw.strip()
                if value:
                    finite_decimal(value, f"Pasted row {offset + 1}, column {index + 1}", nonnegative=True)
                r, c = row + offset, column + index
                before = self.item(r, c).text()
                if before != value:
                    changes.append((r, c, before, value))
        if changes:
            self.undo_stack.push(CellEdit(self, changes, "Paste ratings"))

    def ratings(self) -> tuple[RatingValue, ...]:
        result = []
        for row, temperature in enumerate(self.temperatures):
            for column, condition in enumerate(self.conditions):
                value = self.item(row, column).text().strip()
                if value:
                    result.append(RatingValue(temperature, condition,
                        finite_decimal(value, f"{display(temperature)}°F / {condition}", nonnegative=True)))
        return tuple(result) + self.retired_ratings
