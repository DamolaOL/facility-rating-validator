"""Compatibility wrapper for the equipment export action."""
from facility_rating_app.gui.dialogs.operation_dialog import OperationDialog


class ExcelExportDialog(OperationDialog):
    def __init__(self, operation, parent=None) -> None:
        super().__init__(operation, parent, title="Export equipment")
