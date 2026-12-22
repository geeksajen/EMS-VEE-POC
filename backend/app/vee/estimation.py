"""Estimation: fill FAILED_UNRESOLVED intervals.

* kWh outages whose total the register knows -> that total, spread over the
  outage in the shape the methods below give (see allocation.py).
* Short runs (<= max_linear_intervals of the meter) with usable neighbours on both sides
  -> time-weighted linear interpolation between the two anchors.
* Longer runs (or runs at the edge of the data)
  -> like-day average: same local time-of-day on the nearest days of the same
     day type (working day / day off), using only RAW_VALID / EDITED reference
     values so estimates are never built on other estimates.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from ..config import LIKE_DAY_MAX_DAYS, SYSTEM_ACTOR
from ..models import TelemetryEffective, utcnow
from ..quality import ANOMALY_MASK, AuditAction, MetricType, Quality, VeeStatus
from .day_types import DayTypes, load_day_types
from .ledger import apply_change
from .rules import load_rules
from .series import USABLE_STATUSES, derive_raw_series, load_effective, local_date, series_keys

LIKE_DAY_SOURCE_STATUSES = {VeeStatus.RAW_VALID.value, VeeStatus.EDITED.value}


@dataclass
class LikeDayResult:
    value: float
    dates: list[str]


def find_runs(rows: list[TelemetryEffective], status: str = VeeStatus.FAILED_UNRESOLVED.value) -> list[tuple[int, int]]:
    runs, i = [], 0
    while i < len(rows):
        if rows[i].vee_status != status:
            i += 1
            continue
        j = i
        while j + 1 < len(rows) and rows[j + 1].vee_status == status:
            j += 1
        runs.append((i, j))
        i = j + 1
    return runs


def _usable(row: TelemetryEffective) -> bool:
    return row.vee_status in USABLE_STATUSES and row.value is not None


def find_anchors(rows: list[TelemetryEffective], i0: int, i1: int) -> tuple[int, int] | None:
    """Nearest usable rows strictly outside [i0, i1]."""
    a = next((k for k in range(i0 - 1, -1, -1) if _usable(rows[k])), None)
    b = next((k for k in range(i1 + 1, len(rows)) if _usable(rows[k])), None)
    if a is None or b is None:
        return None
    return a, b


def linear_values(rows: list[TelemetryEffective], i0: int, i1: int) -> tuple[dict[int, float], str] | None:
    anchors = find_anchors(rows, i0, i1)
    if anchors is None:
        return None
    a, b = anchors
    ra, rb = rows[a], rows[b]
    span = (rb.time - ra.time).total_seconds()
    out = {}
    for k in range(i0, i1 + 1):
        frac = (rows[k].time - ra.time).total_seconds() / span
        out[k] = ra.value + (rb.value - ra.value) * frac
    note = f"錨點 {ra.time:%m-%d %H:%MZ}={ra.value:.3f} → {rb.time:%m-%d %H:%MZ}={rb.value:.3f}"
    return out, note


def like_day_value(by_time: dict[datetime, TelemetryEffective], t: datetime, days: DayTypes) -> LikeDayResult | None:
    day_off = days.is_day_off(t)
    same, other = [], []
    for k in range(1, 29):
        for sign in (-1, 1):
            t2 = t + sign * timedelta(days=k)
            r = by_time.get(t2)
            if r is None or r.vee_status not in LIKE_DAY_SOURCE_STATUSES or r.value is None:
                continue
            (same if days.is_day_off(t2) == day_off else other).append((k, t2, r.value))
    pool = same or other
    if not pool:
        return None
    pool.sort(key=lambda x: x[0])
    picked = pool[:LIKE_DAY_MAX_DAYS]
    return LikeDayResult(
        value=sum(v for _, _, v in picked) / len(picked),
        dates=[str(local_date(t2)) for _, t2, _ in picked],
    )


def estimate_quality(old_code: int, method: Quality) -> int:
    return (old_code & ANOMALY_MASK) | int(method)


def run_auto_estimation(
    db: Session, meter_id: str | None = None, metric_type: str | None = None
) -> dict:
    from .allocation import CannotAllocate, allocate, find_outages  # it builds on this module

    now = utcnow()
    stats = {"runs": 0, "allocated_points": 0, "linear_points": 0, "like_day_points": 0, "skipped_points": 0}
    days = load_day_types(db)
    for mid, mt in series_keys(db):
        if (meter_id and mid != meter_id) or (metric_type and mt != metric_type):
            continue
        rows, rules = load_effective(db, mid, mt), load_rules(db, mid)
        by_time = {r.time: r for r in rows}
        stats["runs"] += len(find_runs(rows))
        if mt == MetricType.KWH_IMPORT.value and rows:
            index = {r.time: k for k, r in enumerate(rows)}
            for outage in find_outages((p.time, p.value) for p in derive_raw_series(db, mid, mt)):
                free = {t for t in outage.times
                        if t in index and rows[index[t]].vee_status == VeeStatus.FAILED_UNRESOLVED.value}
                if not free:
                    continue
                try:
                    share = allocate(outage, free, rows, index, rules, days)
                except CannotAllocate:
                    continue  # estimated below, without a total
                batch = str(uuid.uuid4())
                for t, v in share.values.items():
                    row = rows[index[t]]
                    apply_change(
                        db, row, new_value=v, new_status=VeeStatus.ESTIMATED,
                        quality_code=estimate_quality(row.quality_code, Quality.EST_ALLOCATED),
                        action=AuditAction.ESTIMATE_AUTO, reason_code="AUTO_ALLOCATED",
                        comment=f"自動分攤：{share.note}", actor_id=SYSTEM_ACTOR, batch_id=batch, now=now,
                    )
                    stats["allocated_points"] += 1
        for i0, i1 in find_runs(rows):
            batch = str(uuid.uuid4())
            length = i1 - i0 + 1
            lin = linear_values(rows, i0, i1) if length <= rules.max_linear_intervals else None
            if lin is not None:
                values, note = lin
                for k, v in values.items():
                    apply_change(
                        db, rows[k],
                        new_value=v, new_status=VeeStatus.ESTIMATED,
                        quality_code=estimate_quality(rows[k].quality_code, Quality.EST_LINEAR),
                        action=AuditAction.ESTIMATE_AUTO, reason_code="AUTO_LINEAR",
                        comment=f"自動線性內插（連續 {length} 筆）；{note}",
                        actor_id=SYSTEM_ACTOR, batch_id=batch, now=now,
                    )
                    stats["linear_points"] += 1
                continue
            # Long run (or no anchors): like-day per point, linear as fallback
            fallback = linear_values(rows, i0, i1)
            for k in range(i0, i1 + 1):
                ld = like_day_value(by_time, rows[k].time, days)
                if ld is not None:
                    v, method, code = ld.value, Quality.EST_LIKE_DAY, "AUTO_LIKE_DAY"
                    comment = f"自動同類日平均（連續 {length} 筆）；參考日 {', '.join(ld.dates)}"
                    stats["like_day_points"] += 1
                elif fallback is not None:
                    v, method, code = fallback[0][k], Quality.EST_LINEAR, "AUTO_LINEAR"
                    comment = f"無同類日可用，退回線性內插；{fallback[1]}"
                    stats["linear_points"] += 1
                else:
                    stats["skipped_points"] += 1
                    continue
                apply_change(
                    db, rows[k],
                    new_value=v, new_status=VeeStatus.ESTIMATED,
                    quality_code=estimate_quality(rows[k].quality_code, method),
                    action=AuditAction.ESTIMATE_AUTO, reason_code=code, comment=comment,
                    actor_id=SYSTEM_ACTOR, batch_id=batch, now=now,
                )
    db.flush()
    return stats
