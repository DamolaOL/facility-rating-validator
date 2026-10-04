"""Read the two-row utility export without conflating repeated condition headers."""
import re
import json
from decimal import Decimal
from facility_rating_app.config.constants import GUIDE_CONDITIONS, CONDITION_LABELS, DEFAULT_TEMPERATURES
from facility_rating_app.models.source_metadata import REPORT_FIELDS, source_text, parse_metadata

METADATA_HEADERS = ("Location", "Position", "Equip Category", "Equip Type", "Equip no", "Equip Id", "Voltage kV",
                    "Continuous Current Rating", "Manufacturer", "Model", "Install Date", "Notes 1", "Notes 2",
                    "Max Ratio", "Tap Ratio", "CT Rating Factor", 'Equipment name', 'Description',
                    'Conductor Type', 'Source Metadata', 'Matrix rating unit') + tuple(label for label, _ in REPORT_FIELDS)


def normalized(value):
    return re.sub(r"[^a-z0-9]", "", str(value or "").casefold())


def wide_rows(sheet, rating_unit=None):
    """Return normalized rows and original row numbers, or None for a normal template."""
    header_row = None
    for row in sheet.iter_rows(min_row=1, max_row=min(10, sheet.max_row)):
        labels = [normalized(c.value) for c in row]
        if ("position" in labels or "equipcategory" in labels) and "equiptype" in labels:
            header_row = row[0].row
            break
    if header_row is None:
        return None
    if header_row == 1:
        raise ValueError("Wide export requires a temperature header row above the equipment headers.")
    header = list(sheet.iter_rows(min_row=header_row, max_row=header_row))[0]
    metadata_labels = {normalized(label) for label in METADATA_HEADERS}
    columns = {}
    for cell in header:
        label = normalized(cell.value)
        if label not in metadata_labels and label != 'sourceworksheet' and not re.fullmatch(r'sourceheadingrow\d+', label):
            continue
        if label in columns:
            raise ValueError(f"{cell.coordinate}: duplicate metadata header {cell.value!r}.")
        columns[label] = cell.column
    title = " ".join(str(sheet.cell(r, 1).value or "") for r in range(1, header_row))
    units = set()
    if re.search(r"\bMVA\b", title, re.I):
        units.add("MVA")
    if re.search(r"\b(?:Amps|Amperes)\b|\(\s*A\s*\)|\b(?:ratings?\s+(?:in\s+)?|units?\s*[:=]\s*)A\b", title, re.I):
        units.add("A")
    if rating_unit not in (None, "A", "MVA"):
        raise ValueError("Rating unit must be A or MVA.")
    if len(units) > 1 or (units and rating_unit and rating_unit not in units):
        raise ValueError("Wide export must identify unambiguous rating units; selected unit conflicts with the title.")
    unit = next(iter(units)) if units else (rating_unit or "MVA")
    lookup = {normalized(label): key for key, label in CONDITION_LABELS.items() if key in GUIDE_CONDITIONS}
    rating_columns = {}
    for cell in header:
        temperature = sheet.cell(header_row - 1, cell.column).value
        # These obsolete blocks sometimes contain a parenthetical Fahrenheit
        # equivalent. Never treat that equivalent as a second Fahrenheit matrix.
        if re.match(r"^\s*-?\d+(?:\.\d+)?\s*°?\s*C\b", str(temperature or ''), re.I):
            continue
        match = re.fullmatch(r"\s*(-?\d+(?:\.\d+)?)\s*°?\s*F\s*(?:\([^()]+\))?\s*", str(temperature or ""), re.I)
        if not match:
            if normalized(cell.value) in lookup:
                raise ValueError(f"{cell.coordinate}: rating column requires a temperature header such as 130F.")
            continue
        if normalized(cell.value) in {"ste2hrday", "ste2hrnight"}:
            continue
        condition = lookup.get(normalized(cell.value))
        if condition is None:
            raise ValueError(f"{cell.coordinate}: unrecognized rating condition {cell.value!r}.")
        point = (Decimal(match[1]), condition)
        if point[0] not in DEFAULT_TEMPERATURES:
            raise ValueError(f'{cell.coordinate}: guide temperatures must be -55F to 130F in 5F increments.')
        if point in rating_columns:
            raise ValueError(f"{cell.coordinate}: duplicate temperature/condition header.")
        rating_columns[point] = cell.column
    if not rating_columns:
        raise ValueError("Wide export has no recognized temperature/condition columns.")
    temperatures = sorted({t for t, _ in rating_columns}, reverse=True)
    headers = ("Equipment Name", "Equipment Type", "Equipment Code", "Voltage Level", "Current Capacity",
               "Manufacturer", "Model", "Installation Date", "Description", "Equipment Key", "Rating Unit",
               "Max Ratio", "Tap Ratio", "Rating Factor", "Conductor Type", "Matrix Profile", "Equipment Category", "Location",
               "Position", "Cascade Equip Id", "Source Metadata", "Relay MVA", "Temperature") + tuple(
                   "Rating: " + c for c in GUIDE_CONDITIONS)
    rows, sources = [], []
    name_label = "Position" if "position" in columns else "Equip Category"
    for number in range(header_row + 1, sheet.max_row + 1):
        def value(label):
            index = columns.get(normalized(label))
            return sheet.cell(number, index) if index else None
        position = value(name_label)
        if position is None or position.value is None or not str(position.value).strip():
            identity_columns = [column for label, column in columns.items()
                                if label not in {normalized(name) for name in ("Location", "Notes 1", "Notes 2", "Position")}]
            if any(sheet.cell(number, column).value is not None and str(sheet.cell(number, column).value).strip()
                   for column in (*identity_columns, *rating_columns.values())):
                raise ValueError(f"Row {number}: {name_label} is required for an equipment row containing data.")
            continue
        def raw(label):
            cell = value(label)
            if cell is None:
                return None
            if cell.data_type in {"f", "e"}:
                raise ValueError(f"{cell.coordinate}: replace formula/error cells with supplied values.")
            return cell.value
        notes = " | ".join(str(raw(label)) for label in ("Location", "Notes 1", "Notes 2") if raw(label) is not None)
        kind = raw("Equip Type")
        conductor = raw("Model") if "conductor" in normalized(kind) or "bus" in normalized(kind) else None
        conductor = raw('Conductor Type') or conductor
        supplied_unit = raw('Matrix rating unit')
        row_unit = unit if supplied_unit is None or isinstance(supplied_unit, str) and not supplied_unit.strip() else str(supplied_unit).strip()
        if row_unit not in ('A', 'MVA'):
            raise ValueError(f'Row {number}: rating unit must be A or MVA.')
        if (units or rating_unit is not None) and row_unit != unit:
            raise ValueError(f'Row {number}: matrix rating unit conflicts with the report unit.')
        supplied_metadata = raw('Source Metadata')
        extra = [] if supplied_metadata is None or isinstance(supplied_metadata, str) and not supplied_metadata.strip() else list(parse_metadata(supplied_metadata))
        extra += [(label, source_text(raw(label))) for label, field in REPORT_FIELDS
                 if field is None and raw(label) is not None]
        extra += [(label, source_text(raw(label))) for label in ('Notes 1', 'Notes 2') if raw(label) is not None]
        extra += [(str(cell.value), source_text(raw(str(cell.value)))) for cell in header
                  if (normalized(cell.value) == 'sourceworksheet' or re.fullmatch(r'sourceheadingrow\d+', normalized(cell.value)))
                  and raw(str(cell.value)) is not None]
        # Preserve source provenance without assigning equipment to a live facility.
        extra = dict(extra)
        extra.setdefault('Source worksheet', sheet.title)
        for row in range(1, header_row):
            cell = sheet.cell(row, 1)
            if cell.value is not None:
                if cell.data_type in {'f', 'e'}:
                    raise ValueError(f'{cell.coordinate}: replace formula/error cells with supplied values.')
                extra.setdefault(f'Source heading row {row}', source_text(cell.value))
        cascade = raw('Cascade Equip Id')
        legacy_id = raw('Equip Id')
        if cascade is not None and legacy_id is not None and source_text(cascade) != source_text(legacy_id):
            raise ValueError(f'Row {number}: conflicting Cascade Equip Id and Equip Id.')
        cascade = cascade if cascade is not None else legacy_id
        metadata = (raw('Equipment name') or raw(name_label), kind, None if raw('Equip no') is None else source_text(raw('Equip no')), raw("Voltage kV"), raw("Continuous Current Rating"),
                    raw("Manufacturer"), raw("Model"), raw("Install Date"), raw('Description') if 'description' in columns else notes or None,
                    f"source-row-{number}", row_unit, raw("Max Ratio"), raw("Tap Ratio"), raw("CT Rating Factor"), conductor, "guide", raw("Equip Category"), raw("Location"),
                    raw('Position'), None if cascade is None else source_text(cascade), json.dumps(sorted(extra.items())), raw('MVA Trip Rating'))
        for temperature in temperatures:
            ratings = []
            for condition in GUIDE_CONDITIONS:
                column = rating_columns.get((temperature, condition))
                cell = sheet.cell(number, column) if column else None
                if cell is not None and cell.data_type in {"f", "e"}:
                    raise ValueError(f"{cell.coordinate}: replace formula/error cells with supplied values.")
                ratings.append(cell.value if cell else None)
            rows.append((*metadata, temperature, *ratings))
            sources.append(number)
    facility_cell = sheet.cell(header_row - 1, 1)
    facility_name = str(facility_cell.value).strip() if facility_cell.value is not None else None
    return headers, tuple(rows), tuple(sources), facility_name
