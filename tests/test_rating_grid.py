from decimal import Decimal
import pytest
from PySide6.QtGui import QKeySequence
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QTableWidgetSelectionRange
from test_gui import app, services
from facility_rating_app.config.constants import DEFAULT_CONDITIONS, GUIDE_CONDITIONS
from facility_rating_app.gui.widgets.rating_grid import RatingGrid
from facility_rating_app.gui.dialogs.equipment_dialog import EquipmentDialog
from facility_rating_app.models.catalog import EquipmentData
from facility_rating_app.models.rating import RatingValue


def test_paste_rectangle_blanks_zero_and_atomic_undo_redo(app):
    grid = RatingGrid()
    grid.item(2, 3).setText('99')
    grid.setCurrentCell(1, 2)
    grid.paste_text('0\t12.5\r\n20\t\r\n')
    assert [[grid.item(r, c).text() for c in (2, 3)] for r in (1, 2)] == [['0', '12.5'], ['20', '']]
    grid.undo_stack.undo()
    assert grid.item(2, 3).text() == '99'
    assert grid.item(1, 2).text() == ''
    grid.undo_stack.redo()
    assert grid.item(2, 3).text() == ''
    assert grid.item(1, 2).text() == '0'
    assert any(r.rating_value == 0 for r in grid.ratings())
    # Manual edits participate in the same history, so undo cannot erase later edits.
    grid.item(1, 2).setText('45')
    grid.undo_stack.undo()
    assert grid.item(1, 2).text() == '0'
    grid.undo_stack.undo()
    assert grid.item(2, 3).text() == '99'


@pytest.mark.parametrize('text', ['1\tbad', '1\t-2', '1\tNaN', '1\tInfinity',
                                  '1\t2\n3', '1\t=SUM(A1)', ''])
def test_invalid_paste_changes_nothing(app, text):
    grid = RatingGrid()
    grid.item(0, 0).setText('17')
    grid.setCurrentCell(0, 0)
    before = grid.ratings()
    commands = grid.undo_stack.count()
    with pytest.raises(ValueError):
        grid.paste_text(text)
    assert grid.ratings() == before
    assert grid.undo_stack.count() == commands


def test_paste_requires_anchor_and_fits_both_dimensions(app):
    grid = RatingGrid()
    with pytest.raises(ValueError, match='starting cell'):
        grid.paste_text('1')
    grid.setCurrentCell(grid.rowCount() - 1, grid.columnCount() - 1)
    for text in ('1\t2', '1\n2'):
        with pytest.raises(ValueError, match='beyond'):
            grid.paste_text(text)
    assert not grid.ratings()
    grid.paste_text('1\r\n')
    assert len(grid.ratings()) == 1


def test_clipboard_actions_copy_round_trip_and_readonly(app):
    grid = RatingGrid()
    grid.setCurrentCell(0, 0)
    QApplication.clipboard().setText('10\t\r\n0\t20\r\n')
    grid.paste_action.trigger()
    grid.setRangeSelected(QTableWidgetSelectionRange(0, 0, 1, 1), True)
    grid.copy_action.trigger()
    assert QApplication.clipboard().text() == '10\t\n0\t20\n'
    view = RatingGrid(grid.ratings(), readonly=True)
    before = view.ratings()
    view.setCurrentCell(0, 0)
    view.paste_cells()
    assert not view.paste_action.isEnabled()
    with pytest.raises(ValueError, match='read-only'):
        view.paste_text('100')
    view.undo_action.trigger()
    assert view.ratings() == before
    view.setRangeSelected(QTableWidgetSelectionRange(0, 0, 1, 1), True)
    view.copy_action.trigger()
    assert QApplication.clipboard().text() == '10\t\n0\t20\n'


def test_standard_keyboard_paste_and_undo(app):
    grid = RatingGrid()
    grid.show()
    grid.activateWindow()
    grid.setFocus()
    grid.setCurrentCell(0, 0)
    app.processEvents()
    QApplication.clipboard().setText('123\t456')
    QTest.keySequence(grid, QKeySequence(QKeySequence.StandardKey.Paste))
    assert grid.item(0, 1).text() == '456'
    QTest.keySequence(grid, QKeySequence(QKeySequence.StandardKey.Undo))
    assert grid.item(0, 0).text() == grid.item(0, 1).text() == ''
    grid.close()


def test_legacy_columns_hidden_but_metadata_save_preserves_values(app, services):
    equipment, _ = services
    ratings = tuple(RatingValue(Decimal(130), c, Decimal(100)) for c in DEFAULT_CONDITIONS)
    identifier = equipment.save(EquipmentData('Legacy', 'Bus', ratings=ratings))
    dialog = EquipmentDialog(equipment, equipment.get(identifier))
    assert dialog.grid.conditions == list(GUIDE_CONDITIONS)
    dialog.fields['name'].setText('Renamed')
    dialog.save()
    record = equipment.get(identifier)
    assert set(record.ratings) == set(ratings)
    assert record.matrix_profile == 'legacy'


def test_paste_save_unit_conversion_and_validation_feedback(app, services):
    equipment, _ = services
    dialog = EquipmentDialog(equipment)
    dialog.fields['name'].setText('Pasted equipment')
    dialog.fields['voltage'].setText('138')
    dialog.grid.setCurrentCell(0, 0)
    QApplication.clipboard().setText('239\tbad')
    dialog.grid.paste_action.trigger()
    assert 'numeric' in dialog.error.text()
    assert not dialog.grid.ratings()
    QApplication.clipboard().setText('239\t478')
    dialog.grid.paste_action.trigger()
    assert not dialog.error.text()
    dialog.unit.setCurrentText('A')
    assert dialog.grid.item(0, 0).text() == '1000'
    dialog.unit.setCurrentText('MVA')
    assert dialog.grid.item(0, 0).text() == '239'
    dialog.save()
    saved = equipment.get(dialog.saved_id)
    assert saved.rating_unit == 'MVA' and saved.matrix_profile == 'guide'
    assert {r.condition: r.rating_value for r in saved.ratings} == {'NORMAL_DAY': 239, 'LTE_4H_DAY': 478}


@pytest.mark.parametrize('use_menu', [False, True])
def test_paste_while_editing_validates_range_and_undoes_atomically(app, use_menu):
    from facility_rating_app.gui.widgets.rating_grid import RatingCellEditor
    grid = RatingGrid()
    grid.item(0, 0).setText('17')
    grid.show()
    grid.activateWindow()
    grid.setCurrentCell(0, 0)
    grid.editItem(grid.item(0, 0))
    app.processEvents()
    editor = grid.findChild(RatingCellEditor)
    assert editor is not None
    editor.setText('pending text')
    errors = []
    grid.status.connect(errors.append)

    def paste():
        if use_menu:
            from PySide6.QtGui import QContextMenuEvent
            from PySide6.QtCore import QPoint, QTimer
            from PySide6.QtWidgets import QMenu
            def choose_paste():
                menu = app.activePopupWidget()
                assert isinstance(menu, QMenu)
                next(action for action in menu.actions() if action.text() == "Paste cells").trigger()
                menu.close()
            QTimer.singleShot(0, choose_paste)
            editor.contextMenuEvent(QContextMenuEvent(QContextMenuEvent.Reason.Mouse, QPoint(), editor.mapToGlobal(QPoint())))
        else:
            QTest.keySequence(editor, QKeySequence(QKeySequence.StandardKey.Paste))
        app.processEvents()

    QApplication.clipboard().setText('123\tbad')
    paste()
    assert errors[-1] and editor.text() == 'pending text'
    assert grid.item(0, 0).text() == '17' and grid.item(0, 1).text() == ''
    QApplication.clipboard().setText('123\t456')
    paste()
    assert grid.item(0, 0).text() == '123' and grid.item(0, 1).text() == '456'
    grid.undo_stack.undo()
    assert grid.item(0, 0).text() == '17' and grid.item(0, 1).text() == ''
    grid.close()



def test_saved_paste_uses_guide_values_and_does_not_fill_blanks_from_legacy(app, services):
    from facility_rating_app.models.catalog import FacilityData
    from facility_rating_app.services.calculation_service import CalculationService
    equipment, facilities = services
    legacy = tuple(RatingValue(Decimal(130), c, Decimal(1)) for c in DEFAULT_CONDITIONS)
    eid = equipment.save(EquipmentData('Existing', 'Bus', ratings=legacy, rating_unit='MVA'))
    dialog = EquipmentDialog(equipment, equipment.get(eid))
    dialog.grid.setCurrentCell(0, 0)
    dialog.grid.paste_text('100	200		400	500	600	700	800')
    dialog.save()
    saved = equipment.get(eid)
    assert saved.matrix_profile == 'guide'
    assert all(r in saved.ratings for r in legacy)
    fid = facilities.save(FacilityData('Test', equipment_ids=(eid,)))
    run = CalculationService(equipment.factory).calculate(fid)
    assert run.conditions == GUIDE_CONDITIONS
    values = {r.condition: r.facility_rating for r in run.results if r.temperature_f == 130}
    assert values == dict(zip(GUIDE_CONDITIONS, (100, 200, None, 400, 500, 600, 700, 800)))
