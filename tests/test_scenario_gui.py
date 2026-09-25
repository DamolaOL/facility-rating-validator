import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import time
import pytest
from PySide6.QtWidgets import QApplication, QMessageBox
from facility_rating_app.gui.pages.scenario_page import ScenarioPage
from facility_rating_app.gui.main_window import MainWindow
from test_scenario_service import context


@pytest.fixture(scope='module')
def app():
    return QApplication.instance() or QApplication([])


def wait(app, page):
    deadline = time.monotonic() + 10
    while page.busy and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(.005)
    app.processEvents()
    assert not page.busy


def page_for(context):
    equipment, facilities, calculations, service, facility, old, other, new = context
    page = ScenarioPage(service, equipment, facilities)
    page.refresh()
    page.old.setCurrentIndex(page.old.findData(old))
    page.replacement.setCurrentIndex(page.replacement.findData(new))
    return page


def test_preview_table_chart_discard_and_selection_invalidation(app, context):
    page = page_for(context)
    page.show()
    page.calculate()
    wait(app, page)
    assert page.table.rowCount() == 4
    assert page.apply_button.isEnabled()
    assert len(page.chart.chart().series()) == 2
    assert '2 of 4' in page.insights.toPlainText()
    page.old.setCurrentIndex(page.old.findData(context[6]))
    assert page.scenario is None and not page.apply_button.isEnabled()
    page.calculate()
    wait(app, page)
    page.discard()
    assert page.table.rowCount() == 0
    assert not context[2].list_history(context[4])
    page.close()


def test_apply_requires_confirmation_and_emits_dashboard_refresh(app, context, monkeypatch):
    page = page_for(context)
    page.calculate()
    wait(app, page)
    monkeypatch.setattr(QMessageBox, 'question', lambda *args: QMessageBox.StandardButton.No)
    page.apply_replacement()
    assert not page.busy
    assert not context[2].list_history(context[4])
    changed = []
    page.applied.connect(changed.append)
    monkeypatch.setattr(QMessageBox, 'question', lambda *args: QMessageBox.StandardButton.Yes)
    page.apply_replacement()
    wait(app, page)
    assert changed == [context[4]]
    assert set(context[1].get(context[4]).equipment_ids) == {context[6], context[7]}
    assert page.scenario is None
    assert len(context[2].list_history(context[4])) == 2


def test_main_window_scenario_navigation_and_safe_close(app, context, monkeypatch):
    from threading import Event
    equipment, facilities, calculations, service, facility, old, other, new = context
    window = MainWindow(equipment, facilities, calculations)
    window.show()
    window.sidebar.setCurrentRow(4)
    page = window.scenarios_page
    assert window.pages.currentWidget() is page
    gate = Event()
    original = page.service.preview
    def delayed(*args):
        gate.wait(5)
        return original(*args)
    monkeypatch.setattr(page.service, 'preview', delayed)
    page.calculate()
    try:
        window.close()
        assert window.isVisible()
    finally:
        gate.set()
        wait(app, page)
    window.close()


def test_stale_apply_failure_keeps_assignments_and_reports_error(app, context, monkeypatch):
    from dataclasses import replace
    page = page_for(context)
    page.calculate()
    wait(app, page)
    context[0].save(replace(context[0].get(context[7]), description='Changed'))
    monkeypatch.setattr(QMessageBox, 'question', lambda *args: QMessageBox.StandardButton.Yes)
    page.apply_replacement()
    wait(app, page)
    assert 'changed' in page.message.text()
    assert set(context[1].get(context[4]).equipment_ids) == {context[5], context[6]}


def test_add_and_import_missing_replacements_return_to_scenario(app, context, monkeypatch):
    from PySide6.QtWidgets import QDialog
    from facility_rating_app.gui.dialogs.equipment_dialog import EquipmentDialog
    from facility_rating_app.gui.dialogs.excel_import_dialog import ExcelImportDialog
    from facility_rating_app.models.catalog import EquipmentData
    page = page_for(context)
    def add(dialog):
        dialog.fields['name'].setText('Added replacement')
        dialog.save()
        return dialog.result()
    monkeypatch.setattr(EquipmentDialog, 'exec', add)
    page.add_equipment()
    assert context[0].get(page.replacement.currentData()).name == 'Added replacement'
    assert page.old.currentData() == context[5]
    def imported(dialog):
        dialog.imported_ids = context[0].insert_many((EquipmentData('Imported replacement', 'Bus'),))
        return QDialog.DialogCode.Accepted
    monkeypatch.setattr(ExcelImportDialog, 'exec', imported)
    page.import_equipment()
    assert context[0].get(page.replacement.currentData()).name == 'Imported replacement'
    assert page.old.currentData() == context[5]
    assert not context[2].list_history(context[4])


def test_failed_apply_requires_new_preview(app, context, monkeypatch):
    from dataclasses import replace
    page = page_for(context)
    page.calculate()
    wait(app, page)
    context[0].save(replace(context[0].get(context[7]), description='Edited'))
    monkeypatch.setattr(QMessageBox, 'question', lambda *args: QMessageBox.StandardButton.Yes)
    page.apply_replacement()
    wait(app, page)
    assert page.scenario is None
    assert not page.apply_button.isEnabled()
    page.calculate()
    wait(app, page)
    assert page.apply_button.isEnabled()


def test_chart_condition_choices_follow_actual_scenario_grid(app, context):
    from facility_rating_app.services.rating_engine import RatingEngine
    page = page_for(context)
    context[2].engine = RatingEngine(temperatures=(90,), conditions=('NORMAL',))
    page.calculate()
    wait(app, page)
    assert page.condition.count() == 1
    assert page.condition.currentText() == 'NORMAL'
