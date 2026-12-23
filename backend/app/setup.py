"""Guided setup: what is still missing before the results can be trusted, and
editing the meter master data (name, place in the hierarchy, rated power)."""
from __future__ import annotations

from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .auth.deps import require_admin
from .auth.service import log_event
from .config import INTERVAL, SITE_UTC_OFFSET
from .database import get_db
from .models import BillingContract, CalendarDay, DataImport, Meter, MeterRules, SetupSkip, TelemetryEffective, User, utcnow
from .settings import RULE_RANGES, RuleSet, change_rules
from .vee.balance import balance
from .vee.rules import overrides

router = APIRouter(prefix="/api", tags=["setup"])

Step = Literal["import", "meters", "contracts", "calendar"]
SKIPPABLE = ("meters", "contracts", "calendar")


@router.get("/setup")
def setup_status(db: Session = Depends(get_db)):
    meters = list(db.scalars(select(Meter)))
    demo = db.scalar(select(DataImport.import_id).limit(1)) is None
    contracts = set(db.scalars(select(BillingContract.meter_id)))
    skipped = set(db.scalars(select(SetupSkip.step)))
    first, last = _days(db)
    years = list(range(first.year, last.year + 1)) if first else []
    known_years = {d.year for d in db.scalars(select(CalendarDay.day))}

    unplaced = [m for m in meters if m.parent_meter_id is None and not m.is_main_meter]
    unrated = [m for m in meters if m.max_rated_kw is None]
    mains = [m for m in meters if m.is_main_meter and m.parent_meter_id is None]
    no_contract = [m for m in mains if m.meter_id not in contracts]
    no_calendar = [y for y in years if y not in known_years]
    done: dict[str, bool] = {
        "import": not demo,
        # the import replaces the demo data together with its meters and contracts
        "meters": not demo and not unplaced and not unrated,
        "contracts": not demo and bool(mains) and not no_contract,
        "calendar": not demo and not no_calendar,
    }
    steps = [{"step": s, "done": ok, "skipped": not ok and s in skipped} for s, ok in done.items()]
    return {
        "steps": steps,
        "remaining": sum(not s["done"] and not s["skipped"] for s in steps),
        "demo": demo, "meters": len(meters), "first_day": first, "last_day": last,
        "unplaced": [m.meter_id for m in unplaced], "unrated": [m.meter_id for m in unrated],
        "mains": len(mains), "missing_calendar_years": no_calendar,
    }


def _days(db: Session) -> tuple[date | None, date | None]:
    E = TelemetryEffective
    lo, hi = db.execute(select(func.min(E.time), func.max(E.time))).one()
    if lo is None:
        return None, None
    return tuple((t - INTERVAL + SITE_UTC_OFFSET).date() for t in (lo, hi))


@router.post("/setup/{step}/skip")
def skip_step(step: Step, user: User = Depends(require_admin), db: Session = Depends(get_db)):
    if step not in SKIPPABLE:
        raise HTTPException(422, "這一步不能略過")
    db.merge(SetupSkip(step=step, actor_id=user.username, created_at=utcnow()))
    db.commit()
    return {"skipped": step}


@router.delete("/setup/{step}/skip")
def unskip_step(step: Step, user: User = Depends(require_admin), db: Session = Depends(get_db)):
    if row := db.get(SetupSkip, step):
        db.delete(row)
        db.commit()
    return {"step": step}


# ---- meter master data ------------------------------------------------------------
class MeterIn(BaseModel):
    meter_id: str
    name: str = Field(..., max_length=128)
    is_main_meter: bool
    parent_meter_id: str | None
    max_rated_kw: float | None

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("電錶名稱不能空白")
        return v.strip()

    @field_validator("max_rated_kw")
    @classmethod
    def _rated(cls, v: float | None) -> float | None:
        ok, expected = RULE_RANGES["max_rated_kw"]
        if v is not None and not ok(v):
            raise ValueError(f"額定 kW {expected}")
        return v


class MetersIn(BaseModel):
    meters: list[MeterIn] = Field(..., min_length=1, max_length=5000)


@router.put("/meters")
def save_meters(req: MetersIn, user: User = Depends(require_admin), db: Session = Depends(get_db)):
    """Save several meters at once; all of them or none."""
    meters = {m.meter_id: m for m in db.scalars(select(Meter))}
    if unknown := [m.meter_id for m in req.meters if m.meter_id not in meters]:
        raise HTTPException(404, f"找不到電錶：{'、'.join(unknown)}")
    _check_tree(meters, req.meters)
    stats = {"changed": 0, "flagged": 0, "cleared": 0}
    try:
        for new in req.meters:
            m = meters[new.meter_id]
            before = (m.name, m.parent_meter_id, m.is_main_meter, m.max_rated_kw)
            m.name, m.parent_meter_id = new.name, new.parent_meter_id
            m.is_main_meter = new.is_main_meter and new.parent_meter_id is None
            if new.max_rated_kw != m.max_rated_kw:  # judges the existing data again
                rules = RuleSet(**{**overrides(db.get(MeterRules, m.meter_id)), "max_rated_kw": new.max_rated_kw})
                impact = change_rules(db, m.meter_id, rules, user.username)
                stats["flagged"] += impact["flagged"]
                stats["cleared"] += impact["cleared"]
            stats["changed"] += before != (m.name, m.parent_meter_id, m.is_main_meter, m.max_rated_kw)
        if stats["changed"]:
            log_event(db, "METERS_CHANGED", user.username, user.username, f"修改 {stats['changed']} 顆電錶")
        db.commit()
    except Exception:
        db.rollback()
        raise
    return {**stats, "balance": [
        {"parent_name": g["parent_name"], "children": len(g["children"]), "unmetered_pct": g["baseline_pct"], "no_data": g["no_data"]}
        for g in balance(db)
    ]}


def _check_tree(meters: dict[str, Meter], changes: list[MeterIn]) -> None:
    parents = {mid: m.parent_meter_id for mid, m in meters.items()} | {c.meter_id: c.parent_meter_id for c in changes}
    for c in changes:
        if c.parent_meter_id is not None and c.parent_meter_id not in meters:
            raise HTTPException(404, f"找不到上層電錶：{c.parent_meter_id}")
        seen, at = {c.meter_id}, c.parent_meter_id
        while at is not None:
            if at in seen:
                raise HTTPException(422, f"「{c.name}」的上層電錶繞回自己，請檢查上下層關係")
            seen.add(at)
            at = parents.get(at)
