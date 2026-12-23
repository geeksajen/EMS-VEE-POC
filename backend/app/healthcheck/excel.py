"""Turns a worksheet of an Excel file into the CSV text the rest of the import reads.

.xlsx is read with openpyxl and the older .xls with xlrd. Formulas give the
value Excel last saved. Row numbers stay the same, so an import issue points at
the row the person sees in Excel.
"""
from __future__ import annotations

import csv
import io
import zipfile
from datetime import date, datetime, time, timedelta
from typing import Callable, Iterator

import xlrd
from openpyxl import load_workbook

from .columns import inspect_csv

MAX_FILE_BYTES = 50_000_000
MAX_UNZIPPED_BYTES = 1_000_000_000  # a small file can unpack to something enormous


class ExcelError(ValueError):
    """The message is for the person who chose the file."""


def _clock(t: timedelta) -> str:
    seconds = round(t.total_seconds())
    return f"{seconds // 3600:02}:{seconds % 3600 // 60:02}:{seconds % 60:02}"


def cell_text(v: object) -> str:
    if v is None:
        return ""
    if isinstance(v, bool):
        return str(v).upper()
    if isinstance(v, datetime):
        # Excel counts in fractions of a day, which rarely hit the second exactly
        v = (v + timedelta(milliseconds=500)).replace(microsecond=0)
        if v.year < 1901:  # a time of day that reached 24:00
            return _clock(timedelta(days=1) + timedelta(hours=v.hour, minutes=v.minute, seconds=v.second))
        # a cell with only a date may have its time in the next column
        return v.strftime("%Y-%m-%d" if v.time() == time(0) else "%Y-%m-%d %H:%M:%S")
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, time):
        return _clock(timedelta(hours=v.hour, minutes=v.minute, seconds=v.second, microseconds=v.microsecond))
    if isinstance(v, timedelta):
        return _clock(v)
    if isinstance(v, float) and v.is_integer() and abs(v) < 1e15:
        return str(int(v))
    return str(v)


Sheets = dict[str, Callable[[], Iterator[list[str]]]]


def _xlsx(data: bytes) -> Sheets:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        if sum(i.file_size for i in z.infolist()) > MAX_UNZIPPED_BYTES:
            raise ExcelError("Excel 檔的內容太大，請分成幾個檔案上傳")
    book = load_workbook(io.BytesIO(data), read_only=True, data_only=True)

    def rows(ws) -> Iterator[list[str]]:
        ws.reset_dimensions()  # some systems write a wrong size, which would hide rows
        last = 0
        for row in ws.iter_rows():
            if not row:
                continue
            number = next((c.row for c in row if getattr(c, "row", None)), last + 1)
            yield from ([] for _ in range(last + 1, number))  # rows left out of the file
            last = number
            yield [cell_text(c.value) for c in row]

    visible = [ws for ws in book.worksheets if ws.sheet_state == "visible"] or book.worksheets
    return {ws.title: (lambda ws=ws: rows(ws)) for ws in visible}


def _xls(data: bytes) -> Sheets:
    book = xlrd.open_workbook(file_contents=data, on_demand=True)

    def text(cell) -> str:
        if cell.ctype == xlrd.XL_CELL_DATE:
            if cell.value < 1:
                return _clock(timedelta(days=cell.value))
            if cell.value == 1:
                return "24:00:00"
            return cell_text(xlrd.xldate_as_datetime(cell.value, book.datemode))
        if cell.ctype == xlrd.XL_CELL_BOOLEAN:
            return cell_text(bool(cell.value))
        if cell.ctype == xlrd.XL_CELL_ERROR:
            return xlrd.error_text_from_code.get(cell.value, "#ERROR")
        return cell_text(cell.value)

    def rows(index: int) -> Iterator[list[str]]:
        sheet = book.sheet_by_index(index)
        for r in range(sheet.nrows):
            yield [text(c) for c in sheet.row(r)]

    names = book.sheet_names()
    visible = [i for i in range(book.nsheets) if book._sheet_visibility[i] == 0] or list(range(book.nsheets))
    return {names[i]: (lambda i=i: rows(i)) for i in visible}


def _csv(rows: Iterator[list[str]], max_chars: int) -> str:
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    blank = 0
    for row in rows:
        while row and not row[-1].strip():
            row.pop()
        if not row:
            blank += 1  # formatted but empty rows at the end are not written
            continue
        out.write("\n" * blank)
        blank = 0
        writer.writerow(row)
        if out.tell() > max_chars:
            raise ExcelError("這個工作表的資料太多，請分成幾個檔案上傳")
    return out.getvalue()


def read_excel(data: bytes, sheet: str | None, max_chars: int) -> dict:
    """The sheet names, and one sheet as CSV: the one asked for, else the first with readings."""
    if len(data) > MAX_FILE_BYTES:
        raise ExcelError("Excel 檔太大（上限 50 MB），請分成幾個檔案上傳")
    try:
        if data[:4] == b"PK\x03\x04":
            sheets = _xlsx(data)
        elif data[:4] == b"\xd0\xcf\x11\xe0":
            if "EncryptedPackage".encode("utf-16-le") in data:
                raise ExcelError("這個 Excel 檔有密碼保護，請先移除密碼再上傳")
            sheets = _xls(data)
        else:
            raise ExcelError("這不是 Excel 檔")
        if not sheets:
            raise ExcelError("這個 Excel 檔沒有工作表")
        if sheet is not None:
            if sheet not in sheets:
                raise ExcelError(f"找不到工作表「{sheet}」")
            return {"sheets": list(sheets), "sheet": sheet, "csv": _csv(sheets[sheet](), max_chars)}
        first = None
        for name, rows in sheets.items():
            text = _csv(rows(), max_chars)
            first = first or (name, text)
            if inspect_csv(text) is not None:
                first = (name, text)
                break
        return {"sheets": list(sheets), "sheet": first[0], "csv": first[1]}
    except ExcelError:
        raise
    except xlrd.XLRDError as e:
        if "encrypted" in str(e).lower():
            raise ExcelError("這個 Excel 檔有密碼保護，請先移除密碼再上傳") from e
        raise ExcelError("無法讀取這個 Excel 檔，請用 Excel 開啟後另存成 .xlsx 再上傳") from e
    except Exception as e:  # a damaged file fails in many ways inside the two libraries
        raise ExcelError("無法讀取這個 Excel 檔，請用 Excel 開啟後另存成 .xlsx 再上傳") from e
