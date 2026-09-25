"""Small persisted desktop preferences; engineering matrices and units stay explicit."""
from dataclasses import dataclass, asdict
import json
import logging
from pathlib import Path
from facility_rating_app.config.constants import DEFAULT_TEMPERATURES
from facility_rating_app.models.rating import finite_decimal
from facility_rating_app.services.export_utils import atomic_output


@dataclass(frozen=True)
class Preferences:
    reference_temperature: str = '130'
    export_directory: str = ''
    log_level: str = 'INFO'


def validate_preferences(value: Preferences) -> Preferences:
    temperature = finite_decimal(value.reference_temperature, 'Reference temperature')
    if temperature not in DEFAULT_TEMPERATURES:
        raise ValueError('Choose a supported reference temperature.')
    if not isinstance(value.log_level, str) or value.log_level not in {'DEBUG', 'INFO', 'WARNING', 'ERROR'}:
        raise ValueError('Choose a supported logging level.')
    if not isinstance(value.export_directory, str):
        raise ValueError('Export directory must be text.')
    if value.export_directory and not Path(value.export_directory).expanduser().is_dir():
        raise ValueError('Choose an existing export directory.')
    directory = str(Path(value.export_directory).expanduser().resolve()) if value.export_directory else ''
    return Preferences(str(int(temperature)), directory, value.log_level)


class PreferencesService:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.current = Preferences()
        self.load_error = ''
        if path.exists():
            try:
                self.current = validate_preferences(Preferences(**json.loads(path.read_text(encoding='utf-8'))))
            except (ValueError, TypeError, OSError) as exc:
                self.load_error = 'Settings could not be loaded. Defaults are in use; review Settings before saving.'
                logging.getLogger(__name__).warning('Invalid preferences at %s: %s', path, exc)

    def save(self, value: Preferences) -> None:
        value = validate_preferences(value)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with atomic_output(self.path) as temporary:
            temporary.write_text(json.dumps(asdict(value), indent=2), encoding='utf-8')
        self.current = value
        self.load_error = ''
        logging.getLogger().setLevel(value.log_level)
