"""Monthly report and data export.

Run from backend/:  python -m unittest discover -s tests -v
"""
from __future__ import annotations

import asyncio
import csv
import io
import unittest
from datetime import date, datetime, timedelta, timezone

import test_import  # sets up the test database
from test_import import HEADER, WINNIE

from openpyxl import load_workbook

from app.healthcheck.api import ImportRequest, RunRequest, create_run, import_run
from app.quality import EditAction, MetricType
from app.reports.api import export_csv
from app.reports.excel import workbook
from app.reports.monthly import available_months, monthly_report
from app.schemas import EditRequest
from app.vee.editing import apply_edit

TPE = timezone(timedelta(hours=8))
NOV30 = datetime(2025, 11, 30, tzinfo=TPE)
FIRST = 96            # index of 2025-12-01 00:00 local
LAST = 96 * 32        # index of 2026-01-01 00:00 local
MASTER = "meter_id,name,max_rated_kw,parent_meter_id\nMAIN,=1+1,500,\nSUB,分錶,100,MAIN\n"


def stamp(i: int) -> datetime:
    return NOV30 + timedelta(minutes=15 * i)


class ReportTest(unittest.TestCase):
    setUp = test_import.ImportTest.setUp

    def load(self, series: dict[tuple[str, str], dict[int, float]], meters: str | None = MASTER):
        body = "".join(f"{stamp(i).isoformat()},{m},{k},{v}\n" for (m, k), pts in series.items() for i, v in pts.items())
        run = create_run(RunRequest(source_name="t.csv", readings_csv=HEADER + body, meters_csv=meters), self.db)
        import_run(run["run_id"], ImportRequest(), WINNIE, self.db)

    def december(self) -> dict:
        return monthly_report(self.db, date(2025, 12, 1))

    def full(self, step: float = 1.0) -> dict[int, float]:
        return {i: 1000 + i * step for i in range(FIRST - 10, LAST + 10)}

    def export(self, **kw) -> list[dict]:
        async def read(res):
            return "".join([part async for part in res.body_iterator])
        args = {"meter_id": None, "metric_type": None, "start": date(2025, 12, 1), "end": date(2025, 12, 31), **kw}
        return list(csv.DictReader(io.StringIO(asyncio.run(read(export_csv(db=self.db, **args))).lstrip("\ufeff"))))

    def test_month_equals_register_difference(self):
        self.load({("MAIN", "kWh"): self.full(2.0), ("SUB", "kWh"): self.full()})
        r = self.december()
        main, sub = r["meters"]
        self.assertEqual((main["meter_id"], sub["parent_meter_id"]), ("MAIN", "MAIN"))
        self.assertEqual(main["kwh"], 31 * 96 * 2.0)
        self.assertEqual((main["register_kwh"], main["register_gap_kwh"]), (main["kwh"], 0))
        self.assertEqual(main["coverage_pct"], 100.0)
        self.assertEqual(r["top_level"]["kwh"], main["kwh"])  # sub-meters are not counted twice
        self.assertTrue(all(d["measured"] == 192.0 for d in main["daily"]))
        self.assertEqual(len(main["daily"]), 31)
        self.assertTrue(r["final"])

    def test_months_follow_the_interval_end_convention(self):
        self.load({("SUB", "kW"): {i: 1.0 + i / 1e4 for i in range(FIRST - 5, FIRST + 1)}})
        self.assertEqual(available_months(self.db), ["2025-11"])  # Dec 1 00:00 still belongs to November

    def test_unresolved_makes_it_provisional_and_is_not_counted(self):
        pts = self.full()
        for i in range(FIRST + 200, FIRST + 210):
            del pts[i]
        self.load({("SUB", "kWh"): pts})
        r = self.december()
        (m,) = r["meters"]
        self.assertFalse(r["final"])
        self.assertEqual(m["unresolved_points"], 11)  # the gap and the delta that spans it
        self.assertEqual(m["kwh"], 31 * 96 - 11)
        self.assertEqual(m["register_gap_kwh"], -11)
        self.assertEqual(sum(d["unresolved_points"] for d in m["daily"]), 11)

    def test_meter_exchange_disables_the_register_check(self):
        self.load({("SUB", "kWh"): {i: v if i < FIRST + 500 else v - 1500 for i, v in self.full().items()}})
        (m,) = self.december()["meters"]
        self.assertIsNone(m["register_kwh"])
        self.assertIn("換表", m["register_note"])

    def test_unit_change_disables_the_register_check(self):
        self.load({("SUB", "kWh"): {i: v if i < FIRST + 500 else v * 1000 for i, v in self.full().items()}})
        (m,) = self.december()["meters"]
        self.assertEqual((m["kwh"], m["register_kwh"]), (499.0, None))
        self.assertIn("單位", m["register_note"])

    def test_large_step_after_an_outage_still_allows_the_check(self):
        pts = {i: v for i, v in self.full(20.0).items() if not FIRST + 100 <= i < FIRST + 110}
        self.load({("SUB", "kWh"): pts})
        (m,) = self.december()["meters"]
        self.assertIsNone(m["register_note"])
        self.assertEqual(m["register_gap_kwh"], -11 * 20.0)

    def test_edits_show_up_by_source_and_in_the_change_list(self):
        self.load({("SUB", "kWh"): self.full(), ("SUB", "kW"): {i: 10 + i % 7 for i in range(FIRST, LAST + 1)}})
        apply_edit(self.db, EditRequest(
            meter_id="SUB", metric_type=MetricType.KWH_IMPORT, start_time=stamp(FIRST + 1), end_time=stamp(FIRST + 4),
            action=EditAction.MANUAL_OVERRIDE, value=3.0, reason_code="OTHER", comment="=cmd"), "alice")
        self.db.commit()
        r = self.december()
        (m,) = r["meters"]
        self.assertEqual(m["kwh_by_source"], {"measured": 31 * 96 - 4.0, "estimated": 0.0, "edited": 12.0})
        self.assertEqual((m["peak_kw"], m["edited_points"], m["register_gap_kwh"]), (16.0, 4, 8.0))
        (c,) = r["changes"]
        self.assertEqual((c["points"], c["kwh_change"], c["actor_id"]), (4, 8.0, "alice"))

    def test_excel_opens_and_never_contains_formulas(self):
        self.load({("MAIN", "kWh"): self.full()})
        wb = load_workbook(io.BytesIO(workbook(self.december())))
        self.assertEqual(wb.sheetnames, ["摘要", "每日用電", "異常統計", "人工處理"])
        cells = [c for ws in wb for row in ws.iter_rows() for c in row]
        self.assertFalse([c.value for c in cells if c.data_type == "f"])
        self.assertIn("=1+1", [c.value for c in cells])
        self.assertEqual(wb["每日用電"].max_row, 32)

    def test_data_that_stops_early_is_not_final(self):
        self.load({("SUB", "kWh"): {i: v for i, v in self.full().items() if i < FIRST + 960}})
        r = self.december()
        self.assertEqual((r["final"], r["unresolved_points"], r["meters_partial"]), (False, 0, 1))
        (m,) = r["meters"]  # checked against its last reading instead
        self.assertEqual((m["kwh"], m["register_gap_kwh"]), (959.0, 0))

    def test_data_that_starts_late_is_not_final(self):
        self.load({("SUB", "kWh"): {i: v for i, v in self.full().items() if i >= FIRST + 960}})
        r = self.december()
        self.assertEqual((r["final"], r["meters_partial"]), (False, 1))
        self.assertEqual(r["meters"][0]["register_gap_kwh"], 0)

    def test_missing_boundary_reading_cannot_be_checked(self):
        self.load({("SUB", "kWh"): {i: v for i, v in self.full().items() if i != LAST}})
        (m,) = self.december()["meters"]
        self.assertIsNone(m["register_gap_kwh"])
        self.assertIn("無法核對", m["register_note"])

    def test_empty_month(self):
        r = self.december()
        self.assertEqual((r["meters"], r["final"], r["top_level"]["kwh"]), ([], False, None))
        workbook(r)

    def test_export_matches_the_report(self):
        pts = self.full()
        del pts[FIRST + 50]
        self.load({("MAIN", "kWh"): pts, ("SUB", "kW"): {i: 10 + i % 7 for i in range(FIRST, LAST + 1)}})
        rows = self.export()
        self.assertEqual(len(rows), 2 * 31 * 96)
        self.assertEqual(rows[0]["interval_end"], "2025-12-01 00:15:00+08:00")
        self.assertEqual(rows[0]["meter_name"], "'=1+1")
        kwh = [r for r in rows if r["metric"] == "kWh_interval"]
        self.assertAlmostEqual(sum(float(r["value"]) for r in kwh if r["value"]), self.december()["meters"][0]["kwh"])
        self.assertEqual(sum(1 for r in kwh if r["status"] == "FAILED_UNRESOLVED" and r["value"] == ""), 2)
        one_day = self.export(meter_id="SUB", metric_type=MetricType.KW_DEMAND, end=date(2025, 12, 1))
        self.assertEqual((len(one_day), one_day[-1]["interval_end"]), (96, "2025-12-02 00:00:00+08:00"))


if __name__ == "__main__":
    unittest.main()
