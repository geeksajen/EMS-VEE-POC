"""Settings for the bill estimate: the Taipower contract of each main meter."""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ValidationInfo, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..auth.deps import require_admin
from ..auth.service import log_event
from ..database import get_db
from ..models import BillingContract, Meter, User, utcnow
from .tariffs import PLAN_LABELS, TARIFFS

router = APIRouter(prefix="/api/contracts", tags=["billing"])

RANGES = {  # the comparisons also refuse NaN
    "regular_kw": (lambda v: 0 < v <= 10_000_000, "經常契約容量要大於 0"),
    "semi_kw": (lambda v: 0 <= v <= 10_000_000, "半尖峰或非夏月契約不能小於 0"),
    "sat_kw": (lambda v: 0 <= v <= 10_000_000, "週六半尖峰契約不能小於 0"),
    "offpeak_kw": (lambda v: 0 <= v <= 10_000_000, "離峰契約不能小於 0"),
    "power_factor": (lambda v: 1 <= v <= 100, "功率因數要在 1 到 100 之間"),
    "coefficient": (lambda v: 0.1 <= v <= 3, "電價調整係數要在 0.1 到 3 之間"),
}


class ContractIn(BaseModel):
    plan: Literal["HV2", "HV3"]
    regular_kw: float
    semi_kw: float = 0
    sat_kw: float = 0
    offpeak_kw: float = 0
    power_factor: float | None = None
    coefficient: float = 1

    @field_validator(*RANGES)
    @classmethod
    def _range(cls, v: float | None, info: ValidationInfo) -> float | None:
        ok, message = RANGES[info.field_name]
        if v is not None and not ok(v):
            raise ValueError(message)
        return v


@router.get("")
def list_contracts(db: Session = Depends(get_db)):
    rows = {c.meter_id: c for c in db.scalars(select(BillingContract))}
    top = db.scalars(select(Meter).where(Meter.parent_meter_id.is_(None)).order_by(Meter.is_main_meter.desc(), Meter.meter_id))
    return {
        "tariff": TARIFFS[0].name,
        "plans": PLAN_LABELS,
        "meters": [{
            "meter_id": m.meter_id, "name": m.name,
            "contract": {k: getattr(rows[m.meter_id], k) for k in ContractIn.model_fields} if m.meter_id in rows else None,
        } for m in top],
    }


@router.put("/{meter_id}")
def save_contract(meter_id: str, req: ContractIn, user: User = Depends(require_admin), db: Session = Depends(get_db)):
    meter = db.get(Meter, meter_id)
    if meter is None or meter.parent_meter_id is not None:
        raise HTTPException(404, "找不到這顆總錶")
    db.merge(BillingContract(meter_id=meter_id, **req.model_dump(), updated_by=user.username, updated_at=utcnow()))
    log_event(db, "CONTRACT_CHANGED", user.username, user.username,
              f"{meter_id}：{PLAN_LABELS[req.plan]}，經常契約 {req.regular_kw:g} kW")
    db.commit()
    return req


@router.delete("/{meter_id}")
def delete_contract(meter_id: str, user: User = Depends(require_admin), db: Session = Depends(get_db)):
    row = db.get(BillingContract, meter_id)
    if row is None:
        raise HTTPException(404, "這顆電錶沒有設定契約")
    db.delete(row)
    log_event(db, "CONTRACT_CHANGED", user.username, user.username, f"{meter_id}：移除契約設定")
    db.commit()
    return {"deleted": meter_id}
