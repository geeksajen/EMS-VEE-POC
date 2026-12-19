"""Validation: scan telemetry_raw, flag anomalies, seed telemetry_effective.

Rules (per series, on VEE units):
  MISSING         no reading for an expected interval
  NEGATIVE_DELTA  kWh interval energy < 0 (rollover / meter exchange)
  OUT_OF_RANGE    kW > max_rated_kw or kW < 0; interval kWh > rated * 0.25h * tolerance
  FLATLINE        >= N consecutive bit-identical non-zero kW (or zero kWh deltas)
  SPIKE           first reading after a gap: kW > ratio x median(last valid readings);
                  kWh delta always (it spans every interval of the outage)

Validation is incremental and idempotent: only grid points that have no
effective row yet are inserted, so human edits are never overwritten by a
re-run. A point with any anomaly bit becomes FAILED_UNRESOLVED with value NULL
(a suspect reading must never masquerade as usable data in the golden record).
"""
from __future__ import annotations

from statistics import median

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import (
    FLATLINE_MIN_INTERVALS,
    KWH_RANGE_TOLERANCE,
    SPIKE_LOOKBACK_INTERVALS,
    SPIKE_RATIO,
)
from ..models import Meter, TelemetryEffective, utcnow
from ..quality import MetricType, Quality, VeeStatus
from .series import RawPoint, derive_raw_series, global_end, series_keys

EPS = 1e-9


def evaluate(points: list[RawPoint], metric_type: str, rated_kw: float) -> list[int]:
    """Return a quality bitmask per point (pure function – easy to unit test)."""
    is_kwh = metric_type == MetricType.KWH_IMPORT.value
    codes = [0] * len(points)
    kwh_limit = rated_kw * 0.25 * KWH_RANGE_TOLERANCE

    # Point rules
    for i, p in enumerate(points):
        if p.value is None:
            codes[i] |= Quality.MISSING
            continue
        if is_kwh:
            if p.value < -EPS:
                codes[i] |= Quality.NEGATIVE_DELTA
            elif p.value > kwh_limit:
                codes[i] |= Quality.OUT_OF_RANGE
        else:
            if p.value > rated_kw or p.value < -EPS:
                codes[i] |= Quality.OUT_OF_RANGE

    # Flatline: runs of identical values (kW non-zero / kWh delta == 0)
    i = 0
    while i < len(points):
        v = points[i].value
        if v is None:
            i += 1
            continue
        j = i
        while j + 1 < len(points) and points[j + 1].value is not None and abs(points[j + 1].value - v) <= EPS:
            j += 1
        run = j - i + 1
        frozen = (abs(v) <= EPS) if is_kwh else (abs(v) > EPS)
        if run >= FLATLINE_MIN_INTERVALS and frozen:
            for k in range(i, j + 1):
                codes[k] |= Quality.FLATLINE
        i = j + 1

    # Spike right after a comm gap
    for i, p in enumerate(points):
        if p.value is None or p.gap_before < 1:
            continue
        if is_kwh:
            codes[i] |= Quality.SPIKE
            continue
        ref = [
            points[k].value
            for k in range(i - 1, -1, -1)
            if points[k].value is not None and codes[k] == 0
        ][:SPIKE_LOOKBACK_INTERVALS]
        if ref:
            base = median(ref)
            if base > EPS and p.value > SPIKE_RATIO * base:
                codes[i] |= Quality.SPIKE
    return codes


def run_validation(db: Session) -> dict:
    end = global_end(db)
    if end is None:
        return {"series": 0, "inserted": 0, "flagged": 0}
    meters = {m.meter_id: m for m in db.scalars(select(Meter))}
    inserted = flagged = 0
    now = utcnow()
    keys = series_keys(db)
    for meter_id, metric_type in keys:
        meter = meters[meter_id]
        points = derive_raw_series(db, meter_id, metric_type, end)
        codes = evaluate(points, metric_type, meter.max_rated_kw)
        existing = set(
            db.scalars(
                select(TelemetryEffective.time).where(
                    TelemetryEffective.meter_id == meter_id,
                    TelemetryEffective.metric_type == metric_type,
                )
            )
        )
        for p, code in zip(points, codes):
            if p.time in existing:
                continue
            bad = code != 0
            db.add(
                TelemetryEffective(
                    time=p.time,
                    meter_id=meter_id,
                    metric_type=metric_type,
                    value=None if bad else p.value,
                    vee_status=(VeeStatus.FAILED_UNRESOLVED if bad else VeeStatus.RAW_VALID).value,
                    quality_code=int(code),
                    version=1,
                    updated_at=now,
                )
            )
            inserted += 1
            flagged += int(bad)
    db.flush()
    return {"series": len(keys), "inserted": inserted, "flagged": flagged}
