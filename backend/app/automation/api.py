"""Settings and history of the automatic import."""
from __future__ import annotations

import re

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import config
from ..auth.deps import current_user, require_admin
from ..auth.service import Role, log_event
from ..database import get_db
from ..models import Alert, AutoImportFile, User
from . import mail
from .alerts import settings
from .watcher import candidates, folder_problem

router = APIRouter(prefix="/api/automation", tags=["automation"])

ADDRESS = re.compile(r"[^@\s,;<>\"]+@[^@\s,;<>\"]+\.[^@\s,;<>\"]+")


class AutomationIn(BaseModel):
    enabled: bool
    outage_hours: int = Field(..., ge=1, le=24 * 60)
    mail_every_hours: int = Field(..., ge=0, le=24)
    recipients: list[str] = Field(default_factory=list, max_length=20)
    site_url: str = Field("", max_length=255, pattern=r"^(https?://[^\s]+)?$")

    @field_validator("recipients")
    @classmethod
    def _addresses(cls, v: list[str]) -> list[str]:
        v = list(dict.fromkeys(a.strip() for a in v if a.strip()))
        for a in v:
            if len(a) > 254 or not a.isascii() or not ADDRESS.fullmatch(a):
                raise ValueError(f"「{a[:80]}」不是正確的電子郵件地址")
        return v


@router.get("")
def status(user: User = Depends(current_user), db: Session = Depends(get_db)):
    s = settings(db)
    db.commit()
    problem = folder_problem(config.IMPORT_DIR) if s.enabled else None
    waiting, ignored = candidates(config.IMPORT_DIR) if s.enabled and not problem else ([], [])
    admin = user.role == Role.ADMIN.value
    return {
        "enabled": s.enabled, "outage_hours": s.outage_hours, "mail_every_hours": s.mail_every_hours,
        "recipients": s.recipients if admin else [], "recipient_count": len(s.recipients),
        "folder": str(config.IMPORT_DIR), "folder_problem": problem,
        "waiting": [p.name for p in waiting], "ignored": ignored,
        "mail_configured": mail.configured(), "mail_from": config.MAIL_FROM if admin else "",
        "mailed_at": s.mailed_at, "mail_error": s.mail_error if admin else None,
        "files": [
            {"file_id": f.file_id, "created_at": f.created_at, "name": f.name, "ok": f.ok, "message": f.message}
            for f in db.scalars(select(AutoImportFile).order_by(AutoImportFile.file_id.desc()).limit(20))
        ],
        "alerts": [
            {"alert_id": a.alert_id, "created_at": a.created_at, "kind": a.kind, "message": a.message,
             "mailed_at": a.mailed_at, "ended_at": a.ended_at}
            for a in db.scalars(select(Alert).order_by(Alert.alert_id.desc()).limit(20))
        ],
    }


@router.put("")
def save(req: AutomationIn, user: User = Depends(require_admin), db: Session = Depends(get_db)):
    if req.enabled and (problem := folder_problem(config.IMPORT_DIR)):
        raise HTTPException(422, problem)
    s = settings(db)
    for k, v in req.model_dump().items():
        setattr(s, k, v)
    log_event(db, "AUTOMATION_CHANGED", user.username, user.username,
              f"自動匯入{'開啟' if req.enabled else '關閉'}；超過 {req.outage_hours} 小時沒有新資料就通知；收件人 {len(req.recipients)} 位")
    db.commit()
    return status(user, db)


@router.post("/test-mail")
def test_mail(user: User = Depends(require_admin), db: Session = Depends(get_db)):
    s = settings(db)
    recipients = list(s.recipients)
    db.commit()
    if not recipients:
        raise HTTPException(422, "請先填寫收件人並儲存")
    try:
        warning = mail.send(recipients, "[EMS] 測試信", "這是測試信。收到這封信，代表自動匯入的通知可以正常寄達。\n")
    except mail.MailError as e:
        raise HTTPException(422, str(e)) from e
    settings(db).mail_error = warning
    db.commit()
    return {"sent": recipients, "warning": warning}
