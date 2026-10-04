from dataclasses import replace
import pytest
from test_scenario_service import context
from facility_rating_app.services.report_service import scenario_report
from facility_rating_app.database.models import ReplacementScenario


def test_two_replacements_preview_save_apply(context):
    equipment, facilities, calculations, service, fid, old, other, new = context
    second = equipment.save(replace(equipment.get(new), id=None, name='Second replacement'))
    scenario = service.preview_changes(fid, ((old, new), (other, second)))
    assert len(scenario.changes) == 2
    assert scenario.points[0].proposed.facility_rating == 200
    assert set(facilities.get(fid).equipment_ids) == {old, other}
    assert not calculations.list_history(fid)
    saved = service.get_history(service.save_preview(scenario))
    assert saved.scenario == scenario
    assert 'Replace' in dict(scenario_report(saved).metadata)['Changes']
    applied = service.apply(scenario)
    assert set(facilities.get(fid).equipment_ids) == {new, second}
    assert len(calculations.list_history(fid)) == 2
    assert calculations.get(applied.id) == applied


def test_removal_only_preserves_catalog_and_history(context):
    equipment, facilities, calculations, service, fid, old, other, new = context
    before = calculations.calculate(fid)
    scenario = service.preview_changes(fid, ((old, None),))
    assert scenario.points[0].proposed.facility_rating == 150
    assert scenario.points[-1].proposed.facility_rating == 50
    assert scenario.points[-1].difference is None
    saved = service.get_history(service.save_preview(scenario))
    assert saved.scenario == scenario
    assert 'Remove' in dict(scenario_report(saved).metadata)['Changes']
    service.apply(scenario)
    assert facilities.get(fid).equipment_ids == (other,)
    assert equipment.get(old).id == old
    assert calculations.get(before.id) == before


def test_combined_replacement_and_removal(context):
    _, facilities, _, service, fid, old, other, new = context
    scenario = service.preview_changes(fid, ((old, new), (other, None)))
    assert scenario.points[0].proposed.facility_rating == 200
    service.apply(scenario)
    assert facilities.get(fid).equipment_ids == (new,)


@pytest.mark.parametrize('kind', ['empty', 'all_removed', 'duplicate_old', 'duplicate_new', 'assigned_new', 'unassigned_old', 'bool_id'])
def test_invalid_changes_block_preview(context, kind):
    _, facilities, calculations, service, fid, old, other, new = context
    requests = {
        'empty': (), 'all_removed': ((old, None), (other, None)),
        'duplicate_old': ((old, new), (old, None)),
        'duplicate_new': ((old, new), (other, new)),
        'assigned_new': ((old, other),), 'unassigned_old': ((new, None),),
        'bool_id': ((True, None),),
    }[kind]
    with pytest.raises(ValueError):
        service.preview_changes(fid, requests)
    assert set(facilities.get(fid).equipment_ids) == {old, other}
    assert not calculations.list_history(fid)


def test_changed_second_item_blocks_save_and_apply(context):
    equipment, facilities, calculations, service, fid, old, other, new = context
    scenario = service.preview_changes(fid, ((old, new), (other, None)))
    equipment.save(replace(equipment.get(other), description='Changed after preview'))
    for operation in (service.save_preview, service.apply):
        with pytest.raises(ValueError, match='changed'):
            operation(scenario)
    assert set(facilities.get(fid).equipment_ids) == {old, other}
    assert not calculations.list_history(fid)


def test_combined_apply_rolls_back_all_changes(context, monkeypatch):
    _, facilities, calculations, service, fid, old, other, new = context
    scenario = service.preview_changes(fid, ((old, new), (other, None)))
    original = calculations.calculate_in_session
    calls = []
    def calculate(*args, **kwargs):
        calls.append(1)
        if len(calls) == 2:
            raise ValueError('Injected failure')
        return original(*args, **kwargs)
    monkeypatch.setattr(calculations, 'calculate_in_session', calculate)
    with pytest.raises(ValueError, match='Injected'):
        service.apply(scenario)
    assert set(facilities.get(fid).equipment_ids) == {old, other}
    assert not calculations.list_history(fid)


@pytest.mark.parametrize('tamper', ['duplicate', 'missing', 'wrong_target'])
def test_saved_change_list_is_validated_against_snapshots(context, tamper):
    equipment, _, _, service, fid, old, other, new = context
    scenario = service.preview_changes(fid, ((old, new), (other, None)))
    identifier = service.save_preview(scenario)
    with equipment.factory.begin() as session:
        row = session.get(ReplacementScenario, identifier)
        snapshot = dict(row.snapshot)
        changes = list(snapshot['changes'])
        if tamper == 'duplicate':
            changes.append(changes[0])
        elif tamper == 'missing':
            changes.pop()
        else:
            changes[0] = {**changes[0], 'replacement_id': other}
        row.snapshot = {**snapshot, 'changes': changes}
    with pytest.raises(ValueError, match='invalid'):
        service.get_history(identifier)


def test_legacy_single_replacement_snapshot_still_loads(context):
    equipment, _, _, service, fid, old, _, new = context
    scenario = service.preview(fid, old, new)
    identifier = service.save_preview(scenario)
    with equipment.factory() as session:
        assert session.get(ReplacementScenario, identifier).snapshot['version'] == 1
    assert service.get_history(identifier).scenario == scenario


@pytest.mark.parametrize('requests', [None, 42, 'bad', ((1,),), ((1, 2, 3),), (None,), ({'old': 1},)])
def test_malformed_requests_are_validation_errors(context, requests):
    with pytest.raises(ValueError, match='changes|change'):
        context[3].preview_changes(context[4], requests)


@pytest.mark.parametrize('version', [True, 1.0, 2.0])
def test_snapshot_version_must_be_an_integer(context, version):
    equipment, _, _, service, fid, old, _, new = context
    scenario = service.preview_changes(fid, ((old, None),)) if version == 2 else service.preview(fid, old, new)
    identifier = service.save_preview(scenario)
    with equipment.factory.begin() as session:
        row = session.get(ReplacementScenario, identifier)
        row.snapshot = {**row.snapshot, 'version': version}
        # Python equates True/1.0 with 1, so force the malformed JSON to be written.
        from sqlalchemy.orm.attributes import flag_modified
        flag_modified(row, 'snapshot')
    with pytest.raises(ValueError, match='invalid'):
        service.get_history(identifier)


def test_removing_multiple_items_preserves_unaffected_link(context):
    from sqlalchemy import select
    from facility_rating_app.database.models import FacilityEquipment
    equipment, facilities, calculations, service, fid, old, other, new = context
    facilities.save(replace(facilities.get(fid), equipment_ids=(old, other, new)))
    with equipment.factory() as session:
        link = session.scalar(select(FacilityEquipment).where(
            FacilityEquipment.facility_id == fid, FacilityEquipment.equipment_id == new))
        original_link = (link.id, link.added_at)
    scenario = service.preview_changes(fid, ((old, None), (other, None)))
    assert scenario.points[0].proposed.facility_rating == 200
    applied = service.apply(scenario)
    with equipment.factory() as session:
        link = session.scalar(select(FacilityEquipment).where(FacilityEquipment.facility_id == fid))
        assert (link.id, link.added_at) == original_link
    assert calculations.get(applied.id) == applied
    assert facilities.get(fid).equipment_ids == (new,)


def test_removal_preserves_remaining_zero_and_missing_values(context):
    _, _, _, service, fid, _, other, _ = context
    scenario = service.preview_changes(fid, ((other, None),))
    assert scenario.points[2].proposed.facility_rating == 0
    assert scenario.points[3].proposed.facility_rating is None
    assert scenario.points[3].difference is None
