"""Importing a health-checked CSV into the VEE tables.

Run from backend/:  python -m unittest discover -s tests -v
"""
from __future__ import annotations

import os
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

os.environ["EMS_DATABASE_URL"] = os.getenv("EMS_TEST_DATABASE_URL", "sqlite:///:memory:")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi import HTTPException  # noqa: E402
from sqlalchemy import func, select  # noqa: E402

from app.api import reset, telemetry, workspace  # noqa: E402
from app.database import Base, SessionLocal, engine  # noqa: E402
from app.healthcheck.api import ImportRequest, RunRequest, create_run, delete_run, get_run, import_run  # noqa: E402
from app.healthcheck.sample import generate  # noqa: E402
from app.models import (  # noqa: E402
    HealthCheckSource, Meter, TelemetryAuditLog, TelemetryEffective, TelemetryRaw, User,
)
from app.quality import EditAction, MetricType, Quality, VeeStatus  # noqa: E402
from app.schemas import EditRequest  # noqa: E402
from app.vee.editing import apply_edit  # noqa: E402
from app.vee.estimation import run_auto_estimation  # noqa: E402
from app.vee.validation import run_validation  # noqa: E402
from seed_data import seed  # noqa: E402

T0 = datetime(2026, 1, 5, tzinfo=timezone.utc)
KWH, KW = MetricType.KWH_IMPORT.value, MetricType.KW_DEMAND.value


def at(i: int) -> datetime:
    return T0 + timedelta(minutes=15 * i)


def csv_of(points: dict[int, float], meter: str = "M1", metric: str = "kWh") -> str:
    return "".join(f"{at(i).isoformat()},{meter},{metric},{v}\n" for i, v in points.items())


WINNIE = User(username="winnie")
HEADER = "timestamp,meter_id,metric_type,value\n"


class ImportTest(unittest.TestCase):
    def setUp(self):
        Base.metadata.drop_all(engine)
        Base.metadata.create_all(engine)
        self.db = SessionLocal()
        self.addCleanup(self.db.close)

    def check(self, body: str, meters: str | None = None) -> str:
        req = RunRequest(source_name="t.csv", readings_csv=HEADER + body, meters_csv=meters)
        return create_run(req, self.db)["run_id"]

    def load(self, body: str, meters: str | None = None, replace_demo: bool = False) -> dict:
        return import_run(self.check(body, meters), ImportRequest(replace_demo=replace_demo), WINNIE, self.db)

    def row(self, i: int, meter: str = "M1", metric: str = KWH) -> TelemetryEffective:
        return self.db.get(TelemetryEffective, (at(i), meter, metric))

    def test_sample_matches_health_check(self):
        readings, meters_csv, _ = generate(days=14, seed=7)
        run = create_run(RunRequest(readings_csv=readings, meters_csv=meters_csv), self.db)
        self.assertTrue(run["importable"])
        res = import_run(run["run_id"], ImportRequest(), WINNIE, self.db)
        self.assertEqual(res["meters"], run["summary"]["meters"])
        self.assertEqual(res["inserted"], run["summary"]["expected_points"])
        self.assertEqual(res["flagged"], run["summary"]["flagged_points"])
        self.assertIsNotNone(get_run(run["run_id"], self.db)["imported_at"])
        parents = {m.meter_id: m.parent_meter_id for m in self.db.scalars(select(Meter))}
        self.assertEqual(parents["HVAC-1"], "MAIN-A")

    def test_demo_data_needs_consent_then_is_replaced(self):
        seed(self.db)
        self.db.commit()
        run_validation(self.db)
        self.db.commit()
        body = csv_of({i: 100 + i for i in range(10)})
        with self.assertRaises(HTTPException) as e:
            self.load(body)
        self.assertEqual(e.exception.status_code, 409)
        self.assertEqual(self.db.scalar(select(func.count()).select_from(Meter)), 3)
        self.assertTrue(self.load(body, replace_demo=True)["demo_replaced"])
        self.assertEqual(list(self.db.scalars(select(Meter.meter_id))), ["M1"])
        self.assertFalse(workspace(self.db)["demo"])

    def test_reset_refuses_to_wipe_imported_data(self):
        self.load(csv_of({i: 100 + i for i in range(10)}))
        with self.assertRaises(HTTPException) as e:
            reset(force=False, user=WINNIE, db=self.db)
        self.assertEqual(e.exception.status_code, 409)
        self.assertEqual(list(self.db.scalars(select(Meter.meter_id))), ["M1"])

    def test_same_file_twice_changes_nothing(self):
        body = csv_of({i: 100 + i for i in range(10)})
        self.load(body)
        again = self.load(body)
        self.assertEqual((again["raw_added"], again["raw_unchanged"], again["inserted"]), (0, 10, 0))
        self.assertEqual(self.db.scalar(select(func.count()).select_from(TelemetryRaw)), 10)

    def test_backfill_repairs_gap_and_restore_delta(self):
        full = {i: 100.0 + i for i in range(20)}
        self.load(csv_of({i: v for i, v in full.items() if not 5 <= i <= 8}))
        self.assertTrue(self.row(6).quality_code & Quality.MISSING)
        self.assertTrue(self.row(9).quality_code & Quality.SPIKE)
        run_auto_estimation(self.db)  # estimates must give way to real readings too
        self.db.commit()
        res = self.load(csv_of({i: full[i] for i in range(5, 9)}))
        self.assertEqual((res["backfilled"], res["conflicts"], res["inserted"]), (5, 0, 0))
        for i in range(5, 10):
            r = self.row(i)
            self.assertEqual((r.vee_status, r.value, r.quality_code), (VeeStatus.RAW_VALID.value, 1.0, 0))
        actions = set(self.db.scalars(select(TelemetryAuditLog.reason_code).where(
            TelemetryAuditLog.action_type == "BACKFILL")))
        self.assertEqual(actions, {"AUTO_BACKFILL"})

    def test_backfill_never_overwrites_a_person(self):
        full = {i: 100.0 + i for i in range(20)}
        self.load(csv_of({i: v for i, v in full.items() if i != 6}))
        apply_edit(self.db, EditRequest(
            meter_id="M1", metric_type=MetricType.KWH_IMPORT, start_time=at(6), action=EditAction.MANUAL_OVERRIDE,
            value=7.0, reason_code="COMM_FAILURE", comment="field reading"), "alice")
        self.db.commit()
        res = self.load(csv_of({6: full[6]}))
        self.assertEqual((self.row(6).value, self.row(6).vee_status), (7.0, VeeStatus.EDITED.value))
        self.assertEqual(res["conflicts"], 1)
        self.assertTrue(any("人工確認" in w for w in res["warnings"]))

    def test_correction_of_a_valid_value_is_kept_for_review(self):
        self.load(csv_of({i: 50.0 + i for i in range(10)}, metric="kW"))
        res = self.load(csv_of({4: 99.0}, metric="kW"))
        self.assertEqual((res["raw_added"], res["conflicts"]), (1, 1))
        self.assertEqual(self.row(4, metric=KW).value, 54.0)

    def test_file_with_one_meter_leaves_the_others_alone(self):
        self.load(csv_of({i: 100 + i for i in range(10)}) + csv_of({i: 200 + i for i in range(10)}, "M2"))
        self.load(csv_of({i: 100 + i for i in range(10, 20)}))
        self.assertIsNone(self.row(15, "M2"))
        run_validation(self.db)  # a manual run does extend M2 to the global end ...
        self.db.commit()
        self.assertTrue(self.row(15, "M2").quality_code & Quality.MISSING)
        res = self.load(csv_of({i: 200 + i for i in range(10, 20)}, "M2"))  # ... and its own file repairs it
        self.assertEqual(res["backfilled"], 10)
        self.assertEqual(self.row(15, "M2").vee_status, VeeStatus.RAW_VALID.value)

    def test_without_master_rating_is_unknown(self):
        res = self.load(csv_of({i: 1e6 + i for i in range(10)}, metric="kW"))
        self.assertEqual(res["flagged"], 0)
        self.assertTrue(any("額定" in w for w in res["warnings"]))
        self.assertIsNone(telemetry("M1", MetricType.KW_DEMAND, None, None, self.db).meter.max_rated_kw)

    def test_unknown_parent_is_reported(self):
        res = self.load(csv_of({i: 1 + i for i in range(5)}), "meter_id,name,max_rated_kw,parent_meter_id\nM1,A,100,GONE\n")
        self.assertIsNone(self.db.get(Meter, "M1").parent_meter_id)
        self.assertTrue(any("上層" in w for w in res["warnings"]))

    def test_nan_is_rejected(self):
        self.load(csv_of({0: 1.0, 1: float("nan"), 2: 3.0}, metric="kW"))
        self.assertTrue(self.row(1, metric=KW).quality_code & Quality.MISSING)

    def test_deleting_a_run_deletes_its_files(self):
        run_id = self.check(csv_of({0: 1.0, 1: 2.0}))
        delete_run(run_id, self.db)
        self.assertIsNone(self.db.get(HealthCheckSource, run_id))


if __name__ == "__main__":
    unittest.main()
