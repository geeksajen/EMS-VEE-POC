"""Reading Excel files.

Run from backend/:  python -m unittest discover -s tests -v
"""
from __future__ import annotations

import io
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

import test_import  # sets up the test database
from test_import import KW, KWH, WINNIE

from fastapi import HTTPException
from openpyxl import Workbook

from app.healthcheck.api import ImportRequest, RunRequest, create_run, excel, import_run
from app.healthcheck.columns import inspect_csv
from app.healthcheck.excel import ExcelError, read_excel
from app.healthcheck.parser import parse_readings

TPE = timezone(timedelta(hours=8))
START = datetime(2026, 1, 5)
N = 97
LIMIT = 10_000_000


def stamp(i: int) -> datetime:
    return START + timedelta(minutes=15 * i)


def saved(book) -> bytes:
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def workbook(rows: list[list], *, title: str = "讀值", notes: bool = False) -> bytes:
    book = Workbook()
    ws = book.active
    if notes:
        ws.title = "說明"
        ws.append(["由能源管理系統匯出"])
        ws = book.create_sheet()
    ws.title = title
    for r in rows:
        ws.append(r)
    return saved(book)


class ExcelTest(unittest.TestCase):
    def series(self, data: bytes, sheet: str | None = None):
        text = read_excel(data, sheet, LIMIT)["csv"]
        return parse_readings(text, mapping=inspect_csv(text)["mapping"])

    def expect_all(self, p, value=lambda i: 1000 + 1.5 * i):
        got = p.series[("A", KWH)]
        self.assertEqual(got, {stamp(i).replace(tzinfo=TPE).astimezone(timezone.utc): value(i) for i in range(N)})
        self.assertFalse(p.issues.counts)

    def test_date_cells(self):
        data = workbook([["時間", "電錶", "kWh"]] + [[stamp(i), "A", 1000 + 1.5 * i] for i in range(N)])
        self.expect_all(self.series(data))

    def test_date_and_time_cells_in_two_columns(self):
        rows = [["日期", "時刻", "電錶", "kWh"]] + [[stamp(i).date(), stamp(i).time(), "A", 1000 + 1.5 * i] for i in range(N)]
        self.expect_all(self.series(workbook(rows)))
        rows[1:] = [[datetime(r[0].year, r[0].month, r[0].day), *r[1:]] for r in rows[1:]]
        self.expect_all(self.series(workbook(rows)))

    def test_midnight_as_24(self):
        # Excel keeps 24:00 as one whole day
        rows = [["日期", "時刻", "電錶", "kWh"]] + [
            [START + timedelta(days=(i - 1) // 96), timedelta(minutes=15 * ((i - 1) % 96 + 1)), "A", 1000 + 1.5 * i] for i in range(1, N)]
        p = self.series(workbook(rows))
        self.assertEqual(len(p.series[("A", KWH)]), N - 1)
        self.assertEqual(max(p.series[("A", KWH)]), datetime(2026, 1, 5, 16, tzinfo=timezone.utc))

    def test_imprecise_date_numbers(self):
        book = Workbook()
        ws = book.active
        ws.append(["時間", "電錶", "kWh"])
        day0 = (START - datetime(1899, 12, 30)).days
        for i in range(N):
            ws.append([day0 + round(i / 96, 8) - 2e-9, "A", 1000 + 1.5 * i])
            ws.cell(ws.max_row, 1).number_format = "yyyy/mm/dd hh:mm"
        self.expect_all(self.series(saved(book)))

    def test_text_dates_and_the_sheet_with_the_readings(self):
        rows = [["時間", "電錶", "kWh"]] + [[f"115/{stamp(i):%m/%d %H:%M}", "A", 1000 + 1.5 * i] for i in range(N)]
        data = workbook(rows, notes=True)
        r = read_excel(data, None, LIMIT)
        self.assertEqual((r["sheets"], r["sheet"]), (["說明", "讀值"], "讀值"))
        self.expect_all(self.series(data))
        self.assertEqual(read_excel(data, "說明", LIMIT)["csv"], "由能源管理系統匯出\n")

    def test_merged_headers_and_row_numbers(self):
        book = Workbook()
        ws = book.active
        ws["A1"] = "用電紀錄"
        for cell, v in {"A4": "時間", "B4": "A棟", "D4": "B棟", "B5": "kWh", "C5": "kW", "D5": "kWh", "E5": "kW"}.items():
            ws[cell] = v
        for area in ("A1:E1", "A4:A5", "B4:C4", "D4:E4"):
            ws.merge_cells(area)
        for i in range(N):
            ws.append([stamp(i), 1000 + i, 4.5, 2000 + i, "故障" if i == 3 else 5])
        p = self.series(saved(book))
        self.assertEqual({k: len(v) for k, v in p.series.items()},
                         {("A棟", KWH): N, ("A棟", KW): N, ("B棟", KWH): N, ("B棟", KW): N - 1})
        self.assertEqual([(s["row"], s["code"]) for s in p.issues.samples], [(9, "NOT_NUMERIC")])

    def test_wrong_size_in_the_file(self):
        import re
        import zipfile

        data = workbook([["時間", "電錶", "kWh"]] + [[stamp(i), "A", 1000 + 1.5 * i] for i in range(N)])
        out = io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(data)) as src, zipfile.ZipFile(out, "w") as dst:
            for name in src.namelist():
                body = src.read(name)
                if name.endswith("sheet1.xml"):
                    body, n = re.subn(rb'<dimension ref="[^"]*"', b'<dimension ref="A1"', body)
                    self.assertEqual(n, 1)
                dst.writestr(name, body)
        self.expect_all(self.series(out.getvalue()))

    def test_old_xls(self):
        # date cells and time cells of an Excel 97 file, made with xlwt
        self.expect_all(self.series((Path(__file__).parent / "data" / "readings.xls").read_bytes()))

    def test_files_that_cannot_be_read(self):
        good = workbook([["a"]])
        for data, words in [
            (b"a,b\n1,2\n", "不是 Excel"), (good[:300], "另存成"), (b"\xd0\xcf\x11\xe0" + b"\0" * 600, "另存成"),
            (b"\xd0\xcf\x11\xe0" + "EncryptedPackage".encode("utf-16-le"), "密碼"),
        ]:
            with self.assertRaises(ExcelError) as e:
                read_excel(data, None, LIMIT)
            self.assertIn(words, str(e.exception))
        with self.assertRaises(ExcelError):
            read_excel(good, "沒有", LIMIT)
        with self.assertRaises(ExcelError) as e:
            read_excel(workbook([["x" * 50]] * 10), None, 100)
        self.assertIn("太多", str(e.exception))


class UploadTest(unittest.TestCase):
    setUp = test_import.ImportTest.setUp

    def test_upload_then_import(self):
        data = workbook([["時間", "電錶", "kWh"]] + [[stamp(i), "A", 1000 + 1.5 * i] for i in range(N)])
        with self.assertRaises(HTTPException) as e:
            excel(b"x", None)
        self.assertEqual(e.exception.status_code, 422)
        text = excel(data, "讀值")["csv"]
        run = create_run(RunRequest(readings_csv=text, mapping=inspect_csv(text)["mapping"]), self.db)
        self.assertEqual(import_run(run["run_id"], ImportRequest(), WINNIE, self.db)["raw_added"], N)


if __name__ == "__main__":
    unittest.main()
