from decimal import Decimal
from PySide6.QtCore import Qt
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QMainWindow, QStackedWidget, QVBoxLayout, QWidget
from facility_rating_app.services.scenario_service import ScenarioService
from facility_rating_app.services.history_service import HistoryService
from facility_rating_app.services.preferences_service import PreferencesService
from facility_rating_app.gui.pages.interconnection_page import InterconnectionPage
from facility_rating_app.services.interconnection_service import InterconnectionService
from facility_rating_app.gui.pages.history_page import HistoryPage
from facility_rating_app.gui.pages.reports_page import ReportsPage
from facility_rating_app.gui.pages.settings_page import SettingsPage
from facility_rating_app.gui.pages.scenario_page import ScenarioPage
from facility_rating_app.services.calculation_service import CalculationService
from facility_rating_app.gui.pages.facility_detail_page import FacilityDetailPage
from facility_rating_app.config.constants import DISCLAIMER
from facility_rating_app.services.equipment_service import EquipmentService
from facility_rating_app.services.facility_service import FacilityService
from facility_rating_app.gui.pages.dashboard_page import DashboardPage
from facility_rating_app.gui.pages.equipment_page import EquipmentPage
from facility_rating_app.gui.pages.facilities_page import FacilitiesPage


class MainWindow(QMainWindow):
    def __init__(self, equipment: EquipmentService, facilities: FacilityService,
                 calculations: CalculationService | None = None, preferences: PreferencesService | None = None) -> None:
        super().__init__()
        self.setWindowTitle("Facility Rating Validator — Prototype")
        self.resize(1180, 760)
        self.setMinimumSize(920, 600)
        central = QWidget()
        layout = QVBoxLayout(central)
        body = QHBoxLayout()
        self.sidebar = QListWidget()
        self.sidebar.setObjectName("sidebar")
        self.sidebar.setFixedWidth(185)
        self.sidebar.addItems(["Dashboard", "Facilities", "Equipment"])
        calculation_item = QListWidgetItem("Calculations")
        if calculations is None:
            calculation_item.setFlags(calculation_item.flags() & ~Qt.ItemFlag.ItemIsEnabled)
        self.sidebar.addItem(calculation_item)
        scenario_item = QListWidgetItem("Scenarios")
        if calculations is None:
            scenario_item.setFlags(scenario_item.flags() & ~Qt.ItemFlag.ItemIsEnabled)
        self.sidebar.addItem(scenario_item)
        for label, enabled in [("History", calculations is not None), ("Reports", calculations is not None), ("Settings", preferences is not None)]:
            item = QListWidgetItem(label)
            if not enabled:
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEnabled)
            self.sidebar.addItem(item)
        body.addWidget(self.sidebar)
        self.pages = QStackedWidget()
        self.facilities_page = FacilitiesPage(facilities, equipment)
        self.equipment_page = EquipmentPage(equipment)
        self.equipment_page.preferences = preferences
        for page in [DashboardPage(), self.facilities_page, self.equipment_page]:
            self.pages.addWidget(page)
        self.calculations_page = FacilityDetailPage(calculations, facilities, equipment) if calculations else None
        if self.calculations_page is not None:
            self.pages.addWidget(self.calculations_page)
            self.facilities_page.dashboard_requested.connect(self.open_facility_dashboard)
        else:
            self.facilities_page.rating_button.hide()
        scenarios = ScenarioService(calculations) if calculations else None
        self.scenarios_page = ScenarioPage(scenarios, equipment, facilities) if calculations else None
        if self.scenarios_page is not None:
            self.pages.addWidget(self.scenarios_page)
            self.scenarios_page.applied.connect(self.open_facility_dashboard)
        self.history_page = self.reports_page = self.settings_page = None
        if calculations:
            history = HistoryService(calculations.factory)
            self.history_page = HistoryPage(history)
            self.reports_page = ReportsPage(calculations, scenarios, history, preferences)
            self.history_page.open_requested.connect(self.open_history_report)
            self.pages.addWidget(self.history_page)
            self.pages.addWidget(self.reports_page)
            self.settings_page = SettingsPage(preferences) if preferences else QWidget()
            self.pages.addWidget(self.settings_page)
            if preferences:
                self.settings_page.saved.connect(self.apply_preferences)
                self.calculations_page.preferences = preferences
                self.apply_preferences(preferences.current)
        self.sidebar.addItem("Interconnection Requests")
        self.interconnection_page = InterconnectionPage(facilities, InterconnectionService(facilities.factory))
        self.pages.addWidget(self.interconnection_page)
        body.addWidget(self.pages, 1)
        layout.addLayout(body, 1)
        footer = QLabel(DISCLAIMER)
        footer.setWordWrap(True)
        footer.setObjectName("footer")
        layout.addWidget(footer)
        self.setCentralWidget(central)
        self.sidebar.currentRowChanged.connect(self.navigate)
        self.facilities_page.can_delete = lambda: not any(
            page is not None and page.busy for page in
            (self.calculations_page, self.scenarios_page, self.history_page, self.reports_page))
        self.facilities_page.facility_deleted.connect(self.facility_deleted)
        self.sidebar.setCurrentRow(0)
        self.setStyleSheet("""
            QWidget { font-size: 13px; }
            QMainWindow { background: #f4f6f8; }
            QLabel#pageTitle { font-size: 25px; font-weight: 600; color: #18344a; margin: 10px 0; }
            QLabel#footer { color: #526172; padding: 10px; }
            QListWidget#sidebar { background: #e8edf2; border: 0; border-radius: 5px; }
            QListWidget#sidebar::item { padding: 13px; }
            QListWidget#sidebar::item:selected { background: #c7dced; color: #12354f; }
            QLineEdit, QComboBox { padding: 7px; }
            QPushButton { padding: 7px 12px; }
            QTableWidget { gridline-color: #dde3e9; }
        """)

    def navigate(self, index: int) -> None:
        if index == self.sidebar.count() - 1:
            self.pages.setCurrentWidget(self.interconnection_page)
            self.interconnection_page.refresh()
        elif 0 <= index < self.pages.indexOf(self.interconnection_page):
            self.pages.setCurrentIndex(index)
            page = self.pages.currentWidget()
            if hasattr(page, "refresh"):
                page.refresh()

    def facility_deleted(self, identifier: int) -> None:
        # Clear cached results so deleted history cannot still be viewed/exported.
        if self.calculations_page is not None:
            self.calculations_page.refresh()
        if self.scenarios_page is not None:
            self.scenarios_page.refresh()
        if self.history_page is not None:
            for table in self.history_page.tables:
                table.setRowCount(0)
        if self.reports_page is not None:
            self.reports_page.clear_report()
            self.reports_page.source.clear()


    def open_facility_dashboard(self, identifier: int) -> None:
        if self.calculations_page is not None:
            self.sidebar.setCurrentRow(3)
            self.calculations_page.open_facility(identifier)

    def apply_preferences(self, value) -> None:
        if self.calculations_page is not None:
            self.calculations_page.preferred_reference = Decimal(value.reference_temperature)
        if self.reports_page is not None:
            self.reports_page.message.setText("Desktop settings updated.")

    def open_history_report(self, kind: str, identifier: int) -> None:
        if self.reports_page is None:
            return
        self.sidebar.blockSignals(True)
        self.sidebar.setCurrentRow(6)
        self.sidebar.blockSignals(False)
        self.pages.setCurrentIndex(6)
        self.reports_page.open_history(kind, identifier)

    def closeEvent(self, event: QCloseEvent) -> None:
        if self.calculations_page is not None and self.calculations_page.busy:
            self.sidebar.setCurrentRow(3)
            self.calculations_page.message.setText("Calculation is still saving. Please wait before closing the application.")
            event.ignore()
        elif self.scenarios_page is not None and self.scenarios_page.busy:
            self.sidebar.setCurrentRow(4)
            self.scenarios_page.message.setText("Scenario operation is running. Please wait before closing.")
            event.ignore()
        elif any(page is not None and page.busy for page in (self.history_page, self.reports_page)):
            index, page = next((index, page) for index, page in ((5, self.history_page), (6, self.reports_page)) if page is not None and page.busy)
            self.sidebar.setCurrentRow(index)
            page.message.setText("History/report loading is still running. Please wait before closing.")
            event.ignore()
        else:
            super().closeEvent(event)
