"""Browse all history, including snapshots whose live facility has been deleted."""
from datetime import datetime
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker
from facility_rating_app.database.models import FacilityCalculation, ReplacementScenario
from facility_rating_app.models.history import HistoryEntry
from facility_rating_app.services.common import transaction


class HistoryService:
    def __init__(self, factory: sessionmaker[Session]) -> None:
        self.factory = factory

    def list_calculations(self) -> tuple[HistoryEntry, ...]:
        with transaction(self.factory) as session:
            rows = session.scalars(select(FacilityCalculation).order_by(FacilityCalculation.calculated_at.desc(), FacilityCalculation.id.desc()))
            return tuple(self._entry(r.id, r.input_snapshot, r.calculated_at, r.status, r.notes) for r in rows)

    def list_scenarios(self) -> tuple[HistoryEntry, ...]:
        with transaction(self.factory) as session:
            rows = session.scalars(select(ReplacementScenario).order_by(ReplacementScenario.created_at.desc(), ReplacementScenario.id.desc()))
            entries = []
            for row in rows:
                snapshot = row.snapshot if isinstance(row.snapshot, dict) else {}
                changes = snapshot.get('changes')
                note = (f"{len(changes)} scenario changes" if isinstance(changes, list) else
                        f"Replacement #{snapshot.get('old_id')} → #{snapshot.get('replacement_id')}")
                entries.append(self._entry(row.id, snapshot.get('current', {}), row.created_at, row.status,
                    note))
            return tuple(entries)

    @staticmethod
    def _entry(identifier: int, snapshot: dict, created: datetime, status: str, notes: str) -> HistoryEntry:
        try:
            return HistoryEntry(identifier, snapshot['facility']['name'], created, len(snapshot['equipment']), status, notes)
        except (KeyError, TypeError):
            # One corrupt row must not hide all other history. Opening it reports the detailed error.
            return HistoryEntry(identifier, '[Invalid snapshot]', created, 0, 'INVALID', notes)
