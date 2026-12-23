"""Main / sub-meter balance: the findings, and what people decided about them."""
from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import update
from sqlalchemy.orm import Session

from .auth.deps import require_operator
from .database import get_db
from .models import BalanceNote, User, utcnow
from .quality import BalanceDecision
from .vee.balance import balance

router = APIRouter(prefix="/api/balance", tags=["balance"])

MIN_COMMENT = 3


class NoteIn(BaseModel):
    parent_meter_id: str
    start_day: date
    end_day: date
    decision: BalanceDecision
    comment: str = Field(..., max_length=2000)

    @field_validator("comment")
    @classmethod
    def _comment(cls, v: str) -> str:
        v = v.strip()
        if len(v) < MIN_COMMENT:
            raise ValueError(f"請填寫原因（至少 {MIN_COMMENT} 個字）")
        return v


@router.get("")
def list_balance(db: Session = Depends(get_db)):
    return balance(db)


@router.post("/notes")
def add_note(req: NoteIn, user: User = Depends(require_operator), db: Session = Depends(get_db)):
    """Explain an open event, or accept its level as the usual one from its first day on."""
    group = next((g for g in balance(db) if g["parent_meter_id"] == req.parent_meter_id), None)
    if group is None or not any(
        e["status"] == "OPEN" and (e["start_day"], e["end_day"]) == (req.start_day, req.end_day) for e in group["events"]
    ):
        raise HTTPException(409, "這段不平衡已經改變或處理過，請重新整理")
    note = BalanceNote(**req.model_dump(), actor_id=user.username)
    db.add(note)
    db.commit()
    return {"note_id": note.note_id}


@router.post("/notes/{note_id}/revoke")
def revoke_note(note_id: int, user: User = Depends(require_operator), db: Session = Depends(get_db)):
    """The decision no longer counts; who made it and when stays on record."""
    done = db.execute(
        update(BalanceNote).where(BalanceNote.note_id == note_id, BalanceNote.revoked_at.is_(None))
        .values(revoked_by=user.username, revoked_at=utcnow()))
    db.commit()
    if not done.rowcount:
        raise HTTPException(409, "這筆說明已經撤銷，請重新整理")
    return {"note_id": note_id}
