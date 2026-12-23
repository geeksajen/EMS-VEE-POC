"""ORM schema.

Designed with PostgreSQL / TimescaleDB in mind (see ../schema_postgres.sql):
* every time column is UTC; `time` leads the natural key of time-series tables
  so they can become hypertables partitioned on `time`;
* telemetry_raw and telemetry_audit_log are append-only. On SQLite this is
  enforced with BEFORE UPDATE / BEFORE DELETE triggers, on PostgreSQL also
  against TRUNCATE;
* telemetry_effective is the only mutable table (the "golden record"); every
  mutation bumps `version` and writes one audit row.
"""
from __future__ import annotations

from datetime import date, datetime, timezone

from sqlalchemy import (
    DDL,
    BigInteger,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    JSON,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    TypeDecorator,
    event,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from .database import Base


class UTCDateTime(TypeDecorator):
    """Always returns aware UTC. PostgreSQL stores TIMESTAMPTZ; SQLite has no tz
    type and stores naive UTC."""

    impl = DateTime
    cache_ok = True

    def load_dialect_impl(self, dialect):
        return dialect.type_descriptor(DateTime(timezone=dialect.name == "postgresql"))

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        value = value.astimezone(timezone.utc)
        return value if dialect.name == "postgresql" else value.replace(tzinfo=None)

    def process_result_value(self, value, dialect):
        if value is None:
            return None
        return value.astimezone(timezone.utc) if value.tzinfo else value.replace(tzinfo=timezone.utc)


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Meter(Base):
    __tablename__ = "meters"

    meter_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(128))
    site: Mapped[str] = mapped_column(String(64), default="HQ")
    # NULL = rating unknown (no meter master supplied): range checks are skipped
    max_rated_kw: Mapped[float | None] = mapped_column(Float, nullable=True)
    is_main_meter: Mapped[bool] = mapped_column(Boolean, default=False)
    parent_meter_id: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("meters.meter_id"), nullable=True
    )
    ct_ratio: Mapped[float] = mapped_column(Float, default=1.0)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class MeterRules(Base):
    """Thresholds that differ from the site defaults (NULL = default), see vee.rules."""

    __tablename__ = "meter_rules"

    meter_id: Mapped[str] = mapped_column(String(64), ForeignKey("meters.meter_id"), primary_key=True)
    flatline_min_intervals: Mapped[int | None] = mapped_column(Integer, nullable=True)
    spike_ratio: Mapped[float | None] = mapped_column(Float, nullable=True)
    kwh_range_tolerance: Mapped[float | None] = mapped_column(Float, nullable=True)
    max_linear_intervals: Mapped[int | None] = mapped_column(Integer, nullable=True)
    updated_by: Mapped[str] = mapped_column(String(64))
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class BalanceNote(Base):
    """What a person decided about a main / sub-meter imbalance, see vee.balance.
    Never deleted, only revoked."""

    __tablename__ = "balance_notes"

    note_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    parent_meter_id: Mapped[str] = mapped_column(String(64), ForeignKey("meters.meter_id"))
    start_day: Mapped[date] = mapped_column(Date)
    end_day: Mapped[date] = mapped_column(Date)
    decision: Mapped[str] = mapped_column(String(16))  # BalanceDecision
    comment: Mapped[str] = mapped_column(Text)
    actor_id: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    revoked_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)


class BillingContract(Base):
    """Taipower contract behind a main meter, see billing.bill.Contract."""

    __tablename__ = "billing_contracts"

    meter_id: Mapped[str] = mapped_column(String(64), ForeignKey("meters.meter_id"), primary_key=True)
    plan: Mapped[str] = mapped_column(String(8))
    regular_kw: Mapped[float] = mapped_column(Float)
    semi_kw: Mapped[float] = mapped_column(Float, default=0.0)
    sat_kw: Mapped[float] = mapped_column(Float, default=0.0)
    offpeak_kw: Mapped[float] = mapped_column(Float, default=0.0)
    power_factor: Mapped[float | None] = mapped_column(Float, nullable=True)
    coefficient: Mapped[float] = mapped_column(Float, default=1.0)
    updated_by: Mapped[str] = mapped_column(String(64))
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class SetupSkip(Base):
    """A step of the guided setup that does not apply here, see app.setup."""

    __tablename__ = "setup_skips"

    step: Mapped[str] = mapped_column(String(16), primary_key=True)
    actor_id: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class CalendarDay(Base):
    """Local days that differ from Mon-Fri working, Sat-Sun off. Survives a data reset."""

    __tablename__ = "calendar_days"

    day: Mapped[date] = mapped_column(Date, primary_key=True)
    day_off: Mapped[bool] = mapped_column(Boolean)
    name: Mapped[str] = mapped_column(String(64), default="")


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


class HealthCheckSource(Base):
    """The uploaded CSV files of a health check (gzip), so a run can later be
    imported into VEE exactly as it was diagnosed. Deleted with its run."""

    __tablename__ = "healthcheck_sources"

    run_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("healthcheck_runs.run_id", ondelete="CASCADE"), primary_key=True
    )
    readings_gz: Mapped[bytes] = mapped_column(LargeBinary)
    meters_gz: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)


class DataImport(Base):
    """One row per CSV import into the VEE workspace. While this table is empty
    the workspace only holds generated demo data."""

    __tablename__ = "data_imports"

    import_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, index=True)
    run_id: Mapped[str] = mapped_column(String(36), index=True)  # no FK: survives deletion of the run
    source_name: Mapped[str] = mapped_column(String(255))
    actor_id: Mapped[str] = mapped_column(String(64))
    result: Mapped[dict] = mapped_column(JSON)


class AutomationSettings(Base):
    """One row (id 1): the watched folder and who gets mail, see app.automation."""

    __tablename__ = "automation_settings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    outage_hours: Mapped[int] = mapped_column(Integer, default=36)
    mail_every_hours: Mapped[int] = mapped_column(Integer, default=4)  # 0 = with every import
    recipients: Mapped[list] = mapped_column(JSON, default=list)
    site_url: Mapped[str] = mapped_column(String(255), default="")  # link in the mails
    mailed_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    mail_error: Mapped[str | None] = mapped_column(Text, nullable=True)  # of the last attempt


class AutoImportFile(Base):
    """One row per file taken from the watched folder."""

    __tablename__ = "auto_import_files"

    file_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, index=True)
    name: Mapped[str] = mapped_column(String(255))
    ok: Mapped[bool] = mapped_column(Boolean)
    message: Mapped[str] = mapped_column(Text)


class Alert(Base):
    """Something people should hear about by mail. Not tied to the VEE tables, so
    it survives a data reset."""

    __tablename__ = "alerts"

    alert_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, index=True)
    kind: Mapped[str] = mapped_column(String(16))  # AlertKind
    subject: Mapped[str] = mapped_column(String(255))  # OUTAGE: meter_id|metric_type
    message: Mapped[str] = mapped_column(Text)
    mailed_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    ended_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)  # OUTAGE: readings are back


class BackfillConflict(Base):
    """Late data that disagrees with a value the import may not overwrite
    (already valid, or decided by a person). Waits for somebody to choose."""

    __tablename__ = "backfill_conflicts"

    conflict_id: Mapped[int] = mapped_column(
        BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True
    )
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    import_id: Mapped[str] = mapped_column(String(36))
    meter_id: Mapped[str] = mapped_column(String(64), ForeignKey("meters.meter_id"))
    metric_type: Mapped[str] = mapped_column(String(32))
    time: Mapped[datetime] = mapped_column(UTCDateTime)
    # both sides as they were when the conflict was found, in VEE units
    current_value: Mapped[float | None] = mapped_column(Float, nullable=True)
    current_status: Mapped[str] = mapped_column(String(24))
    incoming_value: Mapped[float | None] = mapped_column(Float, nullable=True)
    incoming_code: Mapped[int] = mapped_column(Integer, default=0)  # validation findings on the late reading
    status: Mapped[str] = mapped_column(String(16), default="OPEN", index=True)
    resolved_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    resolved_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    comment: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (Index("ix_conflict_series_time", "meter_id", "metric_type", "time"),)


class MonthClosing(Base):
    """One round of closing a month, see reports.closing. The month owns the
    interval stamps in (start_time, end_time]."""

    __tablename__ = "month_closings"

    closing_id: Mapped[int] = mapped_column(
        BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True
    )
    month: Mapped[str] = mapped_column(String(7), index=True)  # YYYY-MM
    start_time: Mapped[datetime] = mapped_column(UTCDateTime)
    end_time: Mapped[datetime] = mapped_column(UTCDateTime)
    status: Mapped[str] = mapped_column(String(16))
    revision: Mapped[int | None] = mapped_column(Integer, nullable=True)  # 1, 2, ... once approved
    snapshot: Mapped[dict] = mapped_column(JSON)  # the monthly report as submitted
    submitted_by: Mapped[str] = mapped_column(String(64))
    submitted_at: Mapped[datetime] = mapped_column(UTCDateTime)
    submitted_comment: Mapped[str] = mapped_column(Text)
    decided_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    decided_comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    reopened_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    reopened_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    reopened_comment: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        Index(
            "uq_month_closings_active", "month", unique=True,
            sqlite_where=text("status IN ('SUBMITTED', 'LOCKED')"),
            postgresql_where=text("status IN ('SUBMITTED', 'LOCKED')"),
        ),
    )


class User(Base):
    """Accounts are deactivated, never deleted: audit rows refer to usernames."""

    __tablename__ = "users"

    username: Mapped[str] = mapped_column(String(64), primary_key=True)
    display_name: Mapped[str] = mapped_column(String(128))
    role: Mapped[str] = mapped_column(String(16))
    password_hash: Mapped[str] = mapped_column(String(255))
    must_change_password: Mapped[bool] = mapped_column(Boolean, default=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class AuthSession(Base):
    __tablename__ = "auth_sessions"

    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    username: Mapped[str] = mapped_column(String(64), ForeignKey("users.username"), index=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime, index=True)


class SecurityLog(Base):
    """Append-only: logins, account changes, data resets and month closings. Survives a reset."""

    __tablename__ = "security_log"

    log_id: Mapped[int] = mapped_column(
        BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True
    )
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    event: Mapped[str] = mapped_column(String(32))
    username: Mapped[str] = mapped_column(String(64))  # account concerned (no FK: failed logins)
    actor_id: Mapped[str] = mapped_column(String(64))
    detail: Mapped[str] = mapped_column(Text, default="")


VEE_TABLES = [
    Meter.__table__, TelemetryRaw.__table__, TelemetryEffective.__table__, TelemetryAuditLog.__table__,
    DataImport.__table__, BackfillConflict.__table__, MonthClosing.__table__, MeterRules.__table__,
    BalanceNote.__table__, BillingContract.__table__, SetupSkip.__table__,
]


# ---- Immutability guards ------------------------------------------------------
def _sqlite_triggers(table: str) -> list[DDL]:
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


def _postgres_triggers(table: str) -> list[DDL]:
    # "%%" because DDL() applies %-formatting; the function body needs a literal %
    return [
        DDL(
            "CREATE OR REPLACE FUNCTION forbid_mutation() RETURNS trigger LANGUAGE plpgsql AS $$ "
            "BEGIN RAISE EXCEPTION '%% is append-only: %% not allowed', TG_TABLE_NAME, TG_OP; END $$"
        ),
        DDL(
            f"CREATE TRIGGER trg_{table}_immutable BEFORE UPDATE OR DELETE OR TRUNCATE ON {table} "
            "FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation()"
        ),
    ]


APPEND_ONLY_TABLES = [TelemetryRaw.__table__, TelemetryAuditLog.__table__, SecurityLog.__table__]


def append_only_ddl(dialect: str) -> list[DDL]:
    make = _sqlite_triggers if dialect == "sqlite" else _postgres_triggers
    return [ddl for table in APPEND_ONLY_TABLES for ddl in make(table.name)]


for _table in APPEND_ONLY_TABLES:
    for _ddl in _sqlite_triggers(_table.name):
        event.listen(_table, "after_create", _ddl.execute_if(dialect="sqlite"))
    for _ddl in _postgres_triggers(_table.name):
        event.listen(_table, "after_create", _ddl.execute_if(dialect="postgresql"))
