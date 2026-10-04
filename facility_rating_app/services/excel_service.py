"""Value-only Excel exchange. Validation is read-only; insertion is one transaction."""
from dataclasses import dataclass
import json
from facility_rating_app.models.source_metadata import parse_metadata, source_text
from facility_rating_app.models.import_identity import classify_import, normalized
from datetime import date, datetime
from io import BytesIO
from pathlib import Path

import pandas as pd
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill

from facility_rating_app.database.types import storage_decimal
from facility_rating_app.models.catalog import EquipmentData, FacilityData
from facility_rating_app.services.facility_service import FacilityService, ReviewedFacility, facility_data
from facility_rating_app.services.common import transaction
from facility_rating_app.database.repositories.facility_repository import FacilityRepository
from dataclasses import replace
from facility_rating_app.models.rating import RatingValue, finite_decimal, required_text
from facility_rating_app.services.equipment_service import EquipmentService
from facility_rating_app.services.export_utils import atomic_output, excel_value
from facility_rating_app.models.rating_profiles import validate_profile, ratio
from facility_rating_app.services.wide_excel import wide_rows

FIELDS = {
    "name": "Equipment Name", "code": "Equipment Code", "equipment_type": "Equipment Type",
    "voltage": "Voltage Level", "capacity": "Current Capacity", "temperature": "Temperature",
    "NORMAL": "Normal", "LTE": "LTE", "STE": "STE", "LOAD_DUMP": "Load Dump",
    "manufacturer": "Manufacturer", "model": "Model", "description": "Description",
    "installation_date": "Installation Date", "key": "Equipment Key",
    "rating_unit": "Rating Unit", "max_ratio": "Max Ratio", "tap_ratio": "Tap Ratio",
    "rating_factor": "Rating Factor", "conductor_type": "Conductor Type", "relay_mva": "Relay MVA",
    "matrix_profile": "Matrix Profile", "category": "Equipment Category", "location": "Location",
    "position": "Position", "cascade_id": "Cascade Equip Id", "source_metadata": "Source Metadata",
}
CONDITIONS = ("NORMAL", "LTE", "STE", "LOAD_DUMP")


@dataclass(frozen=True)
class SheetData:
    headers: tuple[str, ...]
    rows: tuple[tuple[object, ...], ...]
    first_row: int
    source_rows: tuple[int, ...] = ()
    facility_name: str | None = None


@dataclass(frozen=True)
class InvalidCell:
    message: str


@dataclass(frozen=True)
class ImportPlan:
    equipment: tuple[EquipmentData, ...]
    errors: tuple[str, ...]
    warnings: tuple[str, ...]
    skipped: tuple[EquipmentData, ...] = ()
    source: tuple[EquipmentData, ...] = ()
    facility_name: str | None = None


@dataclass(frozen=True)
class FacilityImportResult:
    created_ids: tuple[int, ...]
    equipment_ids: tuple[int, ...]
    facility_id: int


def blank(value: object) -> bool:
    return value is None or isinstance(value, str) and not value.strip()


def read_workbook(path: str) -> tuple[bytes, tuple[str, ...]]:
    if Path(path).suffix.lower() not in {".xlsx", ".xlsm"}:
        raise ValueError("Select an .xlsx or .xlsm workbook; save legacy .xls files as .xlsx first.")
    content = Path(path).read_bytes()
    try:
        book = load_workbook(BytesIO(content), read_only=True)
        names = tuple(book.sheetnames)
        book.close()
        return content, names
    except Exception as exc:
        raise ValueError("Cannot read this Excel workbook.") from exc


def read_sheet(content: bytes, name: str, header_row: int = 1, rating_unit: str | None = None) -> SheetData:
    if header_row < 1:
        raise ValueError("Header row must be positive.")
    book = load_workbook(BytesIO(content), read_only=False, data_only=False)
    try:
        if name not in book.sheetnames:
            raise ValueError("The selected worksheet no longer exists.")
        sheet = book[name]
        # Some spreadsheet producers cache incorrect used ranges. Read actual cells
        # so an understated dimension cannot silently drop equipment or ratings.
        # The guide has two header rows. Normalize it before the existing mapping/validation steps.
        wide = wide_rows(sheet, rating_unit)
        if wide is not None:
            headers, values, sources, facility_name = wide
            return SheetData(headers, values, sources[0] if sources else 5, sources, facility_name)
        rows = list(sheet.iter_rows(min_row=header_row))
        if not rows:
            raise ValueError("The selected sheet is empty.")
        width = max(len(row) for row in rows)
        headers = tuple("" if cell.value is None else str(cell.value) for cell in rows[0])
        headers += ("",) * (width - len(headers))
        values = [[InvalidCell("Formula/error cells must be replaced with supplied values.")
                   if cell.data_type in {"f", "e"} else cell.value for cell in row] + [None] * (width - len(row)) for row in rows[1:]]
        # Object dtype preserves textual identifiers (including 'NA' and leading zeroes).
        frame = pd.DataFrame(values, columns=range(len(headers)), dtype=object)
        return SheetData(headers, tuple(frame.itertuples(index=False, name=None)), header_row + 1)
    finally:
        book.close()


def auto_mapping(sheet: SheetData) -> dict[str, int]:
    normalize = lambda s: "".join(c for c in s.casefold() if c.isalnum())
    aliases = {normalize(label): key for key, label in FIELDS.items()}
    aliases.update({normalize(key): key for key in FIELDS})
    aliases.update({"temperaturef": "temperature", "voltagekv": "voltage", "capacitya": "capacity"})
    result = {}
    for index, header in enumerate(sheet.headers):
        key = "rating:" + header[7:].strip() if header.startswith("Rating:") else aliases.get(normalize(header))
        if key and key not in result:
            result[key] = index
    return result


class ExcelService:
    def __init__(self, equipment: EquipmentService) -> None:
        self.equipment = equipment

    def validate(self, sheet: SheetData, mapping: dict[str, int]) -> ImportPlan:
        errors: list[str] = []
        warnings: list[str] = []
        if any(key not in FIELDS and (not key.startswith("rating:") or not key[7:].strip()) for key in mapping):
            return ImportPlan((), ("Unknown mapped field or empty rating condition.",), ())
        if not {"name", "equipment_type"}.issubset(mapping):
            return ImportPlan((), ("Map Equipment Name and Equipment Type.",), ())
        if (len(set(mapping.values())) != len(mapping) or
                any(isinstance(i, bool) or not isinstance(i, int) or i < 0 or i >= len(sheet.headers) for i in mapping.values())):
            return ImportPlan((), ("Each mapped field needs a different valid column.",), ())
        groups: dict[object, dict] = {}
        rating_fields = [key for key in mapping if key in CONDITIONS or key.startswith("rating:")]
        conditions = [key[7:] if key.startswith("rating:") else key for key in rating_fields]
        try:
            for condition in conditions:
                required_text(condition, "Rating condition")
        except ValueError as exc:
            return ImportPlan((), (str(exc),), ())
        if len(set(conditions)) != len(conditions):
            return ImportPlan((), ("A rating condition is mapped more than once.",), ())
        if not rating_fields:
            warnings.append("No rating columns mapped. Equipment will be imported without rating values.")
        for offset, row in enumerate(sheet.rows):
            row_number = sheet.source_rows[offset] if sheet.source_rows else sheet.first_row + offset
            values = {key: row[index] for key, index in mapping.items()}
            if all(blank(value) for value in values.values()):
                continue
            try:
                for key, value in values.items():
                    if isinstance(value, InvalidCell):
                        raise ValueError(f"{FIELDS.get(key, key)}: {value.message}")
                metadata = {}
                for key in ("name", "code", "equipment_type", "manufacturer", "model", "description", "key", "category", "location", "position", "cascade_id"):
                    value = values.get(key)
                    metadata[key] = None if blank(value) else source_text(value)
                metadata['source_metadata'] = () if blank(values.get('source_metadata')) else parse_metadata(values['source_metadata'])
                for key in ("voltage", "capacity"):
                    value = values.get(key)
                    metadata[key] = None if blank(value) else storage_decimal(finite_decimal(value, key, nonnegative=True), 14, 4)
                for key in ("rating_unit", "matrix_profile"):
                    value = values.get(key)
                    metadata[key] = None if blank(value) else str(value).strip()
                for key in ("max_ratio", "tap_ratio"):
                    metadata[key] = ratio(values.get(key))
                metadata["conductor_type"] = None if blank(values.get("conductor_type")) else str(values["conductor_type"]).strip()
                for key in ("rating_factor", "relay_mva"):
                    value = values.get(key)
                    metadata[key] = None if blank(value) else finite_decimal(value, key, nonnegative=True)
                value = values.get("installation_date")
                metadata["installation_date"] = (None if blank(value) else value.date() if isinstance(value, datetime)
                    else value if isinstance(value, date) else date.fromisoformat(str(value).strip()))
                identity = tuple(normalized(metadata[k]) for k in ("location", "category", "equipment_type"))
                if metadata['position']:
                    identity += (normalized(metadata['position']), normalized(metadata['model']))
                group_key = ("key", metadata["key"]) if metadata["key"] else (("code", metadata["code"]) if metadata["code"] else
                    (("cascade", metadata['cascade_id']) if metadata['cascade_id'] else
                     (("identity", *identity) if all(identity[:3]) else ("name", metadata["name"], metadata["equipment_type"]))))
                group = groups.setdefault(group_key, {"metadata": metadata.copy(), "ratings": [], "temps": set(), "row": row_number})
                for key, value in metadata.items():
                    previous = group["metadata"][key]
                    if previous is not None and value is not None and previous != value:
                        raise ValueError(f"Conflicting {FIELDS.get(key, key)} for the same equipment.")
                    if previous is None:
                        group["metadata"][key] = value
                temp = values.get("temperature")
                if blank(temp):
                    if any(not blank(values[key]) for key in rating_fields):
                        raise ValueError("Ratings require a temperature.")
                    continue
                temp = storage_decimal(finite_decimal(temp, "Temperature"), 10, 4)
                if temp in group["temps"]:
                    raise ValueError("Duplicate temperature for the same equipment.")
                group["temps"].add(temp)
                for key in rating_fields:
                    value = values[key]
                    if blank(value):
                        warnings.append(f"Row {row_number}, {temp}°F: {FIELDS.get(key, key)} is missing; it will remain missing.")
                    else:
                        rating = storage_decimal(finite_decimal(value, key, nonnegative=True), 18, 6)
                        group["ratings"].append(RatingValue(temp, key[7:] if key.startswith("rating:") else key, rating))
            except (ValueError, TypeError) as exc:
                errors.append(f"Row {row_number}: {exc}")
        items = []

        for group in groups.values():
            metadata = group["metadata"].copy()
            metadata.pop("key")
            # Apply defaults after merging repeated rows, not before inheriting
            # a group's explicitly supplied unit/profile.
            metadata["rating_unit"] = metadata["rating_unit"] or "MVA"
            metadata["matrix_profile"] = metadata["matrix_profile"] or "legacy"
            if not metadata["name"] or not metadata["equipment_type"]:
                errors.append(f"Row {group['row']}: Equipment Name and Equipment Type are required.")
            item = EquipmentData(**metadata, ratings=tuple(group["ratings"]))
            try:
                validate_profile(item)
            except ValueError as exc:
                errors.append(f"Row {group['row']}: {exc}")
            items.append(item)
        if not items:
            errors.append("No equipment rows were found.")
        new, skipped, conflicts = classify_import(items, self.equipment.list_equipment())
        errors.extend(conflicts)
        return ImportPlan(new, tuple(errors), tuple(warnings), skipped, tuple(items), sheet.facility_name)

    def insert_facility(self, plan: ImportPlan, name: str, substation: str = '', *,
                       target: ReviewedFacility | None = None, separate: bool = False) -> FacilityImportResult:
        """Commit equipment and reviewed facility assignments in one transaction."""
        if plan.errors or not (plan.equipment or plan.skipped):
            raise ValueError('Resolve validation errors before importing.')
        if not isinstance(separate, bool) or target is not None and not isinstance(target, ReviewedFacility):
            raise ValueError('Choose a valid reviewed facility or a new-facility action.')
        if target is not None and separate:
            raise ValueError('Choose either an existing facility or a separate new facility, not both.')
        if not isinstance(substation, str):
            raise ValueError('Substation must be text or blank.')
        name = required_text(name, 'Facility name')
        source = plan.source or plan.equipment
        with transaction(self.equipment.factory) as session:
            created, assigned = self.equipment.import_in_session(session, source)
            repository = FacilityRepository(session)
            if target is not None:
                record = repository.get(target.facility.id)
                current = facility_data(record)
                reviewed = target.facility
                if (record.created_at != target.created_at or record.updated_at != target.updated_at or
                        replace(current, equipment_ids=tuple(sorted(current.equipment_ids))) != replace(reviewed, equipment_ids=tuple(sorted(reviewed.equipment_ids)))):
                    raise ValueError('Facility changed during review. Reload the import review and confirm again.')
                if name != current.name:
                    raise ValueError('The facility name must match the selected existing facility.')
                data = replace(current, equipment_ids=assigned)
            else:
                if not separate and any(normalized(f.facility_name) == normalized(name) for f in repository.list_facilities()):
                    raise ValueError('A facility with this name already exists. Choose it to replace assignments or explicitly create a separate facility.')
                voltages = {item.voltage for item in source}
                voltage = next(iter(voltages)) if len(voltages) == 1 else None
                data = FacilityData(name, substation, voltage=voltage, equipment_ids=assigned)
            identifier = FacilityService.save_in_session(session, data)
            return FacilityImportResult(created, assigned, identifier)

    def insert(self, plan: ImportPlan) -> tuple[int, ...]:
        return self.insert_with_assignments(plan)[0]

    def insert_with_assignments(self, plan: ImportPlan) -> tuple[tuple[int, ...], tuple[int, ...]]:
        if plan.errors or not (plan.equipment or plan.skipped):
            raise ValueError("Resolve validation errors before importing.")
        with transaction(self.equipment.factory) as session:
            return self.equipment.import_in_session(session, plan.source or plan.equipment)

    def export(self, path: str, records: list[EquipmentData] | None = None) -> None:
        """None produces the blank application template; [] exports an empty catalog."""
        records = records or []
        custom = sorted({r.condition for item in records for r in item.ratings} - set(CONDITIONS))
        columns = list(FIELDS.values()) + [f"Rating: {condition}" for condition in custom]
        rows = []
        for index, item in enumerate(records):
            temperatures = sorted({r.temperature_f for r in item.ratings}, reverse=True) or [None]
            ratings = {(r.temperature_f, r.condition): r.rating_value for r in item.ratings}
            for temp in temperatures:
                row = {label: getattr(item, key, None) for key, label in FIELDS.items()}
                row['Source Metadata'] = json.dumps(item.source_metadata)
                row["Equipment Key"] = f"equipment-{index + 1}"
                row["Temperature"] = temp
                for condition in (*CONDITIONS, *custom):
                    row[FIELDS[condition] if condition in CONDITIONS else f"Rating: {condition}"] = ratings.get((temp, condition))
                rows.append(row)
        frame = pd.DataFrame(rows, columns=columns, dtype=object)
        book = Workbook()
        sheet = book.active
        sheet.title = "Equipment"
        sheet.append(columns)
        for row_number, values in enumerate(frame.itertuples(index=False, name=None), 2):
            for index, value in enumerate(values, 1):
                cell = sheet.cell(row_number, index)
                value = excel_value(value)
                # Excel cannot round-trip dates before its 1900 date system.
                if isinstance(value, date) and value < date(1900, 1, 1):
                    value = value.isoformat()
                if isinstance(value, str) and len(value) > 32767:
                    raise ValueError("A text field exceeds Excel's 32,767-character cell limit.")
                cell.value = value
                if isinstance(value, str):
                    cell.data_type = "s"  # Metadata is literal text, never executable Excel formulas.
                elif isinstance(value, (float, int)):
                    cell.number_format = "0.######"
                elif isinstance(value, date):
                    cell.number_format = "yyyy-mm-dd"
        for cell in sheet[1]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="17365D")
            sheet.column_dimensions[cell.column_letter].width = 23
        sheet.freeze_panes = "A2"
        sheet.auto_filter.ref = sheet.dimensions
        notes = book.create_sheet("Instructions")
        for text in ["Equipment import template — supplied ratings only", "Name and Type are required. Codes are optional and unique.",
                     "One row per equipment and temperature (°F); Rating Unit is A or MVA, defaulting to MVA when blank. Capacity remains A; voltage is kV.",
                     "Matrix Profile is legacy (four conditions) or guide (eight day/night conditions).",
                     "Repeat metadata. Grouping: Equipment Key, code, Cascade ID, location/category/type/position/model, then name + type.",
                     "Enter codes as text to preserve leading zeroes. Optional metadata may be left blank.",
                     "Blank ratings remain missing; zero is a valid rating. No formulas are calculated.",
                     "Dates: YYYY-MM-DD. Save formulas as values before importing.",
                     "Imports match Cascade ID or code, then location/category/type/position/model. Identical records are skipped; changed or ambiguous matches block import.",
                     "Standard conditions: Normal, LTE, STE, Load Dump. Extra conditions use Rating: CONDITION headers.",
                     "Values exceeding Excel's 15-digit precision are exported as exact decimal text."]:
            notes.append([text])
        notes.column_dimensions["A"].width = 115
        target = Path(path)
        if target.suffix.lower() != ".xlsx":
            raise ValueError("Export filename must end with .xlsx.")
        try:
            with atomic_output(target) as temporary:
                book.save(temporary)
        finally:
            book.close()
