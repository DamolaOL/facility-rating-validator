import os
import sys
from pathlib import Path


def application_data_directory() -> Path:
    """Return persistent per-user storage, independent of the executable directory."""
    if sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    elif sys.platform == "win32":
        local = os.environ.get("LOCALAPPDATA", "")
        base = Path(local) if local and Path(local).is_absolute() else Path.home() / "AppData" / "Local"
    else:
        xdg = os.environ.get("XDG_DATA_HOME", "")
        base = Path(xdg) if xdg and Path(xdg).is_absolute() else Path.home() / ".local" / "share"
    return base / "FacilityRatingValidator"


def database_path(override: str | Path | None = None) -> Path:
    """Resolve CLI > environment > per-user default without creating any files."""
    configured = os.environ.get("FACILITY_RATING_DB", "")
    path = Path(override) if override is not None else (
        Path(configured) if configured.strip() else application_data_directory() / "facility_ratings.sqlite3"
    )
    # Preserve SQLAlchemy's supported transient-database sentinel.
    if str(path) == ":memory:":
        return path
    return path.expanduser().resolve()
