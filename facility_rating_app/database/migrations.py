"""Transactional SQLite schema upgrades for existing desktop databases."""
from sqlalchemy import MetaData
from sqlalchemy.schema import CreateTable
from facility_rating_app.database.models import Facility


def optional_substation(engine):
    with engine.connect() as connection:
        sql = connection.exec_driver_sql("SELECT sql FROM sqlite_master WHERE type='table' AND name='facility'").scalar() or ''
    if 'length(trim(substation_name)) > 0' not in sql:
        return
    raw = engine.raw_connection()
    connection = raw.driver_connection
    previous = connection.autocommit
    try:
        connection.autocommit = True
        connection.execute('PRAGMA foreign_keys=OFF')
        connection.execute('BEGIN IMMEDIATE')
        sql = connection.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='facility'").fetchone()[0]
        if 'length(trim(substation_name)) > 0' in sql:
            objects = connection.execute("SELECT sql FROM sqlite_master WHERE tbl_name='facility' AND type IN ('index','trigger') AND sql IS NOT NULL").fetchall()
            temporary = Facility.__table__.to_metadata(MetaData(), name='facility_optional_substation')
            connection.execute(str(CreateTable(temporary).compile(dialect=engine.dialect)))
            columns = ', '.join('"' + column.name + '"' for column in Facility.__table__.columns)
            connection.execute(f'INSERT INTO facility_optional_substation ({columns}) SELECT {columns} FROM facility')
            connection.execute('DROP TABLE facility')
            connection.execute('ALTER TABLE facility_optional_substation RENAME TO facility')
            for (statement,) in objects:
                connection.execute(statement)
            if connection.execute('PRAGMA foreign_key_check').fetchone() is not None:
                raise ValueError('Substation upgrade failed foreign-key validation.')
        connection.execute('COMMIT')
    except Exception:
        if connection.in_transaction:
            connection.execute('ROLLBACK')
        raise
    finally:
        connection.execute('PRAGMA foreign_keys=ON')
        connection.autocommit = previous
        raw.close()
