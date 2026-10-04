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


def test_queue_mixed_changes_and_apply(app, context, monkeypatch):
    page = page_for(context)
    page.add_change()
    page.old.setCurrentIndex(page.old.findData(context[6]))
    page.operation.setCurrentText('Remove')
    assert not page.replacement.isEnabled()
    page.add_change()
    assert page.change_list.count() == 2
    page.calculate()
    wait(app, page)
    assert len(page.scenario.changes) == 2
    assert page.scenario.points[0].proposed.facility_rating == 200
    page.save_scenario()
    wait(app, page)
    assert page.archived_id is not None
    captured = []
    def confirm(parent, title, text, *args):
        captured.append(text)
        return QMessageBox.StandardButton.Yes
    monkeypatch.setattr(QMessageBox, 'question', confirm)
    page.apply_replacement()
    wait(app, page)
    assert 'Replace' in captured[0] and 'Remove' in captured[0]
    assert context[1].get(context[4]).equipment_ids == (context[7],)
    assert not page.pending_changes and not page.change_list.count()
    page.close()


def test_remove_only_and_reject_duplicate_queue(app, context):
    page = page_for(context)
    page.operation.setCurrentText('Remove')
    page.add_change()
    page.add_change()
    assert len(page.pending_changes) == 1
    assert 'already' in page.message.text()
    page.calculate()
    wait(app, page)
    assert page.scenario.points[0].proposed.facility_rating == 150
    page.change_list.setCurrentRow(0)
    page.remove_change()
    assert page.scenario is None and not page.pending_changes
    page.close()


def test_changing_facility_clears_queued_changes(app, context):
    from facility_rating_app.models.catalog import FacilityData
    other = context[1].save(FacilityData('Other facility', 'Station', equipment_ids=(context[5],)))
    page = page_for(context)
    page.add_change()
    page.facility.setCurrentIndex(page.facility.findData(other))
    assert not page.pending_changes and page.change_list.count() == 0
    page.close()


def test_queued_change_labels_refresh_from_reviewed_equipment(app, context):
    from dataclasses import replace
    page = page_for(context)
    page.add_change()
    equipment = context[0]
    equipment.save(replace(equipment.get(context[5]), name='Renamed old breaker'))
    equipment.save(replace(equipment.get(context[7]), name='Renamed new breaker'))
    page.refresh()
    assert 'Renamed old breaker' in page.change_list.item(0).text()
    assert 'Renamed new breaker' in page.change_list.item(0).text()
    page.calculate()
    wait(app, page)
    assert 'Renamed old breaker' in page.change_list.item(0).text()
    page.close()
