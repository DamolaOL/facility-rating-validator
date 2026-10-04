import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import time
import pytest
from PySide6.QtWidgets import QApplication, QDialog
from facility_rating_app.database.database import create_sqlite_engine, initialize_database, session_factory
from facility_rating_app.models.catalog import EquipmentData
from facility_rating_app.services.equipment_service import EquipmentService
from facility_rating_app.services.facility_service import FacilityService
from facility_rating_app.services.excel_service import ExcelService
from facility_rating_app.gui.dialogs.excel_import_dialog import ExcelImportDialog
from facility_rating_app.gui.dialogs.facility_dialog import FacilityDialog
from facility_rating_app.gui.dialogs.equipment_dialog import EquipmentDialog


@pytest.fixture(scope='module')
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def services(tmp_path):
    engine = create_sqlite_engine(tmp_path / 'gui.db')
    initialize_database(engine)
    factory = session_factory(engine)
    yield EquipmentService(factory), FacilityService(factory)
    engine.dispose()


def wait(app, dialog):
    deadline = time.monotonic() + 10
    while dialog.busy and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(.005)
    app.processEvents()
    assert not dialog.busy


def review(app, equipment, path):
    wizard = ExcelImportDialog(equipment)
    wizard.show()
    wizard.load_file(str(path))
    wait(app, wizard)
    wizard.next()
    assert wizard.currentId() == 1
    wizard.load_preview()
    wait(app, wizard)
    assert wizard.preview.rowCount() == 1
    wizard.next()
    assert wizard.currentId() == 2
    wizard.next()
    wait(app, wizard)
    assert wizard.currentId() == 3
    return wizard


def test_wizard_review_confirmation_and_insert(app, services, tmp_path):
    equipment, _ = services
    path = tmp_path / 'import.xlsx'
    ExcelService(equipment).export(str(path), [EquipmentData('New bus', 'Bus', 'A')])
    wizard = review(app, equipment, path)
    assert not wizard.plan.errors
    assert not equipment.list_equipment()
    assert not wizard.review_page.isComplete()
    wizard.accept()
    assert not equipment.list_equipment()
    wizard.confirm.setChecked(True)
    assert wizard.review_page.isComplete()
    wizard.accept()
    wait(app, wizard)
    assert wizard.result() == QDialog.DialogCode.Accepted
    assert equipment.get(wizard.imported_ids[0]).name == 'New bus'


def test_wizard_errors_block_and_cancel_preserves_database(app, services, tmp_path):
    equipment, _ = services
    equipment.save(EquipmentData('Existing', 'Bus', 'A'))
    path = tmp_path / 'import.xlsx'
    ExcelService(equipment).export(str(path), [EquipmentData('New bus', 'Bus', 'A')])
    wizard = review(app, equipment, path)
    assert wizard.plan.errors
    wizard.confirm.setChecked(True)
    wizard.accept()
    assert not wizard.busy
    assert not wizard.review_page.isComplete()
    wizard.reject()
    assert len(equipment.list_equipment()) == 1


def test_facility_add_equipment_preserves_form_and_checks_new(app, services, monkeypatch):
    equipment, facilities = services
    original = equipment.save(EquipmentData('Original', 'Bus'))
    dialog = FacilityDialog(facilities, equipment.list_equipment(), equipment_service=equipment)
    dialog.fields['name'].setText('Unsaved facility')
    dialog.fields['substation'].setText('Station')
    dialog.selector.set_equipment(equipment.list_equipment(), (original,))
    dialog.selector.search.setText('missing')
    def create(child):
        child.fields['name'].setText('Created within facility')
        child.save()
        return child.result()
    monkeypatch.setattr(EquipmentDialog, 'exec', create)
    dialog.add_equipment()
    assert dialog.fields['name'].text() == 'Unsaved facility'
    assert dialog.fields['substation'].text() == 'Station'
    assert len(dialog.selector.selected_ids()) == 2
    assert original in dialog.selector.selected_ids()
    assert dialog.selector.search.text() == ''
    assert dialog.selector.list.count() == 2
    dialog.save()
    assert len(facilities.list_facilities()[0].equipment_ids) == 2


def test_facility_import_returns_new_equipment_selected(app, services, monkeypatch):
    equipment, facilities = services
    dialog = FacilityDialog(facilities, [], equipment_service=equipment)
    dialog.fields['name'].setText('Pending')
    def imported(child):
        child.imported_ids = equipment.insert_many((EquipmentData('Imported', 'Bus'),))
        child.assigned_ids = child.imported_ids
        return QDialog.DialogCode.Accepted
    monkeypatch.setattr(ExcelImportDialog, 'exec', imported)
    dialog.import_equipment()
    assert dialog.fields['name'].text() == 'Pending'
    assert dialog.selector.selected_ids() == (equipment.list_equipment()[0].id,)


def test_back_navigation_keeps_mapping_and_clears_confirmation(app, services, tmp_path):
    equipment, _ = services
    path = tmp_path / 'import.xlsx'
    ExcelService(equipment).export(str(path), [EquipmentData('New bus', 'Bus')])
    wizard = review(app, equipment, path)
    wizard.confirm.setChecked(True)
    wizard.back()
    wizard.mapping['code'].setCurrentIndex(0)
    wizard.next()
    wait(app, wizard)
    assert not wizard.confirm.isChecked()
    wizard.back()
    assert wizard.mapping['code'].currentData() is None
    wizard.reject()
    assert not equipment.list_equipment()


def test_busy_wizard_remains_alive_and_responsive(app, services):
    from threading import Event
    from PySide6.QtWidgets import QWizard
    equipment, _ = services
    wizard = ExcelImportDialog(equipment)
    wizard.show()
    gate = Event()
    completed = []
    wizard.start_job(lambda: gate.wait(5), completed.append)
    try:
        assert not wizard.button(QWizard.WizardButton.CancelButton).isEnabled()
        wizard.reject()
        wizard.close()
        app.processEvents()
        assert wizard.isVisible()
    finally:
        gate.set()
        wait(app, wizard)
    assert completed == [True]
    wizard.reject()


def test_export_worker_success_and_failure(app, tmp_path):
    from facility_rating_app.gui.dialogs.excel_export_dialog import ExcelExportDialog
    successful = ExcelExportDialog(lambda: (tmp_path / 'saved').write_text('done'))
    deadline = time.monotonic() + 5
    while successful.worker is not None and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(.005)
    assert successful.result() == QDialog.DialogCode.Accepted
    def fail():
        raise ValueError('Cannot export example')
    failed = ExcelExportDialog(fail)
    deadline = time.monotonic() + 5
    while failed.worker is not None and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(.005)
    assert not failed.success
    assert failed.message.text() == 'Cannot export example'
    failed.reject()


def test_previous_review_cannot_be_accepted_after_back(app, services, tmp_path):
    equipment, _ = services
    path = tmp_path / 'review.xlsx'
    ExcelService(equipment).export(str(path), [EquipmentData('Bus', 'Bus')])
    wizard = review(app, equipment, path)
    wizard.confirm.setChecked(True)
    wizard.back()
    assert wizard.plan is None
    assert not wizard.confirm.isChecked()
    wizard.accept()
    assert not wizard.busy
    assert not equipment.list_equipment()
    wizard.reject()


def test_failed_preview_cannot_use_previous_sheet(app, services, tmp_path, monkeypatch):
    equipment, _ = services
    path = tmp_path / 'preview.xlsx'
    ExcelService(equipment).export(str(path), [EquipmentData('Bus', 'Bus')])
    wizard = review(app, equipment, path)
    wizard.back()
    wizard.back()
    def fail(*args):
        raise ValueError('Cannot load sheet')
    monkeypatch.setattr('facility_rating_app.gui.dialogs.excel_import_dialog.read_sheet', fail)
    wizard.load_preview()
    wait(app, wizard)
    assert wizard.sheet_data is None
    assert not wizard.sheet_page.isComplete()
    assert wizard.status_labels[1].text() == 'Cannot load sheet'
    wizard.reject()


def test_repeat_import_wizard_accepts_all_skipped(app, services, tmp_path):
    equipment, _ = services
    record = EquipmentData('Breaker', 'OilBreaker', category='BREAKER', location='Station')
    equipment.save(record)
    path = tmp_path / 'repeat.xlsx'
    ExcelService(equipment).export(str(path), [record])
    wizard = review(app, equipment, path)
    assert not wizard.plan.errors and len(wizard.plan.skipped) == 1
    assert '1 existing records skipped' in wizard.report.toPlainText()
    wizard.confirm.setChecked(True)
    wizard.accept()
    wait(app, wizard)
    assert wizard.imported_ids == ()
    assert len(equipment.list_equipment()) == 1
    wizard.close()


def test_report_wizard_creates_and_reuses_facility_after_explicit_confirmation(app, services, tmp_path):
    from test_replica_import import workbook
    equipment, facilities = services
    path = tmp_path / 'report.xlsx'
    book = workbook()
    book.save(path)
    book.close()
    def reviewed():
        wizard = ExcelImportDialog(equipment)
        wizard.show()
        wizard.load_file(str(path))
        wait(app, wizard)
        wizard.next()
        wizard.load_preview()
        wait(app, wizard)
        wizard.next()
        wizard.next()
        wait(app, wizard)
        return wizard
    wizard = reviewed()
    assert wizard.create_facility.isChecked()
    assert wizard.facility_name.text() == 'Test facility'
    assert wizard.substation.text() == ''
    wizard.accept()
    assert not facilities.list_facilities() and not equipment.list_equipment()
    wizard.confirm.setChecked(True)
    wizard.facility_name.setText('Edited name')
    assert not wizard.confirm.isChecked()
    wizard.facility_name.setText('Test facility')
    wizard.confirm.setChecked(True)
    wizard.accept()
    wait(app, wizard)
    facility = facilities.get(wizard.facility_id)
    assert facility.substation == '' and len(facility.equipment_ids) == 3
    wizard.close()
    again = reviewed()
    assert again.facility_action.currentData() is None
    again.confirm.setChecked(True)
    assert not again.review_page.isComplete()
    again.accept()
    assert len(facilities.list_facilities()) == 1
    again.facility_action.setCurrentIndex(again.facility_action.findData(facility.id))
    assert not again.confirm.isChecked()
    again.confirm.setChecked(True)
    again.accept()
    wait(app, again)
    assert again.facility_id == facility.id
    assert not again.imported_ids and len(again.assigned_ids) == 3
    assert len(equipment.list_equipment()) == 3
    again.close()
