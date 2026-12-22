"""The single write path for telemetry_effective.

Every mutation of the golden record goes through `apply_change`, which bumps
the row version and appends exactly one telemetry_audit_log row in the same
transaction. Nothing else in the code base updates telemetry_effective.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy.orm import Session

from ..models import TelemetryAuditLog, TelemetryEffective
from ..quality import AuditAction, VeeStatus
from . import freeze  # noqa: F401 - its flush guard refuses changes to closed months

VALUE_EPS = 1e-6


def apply_change(
    db: Session,
    row: TelemetryEffective,
    *,
    new_value: float | None,
    new_status: VeeStatus,
    quality_code: int,
    action: AuditAction,
    reason_code: str,
    comment: str,
    actor_id: str,
    batch_id: str,
    now: datetime,
) -> TelemetryAuditLog | None:
    """Apply one change. Returns None (and writes nothing) when it is a no-op."""
    if new_value is not None:
        new_value = round(new_value, 4)
    same_value = (
        (row.value is None and new_value is None)
        or (row.value is not None and new_value is not None and abs(row.value - new_value) < VALUE_EPS)
    )
    if same_value and row.vee_status == new_status.value and row.quality_code == quality_code:
        return None

    old_value, old_status = row.value, row.vee_status
    row.value = new_value
    row.vee_status = new_status.value
    row.quality_code = int(quality_code)
    row.version += 1
    row.updated_at = now

    audit = TelemetryAuditLog(
        meter_id=row.meter_id,
        metric_type=row.metric_type,
        target_time=row.time,
        version=row.version,
        action_type=action.value,
        old_value=old_value,
        new_value=new_value,
        old_status=old_status,
        new_status=new_status.value,
        reason_code=reason_code,
        comment=comment,
        actor_id=actor_id,
        batch_id=batch_id,
        created_at=now,
    )
    db.add(audit)
    return audit
