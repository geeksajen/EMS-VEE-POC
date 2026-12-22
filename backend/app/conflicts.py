"""Deciding, interval by interval, between the effective value and late data."""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .auth.deps import require_operator
from .database import get_db
from .models import BackfillConflict, DataImport, Meter, TelemetryEffective, User, utcnow
from .quality import AuditAction, ConflictStatus, Quality, VeeStatus, anomaly_names
from .vee.freeze import frozen_months
from .vee.ledger import apply_change

router = APIRouter(prefix="/api/conflicts", tags=["conflicts"])

MAX_POINTS = 5000
OPEN = ConflictStatus.OPEN.value


class ConflictOut(BaseModel):
    conflict_id: int
    created_at: datetime
    source_name: str | None
    meter_id: str
    meter_name: str
    metric_type: str
    time: datetime
    current_value: float | None
    current_status: str
    incoming_value: float | None
    incoming_flags: list[str]
    status: ConflictStatus
    resolved_at: datetime | None
    resolved_by: str | None
    comment: str | None


class ConflictPage(BaseModel):
    total: int
    items: list[ConflictOut]


class ResolveRequest(BaseModel):
    conflict_ids: list[int] = Field(..., min_length=1, max_length=MAX_POINTS)
    decision: Literal["KEEP", "ADOPT"]
    comment: str

    @field_validator("comment")
    @classmethod
    def _comment(cls, v: str) -> str:
        v = v.strip()
        if len(v) < 3:
            raise ValueError("備註至少需要 3 個字")
        return v


@router.get("", response_model=ConflictPage)
def list_conflicts(
    resolved: bool = False, limit: int = Query(MAX_POINTS, ge=1, le=MAX_POINTS), db: Session = Depends(get_db)
):
    """Open conflicts in series order, or the decided ones, latest first."""
    C = BackfillConflict
    where = C.status != OPEN if resolved else C.status == OPEN
    order = (C.resolved_at.desc(), C.meter_id, C.metric_type, C.time) if resolved else (C.meter_id, C.metric_type, C.time)
    rows = db.execute(
        select(C, Meter.name, DataImport.source_name)
        .join(Meter, Meter.meter_id == C.meter_id)
        .outerjoin(DataImport, DataImport.import_id == C.import_id)
        .where(where).order_by(*order).limit(limit)
    )
    items = [
        ConflictOut(
            conflict_id=c.conflict_id, created_at=c.created_at, source_name=source, meter_id=c.meter_id,
            meter_name=name, metric_type=c.metric_type, time=c.time, current_value=c.current_value,
            current_status=c.current_status, incoming_value=c.incoming_value,
            incoming_flags=anomaly_names(c.incoming_code), status=ConflictStatus(c.status),
            resolved_at=c.resolved_at, resolved_by=c.resolved_by, comment=c.comment,
        )
        for c, name, source in rows
    ]
    return ConflictPage(total=db.scalar(select(func.count()).select_from(C).where(where)), items=items)


@router.post("/resolve")
def resolve(req: ResolveRequest, user: User = Depends(require_operator), db: Session = Depends(get_db)):
    ids = sorted(set(req.conflict_ids))
    frozen = frozen_months(db)
    # locked, so two people deciding at once cannot both win (no-op on SQLite)
    conflicts = [c for i in ids if (c := db.get(BackfillConflict, i, with_for_update=True))]
    if len(conflicts) != len(ids) or any(c.status != OPEN for c in conflicts):
        db.rollback()
        raise HTTPException(409, "部分項目已經處理過或有更新的資料，請重新整理後再決定")
    now, batch = utcnow(), str(uuid.uuid4())
    adopt = req.decision == "ADOPT"
    for c in conflicts:
        if adopt:
            frozen.check(c.time)  # keeping the value is fine, it changes nothing
            if c.incoming_value is None:
                db.rollback()
                raise HTTPException(422, "補傳資料在這個區間沒有數值，無法採用")
            apply_change(
                db, db.get(TelemetryEffective, (c.time, c.meter_id, c.metric_type)),
                new_value=c.incoming_value, new_status=VeeStatus.RAW_VALID,
                quality_code=c.incoming_code | Quality.MANUAL_ACCEPT, action=AuditAction.MANUAL_ACCEPT,
                reason_code="BACKFILL_ADOPTED", comment=f"[採用補傳資料] {req.comment}",
                actor_id=user.username, batch_id=batch, now=now,
            )
        c.status = (ConflictStatus.ADOPTED if adopt else ConflictStatus.KEPT).value
        c.resolved_at, c.resolved_by, c.comment = now, user.username, req.comment
    db.commit()
    return {"resolved": len(conflicts), "decision": req.decision}
