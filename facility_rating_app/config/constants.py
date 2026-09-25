from enum import StrEnum


class OperatingCondition(StrEnum):
    NORMAL = "NORMAL"
    LTE = "LTE"
    STE = "STE"
    LOAD_DUMP = "LOAD_DUMP"


DEFAULT_TEMPERATURES = tuple(range(130, -56, -5))
DEFAULT_CONDITIONS = tuple(condition.value for condition in OperatingCondition)
GUIDE_CONDITIONS = tuple(f"{condition}_{period}" for period in ("DAY", "NIGHT")
                         for condition in ("NORMAL", "LTE_4H", "STE_2H", "STE_30M", "LD_15M"))
CONDITION_LABELS = dict(zip(GUIDE_CONDITIONS, (
    "Norm Day", "LTE (4Hr) Day", "STE (2Hr) Day", "STE (30Min) Day", "LD (15Min) Day",
    "Norm Night", "LTE (4Hr) Night", "STE (2Hr) Night", "STE (30Min) Night", "LD (15Min) Night")))
CONDITION_LABELS.update(NORMAL="Normal", LTE="LTE", STE="STE", LOAD_DUMP="Load Dump")
DISCLAIMER = "Prototype engineering analysis tool. Results must be independently verified before operational use."
DEMO_NOTICE = "DEMO / NON-ENGINEERING DATA"
