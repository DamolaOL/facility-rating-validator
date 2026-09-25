"""Headless demo and calculation harness; imports no Qt modules."""
import argparse
import logging
from pathlib import Path

from sqlalchemy.exc import SQLAlchemyError

from facility_rating_app.config.constants import DISCLAIMER, DEMO_NOTICE
from facility_rating_app.config.settings import database_path
from facility_rating_app.database.database import create_sqlite_engine, initialize_database, session_factory
from facility_rating_app.database.repositories.facility_repository import FacilityRepository
from facility_rating_app.database.seed import seed_demo_data
from facility_rating_app.services.calculation_service import CalculationService
from facility_rating_app.models.rating_profiles import matrices


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Facility rating prototype command line (no GUI)")
    parser.add_argument("--db", type=Path, help="SQLite database file (default: per-user application data)")
    parser.add_argument("--seed-demo", action="store_true", help="Load fictional data into an empty database")
    parser.add_argument("--calculate", type=int, metavar="FACILITY_ID", help="Print all operating points")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO)
    print(DISCLAIMER)
    engine = None
    try:
        args.db = database_path(args.db)
        engine = create_sqlite_engine(args.db)
        initialize_database(engine)
        factory = session_factory(engine)
        if args.seed_demo:
            with factory.begin() as session:
                seeded = seed_demo_data(session)
            print(f"{DEMO_NOTICE}: " + ("seeded 15 equipment and 3 facilities." if seeded else "seed skipped; database is not empty."))
        with factory() as session:
            repository = FacilityRepository(session)
            print(f"Database: {args.db}")
            for facility in repository.list_facilities():
                print(f"{facility.id}: {facility.facility_name} | {facility.substation_name}")
            if args.calculate is not None:
                calculations = CalculationService(factory)
                inputs = calculations.inputs_in_session(session, args.calculate)
                calculator = calculations.engine_for(inputs.equipment)
                for result in calculator.calculate(matrices(inputs.equipment, calculator.rating_unit)):
                    if result.warnings:
                        print("WARNING: " + " ".join(result.warnings))
                    else:
                        names = ", ".join(item.name for item in result.limiting_equipment)
                        print(f"{result.temperature_f}°F / {result.condition}: {result.facility_rating} {result.rating_unit} | {names}")
        return 0
    except (SQLAlchemyError, ValueError, OSError):
        logging.exception("Command-line operation failed")
        print("Unable to complete the operation. Check the database path, facility ID, and input data; see the log for details.")
        return 1
    finally:
        if engine is not None:
            engine.dispose()
