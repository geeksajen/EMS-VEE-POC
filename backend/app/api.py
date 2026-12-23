from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .auth.deps import require_admin, require_operator
from .auth.service import log_event
from .config import (
    FLATLINE_MIN_INTERVALS,
    KWH_RANGE_TOLERANCE,
    LIKE_DAY_MAX_DAYS,
    MAX_LINEAR_INTERVALS,
    SPIKE_LOOKBACK_INTERVALS,
    SPIKE_RATIO,
)
from .database import SessionLocal, get_db
from .models import BackfillConflict, DataImport, Meter, MonthClosing, TelemetryAuditLog, TelemetryEffective, User
from .quality import (
    ALL_FLAGS,
    ANOMALY_FLAGS,
    FLAG_LABELS,
    REASON_CODES,
    SYSTEM_REASON_CODES,
    AuditAction,
    ClosingStatus,
    ConflictStatus,
    EditAction,
    MetricType,
    VeeStatus,
    decode,
)
from .schemas import (
    AuditOut,
    EditRequest,
    EditResult,
    EstimateRequest,
    ExceptionEvent,
    KpiOut,
    MeterOut,
    TelemetryPoint,
    TelemetrySeries,
)
from .vee.editing import apply_edit
from .vee.estimation import run_auto_estimation
from .vee.reporting import QUEUE_STATUSES, build_events, compute_kpi
from .vee.series import derive_raw_series
from .vee.validation import run_validation

router = APIRouter(prefix="/api")
public_router = APIRouter(prefix="/api")

UNITS = {MetricType.KWH_IMPORT.value: "kWh / 15min", MetricType.KW_DEMAND.value: "kW"}


@public_router.get("/health")
def health():
    return {"status": "ok"}


@router.get("/meta")
def meta():
    return {
        "metric_types": [{"value": m.value, "unit": UNITS[m.value]} for m in MetricType],
        "vee_statuses": [s.value for s in VeeStatus],
        "audit_actions": [a.value for a in AuditAction],
        "edit_actions": [a.value for a in EditAction],
        "reason_codes": [{"code": k, "label": v} for k, v in REASON_CODES.items()],
        "system_reason_codes": [{"code": k, "label": v} for k, v in SYSTEM_REASON_CODES.items()],
        "quality_flags": [{"name": f.name, "bit": int(f), "label": FLAG_LABELS[f.name]} for f in ALL_FLAGS],
        "anomaly_flags": [f.name for f in ANOMALY_FLAGS],
        "rules": {
            "flatline_min_intervals": FLATLINE_MIN_INTERVALS,
            "spike_ratio": SPIKE_RATIO,
            "spike_lookback_intervals": SPIKE_LOOKBACK_INTERVALS,
            "kwh_range_tolerance": KWH_RANGE_TOLERANCE,
            "max_linear_intervals": MAX_LINEAR_INTERVALS,
            "like_day_max_days": LIKE_DAY_MAX_DAYS,
        },
    }


@router.get("/meters", response_model=list[MeterOut])
def list_meters(db: Session = Depends(get_db)):
    return list(db.scalars(select(Meter).order_by(Meter.is_main_meter.desc(), Meter.meter_id)))


@router.get("/workspace")
def workspace(db: Session = Depends(get_db)):
    """What the VEE tables currently hold: generated demo data or imported data."""
    # the automatic import can add many a day
    imports = list(db.scalars(select(DataImport).order_by(DataImport.created_at.desc()).limit(50)))
    return {
        "demo": not imports,
        "import_count": db.scalar(select(func.count()).select_from(DataImport)),
        "open_conflicts": db.scalar(
            select(func.count()).select_from(BackfillConflict).where(BackfillConflict.status == ConflictStatus.OPEN.value)
        ),
        "pending_closings": db.scalar(
            select(func.count()).select_from(MonthClosing).where(MonthClosing.status == ClosingStatus.SUBMITTED.value)
        ),
        "imports": [
            {"import_id": i.import_id, "created_at": i.created_at, "run_id": i.run_id,
             "source_name": i.source_name, "actor_id": i.actor_id, "result": i.result}
            for i in imports
        ],
    }


@router.get("/kpi", response_model=KpiOut)
def kpi(meter_id: str | None = None, metric_type: MetricType | None = None, db: Session = Depends(get_db)):
    return compute_kpi(db, meter_id, metric_type.value if metric_type else None)


@router.get("/exceptions", response_model=list[ExceptionEvent])
def exceptions(
    meter_id: str | None = None,
    metric_type: MetricType | None = None,
    anomaly: str | None = Query(None, description="e.g. FLATLINE"),
    status: list[VeeStatus] | None = Query(None),
    db: Session = Depends(get_db),
):
    statuses = tuple(s.value for s in status) if status else QUEUE_STATUSES
    events = build_events(db, meter_id, metric_type.value if metric_type else None, statuses)
    if anomaly:
        events = [e for e in events if anomaly in e.anomalies]
    return events


@router.get("/telemetry", response_model=TelemetrySeries)
def telemetry(
    meter_id: str,
    metric_type: MetricType,
    start: datetime | None = None,
    end: datetime | None = None,
    db: Session = Depends(get_db),
):
    meter = db.get(Meter, meter_id)
    if meter is None:
        raise HTTPException(404, f"meter {meter_id} not found")
    mt = metric_type.value
    raw = {p.time: p for p in derive_raw_series(db, meter_id, mt)}
    stmt = select(TelemetryEffective).where(
        TelemetryEffective.meter_id == meter_id, TelemetryEffective.metric_type == mt
    )
    if start:
        stmt = stmt.where(TelemetryEffective.time >= start)
    if end:
        stmt = stmt.where(TelemetryEffective.time <= end)
    points = []
    for r in db.scalars(stmt.order_by(TelemetryEffective.time)):
        rp = raw.get(r.time)
        points.append(TelemetryPoint(
            time=r.time,
            raw_value=rp.value if rp else None,
            raw_register=rp.register if rp else None,
            value=r.value, vee_status=r.vee_status, quality_code=r.quality_code,
            flags=decode(r.quality_code), version=r.version,
        ))
    return TelemetrySeries(meter=MeterOut.model_validate(meter), metric_type=mt, unit=UNITS[mt], points=points)


@router.get("/audit", response_model=list[AuditOut])
def audit(
    meter_id: str | None = None,
    metric_type: MetricType | None = None,
    start: datetime | None = Query(None, description="filter on target_time"),
    end: datetime | None = None,
    limit: int = Query(2000, le=10000),
    db: Session = Depends(get_db),
):
    stmt = select(TelemetryAuditLog)
    if meter_id:
        stmt = stmt.where(TelemetryAuditLog.meter_id == meter_id)
    if metric_type:
        stmt = stmt.where(TelemetryAuditLog.metric_type == metric_type.value)
    if start:
        stmt = stmt.where(TelemetryAuditLog.target_time >= start)
    if end:
        stmt = stmt.where(TelemetryAuditLog.target_time <= end)
    stmt = stmt.order_by(TelemetryAuditLog.created_at.desc(), TelemetryAuditLog.audit_id.desc()).limit(limit)
    return list(db.scalars(stmt))


@router.post("/vee/validate", dependencies=[Depends(require_operator)])
def validate(db: Session = Depends(get_db)):
    result = run_validation(db)
    db.commit()
    return result


@router.post("/vee/estimate", dependencies=[Depends(require_operator)])
def estimate(req: EstimateRequest | None = None, db: Session = Depends(get_db)):
    req = req or EstimateRequest()
    result = run_auto_estimation(db, req.meter_id, req.metric_type.value if req.metric_type else None)
    db.commit()
    return result


@router.post("/edits", response_model=EditResult)
def edit(req: EditRequest, user: User = Depends(require_operator), db: Session = Depends(get_db)):
    try:
        result = apply_edit(db, req, user.username)
        db.commit()
        return result
    except Exception:
        db.rollback()
        raise


@router.post("/admin/reset")
def reset(
    auto_estimate: bool = False, rng_seed: int = 42, force: bool = False,
    user: User = Depends(require_admin), db: Session = Depends(get_db),
):
    """Wipe everything, regenerate mock data, run validation (and optionally estimation).
    Refuses to wipe imported data (and its audit trail) unless `force` is set."""
    from seed_data import reset_database, seed

    has_imports = db.scalar(select(DataImport).limit(1)) is not None
    if has_imports and not force:
        raise HTTPException(409, "目前是匯入的資料，重置會永久刪除原始資料與稽核紀錄；確定要刪除請帶 force=true")
    log_event(db, "DATA_RESET", user.username, user.username, "imported data" if has_imports else "demo data")
    db.commit()
    db.close()
    reset_database()
    with SessionLocal() as db:
        seeded = seed(db, rng_seed=rng_seed)
        db.commit()
        validation = run_validation(db)
        db.commit()
        estimation = None
        if auto_estimate:
            estimation = run_auto_estimation(db)
            db.commit()
    return {"seed": seeded.as_dict(), "validation": validation, "estimation": estimation}
