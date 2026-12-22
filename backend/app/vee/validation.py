"""Validation: scan telemetry_raw, flag anomalies, seed telemetry_effective.

Rules (per series, on VEE units; thresholds per meter, see vee.rules):
  MISSING         no reading for an expected interval
  NEGATIVE_DELTA  kWh interval energy < 0 (rollover / meter exchange)
  OUT_OF_RANGE    kW > max_rated_kw or kW < 0; interval kWh > rated * 0.25h * tolerance
  FLATLINE        >= N consecutive bit-identical non-zero kW (or zero kWh deltas)
  SPIKE           first reading after a gap: kW > ratio x median(last valid readings);
                  kWh delta always (it spans every interval of the outage)

Validation is incremental and idempotent: only grid points that have no
effective row yet are inserted, so human edits are never overwritten by a
re-run. Late data arriving through an import is handled separately, see
`validate_imported_series`. A point with any anomaly bit becomes FAILED_UNRESOLVED with value NULL
(a suspect reading must never masquerade as usable data in the golden record).
"""
from __future__ import annotations

import uuid
from datetime import datetime
from statistics import median

from sqlalchemy import insert, select
from sqlalchemy.orm import Session

from ..config import SPIKE_LOOKBACK_INTERVALS, SYSTEM_ACTOR
from ..models import BackfillConflict, TelemetryAuditLog, TelemetryEffective, utcnow
from ..quality import ANOMALY_MASK, PROVENANCE_MASK, AuditAction, ConflictStatus, MetricType, Quality, VeeStatus
from .allocation import find_outages
from .freeze import frozen_months
from .ledger import VALUE_EPS, apply_change
from .rules import Rules, load_rules
from .series import RawPoint, derive_raw_series, global_end, load_effective, series_keys

EPS = 1e-9


def evaluate(points: list[RawPoint], metric_type: str, rules: Rules) -> list[int]:
    """Return a quality bitmask per point (pure function – easy to unit test)."""
    is_kwh = metric_type == MetricType.KWH_IMPORT.value
    codes = [0] * len(points)

    # Point rules
    for i, p in enumerate(points):
        if p.value is None:
            codes[i] |= Quality.MISSING
            continue
        if is_kwh:
            if p.value < -EPS:
                codes[i] |= Quality.NEGATIVE_DELTA
            elif p.value > rules.kwh_limit:
                codes[i] |= Quality.OUT_OF_RANGE
        else:
            if p.value > rules.rated_kw or p.value < -EPS:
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
        if 0 < rules.flatline_min_intervals <= run and frozen:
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
            if base > EPS and p.value > rules.spike_ratio * base:
                codes[i] |= Quality.SPIKE
    return codes


def run_validation(db: Session) -> dict:
    end = global_end(db)
    if end is None:
        return {"series": 0, "inserted": 0, "flagged": 0}
    inserted = flagged = 0
    keys = series_keys(db)
    for meter_id, metric_type in keys:
        points = derive_raw_series(db, meter_id, metric_type, end)
        codes = _codes(db, meter_id, metric_type, points)
        n, bad = _insert_new(db, meter_id, metric_type, points, codes)
        inserted += n
        flagged += bad
    db.flush()
    return {"series": len(keys), "inserted": inserted, "flagged": flagged}


def _insert_new(
    db: Session, meter_id: str, metric_type: str, points: list[RawPoint], codes: list[int]
) -> tuple[int, int]:
    """Create effective rows for grid points that have none. Returns (inserted, flagged).
    Closed months get no new rows; validating again after a reopening adds them."""
    frozen = frozen_months(db)
    existing = set(
        db.scalars(
            select(TelemetryEffective.time).where(
                TelemetryEffective.meter_id == meter_id,
                TelemetryEffective.metric_type == metric_type,
            )
        )
    )
    now = utcnow()
    rows = [
        dict(
            time=p.time,
            meter_id=meter_id,
            metric_type=metric_type,
            value=None if code else p.value,
            vee_status=(VeeStatus.FAILED_UNRESOLVED if code else VeeStatus.RAW_VALID).value,
            quality_code=int(code),
            version=1,
            updated_at=now,
        )
        for p, code in zip(points, codes)
        if p.time not in existing and not frozen.covers(p.time)
    ]
    if rows:
        db.execute(insert(TelemetryEffective), rows)
    return len(rows), sum(1 for r in rows if r["quality_code"])


Judged = dict[datetime, tuple[float | None, int]]


def judge_raw(db: Session, meter_id: str, metric_type: str, end: datetime | None = None) -> Judged:
    """What the raw data alone says: {time: (value, anomaly bits)}."""
    points = derive_raw_series(db, meter_id, metric_type, end)
    return {p.time: (p.value, code) for p, code in zip(points, _codes(db, meter_id, metric_type, points))}


def _codes(db: Session, meter_id: str, metric_type: str, points: list[RawPoint]) -> list[int]:
    return [int(c) for c in evaluate(points, metric_type, load_rules(db, meter_id))]


def _decided_by_people(db: Session, meter_id: str, metric_type: str) -> set[datetime]:
    A = TelemetryAuditLog
    return set(db.scalars(select(A.target_time).where(
        A.meter_id == meter_id, A.metric_type == metric_type,
        A.action_type.in_([AuditAction.MANUAL_EDIT.value, AuditAction.MANUAL_ACCEPT.value]),
    )))


def _same(a: float | None, b: float | None) -> bool:
    return a is b if a is None or b is None else abs(a - b) <= VALUE_EPS


def validate_imported_series(
    db: Session, meter_id: str, metric_type: str, *, before: Judged, file_end: datetime, source: str, import_id: str
) -> dict:
    """Validate one series right after new raw rows were appended to it.
    `before` is judge_raw() from just before that.

    New intervals are inserted as usual. Existing intervals are re-evaluated,
    because late data can fill a gap (and, for a register, also corrects the
    delta right after that gap):

      unresolved / auto-estimated, now valid   -> replaced by the reading (AUTO_BACKFILL)
      unresolved / auto-estimated, still bad   -> only the anomaly bits are refreshed
      auto-allocated, but the outage changed   -> unresolved again: its share is wrong
      decided by a person, or already valid    -> never overwritten; a disagreement
                                                  becomes a BackfillConflict to decide
      auto-estimated in a closed month, now valid -> also a BackfillConflict

    The grid ends at the end of the imported file (or of this series, if
    later), not at the global end: a file that covers only some meters must not
    make the others look disconnected.
    """
    points = derive_raw_series(db, meter_id, metric_type)
    last = max((p.time for p in points if p.value is not None or p.register is not None), default=file_end)
    points = derive_raw_series(db, meter_id, metric_type, max(file_end, last))
    codes = _codes(db, meter_id, metric_type, points)

    rows = load_effective(db, meter_id, metric_type)
    inserted, flagged = _insert_new(db, meter_id, metric_type, points, codes)
    stats = {"inserted": inserted, "flagged": flagged, "backfilled": 0, "conflicts": 0, "reopened": 0}
    if not rows:
        return stats

    manual = _decided_by_people(db, meter_id, metric_type)
    latest_conflict = {
        c.time: c for c in db.scalars(
            select(BackfillConflict)
            .where(BackfillConflict.meter_id == meter_id, BackfillConflict.metric_type == metric_type)
            .order_by(BackfillConflict.conflict_id)
        )
    }
    fresh: Judged = {p.time: (p.value, code) for p, code in zip(points, codes)}
    was_in, now_in = (
        {t: o for o in find_outages((t, j[t][0]) for t in sorted(j)) for t in o.times} for j in (before, fresh))
    batch, now = str(uuid.uuid4()), utcnow()
    frozen = frozen_months(db)
    for row in rows:
        if row.time not in fresh:
            continue
        value, code = fresh[row.time]
        known = row.quality_code & ANOMALY_MASK
        # an estimate that is part of closed figures is as fixed as a person's value
        fixed_estimate = row.vee_status == VeeStatus.ESTIMATED.value and frozen.covers(row.time)
        if fixed_estimate and row.time not in manual and code:
            continue  # the late reading is no better than what was estimated
        if row.time in manual or fixed_estimate or row.vee_status == VeeStatus.RAW_VALID.value:
            old = latest_conflict.get(row.time)
            if row.time in manual or fixed_estimate:
                # A person's value may differ from raw on purpose, so it is only
                # questioned when the raw data itself changed.
                was_value, was_code = before.get(row.time, (None, int(Quality.MISSING)))
                if _same(value, was_value) and code == was_code:
                    continue
                agrees = _same(value, row.value) and code == 0
            else:
                agrees = _same(value, row.value) and code == known
            asked = old is not None and _same(value, old.incoming_value) and code == old.incoming_code
            if not agrees and asked and old.status in (ConflictStatus.OPEN.value, ConflictStatus.KEPT.value):
                continue  # still waiting, or already decided for exactly this reading
            if old is not None and old.status == ConflictStatus.OPEN.value:
                old.status, old.resolved_at, old.resolved_by = ConflictStatus.SUPERSEDED.value, now, SYSTEM_ACTOR
            if not agrees:
                db.add(BackfillConflict(
                    created_at=now, import_id=import_id, meter_id=meter_id, metric_type=metric_type, time=row.time,
                    current_value=row.value, current_status=row.vee_status,
                    incoming_value=value, incoming_code=code, status=ConflictStatus.OPEN.value,
                ))
                stats["conflicts"] += 1
            continue
        reopened = bool(code and row.quality_code & Quality.EST_ALLOCATED and was_in.get(row.time) != now_in.get(row.time))
        if reopened:
            new_value, status, quality = None, VeeStatus.FAILED_UNRESOLVED, code
        elif code == 0:
            new_value, status, quality = value, VeeStatus.RAW_VALID, 0
        elif code != known:
            new_value, status = row.value, VeeStatus(row.vee_status)
            quality = (row.quality_code & PROVENANCE_MASK) | code
        else:
            continue
        audit = apply_change(
            db, row, new_value=new_value, new_status=status, quality_code=quality,
            action=AuditAction.BACKFILL, reason_code="AUTO_BACKFILL",
            comment=f"補傳資料後{'斷線範圍改變，需重新分攤' if reopened else '重新驗證'}；來源 {source}", actor_id=SYSTEM_ACTOR, batch_id=batch, now=now,
        )
        stats["backfilled"] += int(audit is not None and code == 0)
        stats["reopened"] += int(reopened)
    return stats


def revalidate(db: Session, meter_id: str, *, actor: str, why: str) -> dict:
    """Judge the existing intervals of a meter again after its thresholds changed.

      valid, now suspicious              -> unresolved
      unresolved / estimated, now valid  -> the reading
      suspicious for another reason      -> only the anomaly bits change
      decided by a person, waiting for or kept in a backfill decision,
      or in a closed month               -> left alone ("protected")
    """
    stats = {"flagged": 0, "cleared": 0, "reclassified": 0, "protected": 0}
    frozen = frozen_months(db)
    batch, now = str(uuid.uuid4()), utcnow()
    C = BackfillConflict
    for mid, metric_type in series_keys(db):
        if mid != meter_id:
            continue
        rows = load_effective(db, meter_id, metric_type)
        if not rows:
            continue
        judged = judge_raw(db, meter_id, metric_type, rows[-1].time)
        protected = _decided_by_people(db, meter_id, metric_type) | set(db.scalars(select(C.time).where(
            C.meter_id == meter_id, C.metric_type == metric_type,
            C.status.in_([ConflictStatus.OPEN.value, ConflictStatus.KEPT.value]))))
        for row in rows:
            known = row.quality_code & ANOMALY_MASK
            value, code = judged.get(row.time, (None, known))
            if code == known:
                continue
            if row.time in protected or frozen.covers(row.time):
                stats["protected"] += 1
                continue
            if code == 0:
                new_value, status, quality, kind = value, VeeStatus.RAW_VALID, 0, "cleared"
            elif row.vee_status == VeeStatus.RAW_VALID.value:
                new_value, status, quality, kind = None, VeeStatus.FAILED_UNRESOLVED, code, "flagged"
            else:
                new_value, status, kind = row.value, VeeStatus(row.vee_status), "reclassified"
                quality = (row.quality_code & PROVENANCE_MASK) | code
            apply_change(
                db, row, new_value=new_value, new_status=status, quality_code=quality,
                action=AuditAction.REVALIDATE, reason_code="RULES_CHANGED", comment=f"規則變更：{why}",
                actor_id=actor, batch_id=batch, now=now,
            )
            stats[kind] += 1
    return stats
