from PySide6.QtCore import Signal
from PySide6.QtWidgets import QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QTabWidget, QTableWidget
from facility_rating_app.gui.widgets.async_page import AsyncPage
from facility_rating_app.gui.widgets.common import configure_table, populate, selected_id
from facility_rating_app.services.history_service import HistoryService


class HistoryPage(AsyncPage):
    open_requested = Signal(str, int)

    def __init__(self, service: HistoryService, parent=None) -> None:
        super().__init__(parent)
        self.service = service
        layout = QVBoxLayout(self)
        title = QLabel('Calculation and scenario history')
        title.setObjectName('pageTitle')
        layout.addWidget(title)
        self.tabs = QTabWidget()
        self.tables = []
        for name in ('Calculations', 'Scenarios'):
            table = QTableWidget()
            configure_table(table, ['ID', 'Facility', 'Date UTC', 'Equipment count', 'Status', 'Notes'])
            self.tabs.addTab(table, name)
            self.tables.append(table)
            table.itemDoubleClicked.connect(self.open_selected)
        layout.addWidget(self.tabs)
        bar = QHBoxLayout()
        refresh, open_button = QPushButton('Refresh'), QPushButton('Open saved results')
        refresh.clicked.connect(self.refresh)
        open_button.clicked.connect(self.open_selected)
        bar.addWidget(refresh)
        bar.addWidget(open_button)
        layout.addLayout(bar)
        layout.addWidget(self.progress)
        layout.addWidget(self.message)
        self.controls = [self.tabs, refresh, open_button]

    def refresh(self) -> None:
        def loaded(result) -> None:
            for table, entries in zip(self.tables, result):
                populate(table, [(item.id, [item.id, item.facility, item.created_at.strftime('%Y-%m-%d %H:%M:%S'),
                    item.equipment_count, item.status, item.notes]) for item in entries])
            self.message.setText('Open a row to review or export its saved snapshot. Live edits never change these results.')
        self.run_task(lambda: (self.service.list_calculations(), self.service.list_scenarios()), loaded)

    def open_selected(self, *_: object) -> None:
        index = self.tabs.currentIndex()
        identifier = selected_id(self.tables[index])
        if identifier is None:
            self.message.setText('Select a history record to open.')
            return
        self.open_requested.emit('scenario' if index else 'calculation', identifier)
