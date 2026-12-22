"""Months under review or closed: their golden record may not change.

Writers call `frozen_months` before they decide what to write; it also keeps
anybody from closing a month until the writer's transaction ends. As a safety
net, every flush that touches telemetry_effective is checked again.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from fastapi import HTTPException
from sqlalchemy import event, select, text
from sqlalchemy.orm import Session

from ..models import MonthClosing, TelemetryEffective
from ..quality import ACTIVE_CLOSINGS, ClosingStatus

LOCK_ID = 7_316_043  # arbitrary; must differ from the one in migrate.py


class MonthFrozen(HTTPException):
    def __init__(self, month: str, status: str):
        why = ("已月結鎖定，資料不能修改；要修改請先由管理員解鎖" if status == ClosingStatus.LOCKED.value
               else "月結審核中，資料不能修改；要修改請先撤回或退回送審")
        super().__init__(409, f"{month} {why}")


@dataclass(frozen=True)
class Frozen:
    months: list[tuple[datetime, datetime, str, str]]  # start, end, month, status

    def covers(self, t: datetime) -> bool:
        return any(start < t <= end for start, end, _, _ in self.months)

    def check(self, t: datetime) -> None:
        for start, end, month, status in self.months:
            if start < t <= end:
                raise MonthFrozen(month, status)


def hold(db: Session, *, exclusive: bool) -> None:
    """Until the transaction ends: writers of telemetry data share the lock, closing a month needs it alone."""
    if db.get_bind().dialect.name == "postgresql":
        db.execute(text(f"SELECT pg_advisory_xact_lock{'' if exclusive else '_shared'}(:id)"), {"id": LOCK_ID})
    else:
        # SQLite has a single writer; any UPDATE statement makes it us, even one that matches nothing
        db.execute(text("UPDATE month_closings SET month = month WHERE 1 = 0"))


def frozen_months(db: Session) -> Frozen:
    hold(db, exclusive=False)
    C = MonthClosing
    rows = db.execute(select(C.start_time, C.end_time, C.month, C.status).where(C.status.in_(ACTIVE_CLOSINGS)))
    return Frozen([tuple(r) for r in rows])


@event.listens_for(Session, "before_flush")
def _guard(db: Session, _context, _instances) -> None:
    times = [o.time for o in (*db.dirty, *db.new, *db.deleted) if isinstance(o, TelemetryEffective)]
    if times:
        frozen = frozen_months(db)
        for t in times:
            frozen.check(t)
