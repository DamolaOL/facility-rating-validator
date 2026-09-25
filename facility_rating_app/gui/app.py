"""Desktop composition root. SQLAlchemy is wired here, never in Qt widgets."""
import argparse
import logging
from pathlib import Path
from PySide6.QtWidgets import QApplication, QMessageBox
from sqlalchemy.exc import SQLAlchemyError
from facility_rating_app.config.settings import database_path
from facility_rating_app.config.logging_config import configure_logging
from facility_rating_app.services.preferences_service import PreferencesService
from facility_rating_app.database.database import create_sqlite_engine, initialize_database, session_factory
from facility_rating_app.services.calculation_service import CalculationService
from facility_rating_app.services.equipment_service import EquipmentService
from facility_rating_app.services.facility_service import FacilityService
from facility_rating_app.gui.main_window import MainWindow
from facility_rating_app.gui.theme import apply_theme


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Facility Rating Validator desktop")
    parser.add_argument("--db", type=Path, help="SQLite database file (default: per-user application data)")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO)
    application = QApplication.instance() or QApplication([])
    application.setApplicationName("Facility Rating Validator")
    apply_theme(application)
    engine = None
    try:
        args.db = database_path(args.db)
        preferences = PreferencesService(args.db.with_suffix(".settings.json"))
        configure_logging(args.db.parent / "facility_rating.log", preferences.current.log_level)
        engine = create_sqlite_engine(args.db)
        initialize_database(engine)
        factory = session_factory(engine)
        window = MainWindow(EquipmentService(factory), FacilityService(factory), CalculationService(factory), preferences)
        window.show()
        if preferences.load_error:
            QMessageBox.warning(window, "Settings need attention", preferences.load_error)
        return application.exec()
    except (SQLAlchemyError, OSError, ValueError):
        logging.exception("Unable to launch desktop")
        QMessageBox.critical(None, "Cannot start application", "Application data could not be opened. Check the database, settings, and log directory permissions.")
        return 1
    finally:
        if engine is not None:
            engine.dispose()
