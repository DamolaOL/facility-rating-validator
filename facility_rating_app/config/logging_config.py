import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path


def configure_logging(path: Path, level: str = 'INFO') -> None:
    """Bounded local diagnostic log; no duplicate handlers on repeated initialization."""
    path.parent.mkdir(parents=True, exist_ok=True)
    root = logging.getLogger()
    root.setLevel(level)
    for handler in list(root.handlers):
        if getattr(handler, '_facility_log', False):
            root.removeHandler(handler)
            handler.close()
    handler = RotatingFileHandler(path, maxBytes=2_000_000, backupCount=3, encoding='utf-8')
    handler._facility_log = True
    handler.setFormatter(logging.Formatter('%(asctime)s %(levelname)s %(name)s: %(message)s'))
    root.addHandler(handler)
