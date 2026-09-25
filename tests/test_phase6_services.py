from dataclasses import replace
from decimal import Decimal as D
import csv
import logging
import pytest
from openpyxl import load_workbook
from sqlalchemy import delete, select
from facility_rating_app.database.models import ReplacementScenario, Facility, FacilityEquipment
from facility_rating_app.services.history_service import HistoryService
from facility_rating_app.services.report_service import calculation_report, scenario_report
from facility_rating_app.services.report_export import export_report
from facility_rating_app.services.preferences_service import Preferences, PreferencesService
from test_scenario_service import context


def test_saved_preview_is_independent_and_does_not_modify_live_facility(context):
    equipment, facilities, calculations, service, facility, old, other, new = context
    scenario = service.preview(facility, old, new)
    identifier = service.save_preview(scenario)
    assert service.get_history(identifier).scenario == scenario
    assert set(facilities.get(facility).equipment_ids) == {old, other}
    assert not calculations.list_history(facility)
    equipment.save(replace(equipment.get(new), name='Edited'))
    assert service.get_history(identifier).scenario == scenario
    assert HistoryService(equipment.factory).list_scenarios()[0].id == identifier


def test_applied_scenario_history_links_and_survives_deleted_facility(context):
    equipment, facilities, calculations, service, facility, old, other, new = context
    applied = service.apply(service.preview(facility, old, new))
    history = HistoryService(equipment.factory)
    identifier = history.list_scenarios()[0].id
    saved = service.get_history(identifier)
    assert saved.status == 'APPLIED'
    assert saved.after_calculation_id == applied.id
    assert calculations.get(saved.before_calculation_id).inputs.facility.equipment_ids == (old, other)
    with equipment.factory.begin() as session:
        session.execute(delete(FacilityEquipment).where(FacilityEquipment.facility_id == facility))
        session.execute(delete(Facility).where(Facility.id == facility))
    assert service.get_history(identifier) == saved
    assert len(history.list_calculations()) == 2
    assert len(history.list_scenarios()) == 1


def test_scenario_history_failure_rolls_back_entire_apply(context, monkeypatch):
    equipment, facilities, calculations, service, facility, old, other, new = context
    scenario = service.preview(facility, old, new)
    def fail(*args):
        raise ValueError('Cannot encode history')
    monkeypatch.setattr('facility_rating_app.services.scenario_service.encode_scenario', fail)
    with pytest.raises(ValueError, match='Cannot encode'):
        service.apply(scenario)
    assert set(facilities.get(facility).equipment_ids) == {old, other}
    assert not calculations.list_history(facility)
    assert not HistoryService(equipment.factory).list_scenarios()


@pytest.mark.parametrize('corruption', ['missing_grid', 'wrong_replacement', 'bad_json'])
def test_corrupt_scenario_is_reported_and_does_not_hide_other_history(context, corruption):
    equipment, facilities, calculations, service, facility, old, other, new = context
    identifier = service.save_preview(service.preview(facility, old, new))
    with equipment.factory.begin() as session:
        record = session.get(ReplacementScenario, identifier)
        snapshot = dict(record.snapshot)
        if corruption == 'missing_grid':
            snapshot['proposed_results'] = []
        elif corruption == 'wrong_replacement':
            snapshot['replacement_id'] = old
        else:
            snapshot = []
        record.snapshot = snapshot
    assert len(HistoryService(equipment.factory).list_scenarios()) == 1
    with pytest.raises(ValueError, match='invalid'):
        service.get_history(identifier)


@pytest.mark.parametrize('kind', ['Calculation results', 'Facility rating table', 'Facility equipment'])
@pytest.mark.parametrize('extension', ['xlsx', 'csv'])
def test_calculation_report_exports(context, tmp_path, kind, extension):
    calculations, facility = context[2], context[4]
    report = calculation_report(calculations.calculate(facility), kind)
    path = tmp_path / f'report.{extension}'
    export_report(report, str(path))
    if extension == 'xlsx':
        book = load_workbook(path)
        assert book.sheetnames == ['Summary', 'Results']
        assert book['Results'].max_row == len(report.rows) + 1
        assert tuple(c.value for c in book['Results'][1]) == report.headers
        book.close()
    else:
        with path.open(encoding='utf-8-sig', newline='') as stream:
            rows = list(csv.reader(stream))
        assert len(rows) == len(report.rows) + 1
        assert 'Calculation ID' in rows[0]
        assert 'Disclaimer' in rows[0]
        assert tuple(rows[0][-len(report.headers):]) == report.headers


def test_report_export_retains_zero_missing_colimiters_and_exact_percentages(context, tmp_path):
    service, facility, old, new = context[3], context[4], context[5], context[7]
    saved = service.get_history(service.save_preview(service.preview(facility, old, new)))
    report = scenario_report(saved)
    assert report.rows[1][4] == 0
    assert report.rows[2][2] == 0 and report.rows[2][5] is None
    assert report.rows[3][2] is None and report.rows[3][4] is None
    assert 'Old' in report.rows[1][6] and 'Other' in report.rows[1][6]
    export_report(report, str(tmp_path / 'scenario.xlsx'))
    book = load_workbook(tmp_path / 'scenario.xlsx')
    assert book['Results']['C4'].value == 0
    assert book['Results']['F4'].value is None
    book.close()


def test_export_text_is_literal_and_csv_formula_text_is_escaped(tmp_path):
    from facility_rating_app.services.report_service import Report
    report = Report('Test', (('Name', '=HYPERLINK("bad")'),), ('Text', 'Exact', 'Negative'),
                    (('=1+2', D('1234567890.123456'), D(-1)),))
    export_report(report, str(tmp_path / 'safe.xlsx'))
    book = load_workbook(tmp_path / 'safe.xlsx')
    assert book['Results']['A2'].data_type == 's'
    assert book['Results']['B2'].value == '1234567890.123456'
    assert book['Summary']['B2'].data_type == 's'
    book.close()
    export_report(report, str(tmp_path / 'safe.csv'))
    with (tmp_path / 'safe.csv').open(encoding='utf-8-sig', newline='') as stream:
        rows = list(csv.reader(stream))
    assert rows[1][0].startswith("'=") and rows[1][1] == "'=1+2"
    assert rows[1][-1] == '-1'


def test_export_failure_preserves_destination(tmp_path):
    from facility_rating_app.services.report_service import Report
    path = tmp_path / 'existing.xlsx'
    path.write_bytes(b'original')
    with pytest.raises(ValueError, match='cell limit'):
        export_report(Report('Too long', (), ('Text',), (('a' * 32768,),)), str(path))
    assert path.read_bytes() == b'original'
    assert list(tmp_path.iterdir()) == [path]


def test_preferences_persist_and_invalid_settings_do_not_overwrite(tmp_path):
    path = tmp_path / 'prefs.json'
    service = PreferencesService(path)
    value = Preferences('90', str(tmp_path), 'WARNING')
    old_level = logging.getLogger().level
    try:
        service.save(value)
        assert PreferencesService(path).current == value
        original = path.read_bytes()
        for invalid in [replace(value, reference_temperature='NaN'), replace(value, reference_temperature='91'),
                        replace(value, export_directory=str(tmp_path / 'absent')), replace(value, log_level='INVALID')]:
            with pytest.raises(ValueError):
                service.save(invalid)
            assert path.read_bytes() == original
        path.write_text('broken JSON')
        recovered = PreferencesService(path)
        assert recovered.current == Preferences()
        assert recovered.load_error
        assert path.read_text() == 'broken JSON'
    finally:
        logging.getLogger().setLevel(old_level)


def test_additive_initialization_preserves_phase5_history(context):
    from facility_rating_app.database.database import initialize_database
    equipment, facilities, calculations, service, facility, old, other, new = context
    run = calculations.calculate(facility)
    bind = equipment.factory.kw['bind']
    ReplacementScenario.__table__.drop(bind)
    initialize_database(bind)
    assert calculations.get(run.id) == run
    assert not HistoryService(equipment.factory).list_scenarios()


def test_saved_scenario_reopens_without_rating_engine_recalculation(context, monkeypatch):
    from facility_rating_app.database.database import create_sqlite_engine, session_factory
    from facility_rating_app.services.calculation_service import CalculationService
    from facility_rating_app.services.scenario_service import ScenarioService
    equipment, facilities, calculations, service, facility, old, other, new = context
    identifier = service.save_preview(service.preview(facility, old, new))
    original = service.get_history(identifier)
    other_engine = create_sqlite_engine(equipment.factory.kw['bind'].url.database)
    try:
        reopened = ScenarioService(CalculationService(session_factory(other_engine)))
        monkeypatch.setattr(reopened.calculations.engine, 'calculate', lambda *args: pytest.fail('History must not recalculate'))
        assert reopened.get_history(identifier) == original
    finally:
        other_engine.dispose()


def test_rotating_logging_does_not_duplicate_handlers(tmp_path):
    from facility_rating_app.config.logging_config import configure_logging
    root = logging.getLogger()
    previous = root.level
    path = tmp_path / 'prototype.log'
    try:
        configure_logging(path)
        configure_logging(path)
        handlers = [handler for handler in root.handlers if getattr(handler, '_facility_log', False)]
        assert len(handlers) == 1
        logging.getLogger('phase6-test').info('Snapshot export completed')
        handlers[0].flush()
        assert path.read_text().count('Snapshot export completed') == 1
        assert handlers[0].maxBytes == 2_000_000
    finally:
        for handler in list(root.handlers):
            if getattr(handler, '_facility_log', False):
                root.removeHandler(handler)
                handler.close()
        root.setLevel(previous)
