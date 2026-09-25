from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class HistoryEntry:
    id: int
    facility: str
    created_at: datetime
    equipment_count: int
    status: str
    notes: str = ''
