"""Shared lossless numeric conversion and atomic file replacement."""
from contextlib import contextmanager
from collections.abc import Iterator
from decimal import Decimal
import os
from pathlib import Path
import tempfile


def excel_value(value: object) -> object:
    if isinstance(value, Decimal):
        return float(value) if Decimal(format(float(value), '.15g')) == value else str(value)
    return value


@contextmanager
def atomic_output(target: Path) -> Iterator[Path]:
    descriptor, filename = tempfile.mkstemp(dir=target.parent, suffix=target.suffix)
    os.close(descriptor)
    temporary = Path(filename)
    try:
        yield temporary
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)
