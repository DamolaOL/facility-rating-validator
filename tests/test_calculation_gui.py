import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from dataclasses import replace
from decimal import Decimal
import time
import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from facility_rating_app.database.database import create_sqlite_engine, initialize_database, session_factory
from facility_rating_app.database.seed import seed_demo_data
from facility_rating_app.models.catalog import EquipmentData, FacilityData
from facility_rating_app.models.rating import RatingValue
from facility_rating_app.services.equipment_service import EquipmentService
from facility_rating_app.services.facility_service import FacilityService
from facility_rating_app.services.calculation_service import CalculationService
from facility_rating_app.services.rating_engine import RatingEngine
from facility_rating_app.gui.main_window import MainWindow
from facility_rating_app.gui.theme import apply_theme


@pytest.fixture(scope="module")
def app():
    application = QApplication.instance() or QApplication([])
    apply_theme(application)
    return application


@pytest.fixture
def context(tmp_path):
    engine = create_sqlite_engine(tmp_path / "dashboard.sqlite3")
    initialize_database(engine)
    factory = session_factory(engine)
    yield factory, EquipmentService(factory), FacilityService(factory)
    engine.dispose()


def wait_for_calculation(app, page):
    deadline = time.monotonic() + 10
    while page.busy and time.monotonic() < deadline:
        app.processEvents()
        QTest.qWait(10)
    assert not page.busy, "Calculation worker did not finish"
    app.processEvents()


def test_calculate_from_facility_dashboard_and_reload_history(app, context):
    factory, equipment, facilities = context
    with factory.begin() as session:
        seed_demo_data(session)
    service = CalculationService(factory)
    window = MainWindow(equipment, facilities, service)
    window.show()
    window.open_facility_dashboard(1)
    page = window.calculations_page
    assert page.equipment_table.rowCount() == 5
    page.notes.setText("GUI run")
    page.calculate_button.click()
    assert page.busy and not page.calculate_button.isEnabled()
    wait_for_calculation(app, page)
    assert page.run is not None, page.message.text()
    first_id = page.run.id
    assert page.table.rowCount() == 38 and page.table.columnCount() == 9
    assert page.cards["NORMAL"].value.text().endswith(" A")
    assert len(page.profile.chart().series()) == 4
    assert len(page.distribution.chart().series()) == 1
    assert "Last calculated:" in page.metadata.text() and "Never" not in page.metadata.text()
    assert "Bus: 1" in page.composition.text()
    page.reference.setCurrentIndex(1)
    assert "125 °F" in page.cards["NORMAL"].detail.text()
    page.calculate()
    wait_for_calculation(app, page)
    assert page.history.count() == 2
    page.history.setCurrentIndex(page.history.findData(first_id))
    assert page.run.id == first_id
    page.review_current()
    assert page.run is None and page.results_panel.isHidden()
    page.history.setCurrentIndex(0)
    assert page.run is not None
    window.close()
    reopened = MainWindow(equipment, facilities, service)
    reopened.open_facility_dashboard(1)
    assert reopened.calculations_page.history.count() == 2
    assert reopened.calculations_page.run is not None
    reopened.close()


def test_incomplete_and_colimiters_display_without_false_zero(app, context):
    factory, equipment, facilities = context
    ratings = (RatingValue(Decimal(130), "NORMAL", Decimal(100)),)
    a = equipment.save(EquipmentData("Bus", "Bus", "BUS", ratings=ratings))
    b = equipment.save(EquipmentData("Switch", "Switch", "DS", ratings=ratings))
    identifier = facilities.save(FacilityData("Line", "Station", equipment_ids=(a, b)))
    service = CalculationService(factory)
    run = service.calculate(identifier)
    window = MainWindow(equipment, facilities, service)
    window.open_facility_dashboard(identifier)
    page = window.calculations_page
    assert "BUS, DS" == page.table.item(0, 2).text()
    assert page.table.item(0, 3).text() == "Incomplete"
    assert page.cards["LTE"].value.text() == "Incomplete"
    assert "WARNING" in page.message.text()
    distribution_axis = page.distribution.chart().axes(Qt.Orientation.Horizontal)[0]
    assert distribution_axis.tickInterval() == 1
    assert distribution_axis.max() == 1
    assert "BUS" in page.warnings.toPlainText()
    equipment.save(replace(equipment.get(a), name="Edited", ratings=()))
    page.refresh()
    assert page.run == run
    page.review_current()
    assert any(page.equipment_table.item(row, 0).text() == "Edited" for row in range(2))
    window.close()


def test_failed_worker_restores_controls_and_does_not_save(app, context):
    from facility_rating_app.database.models import Facility
    factory, equipment, facilities = context
    with factory.begin() as session:
        session.add(Facility(facility_name="Draft", substation_name="Station"))
    service = CalculationService(factory)
    window = MainWindow(equipment, facilities, service)
    window.open_facility_dashboard(1)
    page = window.calculations_page
    page.calculate()
    wait_for_calculation(app, page)
    assert "at least one" in page.message.text()
    assert page.calculate_button.isEnabled()
    assert not service.list_history(1)
    window.close()


def test_close_and_navigation_are_safe_during_calculation(app, context):
    from threading import Event
    factory, equipment, facilities = context
    with factory.begin() as session:
        seed_demo_data(session)
    started, release = Event(), Event()
    class PausedCalculationService(CalculationService):
        def calculate(self, facility_id, notes=""):
            started.set()
            if not release.wait(5):
                raise ValueError("Test worker timed out")
            return super().calculate(facility_id, notes)
    service = PausedCalculationService(factory)
    window = MainWindow(equipment, facilities, service)
    window.show()
    window.open_facility_dashboard(1)
    page = window.calculations_page
    try:
        page.calculate()
        assert started.wait(2)
        window.close()
        assert window.isVisible() and page.busy
        page.open_facility(2)
        assert page.facility_selector.currentData() == 1
        assert not page.edit_button.isEnabled()
    finally:
        release.set()
        wait_for_calculation(app, page)
        window.close()
    assert len(service.list_history(1)) == 1
    assert not service.list_history(2)


def test_all_missing_chart_and_empty_facility_list(app, context):
    factory, equipment, facilities = context
    window = MainWindow(equipment, facilities, CalculationService(factory))
    window.sidebar.setCurrentRow(3)
    page = window.calculations_page
    assert "No facilities" in page.metadata.text()
    assert not page.calculate_button.isEnabled()
    identifier = equipment.save(EquipmentData("No ratings", "Bus"))
    facility_id = facilities.save(FacilityData("Line", "Station", equipment_ids=(identifier,)))
    page.open_facility(facility_id)
    page.calculate()
    wait_for_calculation(app, page)
    assert page.run is not None
    assert "no complete points" in page.profile.chart().title()
    assert "no complete points" in page.distribution.chart().title()
    assert all(card.value.text() == "Incomplete" for card in page.cards.values())
    window.close()


def test_history_load_failure_clears_previous_result(app, context, monkeypatch):
    factory, equipment, facilities = context
    with factory.begin() as session:
        seed_demo_data(session)
    service = CalculationService(factory)
    old = service.calculate(1)
    latest = service.calculate(1)
    window = MainWindow(equipment, facilities, service)
    try:
        window.open_facility_dashboard(1)
        page = window.calculations_page
        assert page.run.id == latest.id
        def fail(identifier):
            raise ValueError("Saved calculation is unavailable")
        monkeypatch.setattr(service, "get", fail)
        page.history.setCurrentIndex(page.history.findData(old.id))
        assert page.run is None
        assert page.results_panel.isHidden()
        assert page.equipment_table.rowCount() == 0
        assert "unavailable" in page.message.text()
    finally:
        window.close()


def test_successful_save_with_history_refresh_failure_has_correct_date(app, context, monkeypatch):
    factory, equipment, facilities = context
    with factory.begin() as session:
        seed_demo_data(session)
    service = CalculationService(factory)
    window = MainWindow(equipment, facilities, service)
    try:
        window.open_facility_dashboard(1)
        run = service.calculate(1)
        def fail(identifier):
            raise ValueError("Cannot refresh history")
        monkeypatch.setattr(service, "list_history", fail)
        window.calculations_page.calculation_completed(run)
        assert run.calculated_at.strftime("%Y-%m-%d %H:%M:%S UTC") in window.calculations_page.metadata.text()
        assert "Never" not in window.calculations_page.metadata.text()
        assert window.calculations_page.history.currentData() == run.id
    finally:
        window.close()
