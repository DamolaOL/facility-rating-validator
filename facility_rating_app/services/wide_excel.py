"""Read the two-row utility export without conflating repeated condition headers."""
import re
from decimal import Decimal
from facility_rating_app.config.constants import GUIDE_CONDITIONS, CONDITION_LABELS

METADATA_HEADERS = ("Location", "Position", "Equip Category", "Equip Type", "Equip no", "Equip Id", "Voltage kV",
                    "Continuous Current Rating", "Manufacturer", "Model", "Install Date", "Notes 1", "Notes 2",
                    "Max Ratio", "Tap Ratio", "CT Rating Factor")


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
        if label not in metadata_labels:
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
    if not units and rating_unit is None:
        raise ValueError("Wide export must identify unambiguous rating units (MVA or A). Select the report's rating unit and load preview again.")
    unit = next(iter(units)) if units else rating_unit
    lookup = {normalized(label): key for key, label in CONDITION_LABELS.items() if key in GUIDE_CONDITIONS}
    rating_columns = {}
    for cell in header:
        temperature = sheet.cell(header_row - 1, cell.column).value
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
        if point in rating_columns:
            raise ValueError(f"{cell.coordinate}: duplicate temperature/condition header.")
        rating_columns[point] = cell.column
    if not rating_columns:
        raise ValueError("Wide export has no recognized temperature/condition columns.")
    temperatures = sorted({t for t, _ in rating_columns}, reverse=True)
    headers = ("Equipment Name", "Equipment Type", "Equipment Code", "Voltage Level", "Current Capacity",
               "Manufacturer", "Model", "Installation Date", "Description", "Equipment Key", "Rating Unit",
               "Max Ratio", "Tap Ratio", "Rating Factor", "Conductor Type", "Matrix Profile", "Equipment Category", "Location", "Temperature") + tuple(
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
        metadata = (raw(name_label), kind, raw("Equip no"), raw("Voltage kV"), raw("Continuous Current Rating"),
                    raw("Manufacturer"), raw("Model"), raw("Install Date"), notes or None,
                    f"source-row-{number}", unit, raw("Max Ratio"), raw("Tap Ratio"), raw("CT Rating Factor"), conductor, "guide", raw("Equip Category"), raw("Location"))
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
    return headers, tuple(rows), tuple(sources)
