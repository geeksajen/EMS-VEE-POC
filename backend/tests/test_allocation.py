"""kWh of an outage: the estimates add up to what the register counted.

Run from backend/:  python -m unittest discover -s tests -v
"""
from __future__ import annotations

import unittest

import test_import  # sets up the test database
from test_import import KW, KWH, at, csv_of

from fastapi import HTTPException
from sqlalchemy import select

from app.models import TelemetryAuditLog
from app.quality import EditAction, MetricType, Quality, VeeStatus
from app.schemas import EditRequest
from app.vee.editing import apply_edit
from app.vee.estimation import run_auto_estimation

MASTER = "meter_id,name,max_rated_kw\nM1,A,100\n"  # at most 26.25 kWh per interval
DAY = 96


class AllocationTest(unittest.TestCase):
    setUp, check = test_import.ImportTest.setUp, test_import.ImportTest.check
    load, row = test_import.ImportTest.load, test_import.ImportTest.row

    def registers(self, n: int = 5 * DAY, step=lambda i: 1.0 + (i % DAY) / DAY) -> dict[int, float]:
        """Mon-Fri; more energy later in the day."""
        out, total = {}, 1000.0
        for i in range(n):
            total += step(i)
            out[i] = round(total, 4)
        return out

    def outage(self, pts: dict[int, float], first: int, n: int, meters: str | None = MASTER) -> None:
        self.load(csv_of({i: v for i, v in pts.items() if not first <= i < first + n}), meters)

    def estimate(self) -> dict:
        stats = run_auto_estimation(self.db)
        self.db.commit()
        return stats

    def values(self, first: int, n: int) -> list[float]:
        self.db.expire_all()
        return [self.row(i).value for i in range(first, first + n)]

    def edit(self, i: int, j: int, action=EditAction.ESTIMATE_ALLOCATE, metric=MetricType.KWH_IMPORT, **kw):
        res = apply_edit(self.db, EditRequest(
            meter_id="M1", metric_type=metric, start_time=at(i), end_time=at(j), action=action,
            reason_code="COMM_FAILURE", comment="by hand", **kw), "alice")
        self.db.commit()
        return res

    def refused(self, *args, **kw) -> str:
        with self.assertRaises(HTTPException) as e:
            self.edit(*args, **kw)
        self.db.rollback()
        self.assertEqual(e.exception.status_code, 422)
        return e.exception.detail

    def test_long_outage_keeps_the_total_and_the_daily_shape(self):
        # the day of the outage uses 20 % more than the others
        pts = self.registers(step=lambda i: (1.0 + (i % DAY) / DAY) * (1.2 if i // DAY == 2 else 1.0))
        a = 2 * DAY + 30
        self.outage(pts, a, 10)
        self.assertEqual(self.estimate()["allocated_points"], 11)
        got = self.values(a, 11)
        self.assertAlmostEqual(sum(got), pts[a + 10] - pts[a - 1], places=6)
        for i, v in enumerate(got):
            self.assertAlmostEqual(v, 1.2 * (1.0 + (30 + i) / DAY), places=3)
        r = self.row(a + 10)
        self.assertEqual((r.vee_status, r.quality_code), (VeeStatus.ESTIMATED.value, Quality.SPIKE | Quality.EST_ALLOCATED))
        audit = self.db.scalars(select(TelemetryAuditLog)).first()
        self.assertEqual(audit.reason_code, "AUTO_ALLOCATED")
        self.assertIn("同類日的形狀", audit.comment)

    def test_short_outage(self):
        pts = self.registers(20, lambda i: 3.0 if i in (10, 11, 12) else 1.0)
        self.outage(pts, 10, 2)
        self.assertEqual(self.estimate()["allocated_points"], 3)
        self.assertEqual(self.values(9, 5), [1.0, 3.0, 3.0, 3.0, 1.0])

    def test_nothing_used_during_the_outage(self):
        self.outage(self.registers(40, lambda i: 0.0 if 10 <= i <= 20 else 1.0), 10, 10)
        self.estimate()
        self.assertEqual(self.values(10, 11), [0.0] * 11)

    def test_meter_exchange_or_impossible_total_falls_back(self):
        for jump in (-500.0, 5000.0):
            with self.subTest(jump=jump):
                self.setUp()
                pts = {i: v + (jump if i >= 20 else 0) for i, v in self.registers(40, lambda i: 1.0).items()}
                self.outage(pts, 10, 10)
                stats = self.estimate()
                self.assertEqual((stats["allocated_points"], stats["linear_points"]), (0, 11))
                self.assertEqual(self.values(10, 11), [1.0] * 11)
                self.assertIn("總量", self.refused(10, 20))

    def test_outage_still_running_has_no_total(self):
        self.load(csv_of(self.registers(20)) + csv_of({i: 5.0 for i in range(30)}, metric="kW"), MASTER)
        self.assertEqual(self.estimate()["allocated_points"], 0)

    def test_kw_is_not_allocated(self):
        self.load(csv_of({i: 50.0 + i for i in range(30) if not 10 <= i < 13}, metric="kW"), MASTER)
        self.assertEqual(self.estimate()["allocated_points"], 0)
        self.assertEqual(self.db.scalar(select(TelemetryAuditLog.reason_code).limit(1)), "AUTO_LINEAR")
        self.assertIn("kWh", self.refused(10, 12, metric=MetricType.KW_DEMAND))

    def test_known_intervals_are_deducted(self):
        self.outage(self.registers(40, lambda i: 1.0), 10, 10)
        self.edit(12, 13, EditAction.MANUAL_OVERRIDE, value=3.0)
        self.estimate()
        got = self.values(10, 11)
        self.assertEqual(got[2:4], [3.0, 3.0])
        self.assertAlmostEqual(sum(got), 11.0, places=6)

    def test_by_hand_replaces_an_older_estimate(self):
        self.outage(self.registers(40, lambda i: 2.0 if 10 <= i <= 20 else 1.0), 10, 10)
        self.edit(10, 20, EditAction.ESTIMATE_LINEAR)
        self.assertEqual(sum(self.values(10, 11)), 11.0)
        res = self.edit(8, 20)
        self.assertEqual((res.updated, len(res.skipped)), (11, 2))
        self.assertAlmostEqual(sum(self.values(10, 11)), 22.0, places=6)
        self.assertEqual(self.values(8, 2), [1.0, 1.0])
        self.assertIn("沒有", self.refused(30, 35))

    def test_by_hand_on_part_of_an_open_outage_is_refused(self):
        self.outage(self.registers(40), 10, 10)
        self.assertIn("整段", self.refused(10, 12))

    def test_partly_filled_outage_is_spread_again(self):
        pts = self.registers(40, lambda i: 2.0 if 10 <= i <= 14 else 1.0)
        self.outage(pts, 10, 10)
        self.estimate()
        res = self.load(csv_of({i: pts[i] for i in range(10, 15)}))
        self.assertEqual((res["backfilled"], res["reopened"], res["conflicts"]), (5, 6, 0))
        self.assertTrue(any("自動推估" in w for w in res["warnings"]))
        self.assertEqual(self.estimate()["allocated_points"], 6)
        self.assertEqual(self.values(10, 5), [2.0] * 5)
        self.assertAlmostEqual(sum(self.values(15, 6)), 6.0, places=6)

    def test_unrelated_import_leaves_allocations_alone(self):
        pts = self.registers(60)
        self.outage({i: v for i, v in pts.items() if i < 40}, 10, 10)
        self.estimate()
        res = self.load(csv_of({i: pts[i] for i in range(40, 60)}))
        self.assertEqual((res["reopened"], res["conflicts"]), (0, 0))


if __name__ == "__main__":
    unittest.main()
