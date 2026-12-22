"""Thresholds per meter and the holiday calendar.

Run from backend/:  python -m unittest discover -s tests -v
"""
from __future__ import annotations

import unittest
from datetime import date, timedelta

import test_import  # sets up the test database
from test_import import KW, KWH, at, csv_of

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import func, select

from app.healthcheck.api import RunRequest, create_run
from app.models import MeterRules, MonthClosing, SecurityLog, TelemetryAuditLog, User, utcnow
from app.quality import EditAction, MetricType, Quality, VeeStatus
from app.schemas import EditRequest
from app.settings import (
    CalendarFile, DayIn, RuleSet, delete_day, import_calendar, list_calendar, list_rules, preview_rules, save_day,
    save_rules,
)
from app.vee.editing import apply_edit
from app.vee.estimation import run_auto_estimation

ROOT = User(username="root", role="admin")
MASTER = "meter_id,name,max_rated_kw\nM1,A,100\n"
DAY = 96


class RulesTest(unittest.TestCase):
    setUp, check = test_import.ImportTest.setUp, test_import.ImportTest.check
    load, row = test_import.ImportTest.load, test_import.ImportTest.row

    def kw(self, pts: dict[int, float]) -> None:
        self.load(csv_of(pts, metric="kW"), MASTER)

    def save(self, **kw) -> dict:
        kw.setdefault("max_rated_kw", 100)
        return save_rules("M1", RuleSet(**kw), ROOT, self.db)

    def at(self, i: int):
        self.db.expire_all()
        r = self.row(i, metric=KW)
        return r.value, r.vee_status, r.quality_code

    def test_higher_rating_clears_and_lower_rating_flags(self):
        self.kw({i: 120.0 if i == 5 else 90.0 if i == 7 else 50.0 + i % 3 for i in range(20)})
        self.assertEqual(self.at(5), (None, "FAILED_UNRESOLVED", Quality.OUT_OF_RANGE))
        res = self.save(max_rated_kw=150)
        self.assertEqual((res["cleared"], res["flagged"]), (1, 0))
        self.assertEqual(self.at(5), (120.0, "RAW_VALID", 0))
        res = self.save(max_rated_kw=80)
        self.assertEqual((res["cleared"], res["flagged"]), (0, 2))
        self.assertEqual(self.at(7), (None, "FAILED_UNRESOLVED", Quality.OUT_OF_RANGE))
        a = self.db.scalars(select(TelemetryAuditLog).order_by(TelemetryAuditLog.audit_id.desc())).first()
        self.assertEqual((a.actor_id, a.action_type, a.reason_code), ("root", "REVALIDATE", "RULES_CHANGED"))
        self.assertIn("150 → 80", a.comment)

    def test_preview_tells_the_same_and_changes_nothing(self):
        self.kw({i: 120.0 if i == 5 else 50.0 + i % 3 for i in range(20)})
        new = RuleSet(max_rated_kw=150, spike_ratio=4)
        seen = preview_rules("M1", new, ROOT, self.db)
        self.assertEqual(self.at(5)[1], "FAILED_UNRESOLVED")
        self.assertEqual(self.db.scalar(select(func.count()).select_from(MeterRules)), 0)
        self.assertEqual(self.db.scalar(select(func.count()).select_from(SecurityLog)), 0)
        self.assertEqual(save_rules("M1", new, ROOT, self.db), seen)
        self.assertEqual(self.db.scalars(select(SecurityLog)).one().event, "RULES_CHANGED")

    def test_flatline_check_can_be_switched_off(self):
        self.kw({i: 40.0 if 5 <= i < 25 else 50.0 + i % 3 for i in range(40)})
        self.assertEqual(self.at(10)[2], Quality.FLATLINE)
        self.assertEqual(self.save(flatline_min_intervals=0)["cleared"], 20)
        self.assertEqual(self.at(10), (40.0, "RAW_VALID", 0))
        self.assertEqual(self.save()["flagged"], 20)  # back to the default

    def test_estimates_are_replaced_by_the_cleared_reading(self):
        self.kw({i: 120.0 if i == 5 else 50.0 for i in range(6)} | {i: 50.0 + i % 3 for i in range(6, 20)})
        run_auto_estimation(self.db)
        self.db.commit()
        self.assertEqual(self.at(5)[1], VeeStatus.ESTIMATED.value)
        self.save(max_rated_kw=150)
        self.assertEqual(self.at(5), (120.0, "RAW_VALID", 0))

    def test_decisions_of_people_and_closed_months_stay(self):
        self.kw({i: 90.0 if i in (5, 7, 9) else 50.0 + i % 3 for i in range(20)})
        apply_edit(self.db, EditRequest(
            meter_id="M1", metric_type=MetricType.KW_DEMAND, start_time=at(5), action=EditAction.MANUAL_OVERRIDE,
            value=60, reason_code="OTHER", comment="by hand"), "alice")
        self.db.commit()
        self.load(csv_of({7: 91.0}, metric="kW"))  # opens a conflict
        res = self.save(max_rated_kw=80)
        self.assertEqual((res["flagged"], res["protected"]), (1, 2))
        self.assertEqual((self.at(5)[0], self.at(7)[0], self.at(9)[0]), (60.0, 90.0, None))
        self.save(max_rated_kw=100)

        self.db.add(MonthClosing(
            month="2026-01", start_time=at(-480), end_time=at(5000), status="LOCKED", revision=1, snapshot={},
            submitted_by="a", submitted_at=utcnow(), submitted_comment=""))
        self.db.commit()
        self.assertEqual(self.save(max_rated_kw=80)["flagged"], 0)
        self.assertEqual(self.at(9)[0], 90.0)

    def test_new_data_and_the_health_check_use_the_rules(self):
        self.kw({i: 50.0 + i % 3 for i in range(20)})
        self.save(flatline_min_intervals=0)
        flat = csv_of({i: 40.0 for i in range(20, 40)}, metric="kW")
        run = create_run(RunRequest(readings_csv=test_import.HEADER + flat, meters_csv=MASTER), self.db)
        self.assertEqual(run["summary"]["flagged_points"], 0)
        self.assertEqual(self.load(flat)["flagged"], 0)

    def test_linear_limit_per_meter(self):
        self.kw({i: 50.0 + i % 5 for i in range(3 * DAY) if not 120 <= i < 126})
        self.save(max_linear_intervals=6)
        self.assertEqual(run_auto_estimation(self.db)["linear_points"], 6)

    def test_import_that_changes_the_rating_says_so(self):
        self.kw({i: 50.0 + i % 3 for i in range(20)})
        self.save(max_rated_kw=150)
        res = self.load(csv_of({20: 50.0}, metric="kW"), MASTER)
        self.assertTrue(any("150 → 100" in w for w in res["warnings"]))

    def test_listing_and_bad_input(self):
        self.kw({i: 50.0 + i % 3 for i in range(20)})
        self.assertEqual(self.save()["changed"], [])
        self.save(spike_ratio=4)
        r = list_rules(self.db)
        self.assertEqual(r["defaults"]["spike_ratio"], 2.5)
        self.assertEqual((r["meters"][0]["spike_ratio"], r["meters"][0]["flatline_min_intervals"]), (4, None))
        for bad in ({"flatline_min_intervals": 1}, {"spike_ratio": 1}, {"max_rated_kw": 0}, {"kwh_range_tolerance": 0.5}):
            with self.subTest(bad), self.assertRaises(ValidationError):
                RuleSet(**bad)
        with self.assertRaises(HTTPException):
            save_rules("nope", RuleSet(), ROOT, self.db)


def office_csv(first: date, last: date, special: dict[date, tuple[str, str]]) -> str:
    out, d = ["\ufeff西元日期,星期,是否放假,備註"], first
    while d <= last:
        off, name = special.get(d, ("2" if d.weekday() >= 5 else "0", ""))
        out.append(f"{d:%Y%m%d},{'一二三四五六日'[d.weekday()]},{off},{name}")
        d += timedelta(days=1)
    return "\r\n".join(out) + "\r\n"


class CalendarTest(unittest.TestCase):
    setUp, check, load = test_import.ImportTest.setUp, test_import.ImportTest.check, test_import.ImportTest.load
    row = test_import.ImportTest.row

    def days(self):
        return {d["day"]: d["day_off"] for d in list_calendar(self.db)}

    def test_holidays_are_estimated_from_days_off(self):
        # Mon 5 Jan - Sun 18 Jan 2026 (UTC+8); Wed 14th is a holiday with the load of a weekend
        def load_of(i):  # at(i) is UTC
            local = date(2026, 1, 5) + timedelta(days=(i + 32) // DAY)
            return (20.0 if local.weekday() >= 5 or local == date(2026, 1, 14) else 80.0) + i % 5 / 10
        hole = range(9 * DAY, 9 * DAY + 20)  # 08:00 - 13:00 local on the 14th
        self.load(csv_of({i: load_of(i) for i in range(13 * DAY) if i not in hole}, metric="kW"))
        apply = lambda: apply_edit(self.db, EditRequest(
            meter_id="M1", metric_type=MetricType.KW_DEMAND, start_time=at(hole[0]), end_time=at(hole[-1]),
            action=EditAction.ESTIMATE_LIKE_DAY, reason_code="COMM_FAILURE", comment="holiday"), "alice")
        apply()
        self.assertGreater(self.row(hole[3], metric=KW).value, 70)
        save_day(DayIn(day=date(2026, 1, 14), day_off=True, name="測試假日"), ROOT, self.db)
        apply()
        self.assertLess(self.row(hole[3], metric=KW).value, 30)

    def test_import_keeps_only_exceptions_and_replaces_its_period(self):
        save_day(DayIn(day=date(2026, 3, 4), day_off=True, name="old"), ROOT, self.db)
        save_day(DayIn(day=date(2027, 3, 4), day_off=True, name="other year"), ROOT, self.db)
        text = office_csv(date(2026, 1, 1), date(2026, 12, 31), {
            date(2026, 1, 1): ("2", "開國紀念日"), date(2026, 1, 3): ("0", "補行上班")})
        res = import_calendar(CalendarFile(csv=text), ROOT, self.db)
        self.assertEqual((res["days"], res["holidays"], res["workdays"]), (365, 1, 1))
        self.assertEqual(self.days(), {date(2026, 1, 1): True, date(2026, 1, 3): False, date(2027, 3, 4): True})
        self.assertEqual(list_calendar(self.db)[0]["name"], "開國紀念日")

    def test_wrong_files_are_refused_with_a_reason(self):
        good = office_csv(date(2026, 1, 1), date(2026, 1, 31), {})
        for text, hint in (("", "欄位"), ("Subject,Start Date\nx,2026/1/1\n", "欄位"),
                           (good.replace(",0,", ",1,", 1), "0 或 2"), (good.replace("20260105", "2026"), "日期"),
                           ("\r\n".join(l for l in good.splitlines() if "20260105" not in l), "缺少")):
            with self.subTest(hint), self.assertRaises(HTTPException) as e:
                import_calendar(CalendarFile(csv=text), ROOT, self.db)
            self.assertIn(hint, e.exception.detail)
        self.assertEqual(self.days(), {})

    def test_only_exceptions_can_be_set(self):
        with self.assertRaises(HTTPException):
            save_day(DayIn(day=date(2026, 1, 3), day_off=True), ROOT, self.db)  # a Saturday
        save_day(DayIn(day=date(2026, 1, 2), day_off=True, name="a"), ROOT, self.db)
        save_day(DayIn(day=date(2026, 1, 2), day_off=True, name="b"), ROOT, self.db)
        self.assertEqual([d["name"] for d in list_calendar(self.db)], ["b"])
        delete_day(date(2026, 1, 2), ROOT, self.db)
        self.assertEqual(self.days(), {})


if __name__ == "__main__":
    unittest.main()
