-- Reference DDL: the same schema on PostgreSQL + TimescaleDB.
-- Not executed by the app: on plain PostgreSQL the tables and append-only triggers
-- are created from app/models.py at startup. Use this when moving to TimescaleDB.

CREATE EXTENSION IF NOT EXISTS timescaledb;

CREATE TYPE vee_status   AS ENUM ('RAW_VALID', 'ESTIMATED', 'EDITED', 'FAILED_UNRESOLVED');
CREATE TYPE audit_action AS ENUM ('ESTIMATE_AUTO', 'MANUAL_EDIT', 'MANUAL_ACCEPT', 'BACKFILL');

CREATE TABLE meters (
    meter_id        TEXT PRIMARY KEY,
    name            TEXT NOT NULL,
    site            TEXT NOT NULL DEFAULT 'HQ',
    max_rated_kw    DOUBLE PRECISION CHECK (max_rated_kw > 0),  -- NULL = rating unknown
    is_main_meter   BOOLEAN NOT NULL DEFAULT FALSE,
    parent_meter_id TEXT REFERENCES meters(meter_id),
    ct_ratio        DOUBLE PRECISION NOT NULL DEFAULT 1,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- 1. Immutable landing table ------------------------------------------------
CREATE TABLE telemetry_raw (
    time         TIMESTAMPTZ NOT NULL,
    meter_id     TEXT NOT NULL REFERENCES meters(meter_id),
    metric_type  TEXT NOT NULL,                 -- 'kWh_import' (cumulative register) | 'kW_demand'
    raw_value    DOUBLE PRECISION,
    ingested_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (meter_id, metric_type, time, ingested_at)   -- re-deliveries become new rows
);
SELECT create_hypertable('telemetry_raw', 'time', chunk_time_interval => INTERVAL '7 days');
ALTER TABLE telemetry_raw SET (timescaledb.compress, timescaledb.compress_segmentby = 'meter_id, metric_type');
SELECT add_compression_policy('telemetry_raw', INTERVAL '30 days');

-- 2. Golden record --------------------------------------------------------------
CREATE TABLE telemetry_effective (
    time          TIMESTAMPTZ NOT NULL,
    meter_id      TEXT NOT NULL REFERENCES meters(meter_id),
    metric_type   TEXT NOT NULL,                -- kWh_import stored as interval energy (kWh / 15 min)
    value         DOUBLE PRECISION,             -- NULL while FAILED_UNRESOLVED
    vee_status    vee_status NOT NULL,
    quality_code  INTEGER NOT NULL DEFAULT 0,   -- bitmask, see app/quality.py
    version       INTEGER NOT NULL DEFAULT 1,
    updated_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (meter_id, metric_type, time)
);
SELECT create_hypertable('telemetry_effective', 'time', chunk_time_interval => INTERVAL '7 days');
CREATE INDEX ix_eff_status ON telemetry_effective (vee_status, meter_id, time DESC)
    WHERE vee_status IN ('FAILED_UNRESOLVED', 'ESTIMATED');

-- 3. Audit trail (append-only) -----------------------------------------------
CREATE TABLE telemetry_audit_log (
    audit_id     BIGSERIAL,
    meter_id     TEXT NOT NULL REFERENCES meters(meter_id),
    metric_type  TEXT NOT NULL,
    target_time  TIMESTAMPTZ NOT NULL,
    version      INTEGER NOT NULL,
    action_type  audit_action NOT NULL,
    old_value    DOUBLE PRECISION,
    new_value    DOUBLE PRECISION,
    old_status   vee_status NOT NULL,
    new_status   vee_status NOT NULL,
    reason_code  TEXT NOT NULL,
    comment      TEXT NOT NULL CHECK (length(btrim(comment)) >= 3),
    actor_id     TEXT NOT NULL,
    batch_id     UUID,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (audit_id, created_at)
);
SELECT create_hypertable('telemetry_audit_log', 'created_at', chunk_time_interval => INTERVAL '30 days');
CREATE INDEX ix_audit_series ON telemetry_audit_log (meter_id, metric_type, target_time);

-- 4. Accounts (never deleted, only deactivated) -------------------------------
CREATE TABLE users (
    username             TEXT PRIMARY KEY,
    display_name         TEXT NOT NULL,
    role                 TEXT NOT NULL CHECK (role IN ('viewer', 'operator', 'admin')),
    password_hash        TEXT NOT NULL,
    must_change_password BOOLEAN NOT NULL DEFAULT TRUE,
    active               BOOLEAN NOT NULL DEFAULT TRUE,
    created_at           TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE auth_sessions (
    token_hash TEXT PRIMARY KEY,
    username   TEXT NOT NULL REFERENCES users(username),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at TIMESTAMPTZ NOT NULL
);
CREATE TABLE security_log (
    log_id     BIGSERIAL PRIMARY KEY,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    event      TEXT NOT NULL,
    username   TEXT NOT NULL,
    actor_id   TEXT NOT NULL,
    detail     TEXT NOT NULL DEFAULT ''
);

-- Immutability: no UPDATE / DELETE on raw and audit, even for the app role.
CREATE OR REPLACE FUNCTION forbid_mutation() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION '% is append-only: % not allowed', TG_TABLE_NAME, TG_OP;
END $$;
CREATE TRIGGER trg_raw_immutable   BEFORE UPDATE OR DELETE ON telemetry_raw
    FOR EACH ROW EXECUTE FUNCTION forbid_mutation();
CREATE TRIGGER trg_audit_immutable BEFORE UPDATE OR DELETE ON telemetry_audit_log
    FOR EACH ROW EXECUTE FUNCTION forbid_mutation();
CREATE TRIGGER trg_security_log_immutable BEFORE UPDATE OR DELETE ON security_log
    FOR EACH ROW EXECUTE FUNCTION forbid_mutation();
REVOKE UPDATE, DELETE ON telemetry_raw, telemetry_audit_log, security_log FROM ems_app;

-- Typical time-series query the UI uses (hourly roll-up of the golden record):
-- SELECT time_bucket('1 hour', time) AS bucket, meter_id, sum(value) AS kwh
-- FROM telemetry_effective WHERE metric_type = 'kWh_import' AND vee_status <> 'FAILED_UNRESOLVED'
-- GROUP BY bucket, meter_id ORDER BY bucket;
