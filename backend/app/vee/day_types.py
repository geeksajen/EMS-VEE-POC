"""Working day or day off? Weekends, corrected by the holiday calendar."""
from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import SITE_UTC_OFFSET
from ..models import CalendarDay


class DayTypes:
    def __init__(self, exceptions: dict[date, bool] | None = None):
        self._exceptions = exceptions or {}  # date -> day off?

    def is_day_off(self, t: datetime) -> bool:
        local = (t + SITE_UTC_OFFSET).date()
        return self._exceptions.get(local, local.weekday() >= 5)


def load_day_types(db: Session) -> DayTypes:
    return DayTypes(dict(db.execute(select(CalendarDay.day, CalendarDay.day_off)).all()))
