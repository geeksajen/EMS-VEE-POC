"""End-to-end VEE checks on an in-memory SQLite DB.

Run from backend/:  python -m unittest discover -s tests -v
"""
from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

os.environ["EMS_DATABASE_URL"] = os.getenv("EMS_TEST_DATABASE_URL", "sqlite:///:memory:")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select, text  # noqa: E402
from sqlalchemy.exc import DatabaseError  # noqa: E402

from app.database import Base, SessionLocal, engine  # noqa: E402
from app.models import TelemetryAuditLog, TelemetryEffective  # noqa: E402
from app.quality import EditAction, MetricType, Quality, VeeStatus  # noqa: E402
from app.schemas import EditRequest  # noqa: E402
from app.vee.editing import apply_edit  # noqa: E402
from app.vee.estimation import run_auto_estimation  # noqa: E402
from app.vee.reporting import build_events, compute_kpi  # noqa: E402
from app.vee.validation import run_validation  # noqa: E402
from seed_data import HVAC, LIGHT, MAIN, seed  # noqa: E402


class VeeFlowTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        Base.metadata.drop_all(engine)
        Base.metadata.create_all(engine)
        cls.db = SessionLocal()
        seed(cls.db)
        cls.db.commit()
        cls.validation = run_validation(cls.db)
        cls.db.commit()

    def flagged(self, meter, metric, flag):
        rows = self.db.scalars(select(TelemetryEffective).where(
            TelemetryEffective.meter_id == meter, TelemetryEffective.metric_type == metric))
        return [r for r in rows if r.quality_code & flag]

    def test_01_grid_complete(self):
        self.assertEqual(self.validation["inserted"], 3 * 2 * 7 * 96)

    def test_02_anomalies_detected(self):
        kwh, kw = MetricType.KWH_IMPORT.value, MetricType.KW_DEMAND.value
        self.assertEqual(len(self.flagged(HVAC, kwh, Quality.NEGATIVE_DELTA)), 1)
        self.assertEqual(len(self.flagged(MAIN, kw, Quality.MISSING)), 8)
        self.assertEqual(len(self.flagged(MAIN, kw, Quality.SPIKE)), 1)
        self.assertEqual(len(self.flagged(MAIN, kwh, Quality.SPIKE)), 1)
        self.assertEqual(len(self.flagged(LIGHT, kw, Quality.FLATLINE)), 24)
        self.assertEqual(len(self.flagged(HVAC, kw, Quality.OUT_OF_RANGE)), 4)
        self.assertEqual(len(self.flagged(LIGHT, kw, Quality.MISSING)), 2)
        # nothing else should be flagged (no false positives in the clean profile)
        self.assertEqual(self.validation["flagged"], 1 + 9 + 9 + 24 + 4 + 2 + 3)

    def test_03_validation_idempotent(self):
        again = run_validation(self.db)
        self.assertEqual(again["inserted"], 0)

    def test_05_auto_estimation(self):
        stats = run_auto_estimation(self.db)
        self.db.commit()
        self.assertEqual(stats["skipped_points"], 0)
        self.assertGreater(stats["linear_points"], 0)
        self.assertGreater(stats["like_day_points"], 0)
        self.assertEqual(compute_kpi(self.db).unresolved_points, 0)
        n_audit = self.db.scalar(text("SELECT count(*) FROM telemetry_audit_log"))
        self.assertEqual(n_audit, self.validation["flagged"])

    def test_06_manual_edits(self):
        ev = next(e for e in build_events(self.db, HVAC, MetricType.KW_DEMAND.value)
                  if "OUT_OF_RANGE" in e.anomalies)
        res = apply_edit(self.db, EditRequest(
            meter_id=HVAC, metric_type=MetricType.KW_DEMAND, start_time=ev.start_time, end_time=ev.end_time,
            action=EditAction.ACCEPT_RAW, reason_code="INRUSH_EVENT", comment="field check ok"), "tester")
        self.db.commit()
        self.assertEqual(res.updated, 4)
        row = self.db.get(TelemetryEffective, (ev.start_time, HVAC, MetricType.KW_DEMAND.value))
        self.assertEqual(row.vee_status, VeeStatus.RAW_VALID.value)
        self.assertEqual(row.value, 305.2)
        self.assertEqual(row.version, 3)  # v1 validation, v2 auto-estimate, v3 accept
        self.assertTrue(row.quality_code & Quality.MANUAL_ACCEPT)

        res = apply_edit(self.db, EditRequest(
            meter_id=HVAC, metric_type=MetricType.KW_DEMAND, start_time=ev.start_time,
            action=EditAction.MANUAL_OVERRIDE, scale_factor=0.5, reason_code="CT_RATIO_ERROR",
            comment="CT ratio fix"), "tester")
        self.db.commit()
        self.assertEqual(res.updated, 1)
        row = self.db.get(TelemetryEffective, (ev.start_time, HVAC, MetricType.KW_DEMAND.value))
        self.assertAlmostEqual(row.value, 152.6)
        self.assertEqual(row.vee_status, VeeStatus.EDITED.value)
        last = self.db.scalars(select(TelemetryAuditLog).order_by(TelemetryAuditLog.audit_id.desc())).first()
        self.assertEqual((last.old_value, last.new_value, last.actor_id), (305.2, 152.6, "tester"))

    def test_08_raw_and_audit_are_immutable(self):
        # runs after estimation so both tables have rows (row triggers need a matching row)
        for table in ("telemetry_raw", "telemetry_audit_log"):
            self.assertGreater(self.db.scalar(text(f"SELECT count(*) FROM {table}")), 0)
            for stmt in (f"DELETE FROM {table}", f"UPDATE {table} SET meter_id = meter_id"):
                with self.subTest(stmt=stmt), self.assertRaises(DatabaseError):
                    self.db.execute(text(stmt))
                self.db.rollback()

    def test_07_comment_required(self):
        with self.assertRaises(ValueError):
            EditRequest(meter_id=HVAC, metric_type=MetricType.KW_DEMAND, start_time="2026-01-01T00:00:00Z",
                        action=EditAction.ACCEPT_RAW, reason_code="OTHER", comment="  ")


if __name__ == "__main__":
    unittest.main()
