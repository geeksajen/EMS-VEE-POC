"""Read models for the UI: KPI summary and the exception queue."""
from __future__ import annotations

from collections import Counter

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import INTERVAL
from ..models import Meter, TelemetryEffective
from ..quality import Quality, VeeStatus, anomaly_names, decode
from ..schemas import ExceptionEvent, KpiOut

QUEUE_STATUSES = (VeeStatus.FAILED_UNRESOLVED.value, VeeStatus.ESTIMATED.value)
METHOD_FLAGS = ("EST_LINEAR", "EST_LIKE_DAY", "EST_ALLOCATED", "MANUAL_OVERRIDE", "MANUAL_SCALED", "MANUAL_ACCEPT")


def _filtered(stmt, meter_id: str | None, metric_type: str | None):
    if meter_id:
        stmt = stmt.where(TelemetryEffective.meter_id == meter_id)
    if metric_type:
        stmt = stmt.where(TelemetryEffective.metric_type == metric_type)
    return stmt


def build_events(
    db: Session,
    meter_id: str | None = None,
    metric_type: str | None = None,
    statuses: tuple[str, ...] = QUEUE_STATUSES,
) -> list[ExceptionEvent]:
    names = {m.meter_id: m.name for m in db.scalars(select(Meter))}
    stmt = _filtered(
        select(TelemetryEffective).where(TelemetryEffective.vee_status.in_(statuses)),
        meter_id, metric_type,
    ).order_by(TelemetryEffective.meter_id, TelemetryEffective.metric_type, TelemetryEffective.time)

    events: list[ExceptionEvent] = []
    cur: dict | None = None

    def close():
        if cur is None:
            return
        flags = set()
        for c in cur["codes"]:
            flags.update(decode(c))
        events.append(ExceptionEvent(
            event_id=f"{cur['meter_id']}|{cur['metric_type']}|{cur['start'].isoformat()}|{cur['status']}",
            meter_id=cur["meter_id"], meter_name=names.get(cur["meter_id"], cur["meter_id"]),
            metric_type=cur["metric_type"], vee_status=cur["status"],
            start_time=cur["start"], end_time=cur["end"], point_count=len(cur["codes"]),
            anomalies=sorted({a for c in cur["codes"] for a in anomaly_names(c)}),
            methods=sorted(f for f in flags if f in METHOD_FLAGS),
        ))

    for r in db.scalars(stmt):
        contiguous = (
            cur is not None
            and cur["meter_id"] == r.meter_id
            and cur["metric_type"] == r.metric_type
            and cur["status"] == r.vee_status
            and r.time - cur["end"] == INTERVAL
        )
        if contiguous:
            cur["end"] = r.time
            cur["codes"].append(r.quality_code)
        else:
            close()
            cur = dict(meter_id=r.meter_id, metric_type=r.metric_type, status=r.vee_status,
                       start=r.time, end=r.time, codes=[r.quality_code])
    close()

    order = {VeeStatus.FAILED_UNRESOLVED.value: 0, VeeStatus.ESTIMATED.value: 1}
    events.sort(key=lambda e: (order.get(e.vee_status, 2), -e.start_time.timestamp()))
    return events


def compute_kpi(db: Session, meter_id: str | None = None, metric_type: str | None = None) -> KpiOut:
    rows = db.execute(
        _filtered(select(TelemetryEffective.vee_status, TelemetryEffective.quality_code), meter_id, metric_type)
    ).all()
    total = len(rows)
    by_status = Counter(s for s, _ in rows)
    missing = sum(1 for _, q in rows if q & Quality.MISSING)
    failed = by_status.get(VeeStatus.FAILED_UNRESOLVED.value, 0)
    est = by_status.get(VeeStatus.ESTIMATED.value, 0)
    edited = by_status.get(VeeStatus.EDITED.value, 0)
    unresolved_events = len(build_events(db, meter_id, metric_type, (VeeStatus.FAILED_UNRESOLVED.value,)))

    def pct(x: int) -> float:
        return round(100.0 * x / total, 2) if total else 0.0

    return KpiOut(
        total_points=total,
        raw_received_pct=pct(total - missing),
        completeness_pct=pct(total - failed),
        estimated_pct=pct(est),
        edited_pct=pct(edited),
        unresolved_points=failed,
        unresolved_events=unresolved_events,
        estimated_points=est,
        edited_points=edited,
        by_status={s.value: by_status.get(s.value, 0) for s in VeeStatus},
    )
