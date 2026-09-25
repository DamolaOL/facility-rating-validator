import logging
from contextlib import contextmanager
from collections.abc import Iterator

from sqlalchemy.exc import IntegrityError, OperationalError, SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker


class ServiceError(ValueError):
    """User-facing operation failure; technical details stay in the log."""


@contextmanager
def transaction(factory: sessionmaker[Session]) -> Iterator[Session]:
    try:
        with factory.begin() as session:
            yield session
    except IntegrityError as exc:
        logging.getLogger(__name__).exception("Database constraint prevented a catalog operation")
        raise ServiceError("Cannot save: a code or rating is duplicated, or equipment is still assigned to a facility.") from exc
    except OperationalError as exc:
        logging.getLogger(__name__).exception("Database operational error")
        if "locked" in str(exc.orig).casefold() or "busy" in str(exc.orig).casefold():
            raise ServiceError("The database operation failed because the database is busy. Wait for other work to finish and retry.") from exc
        raise ServiceError("The database operation failed. Check file access and see the diagnostic log for details.") from exc
    except SQLAlchemyError as exc:
        logging.getLogger(__name__).exception("Catalog database operation failed")
        raise ServiceError("The database operation failed. Check file access and try again.") from exc
