"""Source-report fields retained as immutable text, independent of Excel and Qt."""
import json
from datetime import date

REPORT_FIELDS = (
    ('Location', 'location'), ('Equip Category', 'category'), ('Position', 'position'),
    ('Equip Type', 'equipment_type'), ('Manufacturer', 'manufacturer'), ('Model', 'model'),
    ('Equip no', 'code'), ('Cascade Equip Id', 'cascade_id'),
    ('Nameplate Verified', None), ('Equip Field and CFR Verified', None),
    ('Install Date', 'installation_date'), ('Last Record Update', None), ('Cascade Notes', None),
    ('Rating Standard', None), ('Voltage kV', 'voltage'), ('Sequence', None),
    ('Continuous Current Rating', 'capacity'), ('Breaker Type', None), ('GIS Y/N ?', None),
    ('MVA Trip Rating', 'relay_mva'), ('Max Ratio', 'max_ratio'), ('Tap Ratio', 'tap_ratio'),
    ('CT Rating Factor', 'rating_factor'), ('ACCC', None), ('Interrupting Rating KA', None),
    ('Load Relay Device', None), ('Load Insulation Class', None), ('Powerbase RLID', None),
    ('Max MVA Rating @ 55C', None), ('Cooling Class', None), ('T Diagram #', None),
    ('Amps', None), ('Ohms', None), ('PJM 3 Percent Rating', None),
    ('Normal Day Temperature', None), ('LTE Day Temperature', None), ('STE Day Temperature', None),
    ('Normal Night Temperature', None), ('LTE Night Temperature', None),
    ('STE Night Temperature', None), ('LOAD Notes', None),
)


def source_text(value):
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def metadata_pairs(value):
    """Validate JSON-compatible pairs, returning an immutable canonical form."""
    if not isinstance(value, (list, tuple)):
        raise ValueError('Source metadata must be a list of text pairs.')
    result = []
    seen = set()
    for pair in value:
        if (not isinstance(pair, (list, tuple)) or len(pair) != 2
                or any(not isinstance(v, str) for v in pair) or not pair[0].strip()
                or pair[0] in seen):
            raise ValueError('Source metadata requires unique nonempty keys and text values.')
        seen.add(pair[0])
        result.append(tuple(pair))
    return tuple(sorted(result))


def parse_metadata(value):
    try:
        return metadata_pairs(json.loads(value))
    except (TypeError, json.JSONDecodeError) as exc:
        raise ValueError('Source metadata must be valid JSON text pairs.') from exc


def report_values(item):
    source = dict(item.source_metadata)
    return tuple((item.position or item.name) if field == 'position' else
                 getattr(item, field) if field else source.get(label)
                 for label, field in REPORT_FIELDS)
