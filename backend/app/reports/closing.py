"""Closing a month: one person submits it, another one approves, then it is locked.

    (open) --submit--> SUBMITTED --approve--> LOCKED --reopen--> REOPENED (= open)
                           |--reject----> REJECTED  (= open)
                           '--withdraw--> WITHDRAWN (= open)

The report is stored at submission and the data is frozen from then on, so the
approver decides on exactly the figures that get locked. Every round is a row
of its own: figures that were once approved stay available after a reopening.
"""
from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session, defer

from ..auth.deps import require_operator
from ..auth.service import Role, log_event
from ..database import get_db
from ..models import MonthClosing, TelemetryRaw, User, utcnow
from ..quality import ACTIVE_CLOSINGS, ClosingStatus
from ..vee.freeze import hold
from .monthly import day_start, monthly_report, next_month

router = APIRouter(prefix="/api/closings", tags=["closing"])

MIN_REASON = 3


def blockers(r: dict) -> list[str]:
    """What still has to be done before the month can be submitted."""
    if not r["meters"]:
        return ["這個月沒有資料"]
    out = []
    if not r["month_ended"]:
        out.append("本月尚未結束")
    if r["unresolved_points"]:
        out.append(f"還有 {r['unresolved_points']:,} 個區間的異常未處理")
    if r["open_conflicts"]:
        out.append(f"還有 {r['open_conflicts']:,} 筆補傳資料待比對")
    return out


def _rehydrate(r: dict) -> dict:
    """A stored report with real dates again, as monthly_report() returns it."""
    def dt(d: dict, *keys: str) -> dict:
        return {**d, **{k: datetime.fromisoformat(d[k]) for k in keys if d[k]}}

    return {
        **dt(r, "generated_at"),
        "meters": [
            {**dt(m, "peak_at"), "daily": [{**d, "date": date.fromisoformat(d["date"])} for d in m["daily"]]}
            for m in r["meters"]
        ],
        "changes": [dt(c, "changed_at", "start", "end") for c in r["changes"]],
    }


def _describe(c: MonthClosing, names: dict[str, str]) -> dict:
    out = {"closing_id": c.closing_id, "month": c.month, "status": c.status, "revision": c.revision}
    for step in ("submitted", "decided", "reopened"):
        by = getattr(c, f"{step}_by")
        out[step] = by and {"by": by, "name": names.get(by, by), "at": getattr(c, f"{step}_at"),
                            "comment": getattr(c, f"{step}_comment")}
    return out


def report_with_closing(db: Session, first: date, closing_id: int | None = None) -> dict:
    """The stored report while a month is frozen (or for `closing_id`), otherwise a freshly calculated one."""
    C = MonthClosing
    month = f"{first:%Y-%m}"
    history = list(db.scalars(
        select(C).options(defer(C.snapshot)).where(C.month == month).order_by(C.closing_id.desc())))
    if closing_id is None:
        shown = next((c for c in history if c.status in ACTIVE_CLOSINGS), None)
    else:
        shown = next((c for c in history if c.closing_id == closing_id and c.revision), None)
        if shown is None:
            raise HTTPException(404, "找不到這個月結版本")
    names = dict(db.execute(select(User.username, User.display_name)).all())
    report = _rehydrate(shown.snapshot) if shown else monthly_report(db, first)
    late = 0
    if shown and shown.status in ACTIVE_CLOSINGS:
        R = TelemetryRaw
        late = db.scalar(select(func.count()).select_from(R).where(
            R.time > shown.start_time, R.time <= shown.end_time, R.ingested_at > shown.submitted_at))
    return {
        **report,
        "closing": _describe(shown, names) if shown else None,
        "closings": [_describe(c, names) for c in history],
        "blockers": [] if shown else blockers(report),
        "late_readings": late,  # arrived after the figures were fixed, not included in them
    }


class SubmitRequest(BaseModel):
    month: str = Field(..., pattern=r"^20\d\d-(0[1-9]|1[0-2])$")
    comment: str = Field("", max_length=2000)

    _strip = field_validator("comment")(lambda v: v.strip())


class StepRequest(BaseModel):
    comment: str = Field("", max_length=2000)

    _strip = field_validator("comment")(lambda v: v.strip())


def _log(db: Session, c: MonthClosing, event: str, user: User, comment: str) -> None:
    log_event(db, event, user.username, user.username, f"{c.month} {comment}".strip())


@router.post("")
def submit(req: SubmitRequest, user: User = Depends(require_operator), db: Session = Depends(get_db)):
    first = date.fromisoformat(f"{req.month}-01")
    hold(db, exclusive=True)
    C = MonthClosing
    if db.scalar(select(C.closing_id).where(C.month == req.month, C.status.in_(ACTIVE_CLOSINGS))):
        raise HTTPException(409, f"{req.month} 已經送審或鎖定，請重新整理")
    report = monthly_report(db, first)
    if why := blockers(report):
        raise HTTPException(409, f"{req.month} 還不能送審：{'；'.join(why)}")
    if report["meters_partial"] and len(req.comment) < MIN_REASON:
        raise HTTPException(422, f"有 {report['meters_partial']} 顆電錶的資料沒有涵蓋整個月，請在備註說明原因")
    c = MonthClosing(
        month=req.month, start_time=day_start(first), end_time=day_start(next_month(first)),
        status=ClosingStatus.SUBMITTED.value, snapshot=jsonable_encoder(report),
        submitted_by=user.username, submitted_at=utcnow(), submitted_comment=req.comment,
    )
    db.add(c)
    _log(db, c, "MONTH_SUBMITTED", user, req.comment)
    db.commit()
    return {"closing_id": c.closing_id, "status": c.status}


@router.post("/{closing_id}/{step}")
def advance(
    closing_id: int, step: Literal["approve", "reject", "withdraw", "reopen"], req: StepRequest,
    user: User = Depends(require_operator), db: Session = Depends(get_db),
):
    hold(db, exclusive=True)
    c = db.get(MonthClosing, closing_id, populate_existing=True)
    if c is None:
        raise HTTPException(404, "找不到這筆月結紀錄")
    expected = ClosingStatus.LOCKED if step == "reopen" else ClosingStatus.SUBMITTED
    if c.status != expected.value:
        raise HTTPException(409, "這筆月結的狀態已經改變，請重新整理")

    own = c.submitted_by == user.username
    admin = user.role == Role.ADMIN.value
    if step in ("approve", "reject") and own:
        raise HTTPException(403, "送審的人不能審核自己的月結，請由另一位操作員或管理員處理")
    if step == "withdraw" and not (own or admin):
        raise HTTPException(403, "只有送審的人或管理員可以撤回")
    if step == "reopen" and not admin:
        raise HTTPException(403, "只有管理員可以解鎖")
    if step in ("reject", "reopen") and len(req.comment) < MIN_REASON:
        raise HTTPException(422, "請填寫原因（至少 3 個字）")

    now = utcnow()
    if step == "reopen":
        c.reopened_by, c.reopened_at, c.reopened_comment = user.username, now, req.comment
    else:
        c.decided_by, c.decided_at, c.decided_comment = user.username, now, req.comment
    if step == "approve":
        C = MonthClosing
        c.revision = 1 + (db.scalar(select(func.max(C.revision)).where(C.month == c.month)) or 0)
    status, event = {
        "approve": (ClosingStatus.LOCKED, "MONTH_LOCKED"),
        "reject": (ClosingStatus.REJECTED, "MONTH_REJECTED"),
        "withdraw": (ClosingStatus.WITHDRAWN, "MONTH_WITHDRAWN"),
        "reopen": (ClosingStatus.REOPENED, "MONTH_REOPENED"),
    }[step]
    c.status = status.value
    _log(db, c, event, user, req.comment)
    db.commit()
    return {"closing_id": c.closing_id, "status": c.status}
