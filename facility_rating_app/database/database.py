from pathlib import Path
import sqlite3
from typing import Any

from sqlalchemy import Engine, URL, create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from facility_rating_app.database.models import Base


def create_sqlite_engine(path: Path | str) -> Engine:
    if str(path) == ":memory:":
        url = URL.create("sqlite+pysqlite", database=":memory:")
    else:
        resolved = Path(path).expanduser().resolve()
        resolved.parent.mkdir(parents=True, exist_ok=True)
        url = URL.create("sqlite+pysqlite", database=str(resolved))
    # Python 3.12+ transaction mode makes SELECTs part of a real snapshot.
    engine = create_engine(url, connect_args={"autocommit": False})

    @event.listens_for(engine, "connect")
    def enable_foreign_keys(connection: sqlite3.Connection, record: Any) -> None:
        # SQLite ignores this PRAGMA within a transaction.
        previous = connection.autocommit
        connection.autocommit = True
        try:
            connection.execute("PRAGMA foreign_keys=ON")
        finally:
            connection.autocommit = previous

    return engine


def initialize_database(engine: Engine) -> None:
    """Create missing tables, including additive equipment specification profiles."""
    Base.metadata.create_all(engine)
    from facility_rating_app.database.migrations import optional_substation
    optional_substation(engine)


def session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, expire_on_commit=False)
