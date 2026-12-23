"""Column mapping: files whose columns are not the documented ones.

Run from backend/:  python -m unittest discover -s tests -v
"""
from __future__ import annotations

import unittest
from datetime import datetime, timedelta, timezone

import test_import  # sets up the test database
from test_import import KW, KWH, WINNIE

from fastapi import HTTPException

from app.healthcheck.api import ImportRequest, InspectRequest, RunRequest, create_run, import_run, inspect
from app.healthcheck.columns import ColumnMapping, inspect_csv, mapping_problem, parse_time
from app.healthcheck.parser import parse_readings
from app.healthcheck.sample import generate

TPE = timezone(timedelta(hours=8))
START = datetime(2026, 1, 5, tzinfo=TPE)
N = 96


def when(i: int, fmt: str = "%Y/%m/%d %H:%M") -> str:
    return (START + timedelta(minutes=15 * i)).strftime(fmt)


def use(i: int) -> float:
    """kWh of an interval: goes up and down, unlike a register"""
    return 5 + (i * 7) % 11


def total(i: int) -> float:
    return 1000 + sum(use(k) for k in range(1, i + 1))


def uses(m: ColumnMapping) -> list[str]:
    return [c.use for c in m.columns]


class TimeTest(unittest.TestCase):
    def test_ways_to_write_the_same_time(self):
        for s, order in [
            ("2026-01-05 14:05", "ymd"), ("2026/1/5 14:05", "ymd"), ("115/01/05 14:05:00", "ymd"), ("1150105 1405", "ymd"),
            ("20260105 14:05", "ymd"), ("202601051405", "ymd"), ("2026/1/5 下午 02:05:00", "ymd"), ("2026年1月5日 14時05分", "ymd"),
            ("1/5/2026 2:05 PM", "mdy"), ("5/1/2026 14:05", "dmy"), ("26/1/5 14:05", "ymd"), ("2026-01-05T06:05:00Z", "ymd"),
            ("2026-01-05T06:05:00+00:00", "dmy"),
        ]:
            self.assertEqual(parse_time(s, TPE, order), datetime(2026, 1, 5, 14, 5, tzinfo=TPE), s)
        midnight = datetime(2026, 1, 6, tzinfo=TPE)
        for s in ("2026/1/5 24:00", "2026/1/6 上午 12:00", "2026/1/6"):
            self.assertEqual(parse_time(s, TPE), midnight, s)

    def test_not_times(self):
        for s in ("", "合計", "2026/13/45 00:00", "2026/1/5 25:00", "2026/1/5 24:15", "2026/1/5 下午 14:00", "3482931.5", "12"):
            self.assertIsNone(parse_time(s, TPE), s)


class InspectTest(unittest.TestCase):
    def read(self, text: str, **change):
        m = inspect_csv(text)["mapping"].model_copy(update=change)
        self.assertIsNone(mapping_problem(m))
        return m, parse_readings(text, mapping=m)

    def test_one_column_per_meter(self):
        text = "時間,A棟,B棟\n" + "".join(f"{when(i)},{total(i)},{2 * total(i)}\n" for i in range(N))
        m, p = self.read(text)
        self.assertEqual(uses(m), ["time", "kwh_total", "kwh_total"])
        self.assertEqual({k: len(v) for k, v in p.series.items()}, {("A棟", KWH): N, ("B棟", KWH): N})
        self.assertEqual((p.rows_total, p.rows_used), (2 * N, 2 * N))
        self.assertEqual(p.series[("B棟", KWH)][START + timedelta(minutes=15)], 2 * total(1))

    def test_unclear_values_are_asked_about(self):
        text = "時間,A棟\n" + "".join(f"{when(i)},{use(i)}\n" for i in range(N))
        m = inspect_csv(text)["mapping"]
        self.assertEqual(uses(m), ["time", ""])  # kW or kWh of the interval: the file does not say
        self.assertIn("A棟", mapping_problem(m))

    def test_one_column_per_metric_after_a_preamble(self):
        text = ("能源管理系統匯出\n期間,2026/01/05,2026/01/06\n\n序號,日期,時刻,設備名稱,需量(kW),累計電度(kWh),電壓(V)\n" + "".join(
            f"{k},{when(i, '%Y/%m/%d')},{when(i, '%H:%M')},{name},{use(i)},{total(i)},220\n"
            for k, (name, i) in enumerate((n, i) for n in ("空調", "照明") for i in range(N))))
        m, p = self.read(text)
        self.assertEqual(uses(m), ["ignore", "time", "clock", "meter", "kw", "kwh_total", "ignore"])
        self.assertEqual(set(p.series), {("空調", KW), ("空調", KWH), ("照明", KW), ("照明", KWH)})
        self.assertFalse(p.issues.counts)

    def test_single_meter_needs_a_name(self):
        text = "Date;Time;kWh\n" + "".join(f"{when(i, '%d/%m/%Y')};{when(i, '%H:%M')};{total(i)}\n" for i in range(12 * N))
        m = inspect_csv(text)["mapping"]
        self.assertEqual((m.delimiter, uses(m), m.date_order), (";", ["time", "clock", "kwh_total"], "dmy"))
        self.assertIn("哪一顆電錶", mapping_problem(m))
        m.columns[2].meter_id = "MAIN"
        self.assertEqual(set(parse_readings(text, mapping=m).series), {("MAIN", KWH)})

    def test_ambiguous_date_order_is_asked_about(self):
        text = "Date,Tag,kWh\n" + "".join(f"{when(i, '%m/%d/%Y %H:%M')},A,{total(i)}\n" for i in range(N))
        m = inspect_csv(text)["mapping"]
        self.assertEqual(m.date_order, "")
        self.assertIn("日期", mapping_problem(m))

    def test_interval_energy_becomes_average_kw(self):
        text = "時間,電錶,用電量(kWh)\n" + "".join(f"{when(i)},A,{use(i)}\n" for i in range(N))
        m, p = self.read(text)
        self.assertEqual(uses(m)[2], "kwh_interval")
        self.assertEqual(p.series[("A", KW)][START], use(0) * 4)
        # stamps that open the interval belong to the next one here
        _, p = self.read(text, stamp="start")
        self.assertEqual(p.series[("A", KW)][START + timedelta(minutes=15)], use(0) * 4)

    def test_interval_energy_of_an_hour_is_refused(self):
        text = "時間,電錶,用電量(kWh)\n" + "".join(f"{when(4 * i)},A,{use(i)}\n" for i in range(N))
        _, p = self.read(text)
        self.assertEqual((p.series, p.rows_used, p.issues.counts["WRONG_STEP_REJECTED"]), ({}, 0, 1))
        text = "時間,電錶,需量kW\n" + "".join(f"{when(4 * i)},A,{use(i)}\n" for i in range(N))
        _, p = self.read(text)
        self.assertEqual((len(p.series), p.issues.counts["WRONG_STEP"]), (1, 1))

    def test_metric_names_of_another_system(self):
        text = "Tag,量測項目,時間,數值\n" + "".join(
            f"A,{what},{when(i)},{v}\n" for i in range(N) for what, v in (("正向有效電度", total(i)), ("瞬時功率", use(i)), ("線電壓", 380)))
        m, p = self.read(text)
        self.assertEqual(uses(m), ["meter", "metric", "time", "value"])
        self.assertEqual(m.metrics, {"正向有效電度": "kwh_total", "瞬時功率": "kw", "線電壓": "ignore"})
        self.assertEqual({k: len(v) for k, v in p.series.items()}, {("A", KWH): N, ("A", KW): N})
        self.assertEqual(p.rows_total, 2 * N)  # what was left out on purpose is not a problem

    def test_units_in_a_second_header_row_and_a_meter_added_later(self):
        text = "時間,A,A,C\n,kWh,kW,kWh\n" + "".join(
            f"{when(i)},{total(i)},{use(i)},{total(i) if i > 60 else ''}\n" for i in range(N))
        m, p = self.read(text)
        self.assertEqual([(c.name, c.use, c.meter_id) for c in m.columns[1:]],
                         [("A kWh", "kwh_total", "A"), ("A kW", "kw", "A"), ("C kWh", "kwh_total", "C")])
        self.assertEqual(len(p.series[("C", KWH)]), N - 61)

    def test_no_header(self):
        text = "".join(f"{when(i)},A,{total(i)}\n" for i in range(N))
        found = inspect_csv(text)
        self.assertEqual((found["has_header"], found["mapping"].first_row, uses(found["mapping"])),
                         (False, 0, ["time", "meter", "kwh_total"]))
        self.assertEqual(len(parse_readings(text, mapping=found["mapping"]).series[("A", KWH)]), N)

    def test_nothing_to_read(self):
        for text in ("", "a,b\n1,2\n", "名稱,備註\n總錶,2026/01/01\n"):
            self.assertIsNone(inspect_csv(text))

    def test_problems(self):
        def problem(*cols, **kw):
            return mapping_problem(ColumnMapping(columns=[dict(name=n, use=u, meter_id=m) for n, u, m in cols], **kw))
        t = ("t", "time", "")
        self.assertIsNone(problem(t, ("a", "kw", "A"), ("b", "kwh_total", "A")))
        self.assertIn("時間", problem(("a", "kw", "A")))
        self.assertIn("讀數", problem(t))
        self.assertIn("只能有一欄", problem(t, t, ("a", "kw", "A")))
        self.assertIn("只留一欄", problem(t, ("a", "kw", "A"), ("b", "kw", " A ")))
        self.assertIn("換算成 kW", problem(t, ("a", "kw", "A"), ("b", "kwh_interval", "A")))
        self.assertIn("一起指定", problem(t, ("a", "value", "A")))
        both = {"P": "kw", "E": "kwh_interval"}
        self.assertIn("換算成 kW", problem(t, ("m", "meter", ""), ("k", "metric", ""), ("v", "value", ""), metrics=both))


class MappedImportTest(unittest.TestCase):
    setUp = test_import.ImportTest.setUp

    def look(self, text: str) -> dict:
        return inspect(InspectRequest(readings_csv=text), self.db)

    def month(self, first: int, header: str = "時間,A棟,B棟") -> str:
        return header + "\n" + "".join(f"{when(i)},{total(i)},{use(i)}\n" for i in range(first, first + N))

    def test_documented_columns_need_no_questions(self):
        readings, _, _ = generate(days=14, seed=7)
        r = self.look(readings)
        self.assertEqual((r["ready"], r["remembered"]), (True, False))
        plain = create_run(RunRequest(readings_csv=readings), self.db)
        mapped = create_run(RunRequest(readings_csv=readings, mapping=r["mapping"]), self.db)
        for key in ("summary", "import_issues", "rows_total", "rows_used"):
            self.assertEqual(plain[key], mapped[key], key)

    def test_import_follows_the_mapping_and_the_next_file_reuses_it(self):
        r = self.look(self.month(0))
        self.assertEqual((r["ready"], uses(r["mapping"])), (False, ["time", "kwh_total", ""]))
        with self.assertRaises(HTTPException) as e:
            create_run(RunRequest(readings_csv=self.month(0), mapping=r["mapping"]), self.db)
        self.assertEqual(e.exception.status_code, 422)

        m = r["mapping"]
        m.columns[1].meter_id, m.columns[2].use, m.columns[2].meter_id = "MAIN", "kw", "SUB"
        run = create_run(RunRequest(readings_csv=self.month(0), mapping=m), self.db)
        self.assertFalse(self.look(self.month(N))["remembered"])  # only checked, not imported
        res = import_run(run["run_id"], ImportRequest(), WINNIE, self.db)
        self.assertEqual((res["meters"], res["raw_added"]), (2, 2 * N))

        again = self.look(self.month(N))
        self.assertEqual((again["ready"], again["remembered"]), (True, True))
        self.assertEqual([(c.use, c.meter_id) for c in again["mapping"].columns], [("time", ""), ("kwh_total", "MAIN"), ("kw", "SUB")])
        self.assertFalse(self.look(self.month(N, "時間,A棟,C棟"))["remembered"])

    def test_not_readings(self):
        with self.assertRaises(HTTPException) as e:
            self.look("名稱\n總錶\n")
        self.assertEqual(e.exception.status_code, 422)


if __name__ == "__main__":
    unittest.main()
