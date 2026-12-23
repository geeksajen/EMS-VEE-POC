"""Settings of the VEE engine: thresholds per meter and the holiday calendar."""
from __future__ import annotations

import csv
import io
import re
from datetime import date, datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, ValidationInfo, field_validator
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from .auth.deps import require_admin
from .auth.service import log_event
from .database import get_db
from .models import CalendarDay, Meter, MeterRules, User, utcnow
from .vee.rules import OVERRIDABLE, Rules, overrides
from .vee.validation import revalidate

router = APIRouter(prefix="/api", tags=["settings"])

RULE_LABELS = {
    "max_rated_kw": "額定 kW", "flatline_min_intervals": "凍結值筆數", "spike_ratio": "尖峰倍數",
    "kwh_range_tolerance": "kWh 容許倍數", "max_linear_intervals": "線性內插上限",
}

RULE_RANGES = {  # messages for the user; the comparisons also refuse NaN
    "max_rated_kw": (lambda v: 0 < v <= 10_000_000, "要大於 0"),
    "flatline_min_intervals": (lambda v: v == 0 or 2 <= v <= 2880, "要在 2 到 2880 之間，或填 0 表示不檢查"),
    "spike_ratio": (lambda v: 1 < v <= 1000, "要大於 1，最多 1000"),
    "kwh_range_tolerance": (lambda v: 1 <= v <= 10, "要在 1 到 10 之間"),
    "max_linear_intervals": (lambda v: 0 <= v <= 96, "要在 0 到 96 之間"),
}


# ---- thresholds -----------------------------------------------------------------
class RuleSet(BaseModel):
    """None = site default; for max_rated_kw None = unknown, range checks are skipped."""
    max_rated_kw: float | None = None
    flatline_min_intervals: int | None = None
    spike_ratio: float | None = None
    kwh_range_tolerance: float | None = None
    max_linear_intervals: int | None = None

    @field_validator("*")
    @classmethod
    def _range(cls, v: float | None, info: ValidationInfo) -> float | None:
        ok, expected = RULE_RANGES[info.field_name]
        if v is not None and not ok(v):
            raise ValueError(f"{RULE_LABELS[info.field_name]}{expected}")
        return v


def _describe(meter: Meter, row: MeterRules | None) -> dict:
    return {
        "meter_id": meter.meter_id, "name": meter.name, "max_rated_kw": meter.max_rated_kw, **overrides(row),
        "updated_by": row.updated_by if row else None, "updated_at": row.updated_at if row else None,
    }


@router.get("/rules")
def list_rules(db: Session = Depends(get_db)):
    rows = {r.meter_id: r for r in db.scalars(select(MeterRules))}
    meters = db.scalars(select(Meter).order_by(Meter.is_main_meter.desc(), Meter.meter_id))
    return {
        "defaults": {k: getattr(Rules(), k) for k in OVERRIDABLE},
        "meters": [_describe(m, rows.get(m.meter_id)) for m in meters],
    }


def change_rules(db: Session, meter_id: str, new: RuleSet, actor: str) -> dict:
    """Store the rules and judge the existing data again. The caller commits or rolls back."""
    meter = db.get(Meter, meter_id)
    if meter is None:
        raise HTTPException(404, "找不到這顆電錶")
    row = db.get(MeterRules, meter_id)
    old = {"max_rated_kw": meter.max_rated_kw, **overrides(row)}
    changed = [f"{RULE_LABELS[k]} {_show(k, old[k])} → {_show(k, v)}" for k, v in new.model_dump().items() if v != old[k]]
    if not changed:
        return {"changed": [], "flagged": 0, "cleared": 0, "reclassified": 0, "protected": 0}
    if row is None:
        row = MeterRules(meter_id=meter_id)
        db.add(row)
    for k in OVERRIDABLE:
        setattr(row, k, getattr(new, k))
    meter.max_rated_kw = new.max_rated_kw
    row.updated_by, row.updated_at = actor, utcnow()
    db.flush()
    return {"changed": changed, **revalidate(db, meter_id, actor=actor, why="；".join(changed))}


def _show(key: str, v: float | None) -> str:
    return ("未知" if key == "max_rated_kw" else "預設") if v is None else f"{v:g}"


@router.post("/rules/{meter_id}/preview")
def preview_rules(meter_id: str, req: RuleSet, user: User = Depends(require_admin), db: Session = Depends(get_db)):
    """What saving these rules would do to the existing data. Changes nothing."""
    try:
        return change_rules(db, meter_id, req, user.username)
    finally:
        db.rollback()


@router.put("/rules/{meter_id}")
def save_rules(meter_id: str, req: RuleSet, user: User = Depends(require_admin), db: Session = Depends(get_db)):
    try:
        result = change_rules(db, meter_id, req, user.username)
        if result["changed"]:
            log_event(db, "RULES_CHANGED", user.username, user.username, f"{meter_id}：{'；'.join(result['changed'])}")
        db.commit()
        return result
    except Exception:
        db.rollback()
        raise


# ---- calendar -------------------------------------------------------------------
class DayIn(BaseModel):
    day: date
    day_off: bool
    name: str = Field("", max_length=64)


class CalendarFile(BaseModel):
    csv: str = Field(..., max_length=1_000_000)


def _day(d: CalendarDay) -> dict:
    return {"day": d.day, "day_off": d.day_off, "name": d.name}


def _usual_day_off(d: date) -> bool:
    return d.weekday() >= 5


@router.get("/calendar")
def list_calendar(db: Session = Depends(get_db)):
    """Only the exceptions: weekdays off, and weekend days that are worked."""
    return [_day(d) for d in db.scalars(select(CalendarDay).order_by(CalendarDay.day))]


@router.put("/calendar")
def save_day(req: DayIn, user: User = Depends(require_admin), db: Session = Depends(get_db)):
    if req.day_off == _usual_day_off(req.day):
        raise HTTPException(422, "這一天本來就是" + ("週末" if req.day_off else "平日") + "，不需要設定")
    row = db.merge(CalendarDay(day=req.day, day_off=req.day_off, name=req.name.strip()))
    log_event(db, "CALENDAR_CHANGED", user.username, user.username,
              f"{req.day} {'放假' if req.day_off else '上班'} {row.name}".strip())
    db.commit()
    return _day(row)


@router.delete("/calendar/{day}")
def delete_day(day: date, user: User = Depends(require_admin), db: Session = Depends(get_db)):
    row = db.get(CalendarDay, day)
    if row is None:
        raise HTTPException(404, "這一天沒有設定")
    db.delete(row)
    log_event(db, "CALENDAR_CHANGED", user.username, user.username, f"{day} 移除")
    db.commit()
    return {"deleted": day}


@router.post("/calendar/import")
def import_calendar(req: CalendarFile, user: User = Depends(require_admin), db: Session = Depends(get_db)):
    """The government office calendar (人事行政總處): one row per day, 是否放假 0 or 2.
    Replaces the settings between the first and the last day of the file."""
    try:
        days = parse_office_calendar(req.csv)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    first, last = min(days), max(days)
    db.execute(delete(CalendarDay).where(CalendarDay.day >= first, CalendarDay.day <= last))
    special = [CalendarDay(day=d, day_off=off, name=name) for d, (off, name) in days.items() if off != _usual_day_off(d)]
    db.add_all(special)
    result = {"first": first, "last": last, "days": len(days),
              "holidays": sum(d.day_off for d in special), "workdays": sum(not d.day_off for d in special)}
    log_event(db, "CALENDAR_CHANGED", user.username, user.username,
              f"匯入 {first} – {last}：平日放假 {result['holidays']} 天、週末上班 {result['workdays']} 天")
    db.commit()
    return result


def parse_office_calendar(text: str) -> dict[date, tuple[bool, str]]:
    rows = [r for r in csv.reader(io.StringIO(text.lstrip("\ufeff"))) if any(c.strip() for c in r)]
    header = [c.strip() for c in rows[0]] if rows else []

    def column(*words: str) -> int | None:
        return next((i for i, h in enumerate(header) if any(w in h for w in words)), None)

    col_day, col_off, col_name = column("日期"), column("放假"), column("備註")
    if col_day is None or col_off is None:
        raise ValueError("找不到「西元日期」與「是否放假」欄位，請使用人事行政總處的辦公日曆表 CSV（不是 Google 行事曆專用版）")
    out: dict[date, tuple[bool, str]] = {}
    for n, row in enumerate(rows[1:], start=2):
        row = [c.strip() for c in row] + [""] * len(header)
        digits = re.sub(r"\D", "", row[col_day])
        try:
            day = datetime.strptime(digits, "%Y%m%d").date()
        except ValueError:
            raise ValueError(f"第 {n} 列的日期無法辨識：{row[col_day][:20]}") from None
        if row[col_off] not in ("0", "2"):
            raise ValueError(f"第 {n} 列的「是否放假」應為 0 或 2：{row[col_off][:20]}")
        out[day] = (row[col_off] == "2", row[col_name][:64] if col_name is not None else "")
    if not out:
        raise ValueError("檔案裡沒有日期")
    span = (max(out) - min(out)).days + 1
    if span != len(out):
        raise ValueError(f"檔案缺少日期：{min(out)} 到 {max(out)} 應有 {span} 天，只有 {len(out)} 天")
    return out
