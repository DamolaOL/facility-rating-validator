"""Equipment identity for repeat imports, independent of storage and presentation."""
from dataclasses import replace
from facility_rating_app.models.catalog import EquipmentData


def normalized(value):
    return ' '.join((value or '').split()).casefold()


def import_key(item: EquipmentData):
    parts = (item.location, item.category, item.equipment_type)
    return tuple(normalized(value) for value in parts) if all(parts) else None


def matches_import(source, existing):
    key = import_key(source)
    if key is None:
        return False
    if import_key(existing) is not None:
        return import_key(existing) == key
    # Earlier utility imports stored Location in the first description segment
    # and used Equip Category as the name. Treat these as potential matches;
    # ambiguity and changed data still block the import.
    return (existing.location is None and existing.description is not None
            and normalized(existing.description.split(' | ')[0]) == key[0]
            and normalized(existing.category or existing.name) == key[1]
            and normalized(existing.equipment_type) == key[2])


def same_import(source, existing):
    def canonical(item):
        return replace(item, id=None, location=source.location, category=source.category,
                       equipment_type=source.equipment_type,
                       ratings=tuple(sorted(item.ratings, key=lambda r: (r.temperature_f, r.condition))))
    return canonical(source) == canonical(existing)


def classify_import(items, existing):
    new, skipped, errors = [], [], []
    seen = {}
    codes = {item.code for item in existing if item.code}
    for item in items:
        key = import_key(item)
        if key and key in seen:
            errors.append(f'{item.name}: duplicate Location + Equip Category + Equip Type in this workbook.')
            continue
        if key:
            seen[key] = item
        matches = [record for record in existing if matches_import(item, record)]
        if len(matches) > 1:
            errors.append(f'{item.name}: multiple existing records match Location + Equip Category + Equip Type. Resolve duplicates before importing.')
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
