"""Editing: human actions on a single point or a time range.

Every action requires reason_code + comment (enforced in schemas.EditRequest)
and is written through ledger.apply_change, i.e. one audit row per point.
"""
from __future__ import annotations

import uuid

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import BackfillConflict, Meter, utcnow
from ..quality import ANOMALY_MASK, AuditAction, ConflictStatus, EditAction, MetricType, Quality, VeeStatus
from ..schemas import EditRequest, EditResult, SkippedPoint
from .allocation import CannotAllocate, allocate, find_outages
from .day_types import load_day_types
from .estimation import estimate_quality, like_day_value, linear_values
from .freeze import frozen_months
from .ledger import apply_change
from .rules import load_rules
from .series import derive_raw_series, load_effective


def apply_edit(db: Session, req: EditRequest, actor: str) -> EditResult:
    if db.get(Meter, req.meter_id) is None:
        raise HTTPException(404, f"meter {req.meter_id} not found")
    metric = req.metric_type.value
    rows = load_effective(db, req.meter_id, metric)
    idx = [k for k, r in enumerate(rows) if req.start_time <= r.time <= req.end_time]
    if not idx:
        raise HTTPException(422, "no telemetry_effective points in the selected range")
    i0, i1 = idx[0], idx[-1]
    frozen = frozen_months(db)
    for k in idx:
        frozen.check(rows[k].time)

    now = utcnow()
    batch = str(uuid.uuid4())
    skipped: list[SkippedPoint] = []
    updated = 0
    touched = set()

    def write(k: int, value: float, status: VeeStatus, code: int, action: AuditAction, comment: str) -> None:
        nonlocal updated
        audit = apply_change(
            db, rows[k], new_value=value, new_status=status, quality_code=code, action=action,
            reason_code=req.reason_code, comment=comment, actor_id=actor, batch_id=batch, now=now,
        )
        if audit is None:
            skipped.append(SkippedPoint(time=rows[k].time, reason="no change"))
        else:
            updated += 1
            touched.add(rows[k].time)

    if req.action in (EditAction.ACCEPT_RAW, EditAction.MANUAL_OVERRIDE):
        raw = {p.time: p.value for p in derive_raw_series(db, req.meter_id, metric)}

    if req.action == EditAction.ACCEPT_RAW:
        for k in idx:
            rv = raw.get(rows[k].time)
            if rv is None:
                skipped.append(SkippedPoint(time=rows[k].time, reason="no raw reading to accept"))
                continue
            code = (rows[k].quality_code & ANOMALY_MASK) | Quality.MANUAL_ACCEPT
            write(k, rv, VeeStatus.RAW_VALID, code, AuditAction.MANUAL_ACCEPT,
                  f"[核准原始值] {req.comment}")

    elif req.action == EditAction.ESTIMATE_LINEAR:
        lin = linear_values(rows, i0, i1)
        if lin is None:
            raise HTTPException(422, "linear interpolation needs a usable point on both sides of the range")
        values, note = lin
        for k in idx:
            write(k, values[k], VeeStatus.ESTIMATED,
                  estimate_quality(rows[k].quality_code, Quality.EST_LINEAR),
                  AuditAction.MANUAL_EDIT, f"[線性內插] {req.comment}（{note}）")

    elif req.action == EditAction.ESTIMATE_LIKE_DAY:
        by_time, days = {r.time: r for r in rows}, load_day_types(db)
        for k in idx:
            ld = like_day_value(by_time, rows[k].time, days)
            if ld is None:
                skipped.append(SkippedPoint(time=rows[k].time, reason="no like-day reference available"))
                continue
            write(k, ld.value, VeeStatus.ESTIMATED,
                  estimate_quality(rows[k].quality_code, Quality.EST_LIKE_DAY),
                  AuditAction.MANUAL_EDIT,
                  f"[同類日平均] {req.comment}（參考日 {', '.join(ld.dates)}）")

    elif req.action == EditAction.ESTIMATE_ALLOCATE:
        if req.metric_type != MetricType.KWH_IMPORT:
            raise HTTPException(422, "只有 kWh 有累積讀數，可以依電錶總量分攤")
        index = {r.time: k for k, r in enumerate(rows)}
        selected = {rows[k].time for k in idx}
        rules, days = load_rules(db, req.meter_id), load_day_types(db)
        outages = [o for o in find_outages((p.time, p.value) for p in derive_raw_series(db, req.meter_id, metric))
                   if selected & set(o.times)]
        if not outages:
            raise HTTPException(422, "選取的範圍內沒有已恢復的斷線，沒有總量可以分攤")
        for o in outages:
            free = selected & set(o.times)
            try:
                share = allocate(o, free, rows, index, rules, days)
            except CannotAllocate as e:
                raise HTTPException(422, str(e)) from e
            for t, v in share.values.items():
                write(index[t], v, VeeStatus.ESTIMATED,
                      estimate_quality(rows[index[t]].quality_code, Quality.EST_ALLOCATED),
                      AuditAction.MANUAL_EDIT, f"[依電錶總量分攤] {req.comment}（{share.note}）")
            selected -= free
        skipped += [SkippedPoint(time=t, reason="不在斷線範圍內") for t in sorted(selected)]

    elif req.action == EditAction.MANUAL_OVERRIDE:
        for k in idx:
            row = rows[k]
            if req.value is not None:
                new, tag, extra = req.value, "[手動覆寫]", Quality.MANUAL_OVERRIDE
            else:
                base = raw.get(row.time) if req.scale_base == "RAW" else row.value
                if base is None:
                    skipped.append(SkippedPoint(
                        time=row.time,
                        reason=f"no {'raw' if req.scale_base == 'RAW' else 'current'} value to scale"))
                    continue
                new = base * req.scale_factor
                tag = f"[係數 x{req.scale_factor:g} on {req.scale_base}]"
                extra = Quality.MANUAL_OVERRIDE | Quality.MANUAL_SCALED
            code = (row.quality_code & ANOMALY_MASK) | extra
            write(k, new, VeeStatus.EDITED, code, AuditAction.MANUAL_EDIT, f"{tag} {req.comment}")

    # editing an interval also answers the question whether to take its late reading
    open_conflicts = db.scalars(
        select(BackfillConflict).where(
            BackfillConflict.meter_id == req.meter_id, BackfillConflict.metric_type == metric,
            BackfillConflict.time >= req.start_time, BackfillConflict.time <= req.end_time,
            BackfillConflict.status == ConflictStatus.OPEN.value,
        )
    )
    for c in open_conflicts:
        if c.time in touched:
            c.status, c.resolved_at, c.resolved_by, c.comment = ConflictStatus.EDITED.value, now, actor, req.comment
    db.flush()
    return EditResult(batch_id=batch, action=req.action.value, selected=len(idx), updated=updated, skipped=skipped)
