"""Baseline: the schema as it was when versioning was introduced.

A frozen copy, deliberately not imported from app.models: it must keep
describing this version when the models move on. Tables that already exist are
left alone, which is how databases from before versioning are adopted.
"""
from alembic import op
import sqlalchemy as sa

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

TIME = sa.DateTime(timezone=True)
BIG_ID = sa.BigInteger().with_variant(sa.Integer(), "sqlite")
APPEND_ONLY = ("telemetry_raw", "telemetry_audit_log", "security_log")

schema = sa.MetaData()

sa.Table(
    "data_imports", schema,
    sa.Column("import_id", sa.String(length=36), nullable=False),
    sa.Column("created_at", TIME, nullable=False),
    sa.Column("run_id", sa.String(length=36), nullable=False),
    sa.Column("source_name", sa.String(length=255), nullable=False),
    sa.Column("actor_id", sa.String(length=64), nullable=False),
    sa.Column("result", sa.JSON(), nullable=False),
    sa.PrimaryKeyConstraint("import_id"),
    sa.Index("ix_data_imports_created_at", "created_at"),
    sa.Index("ix_data_imports_run_id", "run_id"),
)

sa.Table(
    "healthcheck_runs", schema,
    sa.Column("run_id", sa.String(length=36), nullable=False),
    sa.Column("created_at", TIME, nullable=False),
    sa.Column("source_name", sa.String(length=255), nullable=False),
    sa.Column("params", sa.JSON(), nullable=False),
    sa.Column("summary", sa.JSON(), nullable=False),
    sa.Column("result", sa.JSON(), nullable=False),
    sa.PrimaryKeyConstraint("run_id"),
    sa.Index("ix_healthcheck_runs_created_at", "created_at"),
)

sa.Table(
    "meters", schema,
    sa.Column("meter_id", sa.String(length=64), nullable=False),
    sa.Column("name", sa.String(length=128), nullable=False),
    sa.Column("site", sa.String(length=64), nullable=False),
    sa.Column("max_rated_kw", sa.Float(), nullable=True),
    sa.Column("is_main_meter", sa.Boolean(), nullable=False),
    sa.Column("parent_meter_id", sa.String(length=64), nullable=True),
    sa.Column("ct_ratio", sa.Float(), nullable=False),
    sa.Column("created_at", TIME, nullable=False),
    sa.ForeignKeyConstraint(["parent_meter_id"], ["meters.meter_id"]),
    sa.PrimaryKeyConstraint("meter_id"),
)

sa.Table(
    "security_log", schema,
    sa.Column("log_id", BIG_ID, autoincrement=True, nullable=False),
    sa.Column("created_at", TIME, nullable=False),
    sa.Column("event", sa.String(length=32), nullable=False),
    sa.Column("username", sa.String(length=64), nullable=False),
    sa.Column("actor_id", sa.String(length=64), nullable=False),
    sa.Column("detail", sa.Text(), nullable=False),
    sa.PrimaryKeyConstraint("log_id"),
)

sa.Table(
    "users", schema,
    sa.Column("username", sa.String(length=64), nullable=False),
    sa.Column("display_name", sa.String(length=128), nullable=False),
    sa.Column("role", sa.String(length=16), nullable=False),
    sa.Column("password_hash", sa.String(length=255), nullable=False),
    sa.Column("must_change_password", sa.Boolean(), nullable=False),
    sa.Column("active", sa.Boolean(), nullable=False),
    sa.Column("created_at", TIME, nullable=False),
    sa.PrimaryKeyConstraint("username"),
)

sa.Table(
    "auth_sessions", schema,
    sa.Column("token_hash", sa.String(length=64), nullable=False),
    sa.Column("username", sa.String(length=64), nullable=False),
    sa.Column("created_at", TIME, nullable=False),
    sa.Column("expires_at", TIME, nullable=False),
    sa.ForeignKeyConstraint(["username"], ["users.username"]),
    sa.PrimaryKeyConstraint("token_hash"),
    sa.Index("ix_auth_sessions_expires_at", "expires_at"),
    sa.Index("ix_auth_sessions_username", "username"),
)

sa.Table(
    "healthcheck_sources", schema,
    sa.Column("run_id", sa.String(length=36), nullable=False),
    sa.Column("readings_gz", sa.LargeBinary(), nullable=False),
    sa.Column("meters_gz", sa.LargeBinary(), nullable=True),
    sa.ForeignKeyConstraint(["run_id"], ["healthcheck_runs.run_id"], ondelete="CASCADE"),
    sa.PrimaryKeyConstraint("run_id"),
)

sa.Table(
    "telemetry_audit_log", schema,
    sa.Column("audit_id", BIG_ID, autoincrement=True, nullable=False),
    sa.Column("meter_id", sa.String(length=64), nullable=False),
    sa.Column("metric_type", sa.String(length=32), nullable=False),
    sa.Column("target_time", TIME, nullable=False),
    sa.Column("version", sa.Integer(), nullable=False),
    sa.Column("action_type", sa.String(length=24), nullable=False),
    sa.Column("old_value", sa.Float(), nullable=True),
    sa.Column("new_value", sa.Float(), nullable=True),
    sa.Column("old_status", sa.String(length=24), nullable=False),
    sa.Column("new_status", sa.String(length=24), nullable=False),
    sa.Column("reason_code", sa.String(length=48), nullable=False),
    sa.Column("comment", sa.Text(), nullable=False),
    sa.Column("actor_id", sa.String(length=64), nullable=False),
    sa.Column("batch_id", sa.String(length=36), nullable=True),
    sa.Column("created_at", TIME, nullable=False),
    sa.ForeignKeyConstraint(["meter_id"], ["meters.meter_id"]),
    sa.PrimaryKeyConstraint("audit_id"),
    sa.Index("ix_audit_created", "created_at"),
    sa.Index("ix_audit_series_time", "meter_id", "metric_type", "target_time"),
    sa.Index("ix_telemetry_audit_log_batch_id", "batch_id"),
)

sa.Table(
    "telemetry_effective", schema,
    sa.Column("time", TIME, nullable=False),
    sa.Column("meter_id", sa.String(length=64), nullable=False),
    sa.Column("metric_type", sa.String(length=32), nullable=False),
    sa.Column("value", sa.Float(), nullable=True),
    sa.Column("vee_status", sa.String(length=24), nullable=False),
    sa.Column("quality_code", sa.Integer(), nullable=False),
    sa.Column("version", sa.Integer(), nullable=False),
    sa.Column("updated_at", TIME, nullable=False),
    sa.ForeignKeyConstraint(["meter_id"], ["meters.meter_id"]),
    sa.PrimaryKeyConstraint("time", "meter_id", "metric_type"),
    sa.Index("ix_eff_series_time", "meter_id", "metric_type", "time"),
    sa.Index("ix_eff_status", "vee_status", "meter_id"),
    sa.Index("ix_telemetry_effective_vee_status", "vee_status"),
)

sa.Table(
    "telemetry_raw", schema,
    sa.Column("time", TIME, nullable=False),
    sa.Column("meter_id", sa.String(length=64), nullable=False),
    sa.Column("metric_type", sa.String(length=32), nullable=False),
    sa.Column("ingested_at", TIME, nullable=False),
    sa.Column("raw_value", sa.Float(), nullable=True),
    sa.ForeignKeyConstraint(["meter_id"], ["meters.meter_id"]),
    sa.PrimaryKeyConstraint("time", "meter_id", "metric_type", "ingested_at"),
    sa.Index("ix_raw_series_time", "meter_id", "metric_type", "time"),
)


def upgrade() -> None:
    bind = op.get_bind()
    missing = [t for t in schema.sorted_tables if not sa.inspect(bind).has_table(t.name)]
    schema.create_all(bind, tables=missing, checkfirst=False)

    guarded = [t.name for t in missing if t.name in APPEND_ONLY]
    if bind.dialect.name == "sqlite":
        for table in guarded:
            for action in ("UPDATE", "DELETE"):
                op.execute(
                    f"CREATE TRIGGER trg_{table}_no_{action.lower()} BEFORE {action} ON {table} "
                    f"BEGIN SELECT RAISE(ABORT, '{table} is append-only: {action} not allowed'); END"
                )
    elif guarded:
        op.execute(
            "CREATE OR REPLACE FUNCTION forbid_mutation() RETURNS trigger LANGUAGE plpgsql AS $$ "
            "BEGIN RAISE EXCEPTION '% is append-only: % not allowed', TG_TABLE_NAME, TG_OP; END $$"
        )
        for table in guarded:
            op.execute(
                f"CREATE TRIGGER trg_{table}_immutable BEFORE UPDATE OR DELETE OR TRUNCATE ON {table} "
                "FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation()"
            )


def downgrade() -> None:
    raise NotImplementedError("restore the backup taken before the upgrade instead")
