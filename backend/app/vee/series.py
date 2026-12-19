"""Shared helpers: expected time grid + raw-to-VEE value derivation.

`kW_demand` is validated as-is. `kWh_import` arrives as a *cumulative register*;
the ETL normalises it to *interval energy* (kWh consumed in each 15-min slot),
which is what the golden record stores and what estimation operates on. The
original register reading stays untouched in telemetry_raw.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import INTERVAL, SITE_UTC_OFFSET
from ..models import TelemetryEffective, TelemetryRaw
from ..quality import MetricType, VeeStatus

USABLE_STATUSES = {VeeStatus.RAW_VALID.value, VeeStatus.EDITED.value, VeeStatus.ESTIMATED.value}


@dataclass
class RawPoint:
    time: datetime
    value: float | None          # value in VEE units (kW, or interval kWh)
    register: float | None       # cumulative register reading (kWh only)
    gap_before: int              # consecutive missing grid points right before this one


def series_keys(db: Session) -> list[tuple[str, str]]:
    rows = db.execute(
        select(TelemetryRaw.meter_id, TelemetryRaw.metric_type).distinct().order_by(
            TelemetryRaw.meter_id, TelemetryRaw.metric_type
        )
    ).all()
    return [(r[0], r[1]) for r in rows]


def global_end(db: Session) -> datetime | None:
    return db.execute(select(func.max(TelemetryRaw.time))).scalar()


def load_raw_latest(db: Session, meter_id: str, metric_type: str) -> dict[datetime, float | None]:
    """Latest ingestion wins per timestamp (raw is never updated in place)."""
    rows = db.execute(
        select(TelemetryRaw.time, TelemetryRaw.raw_value)
        .where(TelemetryRaw.meter_id == meter_id, TelemetryRaw.metric_type == metric_type)
        .order_by(TelemetryRaw.time, TelemetryRaw.ingested_at)
    ).all()
    out: dict[datetime, float | None] = {}
    for t, v in rows:
        out[t] = v
    return out


def build_grid(start: datetime, end: datetime) -> list[datetime]:
    grid, t = [], start
    while t <= end:
        grid.append(t)
        t += INTERVAL
    return grid


def derive_raw_series(
    db: Session, meter_id: str, metric_type: str, end: datetime | None = None
) -> list[RawPoint]:
    raw = load_raw_latest(db, meter_id, metric_type)
    if not raw:
        return []
    end = end or global_end(db)
    times = sorted(raw)
    is_register = metric_type == MetricType.KWH_IMPORT.value
    # For a cumulative register the first reading is only the baseline.
    start = times[0] + INTERVAL if is_register else times[0]
    grid = build_grid(start, end)

    points: list[RawPoint] = []
    last_reg: float | None = raw.get(times[0]) if is_register else None
    gap = 0
    for t in grid:
        if t not in raw or raw[t] is None:
            points.append(RawPoint(t, None, None, gap))
            gap += 1
            continue
        v = raw[t]
        if is_register:
            delta = None if last_reg is None else round(v - last_reg, 4)
            points.append(RawPoint(t, delta, v, gap))
            last_reg = v
        else:
            points.append(RawPoint(t, v, None, gap))
        gap = 0
    return points


def load_effective(db: Session, meter_id: str, metric_type: str) -> list[TelemetryEffective]:
    return list(
        db.scalars(
            select(TelemetryEffective)
            .where(TelemetryEffective.meter_id == meter_id, TelemetryEffective.metric_type == metric_type)
            .order_by(TelemetryEffective.time)
        )
    )


def local_date(t: datetime):
    return (t + SITE_UTC_OFFSET).date()


def is_weekend(t: datetime) -> bool:
    return (t + SITE_UTC_OFFSET).weekday() >= 5
