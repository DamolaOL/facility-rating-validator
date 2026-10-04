"""Equipment identity for repeat imports, independent of storage and presentation."""
from dataclasses import replace
import re
from facility_rating_app.models.catalog import EquipmentData


def normalized(value):
    return ' '.join((value or '').split()).casefold()


def matches_import(source, existing):
    # An ID match remains a match even when descriptive fields have changed;
    # the subsequent comparison blocks overwriting changed data.
    if source.cascade_id and existing.cascade_id and normalized(source.cascade_id) == normalized(existing.cascade_id):
        return True
    if source.code and existing.code and normalized(source.code) == normalized(existing.code):
        return True
    if ((source.cascade_id and existing.cascade_id) or (source.code and existing.code)):
        return False
    key = tuple(normalized(v) for v in (source.location, source.category, source.equipment_type))
    if not all(key):
        return False
    if existing.location and existing.category:
        other = tuple(normalized(v) for v in (existing.location, existing.category, existing.equipment_type))
        return other == key and (not source.position or not existing.position or
                                (normalized(source.position) == normalized(existing.position) and
                                 (not source.model or not existing.model or
                                  normalized(source.model) == normalized(existing.model))))
    # Earlier utility imports stored Location in the first description segment
    # and used Equip Category as the name. Treat these as potential matches;
    # ambiguity and changed data still block the import.
    return (existing.location is None and existing.description is not None
            and normalized(existing.description.split(' | ')[0]) == key[0]
            and normalized(existing.category or existing.name) == key[1]
            and normalized(existing.equipment_type) == key[2])


def same_import(source, existing):
    def canonical(item):
        # Export timestamps, sheet names and sequence are provenance, not equipment changes.
        metadata = tuple(sorted((k, v) for k, v in item.source_metadata
                                if k not in {'Source worksheet', 'Sequence'}
                                and not re.fullmatch(r'Source heading row [1-9]\d*', k)))
        legacy = (not item.location and not item.cascade_id and not item.code and item.description
                  and normalized(item.description.split(' | ')[0]) == normalized(source.location))
        return replace(item, id=None, location=normalized(source.location if legacy else item.location) or None,
                       category=normalized(source.category if legacy else item.category) or None,
                       equipment_type=normalized(item.equipment_type),
                       position=normalized(item.position) or None,
                       cascade_id=normalized(item.cascade_id) or None,
                       source_metadata=metadata,
                       ratings=tuple(sorted(item.ratings, key=lambda r: (r.temperature_f, r.condition))))
    return canonical(source) == canonical(existing)


def classify_import(items, existing):
    new, skipped, errors = [], [], []
    seen = []
    codes = {item.code for item in existing if item.code}
    for item in items:
        if any(matches_import(item, previous) or matches_import(previous, item) for previous in seen):
            errors.append(f'{item.name}: duplicate Location/equipment identity in this workbook. Check Cascade ID, equipment number, position and model.')
            continue
        seen.append(item)
        matches = [record for record in existing if matches_import(item, record)]
        if len(matches) > 1:
            errors.append(f'{item.name}: multiple existing records match the equipment identity. Resolve ambiguous IDs or positions before importing.')
        elif matches:
            match = matches[0]
            if same_import(item, match):
                skipped.append(match)
            else:
                errors.append(f'{item.name}: matches existing equipment #{match.id}, but its data differs. Review/edit that record before reimporting; no data was overwritten.')
        elif item.code and item.code in codes:
            errors.append(f'{item.name}: Equipment code {item.code} already exists or is duplicated.')
        else:
            new.append(item)
            if item.code:
                codes.add(item.code)
    return tuple(new), tuple(skipped), tuple(errors)
