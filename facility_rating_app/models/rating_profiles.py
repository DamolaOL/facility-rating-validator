"""Pure domain rules for equipment specifications, units and supplied relay formulas."""
from dataclasses import replace
from decimal import Decimal, DecimalException, Context, localcontext, ROUND_HALF_UP
import re

from facility_rating_app.config.constants import DEFAULT_TEMPERATURES, GUIDE_CONDITIONS
from facility_rating_app.models.catalog import EquipmentData
from facility_rating_app.models.rating import EquipmentMatrix, EquipmentReference, RatingValue, finite_decimal, required_text

PROFILE_FIELDS = ("rating_unit", "max_ratio", "tap_ratio", "rating_factor", "conductor_type", "relay_mva", "matrix_profile", "category", "location", "position", "cascade_id", "source_metadata")


def equipment_kind(value: str) -> str:
    key = re.sub(r"[^a-z0-9]", "", str(value or "").lower())
    return {"circuitbreaker": "breaker", "sf6breaker": "breaker", "oilbreaker": "breaker",
            "breakerbushingct": "ct", "bushingct": "ct",
            "currenttransformer": "ct", "substationconductorovhd": "conductor",
            "substationtubularbus": "conductor", "bus": "conductor", "tubularbus": "conductor",
            "rectangularbus": "conductor", "conductorovhd": "conductor"}.get(key, key)


def ratio(value: str | None) -> str | None:
    if value is None or not str(value).strip():
        return None
    match = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*:\s*(\d+(?:\.\d+)?)\s*'?", str(value))
    if not match or any(Decimal(part) <= 0 for part in match.groups()):
        raise ValueError("CT ratios must be positive primary:secondary values, such as 2000:5.")
    # Decimal.normalize() rounds under the caller's context. Formatting is exact.
    parts = [format(Decimal(part), "f") for part in match.groups()]
    return ":".join(part.rstrip("0").rstrip(".") if "." in part else part for part in parts)


def validate_profile(item: EquipmentData, require_specs: bool = False) -> None:
    from facility_rating_app.models.source_metadata import metadata_pairs
    metadata_pairs(item.source_metadata)
    for field in ('position', 'cascade_id'):
        if getattr(item, field) is not None:
            required_text(getattr(item, field), field)
    if item.rating_unit not in ("A", "MVA"):
        raise ValueError("Rating unit must be A or MVA.")
    if item.matrix_profile not in ("legacy", "guide"):
        raise ValueError("Matrix profile must be legacy or guide.")
    if item.location is not None:
        required_text(item.location, "Equipment location")
    if item.category is not None:
        required_text(item.category, "Equipment category")
    kind = equipment_kind(item.equipment_type)
    for field in ("voltage", "capacity", "rating_factor", "relay_mva"):
        value = getattr(item, field)
        if value is not None:
            number = finite_decimal(value, field, nonnegative=True)
            if field == "rating_factor" and number == 0:
                raise ValueError("CT rating factor must be positive.")
    ratio(item.max_ratio)
    ratio(item.tap_ratio)
    if item.conductor_type is not None:
        required_text(item.conductor_type, "Conductor type")
    if require_specs:
        required_text(item.equipment_type, "Equipment type")
        required = {"breaker": ("voltage", "capacity"), "linetrap": ("voltage", "capacity"),
                    "ct": ("voltage", "max_ratio", "tap_ratio", "rating_factor"),
                    "conductor": ("voltage", "conductor_type"),
                    "relaythermal": ("voltage", "capacity"), "relaytrip": ("voltage", "relay_mva")}.get(kind, ("voltage",))
        missing = [field.replace("_", " ") for field in required
                   if getattr(item, field) is None or isinstance(getattr(item, field), str) and not getattr(item, field).strip()]
        if missing:
            raise ValueError("Required specifications: " + ", ".join(missing))
        if item.voltage is not None and finite_decimal(item.voltage, "Voltage") <= 0:
            raise ValueError("Voltage must be positive.")


def normalize_profile(item: EquipmentData) -> EquipmentData:
    """Normalize at the service boundary, before matching or JSON serialization."""
    validate_profile(item)
    fields = {key: None if getattr(item, key) is None else finite_decimal(getattr(item, key), key, nonnegative=True)
              for key in ("voltage", "capacity", "rating_factor", "relay_mva")}
    from facility_rating_app.models.source_metadata import metadata_pairs
    return replace(item, **fields, max_ratio=ratio(item.max_ratio), tap_ratio=ratio(item.tap_ratio),
                   source_metadata=metadata_pairs(item.source_metadata))


def _conversion_factor(voltage: object) -> Decimal:
    voltage = finite_decimal(voltage, "Conversion voltage")
    if voltage <= 0:
        raise ValueError("A positive voltage in kV is required to convert amps to MVA.")
    try:
        with localcontext(Context(prec=40)):
            return voltage * Decimal(3).sqrt() / 1000
    except DecimalException as exc:
        raise ValueError("Current or voltage exceeds the supported conversion range.") from exc


def amps_to_mva(value: object, voltage: object, *, round_to_whole: bool = True) -> Decimal:
    try:
        with localcontext(Context(prec=40)):
            mva = finite_decimal(value, "Current", nonnegative=True) * _conversion_factor(voltage)
            return mva.quantize(Decimal("1"), rounding=ROUND_HALF_UP) if round_to_whole else mva
    except DecimalException as exc:
        raise ValueError("Current or voltage exceeds the supported conversion range.") from exc


def relay_ratings(item: EquipmentData) -> EquipmentData:
    validate_profile(item, require_specs=True)
    kind = equipment_kind(item.equipment_type)
    if kind not in {"relaythermal", "relaytrip"}:
        raise ValueError("Automatic generation is supported only for RelayThermal and RelayTrip.")
    try:
        with localcontext(Context(prec=40)):
            value = (amps_to_mva(item.capacity, item.voltage) if kind == "relaythermal" else
                     finite_decimal(item.relay_mva, "Relay MVA", nonnegative=True).quantize(Decimal("0.000001")))
    except DecimalException as exc:
        raise ValueError("Relay rating exceeds the supported conversion range.") from exc
    return replace(item, rating_unit="MVA", matrix_profile="guide", ratings=tuple(
        RatingValue(Decimal(t), c, value) for t in DEFAULT_TEMPERATURES for c in GUIDE_CONDITIONS))


def convert_matrix(rows: tuple[RatingValue, ...], source: str, target: str, voltage: object) -> tuple[RatingValue, ...]:
    if source not in ("A", "MVA") or target not in ("A", "MVA"):
        raise ValueError("Unsupported rating units conversion.")
    if source == target or not rows:
        return rows
    factor = _conversion_factor(voltage)
    try:
        with localcontext(Context(prec=40)):
            result = []
            for row in rows:
                value = row.rating_value
                if value is not None:
                    value = finite_decimal(value, "Rating", nonnegative=True)
                    value = (value * factor if target == "MVA" else value / factor).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
                result.append(replace(row, rating_value=value))
            return tuple(result)
    except DecimalException as exc:
        raise ValueError("Rating exceeds the supported conversion range.") from exc


def matrices(items: tuple[EquipmentData, ...], unit: str) -> tuple[EquipmentMatrix, ...]:
    result = []
    for item in items:
        validate_profile(item)
        rows = item.ratings
        if item.rating_unit != unit:
            if unit != "MVA" or item.rating_unit != "A":
                raise ValueError("Unsupported rating units conversion.")
            if item.voltage is None:
                raise ValueError(f"{item.name}: voltage is required to compare A ratings in MVA.")
            rows = tuple(replace(r, rating_value=None if r.rating_value is None else
                                 amps_to_mva(r.rating_value, item.voltage)) for r in rows)
        result.append(EquipmentMatrix(EquipmentReference(item.id, item.name, item.code, item.category), rows, unit))
    return tuple(result)
