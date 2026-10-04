import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from decimal import Decimal
import pytest
from PySide6.QtWidgets import QApplication, QPushButton
from facility_rating_app.database.database import create_sqlite_engine, initialize_database, session_factory
from facility_rating_app.models.catalog import EquipmentData, FacilityData
from facility_rating_app.models.rating import RatingValue
from facility_rating_app.services.equipment_service import EquipmentService
from facility_rating_app.services.facility_service import FacilityService
from facility_rating_app.services.calculation_service import CalculationService
from facility_rating_app.models.rating_profiles import relay_ratings
from facility_rating_app.gui.dialogs.equipment_dialog import EquipmentDialog
from facility_rating_app.gui.dialogs.specification_dialog import SpecificationDialog
from facility_rating_app.gui.pages.facility_detail_page import FacilityDetailPage


@pytest.fixture(scope='module')
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def context(tmp_path):
    engine = create_sqlite_engine(tmp_path / 'gui.db')
    initialize_database(engine)
    factory = session_factory(engine)
    yield EquipmentService(factory), FacilityService(factory), CalculationService(factory)
    engine.dispose()


def button(dialog, text):
    return next(item for item in dialog.findChildren(QPushButton) if item.text() == text)


def test_relay_form_generates_and_persists_guide_matrix(app, context):
    dialog = EquipmentDialog(context[0])
    dialog.equipment_type.setCurrentText('RelayThermal')
    dialog.fields['name'].setText('Thermal replacement')
    dialog.fields['voltage'].setText('138')
    dialog.fields['capacity'].setText('2000')
    button(dialog, 'Generate relay matrix from specifications').click()
    assert dialog.grid.columnCount() == 8
    assert dialog.unit.currentText() == 'MVA'
    assert dialog.grid.item(0, 0).text() == '478'
    dialog.save()
    record = context[0].get(dialog.saved_id)
    assert record.matrix_profile == 'guide'
    assert len(record.ratings) == 304
    dialog.close()


def test_changing_unit_converts_values_and_missing_voltage_is_rejected(app, context):
    dialog = EquipmentDialog(context[0])
    assert dialog.unit.currentText() == 'MVA'
    dialog.unit.setCurrentText('A')
    dialog.grid.item(0, 0).setText('1000')
    dialog.unit.setCurrentText('MVA')
    assert dialog.unit.currentText() == 'A'
    assert dialog.grid.item(0, 0).text() == '1000'
    dialog.fields['voltage'].setText('138')
    dialog.unit.setCurrentText('MVA')
    assert dialog.grid.item(0, 0).text() == '239'
    assert 'MVA' in dialog.grid.horizontalHeaderItem(0).text()
    dialog.close()


def test_lookup_excludes_assigned_records_and_invalidates_stale_matches(app, context):
    equipment = context[0]
    data = EquipmentData('Trap', 'LineTrap', voltage=Decimal(138), capacity=Decimal(3000),
                         ratings=(RatingValue(Decimal(130), 'NORMAL_DAY', Decimal(500)),), rating_unit='MVA')
    assigned = equipment.save(data)
    replacement = equipment.save(data)
    dialog = SpecificationDialog(equipment, equipment.get(assigned), (assigned,))
    button(dialog, 'Find matching ratings').click()
    assert dialog.matches.count() == 1
    assert dialog.matches.currentData() == replacement
    dialog.fields['capacity'].setText('4000')
    assert dialog.matches.count() == 0
    assert not button(dialog, 'Use selected replacement').isEnabled()
    button(dialog, 'Find matching ratings').click()
    assert 'No matching' in dialog.message.text()
    dialog.close()


def test_dashboard_renders_eight_conditions_and_mva_labels(app, context):
    equipment, facilities, calculations = context
    record = relay_ratings(EquipmentData('Relay', 'RelayTrip', voltage=Decimal(138), relay_mva=Decimal(500)))
    identifier = equipment.save(record)
    facility = facilities.save(FacilityData('Line', 'Station', equipment_ids=(identifier,)))
    run = calculations.calculate(facility)
    page = FacilityDetailPage(calculations, facilities, equipment)
    page.show_run(run)
    assert len(page.cards) == 8
    assert all(card.value.text() == '500 MVA' for card in page.cards.values())
    assert 'MVA' in page.table.horizontalHeaderItem(1).text()
    assert any(axis.titleText() == 'Rating (MVA)' for axis in page.profile.chart().axes())
    page.close()


@pytest.mark.parametrize('explicit_unit', [False, True])
def test_wide_workbook_wizard_imports_without_manual_column_mapping(app, context, tmp_path, explicit_unit):
    import time
    from openpyxl import Workbook
    from facility_rating_app.gui.dialogs.excel_import_dialog import ExcelImportDialog
    book = Workbook()
    sheet = book.active
    sheet['A1'] = 'Approved Ratings report' if explicit_unit else 'Facility ratings (MVA)'
    sheet.append([])
    sheet['D3'] = '130F'
    for column, value in enumerate(('Position', 'Equip Type', 'Voltage kV', 'Norm Day'), 1):
        sheet.cell(4, column, value)
    for column, value in enumerate(('Trap position', 'LineTrap', 138, 500), 1):
        sheet.cell(5, column, value)
    path = tmp_path / 'wide.xlsx'
    book.save(path)
    wizard = ExcelImportDialog(context[0])
    wizard.show()
    def wait():
        deadline = time.monotonic() + 5
        while wizard.busy and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(.005)
        app.processEvents()
        assert not wizard.busy
    wizard.load_file(str(path))
    wait()
    wizard.next()
    if explicit_unit:
        wizard.load_preview()
        wait()
        assert wizard.sheet_data is not None
        assert wizard.sheet_data.rows[0][wizard.sheet_data.headers.index('Rating Unit')] == 'MVA'
        wizard.rating_unit.setCurrentIndex(wizard.rating_unit.findData('MVA'))
    wizard.load_preview()
    wait()
    wizard.next()
    wizard.next()
    wait()
    assert not wizard.plan.errors
    assert wizard.plan.equipment[0].rating_unit == 'MVA'
    assert len(wizard.plan.warnings) == 7
    wizard.confirm.setChecked(True)
    wizard.accept()
    wait()
    record = context[0].get(wizard.imported_ids[0])
    assert record.name == 'Trap position'
    assert record.ratings[0].condition == 'NORMAL_DAY'
    wizard.close()


def test_generated_replacement_does_not_inherit_retired_equipment_metadata(app, context):
    from datetime import date
    old = EquipmentData('Relay position', 'RelayThermal', code='OLD-RELAY', voltage=Decimal(138),
                        capacity=Decimal(2000), manufacturer='Old manufacturer', model='Old model',
                        installation_date=date(1990, 1, 1), description='Verified on the old unit', category='LOAD RELAY')
    dialog = SpecificationDialog(context[0], old)
    button(dialog, 'Create replacement using relay rule').click()
    replacement = context[0].get(dialog.selected_id)
    assert replacement.category == 'LOAD RELAY'
    assert replacement.name == old.name
    assert replacement.manufacturer is None
    assert replacement.model is None
    assert replacement.installation_date is None
    assert replacement.description is None
    assert replacement.code is None
    dialog.close()


def test_edit_preserves_source_information(app, context):
    original = EquipmentData('Position', 'Bus', position='BUS 1', cascade_id='001',
                             source_metadata=(('Rating Standard', 'Standard A'), ('Sequence', '2')))
    identifier = context[0].save(original)
    dialog = EquipmentDialog(context[0], context[0].get(identifier))
    dialog.fields['name'].setText('Updated display name')
    dialog.save()
    updated = context[0].get(identifier)
    assert updated.name == 'Updated display name'
    assert updated.source_metadata == original.source_metadata
    assert updated.position == 'BUS 1' and updated.cascade_id == '001'
    dialog.close()


def test_metadata_edit_preserves_retired_ratings(app, context):
    old = EquipmentData('Old breaker', 'OilBreaker', matrix_profile='guide', rating_unit='MVA',
        ratings=(RatingValue(Decimal(130), 'NORMAL_DAY', Decimal(100)),
                 RatingValue(Decimal(130), 'STE_2H_DAY', Decimal(123))))
    identifier = context[0].save(old)
    dialog = EquipmentDialog(context[0], context[0].get(identifier))
    assert 'STE_2H_DAY' not in dialog.grid.conditions
    dialog.fields['category'].setText('BREAKER')
    dialog.save()
    saved = context[0].get(identifier)
    assert set(saved.ratings) == set(old.ratings)
    assert saved.category == 'BREAKER'
    dialog.close()


def test_unit_toggle_does_not_accumulate_rounding_loss(app, context):
    old = EquipmentData('Breaker', 'OilBreaker', voltage=Decimal(138), matrix_profile='guide',
        ratings=(RatingValue(Decimal(130), 'NORMAL_DAY', Decimal(1)),))
    dialog = EquipmentDialog(context[0], old)
    dialog.unit.setCurrentText('MVA')
    assert dialog.grid.item(0, 0).text() == '0'
    dialog.unit.setCurrentText('A')
    assert dialog.grid.item(0, 0).text() == '1'
    dialog.close()


def test_edit_after_conversion_becomes_new_conversion_source(app, context):
    old = EquipmentData('Breaker', 'OilBreaker', voltage=Decimal(138), matrix_profile='guide',
        ratings=(RatingValue(Decimal(130), 'NORMAL_DAY', Decimal(1000)),))
    dialog = EquipmentDialog(context[0], old)
    dialog.unit.setCurrentText('MVA')
    dialog.grid.item(0, 0).setText('478')
    dialog.unit.setCurrentText('A')
    assert dialog.grid.item(0, 0).text() == '2000'
    dialog.unit.setCurrentText('MVA')
    assert dialog.grid.item(0, 0).text() == '478'
    dialog.close()
