"""Offscreen Qt integration tests, with real services and isolated SQLite files."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from decimal import Decimal
import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox
from facility_rating_app.database.database import create_sqlite_engine, initialize_database, session_factory
from facility_rating_app.models.catalog import EquipmentData
from facility_rating_app.services.equipment_service import EquipmentService
from facility_rating_app.services.facility_service import FacilityService
from facility_rating_app.gui.main_window import MainWindow
from facility_rating_app.gui.dialogs.equipment_dialog import EquipmentDialog
from facility_rating_app.gui.dialogs.facility_dialog import FacilityDialog


@pytest.fixture(scope="module")
def app():
    application = QApplication.instance() or QApplication([])
    yield application


@pytest.fixture
def services(tmp_path):
    engine = create_sqlite_engine(tmp_path / "gui.sqlite3")
    initialize_database(engine)
    factory = session_factory(engine)
    yield EquipmentService(factory), FacilityService(factory)
    engine.dispose()


def test_window_navigation_and_filters(app, services):
    equipment, facilities = services
    equipment.save(EquipmentData("Bus", "Bus", voltage=Decimal(138)))
    equipment.save(EquipmentData("Breaker", "Circuit Breaker", voltage=Decimal(230)))
    window = MainWindow(equipment, facilities)
    window.show()
    app.processEvents()
    assert window.isVisible()
    window.sidebar.setCurrentRow(2)
    app.processEvents()
    page = window.equipment_page
    assert page.table.rowCount() == 2
    page.type_filter.setCurrentText("Bus")
    assert page.table.rowCount() == 1
    page.voltage_filter.setCurrentText("230")
    assert page.table.rowCount() == 0
    window.sidebar.setCurrentRow(1)
    assert window.pages.currentWidget() is window.facilities_page
    window.close()


def test_facility_delete_requires_confirmation_and_keeps_equipment(app, services, monkeypatch):
    from facility_rating_app.models.catalog import FacilityData
    equipment, facilities = services
    eid = equipment.save(EquipmentData('Bus', 'Bus'))
    fid = facilities.save(FacilityData('Delete me', 'Station', equipment_ids=(eid,)))
    window = MainWindow(equipment, facilities)
    page = window.facilities_page
    page.refresh()
    assert not page.delete_button.isEnabled()
    page.table.selectRow(0)
    assert page.delete_button.isEnabled()
    def decline(dialog):
        assert 'Delete me' in dialog.text()
        assert 'saved calculations' in dialog.informativeText()
        assert dialog.defaultButton() == dialog.button(QMessageBox.StandardButton.No)
        return QMessageBox.StandardButton.No
    monkeypatch.setattr(QMessageBox, 'exec', decline)
    page.delete_button.click()
    assert facilities.get(fid).id == fid
    monkeypatch.setattr(QMessageBox, 'exec', lambda _: QMessageBox.StandardButton.Yes)
    page.delete_button.click()
    assert not facilities.list_facilities()
    assert equipment.get(eid).id == eid
    assert page.table.rowCount() == 0
    window.close()


def test_facility_delete_failure_and_busy_guard_preserve_rows(app, services, monkeypatch):
    from facility_rating_app.models.catalog import FacilityData
    equipment, facilities = services
    eid = equipment.save(EquipmentData('Bus', 'Bus'))
    fid = facilities.save(FacilityData('Keep me', 'Station', equipment_ids=(eid,)))
    window = MainWindow(equipment, facilities)
    page = window.facilities_page
    page.refresh()
    page.table.selectRow(0)
    page.can_delete = lambda: False
    monkeypatch.setattr(QMessageBox, 'exec', lambda _: pytest.fail('Must not ask while busy'))
    page.delete_button.click()
    assert 'Wait' in page.message.text()
    page.can_delete = lambda: True
    monkeypatch.setattr(QMessageBox, 'exec', lambda _: QMessageBox.StandardButton.Yes)
    def fail(_, **kwargs):
        raise ValueError('Deletion failed')
    monkeypatch.setattr(facilities, 'delete', fail)
    page.delete_button.click()
    assert page.message.text() == 'Deletion failed'
    assert facilities.get(fid).id == fid and page.table.rowCount() == 1
    window.close()


def test_facility_delete_clears_loaded_calculation_and_report(app, services, monkeypatch):
    from facility_rating_app.models.catalog import FacilityData
    from facility_rating_app.services.calculation_service import CalculationService
    from facility_rating_app.services.report_service import calculation_report
    equipment, facilities = services
    eid = equipment.save(EquipmentData('Bus', 'Bus'))
    fid = facilities.save(FacilityData('Facility', 'Station', equipment_ids=(eid,)))
    calculations = CalculationService(facilities.factory)
    run = calculations.calculate(fid)
    window = MainWindow(equipment, facilities, calculations)
    window.calculations_page.show_run(run)
    window.reports_page.show_report(calculation_report(run))
    page = window.facilities_page
    page.refresh()
    page.table.selectRow(0)
    monkeypatch.setattr(QMessageBox, 'exec', lambda _: QMessageBox.StandardButton.Yes)
    page.delete_button.click()
    assert not facilities.list_facilities()
    assert window.calculations_page.run is None
    assert window.reports_page.report is None
    assert window.scenarios_page.facility.count() == 0
    window.close()


def test_facility_changed_while_confirming_is_not_deleted(app, services, monkeypatch):
    from dataclasses import replace
    from facility_rating_app.models.catalog import FacilityData
    equipment, facilities = services
    eid = equipment.save(EquipmentData('Bus', 'Bus'))
    fid = facilities.save(FacilityData('Original', 'Station', equipment_ids=(eid,)))
    window = MainWindow(equipment, facilities)
    page = window.facilities_page
    page.refresh()
    page.table.selectRow(0)
    def concurrent_edit(dialog):
        assert '0 saved calculations' in dialog.informativeText()
        facilities.save(replace(facilities.get(fid), name='Changed elsewhere'))
        return QMessageBox.StandardButton.Yes
    monkeypatch.setattr(QMessageBox, 'exec', concurrent_edit)
    page.delete_button.click()
    assert facilities.get(fid).name == 'Changed elsewhere'
    assert 'confirm deletion again' in page.message.text()
    window.close()


def test_equipment_dialog_preserves_failed_form_and_saves_grid(app, services):
    equipment, _ = services
    dialog = EquipmentDialog(equipment)
    dialog.fields["name"].setText("New breaker")
    dialog.fields["voltage"].setText("invalid")
    dialog.save()
    assert dialog.result() != QDialog.DialogCode.Accepted
    assert dialog.fields["name"].text() == "New breaker"
    assert dialog.error.text()
    dialog.fields["voltage"].setText("138")
    dialog.grid.item(0, 0).setText("1234")
    dialog.save()
    assert dialog.result() == QDialog.DialogCode.Accepted
    record, = equipment.list_equipment()
    assert record.ratings[0].rating_value == 1234
    view = EquipmentDialog(equipment, record, readonly=True)
    assert not view.grid.item(0, 0).flags() & Qt.ItemFlag.ItemIsEditable
    edit = EquipmentDialog(equipment, record)
    edit.fields["name"].setText("Edited")
    edit.save()
    assert equipment.get(record.id).name == "Edited"
    assert len(equipment.get(record.id).ratings) == 1


def test_facility_multi_selection_survives_search_and_edit(app, services):
    equipment, facilities = services
    for name in ("Bus", "Breaker"):
        equipment.save(EquipmentData(name, "Other"))
    dialog = FacilityDialog(facilities, equipment.list_equipment())
    dialog.fields["name"].setText("Line 1764 XY")
    dialog.fields["substation"].setText("YZ Substation")
    dialog.save()
    assert "Select at least" in dialog.error.text()
    for i in range(2):
        dialog.selector.list.item(i).setCheckState(Qt.CheckState.Checked)
    dialog.selector.search.setText("no match")
    assert len(dialog.selector.selected_ids()) == 2
    dialog.save()
    assert dialog.result() == QDialog.DialogCode.Accepted
    saved, = facilities.list_facilities()
    assert len(saved.equipment_ids) == 2
    edit = FacilityDialog(facilities, equipment.list_equipment(), saved)
    assert len(edit.selector.selected_ids()) == 2
    edit.selector.list.item(0).setCheckState(Qt.CheckState.Unchecked)
    edit.fields["name"].setText("Edited line")
    edit.save()
    assert facilities.get(saved.id).name == "Edited line"
    assert len(facilities.get(saved.id).equipment_ids) == 1


def test_equipment_delete_requires_confirmation(app, services, monkeypatch):
    equipment, facilities = services
    equipment.save(EquipmentData("Bus", "Bus"))
    window = MainWindow(equipment, facilities)
    window.sidebar.setCurrentRow(2)
    page = window.equipment_page
    page.table.selectRow(0)
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.No)
    page.delete_selected()
    assert len(equipment.list_equipment()) == 1
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.Yes)
    page.delete_selected()
    assert equipment.list_equipment() == []
    window.close()


def test_cancel_does_not_persist_equipment(app, services):
    equipment, _ = services
    dialog = EquipmentDialog(equipment)
    dialog.fields["name"].setText("Unsaved bus")
    dialog.reject()
    assert equipment.list_equipment() == []


def test_custom_rating_points_survive_metadata_edit(app, services):
    from facility_rating_app.models.rating import RatingValue
    equipment, _ = services
    identifier = equipment.save(EquipmentData("Bus", "Bus", ratings=(
        RatingValue(Decimal("72.5"), "CUSTOM", Decimal("1500.5")),)))
    original = equipment.get(identifier)
    dialog = EquipmentDialog(equipment, original)
    dialog.fields["description"].setText("Metadata update")
    dialog.save()
    assert dialog.result() == QDialog.DialogCode.Accepted
    assert equipment.get(identifier).ratings == original.ratings


def test_desktop_entrypoint_starts_event_loop(app, tmp_path):
    from PySide6.QtCore import QTimer
    from facility_rating_app.gui.app import main
    QTimer.singleShot(150, app.quit)
    assert main(["--db", str(tmp_path / "launch.sqlite3")]) == 0
    for widget in app.topLevelWidgets():
        widget.close()
    app.processEvents()


@pytest.mark.parametrize("explicit", [False, True])
def test_desktop_storage_sidecars(app, tmp_path, monkeypatch, explicit):
    import logging
    from PySide6.QtCore import QTimer
    from facility_rating_app.config import settings
    from facility_rating_app.gui import app as desktop
    from facility_rating_app.services.preferences_service import Preferences, PreferencesService

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.delenv("FACILITY_RATING_DB", raising=False)
    monkeypatch.setattr(settings, "application_data_directory", lambda: tmp_path / "user-data")
    launch = tmp_path / "launch"
    launch.mkdir()
    monkeypatch.chdir(launch)
    database = tmp_path / ("selected/custom.sqlite3" if explicit else "user-data/facility_ratings.sqlite3")
    original_window = desktop.MainWindow

    def window_with_saved_settings(equipment, facilities, calculations, preferences):
        assert preferences.path == database.with_suffix(".settings.json")
        preferences.save(Preferences(reference_temperature="125"))
        return original_window(equipment, facilities, calculations, preferences)

    monkeypatch.setattr(desktop, "MainWindow", window_with_saved_settings)
    QTimer.singleShot(150, app.quit)
    try:
        assert desktop.main(["--db", "~/selected/custom.sqlite3"] if explicit else []) == 0
        assert database.exists()
        assert (database.parent / "facility_rating.log").exists()
        assert PreferencesService(database.with_suffix(".settings.json")).current.reference_temperature == "125"
        assert list(launch.iterdir()) == []
    finally:
        for widget in app.topLevelWidgets():
            widget.close()
        app.processEvents()
        for handler in list(logging.getLogger().handlers):
            if getattr(handler, "_facility_log", False):
                logging.getLogger().removeHandler(handler)
                handler.close()


def test_theme_has_readable_text_even_with_host_dark_palette(app):
    from PySide6.QtGui import QColor, QPalette
    from facility_rating_app.gui.theme import apply_theme
    dark = QPalette()
    dark.setColor(QPalette.ColorRole.WindowText, QColor("white"))
    dark.setColor(QPalette.ColorRole.Window, QColor("black"))
    app.setPalette(dark)
    apply_theme(app)
    palette = app.palette()
    assert palette.color(QPalette.ColorRole.WindowText).lightness() < 100
    assert palette.color(QPalette.ColorRole.Window).lightness() > 200
    assert palette.color(QPalette.ColorRole.Base).lightness() > 200


def test_table_numeric_sort_and_selection_identity(app):
    from PySide6.QtWidgets import QTableWidget
    from facility_rating_app.gui.widgets.common import configure_table, populate, selected_id
    table = QTableWidget()
    configure_table(table, ["Name", "Voltage"])
    populate(table, [(1, ["Alpha", Decimal(69)]), (2, ["Beta", Decimal(138)])])
    table.sortItems(1, Qt.SortOrder.AscendingOrder)
    assert table.item(0, 0).text() == "Alpha"
    table.selectRow(0)
    populate(table, [(2, ["Beta", Decimal(138)])])
    assert selected_id(table) is None
    table.selectRow(0)
    table.clearSelection()
    assert selected_id(table) is None


def test_refresh_does_not_retarget_selected_record(app):
    from PySide6.QtWidgets import QTableWidget
    from facility_rating_app.gui.widgets.common import configure_table, populate, selected_id
    table = QTableWidget()
    configure_table(table, ["Name"])
    populate(table, [(1, ["Alpha"]), (2, ["Beta"])])
    table.sortItems(0, Qt.SortOrder.AscendingOrder)
    table.selectRow(1)
    assert selected_id(table) == 2
    populate(table, [(1, ["Zulu"]), (2, ["Beta"])])
    assert selected_id(table) == 2
