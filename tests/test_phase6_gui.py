import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import time
import logging
import pytest
from PySide6.QtWidgets import QApplication, QMessageBox
from facility_rating_app.gui.main_window import MainWindow
from facility_rating_app.services.preferences_service import PreferencesService, Preferences
from test_scenario_service import context


@pytest.fixture(scope='module')
def app():
    application = QApplication.instance() or QApplication([])
    # GUI tests open and close independent windows in one process. Keep their
    # shared application alive while real modal export dialogs run.
    application.setQuitOnLastWindowClosed(False)
    return application


def wait(app, page):
    deadline = time.monotonic() + 10
    while page.busy and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(.005)
    app.processEvents()
    assert not page.busy


def window_for(context, tmp_path):
    return MainWindow(context[0], context[1], context[2], PreferencesService(tmp_path / 'preferences.json'))


def test_history_opening_calculation_and_scenario_reports(app, context, tmp_path):
    calculations, scenarios, facility, old, new = context[2], context[3], context[4], context[5], context[7]
    run = calculations.calculate(facility)
    scenarios.save_preview(scenarios.preview(facility, old, new))
    window = window_for(context, tmp_path)
    window.show()
    window.sidebar.setCurrentRow(5)
    wait(app, window.history_page)
    history = window.history_page
    assert history.tables[0].rowCount() == 1
    assert history.tables[1].rowCount() == 1
    history.tables[0].selectRow(0)
    history.open_selected()
    wait(app, window.reports_page)
    assert window.sidebar.currentRow() == 6
    assert window.reports_page.report.title == 'Calculation results'
    assert window.reports_page.table.rowCount() == 4
    window.sidebar.setCurrentRow(5)
    wait(app, history)
    history.tabs.setCurrentIndex(1)
    history.tables[1].selectRow(0)
    history.open_selected()
    wait(app, window.reports_page)
    assert window.reports_page.report.title == 'Scenario comparison'
    assert window.reports_page.table.rowCount() == 4
    window.close()


def test_reports_kind_selection_clears_stale_export_and_loads_new_report(app, context, tmp_path):
    context[2].calculate(context[4])
    window = window_for(context, tmp_path)
    window.sidebar.setCurrentRow(6)
    page = window.reports_page
    wait(app, page)
    page.load_selected()
    wait(app, page)
    assert page.report is not None
    page.kind.setCurrentText('Facility equipment')
    assert page.report is None
    wait(app, page)
    page.load_selected()
    wait(app, page)
    assert page.report.title == 'Facility equipment'
    assert page.table.rowCount() == 2
    page.kind.setCurrentText('Scenario comparison')
    wait(app, page)
    assert page.report is None and page.source.count() == 0
    assert 'No saved records' in page.message.text()
    window.close()


def test_save_scenario_ui_preserves_assignments_and_prevents_duplicate_save(app, context, tmp_path):
    window = window_for(context, tmp_path)
    window.sidebar.setCurrentRow(4)
    page = window.scenarios_page
    page.old.setCurrentIndex(page.old.findData(context[5]))
    page.calculate()
    wait(app, page)
    assert page.save_button.isEnabled()
    page.save_scenario()
    wait(app, page)
    assert page.archived_id is not None
    assert not page.save_button.isEnabled()
    assert set(context[1].get(context[4]).equipment_ids) == {context[5], context[6]}
    assert not context[2].list_history(context[4])
    page.discard()
    assert context[3].get_history(1).status == 'SAVED'
    window.close()


def test_settings_validation_save_reset_confirmation_and_reference(app, context, tmp_path, monkeypatch):
    previous_level = logging.getLogger().level
    window = window_for(context, tmp_path)
    page = window.settings_page
    try:
        page.temperature.setCurrentText('90')
        page.directory.setText(str(tmp_path / 'does-not-exist'))
        page.save()
        assert 'not saved' in page.message.text()
        assert page.temperature.currentText() == '90'
        page.directory.setText(str(tmp_path))
        page.save()
        assert page.service.current.reference_temperature == '90'
        assert window.calculations_page.preferred_reference == 90
        monkeypatch.setattr(QMessageBox, 'question', lambda *args: QMessageBox.StandardButton.No)
        page.reset()
        assert page.service.current.reference_temperature == '90'
        monkeypatch.setattr(QMessageBox, 'question', lambda *args: QMessageBox.StandardButton.Yes)
        page.reset()
        assert page.service.current == Preferences()
    finally:
        logging.getLogger().setLevel(previous_level)
        window.close()


def test_corrupt_report_does_not_leave_exportable_previous_results(app, context, tmp_path):
    from facility_rating_app.database.models import FacilityCalculation
    run = context[2].calculate(context[4])
    window = window_for(context, tmp_path)
    page = window.reports_page
    page.open_history('calculation', run.id)
    wait(app, page)
    assert page.report is not None
    with context[0].factory.begin() as session:
        record = session.get(FacilityCalculation, run.id)
        record.input_snapshot = {}
    page.load_selected()
    wait(app, page)
    assert page.report is None
    assert page.table.rowCount() == 0
    assert 'invalid' in page.message.text()
    window.close()


def test_history_worker_blocks_window_close(app, context, tmp_path, monkeypatch):
    from threading import Event
    window = window_for(context, tmp_path)
    window.show()
    gate = Event()
    original = window.history_page.service.list_calculations
    def delayed():
        gate.wait(5)
        return original()
    monkeypatch.setattr(window.history_page.service, 'list_calculations', delayed)
    window.sidebar.setCurrentRow(5)
    try:
        window.close()
        assert window.isVisible()
        assert window.history_page.progress.isVisible()
    finally:
        gate.set()
        wait(app, window.history_page)
    window.close()


def test_search_text_cannot_silently_use_a_previous_replacement(app, context, tmp_path):
    window = window_for(context, tmp_path)
    window.sidebar.setCurrentRow(4)
    page = window.scenarios_page
    page.replacement.setEditText('Equipment that does not exist')
    page.calculate()
    assert not page.busy
    assert page.scenario is None
    assert 'Select a facility' in page.message.text()
    assert not context[2].list_history(context[4])
    window.close()


@pytest.mark.parametrize('suffix', ['xlsx', 'csv'])
def test_report_export_buttons_write_files_and_signal_success(app, context, tmp_path, monkeypatch, suffix):
    from PySide6.QtWidgets import QFileDialog, QDialog
    from facility_rating_app.gui.widgets.report_export_buttons import ReportExportButtons
    from facility_rating_app.services.report_service import calculation_report
    report = calculation_report(context[2].calculate(context[4]))
    path = tmp_path / ('gui-report.' + suffix)
    monkeypatch.setattr(QFileDialog, 'exec', lambda self: QDialog.DialogCode.Accepted)
    monkeypatch.setattr(QFileDialog, 'selectedFiles', lambda self: [str(path)])
    widget = ReportExportButtons(lambda: report)
    successes = []
    widget.exported.connect(successes.append)
    # The entrypoint test previously exits QApplication.exec(). Start a real
    # application event loop again before opening a nested modal dialog.
    from PySide6.QtCore import QTimer
    failures = []
    def export_in_event_loop():
        try:
            widget.export(suffix)
        except Exception as exc:
            failures.append(exc)
        finally:
            app.quit()
    QTimer.singleShot(0, export_in_event_loop)
    app.exec()
    assert not failures
    assert path.is_file() and path.stat().st_size > 0
    assert len(successes) == 1 and str(path) in successes[0]
