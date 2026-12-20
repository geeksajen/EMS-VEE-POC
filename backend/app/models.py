"""ORM schema.

Designed with PostgreSQL / TimescaleDB in mind (see ../schema_postgres.sql):
* every time column is UTC; `time` leads the natural key of time-series tables
  so they can become hypertables partitioned on `time`;
* telemetry_raw and telemetry_audit_log are append-only. On SQLite this is
  enforced with BEFORE UPDATE / BEFORE DELETE triggers (in PostgreSQL: REVOKE
  UPDATE, DELETE + a trigger, the same idea);
* telemetry_effective is the only mutable table (the "golden record"); every
  mutation bumps `version` and writes one audit row.
"""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import (
    DDL,
    BigInteger,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    JSON,
    Index,
    Integer,
    String,
    Text,
    TypeDecorator,
    event,
)
from sqlalchemy.orm import Mapped, mapped_column

from .database import Base


class UTCDateTime(TypeDecorator):
    """Stores naive UTC (SQLite has no tz type) and always returns aware UTC."""

    impl = DateTime
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        if value.tzinfo is None:
            return value
        return value.astimezone(timezone.utc).replace(tzinfo=None)

    def process_result_value(self, value, dialect):
        if value is None:
            return None
        return value.replace(tzinfo=timezone.utc)


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Meter(Base):
    __tablename__ = "meters"

    meter_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(128))
    site: Mapped[str] = mapped_column(String(64), default="HQ")
    max_rated_kw: Mapped[float] = mapped_column(Float)
    is_main_meter: Mapped[bool] = mapped_column(Boolean, default=False)
    parent_meter_id: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("meters.meter_id"), nullable=True
    )
    ct_ratio: Mapped[float] = mapped_column(Float, default=1.0)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class TelemetryRaw(Base):
    """Write-once landing table. Re-delivered readings are new rows with a later
    ingested_at – the latest ingestion wins when building the effective record."""

    __tablename__ = "telemetry_raw"

    time: Mapped[datetime] = mapped_column(UTCDateTime, primary_key=True)
    meter_id: Mapped[str] = mapped_column(String(64), ForeignKey("meters.meter_id"), primary_key=True)
    metric_type: Mapped[str] = mapped_column(String(32), primary_key=True)
    ingested_at: Mapped[datetime] = mapped_column(UTCDateTime, primary_key=True, default=utcnow)
    raw_value: Mapped[float | None] = mapped_column(Float, nullable=True)

    __table_args__ = (Index("ix_raw_series_time", "meter_id", "metric_type", "time"),)


class TelemetryEffective(Base):
    """Golden record: exactly one row per (meter, metric, interval) on the
    expected 15-min grid – including intervals that never arrived."""

    __tablename__ = "telemetry_effective"

    time: Mapped[datetime] = mapped_column(UTCDateTime, primary_key=True)
    meter_id: Mapped[str] = mapped_column(String(64), ForeignKey("meters.meter_id"), primary_key=True)
    metric_type: Mapped[str] = mapped_column(String(32), primary_key=True)
    value: Mapped[float | None] = mapped_column(Float, nullable=True)
    vee_status: Mapped[str] = mapped_column(String(24), index=True)
    quality_code: Mapped[int] = mapped_column(Integer, default=0)
    version: Mapped[int] = mapped_column(Integer, default=1)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    __table_args__ = (
        Index("ix_eff_series_time", "meter_id", "metric_type", "time"),
        Index("ix_eff_status", "vee_status", "meter_id"),
    )


class TelemetryAuditLog(Base):
    __tablename__ = "telemetry_audit_log"

    audit_id: Mapped[int] = mapped_column(
        BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True
    )
    meter_id: Mapped[str] = mapped_column(String(64), ForeignKey("meters.meter_id"))
    metric_type: Mapped[str] = mapped_column(String(32))
    target_time: Mapped[datetime] = mapped_column(UTCDateTime)
    version: Mapped[int] = mapped_column(Integer)
    action_type: Mapped[str] = mapped_column(String(24))
    old_value: Mapped[float | None] = mapped_column(Float, nullable=True)
    new_value: Mapped[float | None] = mapped_column(Float, nullable=True)
    old_status: Mapped[str] = mapped_column(String(24))
    new_status: Mapped[str] = mapped_column(String(24))
    reason_code: Mapped[str] = mapped_column(String(48))
    comment: Mapped[str] = mapped_column(Text)
    actor_id: Mapped[str] = mapped_column(String(64))
    batch_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    __table_args__ = (
        Index("ix_audit_series_time", "meter_id", "metric_type", "target_time"),
        Index("ix_audit_created", "created_at"),
    )


class HealthCheckRun(Base):
    """A saved data health check (read-only diagnosis of an uploaded CSV).
    Independent of the VEE tables: resetting the VEE mock data keeps these."""

    __tablename__ = "healthcheck_runs"

    run_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, index=True)
    source_name: Mapped[str] = mapped_column(String(255))
    params: Mapped[dict] = mapped_column(JSON)
    summary: Mapped[dict] = mapped_column(JSON)
    result: Mapped[dict] = mapped_column(JSON)


VEE_TABLES = [Meter.__table__, TelemetryRaw.__table__, TelemetryEffective.__table__, TelemetryAuditLog.__table__]


# ---- Immutability guards (SQLite) -------------------------------------------
def _immutable_triggers(table: str) -> list[DDL]:
    return [
        DDL(
            f"CREATE TRIGGER IF NOT EXISTS trg_{table}_no_update BEFORE UPDATE ON {table} "
            f"BEGIN SELECT RAISE(ABORT, '{table} is append-only: UPDATE not allowed'); END;"
        ),
        DDL(
            f"CREATE TRIGGER IF NOT EXISTS trg_{table}_no_delete BEFORE DELETE ON {table} "
            f"BEGIN SELECT RAISE(ABORT, '{table} is append-only: DELETE not allowed'); END;"
        ),
    ]


for _model in (TelemetryRaw, TelemetryAuditLog):
    for _ddl in _immutable_triggers(_model.__tablename__):
        event.listen(_model.__table__, "after_create", _ddl.execute_if(dialect="sqlite"))
