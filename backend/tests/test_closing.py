"""Closing a month: two people, frozen data, late readings, reopening.

Run from backend/:  python -m unittest discover -s tests -v
"""
from __future__ import annotations

import io
import threading
import unittest
from datetime import date

import test_import  # sets up the test database
import test_reports
from test_reports import FIRST, LAST, stamp

from fastapi import HTTPException
from openpyxl import load_workbook
from sqlalchemy import select

from app.conflicts import ResolveRequest, list_conflicts, resolve
from app.database import SessionLocal
from app.models import SecurityLog, TelemetryEffective, User
from app.quality import EditAction, MetricType, VeeStatus
from app.api import workspace
from app.reports.api import monthly, monthly_xlsx, months
from app.reports.closing import StepRequest, SubmitRequest, advance, submit
from app.schemas import EditRequest
from app.vee.editing import apply_edit
from app.vee.estimation import run_auto_estimation
from app.vee.freeze import MonthFrozen
from app.vee.validation import run_validation

ALICE = User(username="alice", role="operator")
BOB = User(username="bob", role="operator")
ROOT = User(username="root", role="admin")
KWH = MetricType.KWH_IMPORT


class ClosingTest(unittest.TestCase):
    setUp, load, full = test_import.ImportTest.setUp, test_reports.ReportTest.load, test_reports.ReportTest.full

    def report(self) -> dict:
        return monthly(date(2025, 12, 1), self.db)

    def submit(self, user: User = ALICE, comment: str = "") -> int:
        return submit(SubmitRequest(month="2025-12", comment=comment), user, self.db)["closing_id"]

    def step(self, cid: int, step: str, user: User, comment: str = "because") -> str:
        return advance(cid, step, StepRequest(comment=comment), user, self.db)["status"]

    def lock(self) -> int:
        cid = self.submit()
        self.assertEqual(self.step(cid, "approve", BOB), "LOCKED")
        return cid

    def fails(self, code: int, fn, *args, **kw) -> str:
        with self.assertRaises(HTTPException) as e:
            fn(*args, **kw)
        self.db.rollback()
        self.assertEqual(e.exception.status_code, code)
        return e.exception.detail

    def edit(self, i: int, j: int | None = None, value: float = 5.0) -> None:
        apply_edit(self.db, EditRequest(
            meter_id="SUB", metric_type=KWH, start_time=stamp(i), end_time=stamp(i if j is None else j),
            action=EditAction.MANUAL_OVERRIDE, value=value, reason_code="OTHER", comment="by hand"), "alice")
        self.db.commit()

    def value(self, i: int) -> float | None:
        return self.db.get(TelemetryEffective, (stamp(i), "SUB", KWH.value), populate_existing=True).value

    def late(self, points: dict[int, float]) -> None:
        self.load({("SUB", "kWh"): points}, meters=None)

    # ---- two people ----------------------------------------------------------------
    def test_needs_a_second_person(self):
        self.load({("SUB", "kWh"): self.full()})
        cid = self.submit()
        self.assertIn("送審的人", self.fails(403, self.step, cid, "approve", ALICE))
        self.fails(403, self.step, cid, "reject", ALICE)
        self.fails(403, self.step, cid, "withdraw", BOB)
        self.fails(409, self.submit)
        self.assertEqual(self.report()["closing"]["status"], "SUBMITTED")
        self.assertEqual(workspace(self.db)["pending_closings"], 1)
        self.step(cid, "approve", BOB)
        self.assertEqual(workspace(self.db)["pending_closings"], 0)
        self.assertEqual({m["month"]: m["closing"] for m in months(self.db)},
                         {"2025-11": None, "2025-12": "LOCKED", "2026-01": None})
        c = self.report()["closing"]
        self.assertEqual((c["status"], c["revision"], c["submitted"]["by"], c["decided"]["by"]), ("LOCKED", 1, "alice", "bob"))
        self.fails(409, self.step, cid, "approve", ROOT)  # only once
        self.assertEqual([e.event for e in self.db.scalars(select(SecurityLog).order_by(SecurityLog.log_id))],
                         ["MONTH_SUBMITTED", "MONTH_LOCKED"])

    def test_an_admin_cannot_approve_their_own_either(self):
        self.load({("SUB", "kWh"): self.full()})
        self.fails(403, self.step, self.submit(ROOT), "approve", ROOT)

    def test_reject_and_withdraw_open_the_month_again(self):
        self.load({("SUB", "kWh"): self.full()})
        for step, user in (("reject", BOB), ("withdraw", ALICE), ("withdraw", ROOT)):
            self.step(self.submit(), step, user)
            self.edit(FIRST + 5)
        cid = self.submit()
        self.fails(422, self.step, cid, "reject", BOB, comment="")
        r = self.report()
        self.assertEqual([c["status"] for c in r["closings"]], ["SUBMITTED", "WITHDRAWN", "WITHDRAWN", "REJECTED"])

    def test_open_work_blocks_submitting(self):
        pts = self.full()
        del pts[FIRST + 50]
        self.load({("SUB", "kWh"): pts})
        self.assertIn("異常未處理", self.fails(409, self.submit))
        self.assertEqual(len(self.report()["blockers"]), 1)
        run_auto_estimation(self.db)
        self.db.commit()
        self.late({FIRST + 80: 1.0})
        self.assertIn("待比對", self.fails(409, self.submit))
        self.assertIn("沒有資料", self.fails(409, submit, SubmitRequest(month="2025-06"), ALICE, self.db))

    def test_data_ending_early_needs_an_explanation(self):
        self.load({("SUB", "kWh"): {i: v for i, v in self.full().items() if i < FIRST + 960}})
        self.fails(422, self.submit)
        self.submit(comment="電錶月中拆除")

    # ---- frozen data ---------------------------------------------------------------
    def test_frozen_from_submission_until_reopened(self):
        self.load({("SUB", "kWh"): self.full()})
        cid = self.submit()
        self.assertIn("審核中", self.fails(409, self.edit, FIRST + 5))
        self.step(cid, "approve", BOB)
        self.assertIn("鎖定", self.fails(409, self.edit, FIRST + 5))
        self.fails(409, self.edit, LAST, LAST + 2)  # partly in the month: nothing is changed
        self.assertEqual((self.value(LAST), self.value(LAST + 1)), (1.0, 1.0))
        self.edit(FIRST)      # 00:00 on the 1st belongs to November
        self.edit(LAST + 1)
        self.fails(403, self.step, cid, "reopen", BOB)
        self.fails(422, self.step, cid, "reopen", ROOT, comment=" ")
        self.step(cid, "reopen", ROOT)
        self.edit(FIRST + 5)
        self.assertEqual(self.value(FIRST + 5), 5.0)

    def test_flush_guard_catches_any_other_write(self):
        self.load({("SUB", "kWh"): self.full()})
        self.lock()
        self.db.get(TelemetryEffective, (stamp(FIRST + 5), "SUB", KWH.value)).value = 9.0
        with self.assertRaises(MonthFrozen):
            self.db.commit()
        self.db.rollback()
        self.assertEqual(self.value(FIRST + 5), 1.0)

    def test_approved_figures_survive_a_reopening(self):
        self.load({("SUB", "kWh"): self.full()})
        first = self.lock()
        self.step(first, "reopen", ROOT)
        self.edit(FIRST + 5)
        second = self.lock()
        r = self.report()
        self.assertEqual((r["closing"]["revision"], r["top_level"]["kwh"]), (2, 31 * 96 + 4.0))

        def cells(closing_id):
            res = monthly_xlsx(date(2025, 12, 1), closing_id, self.db)
            rows = load_workbook(io.BytesIO(res.body))["摘要"].iter_rows(values_only=True)
            return res.headers["content-disposition"], {row[0]: row[1] for row in rows}
        name, old = cells(first)
        self.assertIn("-v1.xlsx", name)
        self.assertEqual(old["最上層電錶合計 kWh"], 31 * 96)
        self.assertIn("解鎖", old["月結"])
        name, new = cells(None)
        self.assertIn("-v2.xlsx", name)
        self.assertEqual(new["最上層電錶合計 kWh"], 31 * 96 + 4.0)
        self.assertEqual(cells(second)[1], new)
        self.step(second, "reopen", ROOT)
        self.fails(404, cells, self.submit())  # not an approved version

    # ---- late readings -------------------------------------------------------------
    def test_late_readings_are_kept_but_change_nothing(self):
        pts = self.full()
        for i in range(FIRST + 200, FIRST + 210):
            del pts[i]
        self.load({("SUB", "kWh"): pts})
        run_auto_estimation(self.db)
        self.db.commit()
        cid = self.lock()
        before = self.report()
        self.assertEqual(before["late_readings"], 0)

        self.late({i: 1000 + i + 0.25 * (i == FIRST + 205) for i in range(FIRST + 200, FIRST + 210)})
        after = self.report()
        self.assertEqual(after["late_readings"], 10)
        self.assertEqual(after["meters"], before["meters"])
        self.assertEqual(self.db.get(TelemetryEffective, (stamp(FIRST + 205), "SUB", KWH.value)).vee_status,
                         VeeStatus.ESTIMATED.value)
        waiting = list_conflicts(resolved=False, limit=100, db=self.db).items
        self.assertIn(stamp(FIRST + 205), [c.time for c in waiting])

        def decide(decision):
            ids = [c.conflict_id for c in waiting]
            return resolve(ResolveRequest(conflict_ids=ids, decision=decision, comment="checked"), ALICE, self.db)
        self.fails(409, decide, "ADOPT")
        self.step(cid, "reopen", ROOT)
        self.assertEqual(decide("ADOPT")["resolved"], len(waiting))
        self.assertEqual(self.value(FIRST + 205), 1.25)

    def test_reimporting_the_same_file_asks_nothing(self):
        pts = self.full()
        del pts[FIRST + 50]
        self.load({("SUB", "kWh"): pts})
        run_auto_estimation(self.db)
        self.db.commit()
        self.lock()
        self.late(pts)
        self.assertEqual(list_conflicts(resolved=False, limit=10, db=self.db).total, 0)
        self.assertEqual(self.report()["late_readings"], 0)

    def test_new_meter_joins_a_closed_month_only_after_reopening(self):
        self.load({("MAIN", "kWh"): self.full()})
        cid = self.lock()
        self.load({("SUB", "kWh"): self.full()}, meters=None)
        self.assertIsNone(self.db.get(TelemetryEffective, (stamp(FIRST + 5), "SUB", KWH.value)))
        self.assertEqual(self.value(LAST + 1), 1.0)
        self.assertEqual(run_validation(self.db)["inserted"], 0)
        self.step(cid, "reopen", ROOT)
        self.assertEqual(run_validation(self.db)["inserted"], 31 * 96)
        self.db.commit()
        self.assertEqual(len(self.report()["meters"]), 2)

    # ---- two at once ---------------------------------------------------------------
    def test_submitting_waits_for_a_running_edit(self):
        self.load({("SUB", "kWh"): self.full()})
        apply_edit(self.db, EditRequest(
            meter_id="SUB", metric_type=KWH, start_time=stamp(FIRST + 5), action=EditAction.MANUAL_OVERRIDE,
            value=5.0, reason_code="OTHER", comment="by hand"), "alice")  # not committed yet
        done = threading.Event()

        def other():
            with SessionLocal() as db:
                submit(SubmitRequest(month="2025-12"), BOB, db)
            done.set()
        t = threading.Thread(target=other)
        t.start()
        self.assertFalse(done.wait(0.5))
        self.db.commit()
        t.join(10)
        self.assertTrue(done.is_set())
        self.assertEqual(self.report()["top_level"]["kwh"], 31 * 96 + 4.0)  # the edit is in the submitted figures


if __name__ == "__main__":
    unittest.main()
