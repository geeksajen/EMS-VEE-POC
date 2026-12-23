"""Column mapping: read files whose columns are not the ones we document.

`inspect_csv` looks at a file and proposes what each column is; the person
corrects the proposal, and `parse_readings` then follows the mapping. The
mapping is kept with the health check, so an import reads the file exactly as it
was checked, and the next file with the same columns needs no questions.

Supported shapes: one reading per row with a column naming the metric, one
column per metric, one column per meter, and files of a single meter.
"""
from __future__ import annotations

import csv
import io
import re
from datetime import date, datetime, timedelta, timezone
from typing import Iterator, Literal

from pydantic import BaseModel, Field

METRIC_KINDS = ("kwh_total", "kwh_interval", "kw")
Use = Literal["", "ignore", "time", "clock", "meter", "metric", "value", "kwh_total", "kwh_interval", "kw"]
MAX_COLUMNS = 1000
MAX_DISTINCT = 40  # a metric column holds a few names; more than this is something else
PREAMBLE_ROWS = 40


class Column(BaseModel):
    name: str = Field("", max_length=200)
    # "" = not decided yet; `value` = its metric is named by the `metric` column
    use: Use = ""
    meter_id: str = Field("", max_length=64, description="for a value column, when no column names the meter")


class ColumnMapping(BaseModel):
    delimiter: Literal[",", ";", "\t"] = ","
    first_row: int = Field(1, ge=0, description="0-based row of the first reading")
    columns: list[Column] = Field(..., min_length=1, max_length=MAX_COLUMNS)
    date_order: Literal["", "ymd", "mdy", "dmy"] = "ymd"
    metrics: dict[str, Literal["", "ignore", "kwh_total", "kwh_interval", "kw"]] = Field(default_factory=dict)
    # whether a time stamp closes or opens the 15 minutes of a kW or interval kWh value
    stamp: Literal["end", "start"] = "end"

    def index(self, use: str) -> int | None:
        return next((i for i, c in enumerate(self.columns) if c.use == use), None)

    def values(self) -> list[int]:
        return [i for i, c in enumerate(self.columns) if c.use in METRIC_KINDS or c.use == "value"]


def mapping_problem(m: ColumnMapping) -> str | None:
    """Why this mapping cannot be used, in words for the person who made it."""
    uses = [c.use for c in m.columns]
    if "" in uses:
        return f"請選擇「{m.columns[uses.index('')].name}」的用途"
    for use, label in (("time", "時間"), ("clock", "時刻"), ("meter", "電錶編號"), ("metric", "量測項目"), ("value", "數值")):
        if uses.count(use) > 1:
            return f"只能有一欄是「{label}」"
    if "time" not in uses:
        return "請指定哪一欄是時間"
    if not m.date_order:
        return "請選擇日期的順序"
    values = m.values()
    if not values:
        return "請指定哪一欄是讀數"
    if ("metric" in uses) != ("value" in uses):
        return "「量測項目」和「數值」要一起指定"
    if "metric" in uses:
        if len(values) > 1:
            return "指定「量測項目」後，讀數只能有「數值」這一欄"
        if "" in m.metrics.values():
            return "請選擇每個量測項目的意思"
        kinds = {k for k in m.metrics.values() if k != "ignore"}
        if not kinds:
            return "至少要匯入一個量測項目"
        if {"kwh_interval", "kw"} <= kinds:
            return "每 15 分鐘用電量會換算成 kW，不能和 kW 同時匯入，請選其中一個"
        return None
    seen: dict[tuple[str, str], str] = {}
    for i in values:
        c = m.columns[i]
        if "meter" not in uses and not c.meter_id.strip():
            return f"請填寫「{c.name}」是哪一顆電錶"
        key = ("" if "meter" in uses else c.meter_id.strip(), "kwh" if c.use == "kwh_total" else "kw")
        if key in seen:
            whose = f"電錶「{key[0]}」" if key[0] else "同一顆電錶"
            if {seen[key], c.use} == {"kwh_interval", "kw"}:
                return f"{whose}的每 15 分鐘用電量會換算成 kW，不能和 kW 同時匯入，請選其中一個"
            return f"{whose}有兩欄相同的讀數，請只留一欄"
        seen[key] = c.use
    return None


# ---------------------------------------------------------------- dates

_DATE = re.compile(r"^(\d{1,4})\s*[-/.年]\s*(\d{1,2})\s*[-/.月]\s*(\d{1,4})日?(?!\d)(.*)$")
_COMPACT = re.compile(r"^(\d{3,4})(\d\d)(\d\d)(?:[ T]?(\d{4}(?:\d\d)?)|[ T]+(.*))?$")
_CLOCK = re.compile(
    r"^[T\s]*(上午|下午|AM|PM)?\s*(\d{1,2})\s*[:：時]\s*(\d{1,2})(?:\s*[:：分]\s*(\d{1,2})(?:\.\d+)?)?\s*[分秒]?\s*(AM|PM)?$", re.I
)
_CLOCK_DIGITS = re.compile(r"^\s*(\d\d)(\d\d)(\d\d)?$")


def _year(y: int) -> int:
    if y < 100:
        return 2000 + y
    return y + 1911 if y < 200 else y  # 民國


def _clock(s: str) -> timedelta | None:
    s = s.strip()
    if not s:
        return timedelta(0)
    if m := _CLOCK.match(s):
        h, mi, sec = int(m[2]), int(m[3]), int(m[4] or 0)
        half = (m[1] or m[5] or "").upper()
        if half:
            if not 1 <= h <= 12:
                return None
            h = h % 12 + (12 if half in ("下午", "PM") else 0)
    elif m := _CLOCK_DIGITS.match(s):
        h, mi, sec = int(m[1]), int(m[2]), int(m[3] or 0)
    else:
        return None
    if mi > 59 or sec > 59 or h > 24 or (h == 24 and (mi or sec)):
        return None
    return timedelta(hours=h, minutes=mi, seconds=sec)  # 24:00 is the next day's 00:00


def _split_date(s: str) -> tuple[tuple[int, int, int], str] | None:
    s = s.strip()
    if m := _DATE.match(s):
        return (int(m[1]), int(m[2]), int(m[3])), m[4]
    if (m := _COMPACT.match(s)) and _valid((int(m[1]), int(m[2]), int(m[3])), "ymd"):
        return (int(m[1]), int(m[2]), int(m[3])), m[4] or m[5] or ""
    return None


def _valid(parts: tuple[int, int, int], order: str) -> date | None:
    y, mo, d = (parts[order.index(c)] for c in "ymd")
    try:
        day = date(_year(y), mo, d)
    except ValueError:
        return None
    return day if 1990 <= day.year <= 2100 else None


def parse_time(s: str, tz: timezone, order: str = "ymd") -> datetime | None:
    """A time stamp as systems in Taiwan write it, in UTC. ISO 8601 with an offset is always understood."""
    s = s.strip()
    iso = s.replace("/", "-")
    if iso.endswith(("Z", "z")):
        iso = iso[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(iso)
        if dt.year < 1990:
            raise ValueError(s)
    except ValueError:
        if (found := _split_date(s)) is None:
            return None
        # a year of three or four digits up front leaves no doubt
        day = _valid(found[0], "ymd" if found[0][0] > 31 else order)
        clock = _clock(found[1])
        if day is None or clock is None:
            return None
        dt = datetime(day.year, day.month, day.day) + clock
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=tz)
    return dt.astimezone(timezone.utc)


# ---------------------------------------------------------------- reading

def sniff_delimiter(text: str) -> str:
    head = "\n".join(text[:20_000].splitlines()[:PREAMBLE_ROWS])
    return max((",", "\t", ";"), key=head.count)


def rows_of(text: str, delimiter: str) -> Iterator[list[str]]:
    return csv.reader(io.StringIO(text), delimiter=delimiter)


def number(s: str) -> float | None:
    try:
        return float(s.replace(",", ""))
    except ValueError:
        return None


# ---------------------------------------------------------------- guessing

_NOT_OURS = ("kvar", "kva", "volt", "電壓", "電流", "amp", "功因", "功率因", "頻率", "hz", "溫度", "濕度", "費", "金額")
_COUNTERS = {"序號", "項次", "編號", "no", "no.", "id", "#", "index"}
_KWH = ("kwh", "度數", "電度", "電量", "energy", "累計", "累積", "讀數", "讀值")
_INTERVAL = ("區間", "每15分", "interval", "usage", "consumption")
_KW = ("kw", "需量", "功率", "demand", "power")
_TIME = ("time", "date", "時間", "日期", "時刻", "ts")
_METER = ("meter", "device", "電錶", "電表", "錶號", "表號", "電號", "設備", "迴路", "回路", "測點", "tag", "point")
_UNIT_TAIL = re.compile(
    r"[\s_\-/:：(（\[]*(kwh(_import|_total|_interval)?|kw(_demand)?|累[積計](電度|電量|用電量|讀數)?|用電量|電度|度數|讀數|讀值|需量|功率)[\s)）\]]*$", re.I
)


def _kind(name: str) -> str:
    """ignore / kwh / kwh_interval / kw, or "" when the name says nothing."""
    n = name.lower()
    if any(w in n for w in _NOT_OURS) or n.strip() == "pf":
        return "ignore"
    if any(w in n for w in _INTERVAL):
        return "kwh_interval"
    if any(w in n for w in _KWH):
        return "kwh"
    return "kw" if any(w in n for w in _KW) else ""


def _meter_of(name: str) -> str:
    while (short := _UNIT_TAIL.sub("", name)) != name:
        name = short
    return name.strip()[:64]


def _is_date(cell: str) -> bool:
    return bool(_DATE.match(cell.strip())) and any(_valid(_split_date(cell)[0], o) for o in ("ymd", "mdy", "dmy"))


def _time_cell(row: list[str]) -> int | None:
    """The column of a data row that holds its date."""
    for i, cell in enumerate(row):
        if _is_date(cell):
            return i
    return 0 if row and _split_date(row[0]) else None


def _find_header(head: list[list[str]]) -> tuple[int, int, list[str]] | None:
    """(first data row, time column, column names)"""
    for r, row in enumerate(head):
        t = _time_cell(row)
        if t is not None and any(number(c) is not None for i, c in enumerate(row) if i != t):
            break
    else:
        return None
    dated = lambda k: len(head[k]) > t and _split_date(head[k][t]) is not None  # noqa: E731
    while r > 0 and dated(r - 1):  # rows before it whose values are empty
        r -= 1
    above = [k for k in range(r) if any(c.strip() for c in head[k])]
    names: list[str] = []
    if above and sum(1 for c in head[above[-1]] if c.strip()) >= 2:
        names = [c.strip().lstrip("\ufeff") for c in head[above[-1]]]
        # a row with only units under the real names
        if not (names[t] if t < len(names) else "") and len(above) > 1:
            upper = [c.strip().lstrip("\ufeff") for c in head[above[-2]]]
            if t < len(upper) and upper[t]:
                for i in range(t + 1, len(names)):  # a cell merged over several columns only fills the first
                    upper += [""] * (i + 1 - len(upper))
                    if names[i] and not upper[i] and i > t + 1:
                        upper[i] = upper[i - 1]
                names = [f"{a} {b}".strip() for a, b in zip(upper + [""] * len(names), names + [""] * len(upper))]
                names = names[: max(len(upper), len(head[above[-1]]))]
    return r, t, names


def _date_order(orders: set[str]) -> str:
    return "ymd" if orders == {"ymd"} else next(iter(orders)) if len(orders) == 1 else ""


def inspect_csv(text: str) -> dict | None:
    """Propose a mapping. None when no row has both a date and a number."""
    delimiter = sniff_delimiter(text)
    head: list[list[str]] = []
    for row in rows_of(text, delimiter):
        head.append(row)
        if len(head) >= PREAMBLE_ROWS + 10:
            break
    found = _find_header(head)
    if found is None:
        return None
    first_row, t, names = found
    data = [r for r in head[first_row:] if any(c.strip() for c in r)]
    width = max(max(len(r) for r in data), len(names))
    if width > MAX_COLUMNS:
        return None
    has_header = bool(names)
    names = [(names[i] if i < len(names) else "") or f"第 {i + 1} 欄" for i in range(width)]
    cells = lambda i: [r[i].strip() for r in data if i < len(r) and r[i].strip()]  # noqa: E731
    sample = [cells(i)[:3] for i in range(width)]

    # one pass over the whole file: the names in each text column, and which date orders fit
    distinct: list[dict[str, None] | None] = [{} for _ in range(width)]
    orders, dates_seen = {"ymd", "mdy", "dmy"}, set()
    for r, row in enumerate(rows_of(text, delimiter)):
        if r < first_row:
            continue
        for i, cell in enumerate(row[:width]):
            seen = distinct[i]
            if seen is not None and cell.strip() and cell.strip() not in seen:
                seen[cell.strip()] = None
                if len(seen) > MAX_DISTINCT:
                    distinct[i] = None
        parts = _split_date(row[t]) if t < len(row) else None
        if parts and parts[0] not in dates_seen:
            dates_seen.add(parts[0])
            fit = {"ymd"} if parts[0][0] > 31 else {o for o in orders if _valid(parts[0], o)}
            orders = (orders & fit) or orders  # a stray bad date does not decide

    uses = [""] * width
    uses[t] = "time"
    dates_only = all((s := _split_date(c)) is None or not s[1].strip() for c in cells(t))
    if dates_only and t + 1 < width and cells(t + 1) and all(_clock(c) is not None for c in cells(t + 1)):
        clocky = any(":" in c or "：" in c or "時" in c for c in cells(t + 1))
        if clocky or any(w in names[t + 1].lower() for w in _TIME):
            uses[t + 1] = "clock"

    def is_numeric(i: int) -> bool:
        # a column may be empty at the start of the file: a meter that was added later
        some = cells(i) or list(distinct[i] or {})
        return distinct[i] is None if not some else sum(number(c) is not None for c in some) * 2 > len(some)

    numeric = [is_numeric(i) for i in range(width)]
    free = lambda i: uses[i] == ""  # noqa: E731

    for i in range(width):
        if free(i) and not numeric[i] and distinct[i] and sum(bool(_kind(v)) for v in distinct[i]) * 2 >= len(distinct[i]) \
                and not any(w in names[i].lower() for w in _METER):
            uses[i] = "metric"
            break
    named_meter = [i for i in range(width) if free(i) and any(w in names[i].lower() for w in _METER) and not _kind(names[i])
                   and not (numeric[i] and "." in "".join(cells(i)))]
    # "Meter 1", "Meter 2" are one column per meter, not columns that name one
    if len(named_meter) == 1 or (named_meter and not numeric[named_meter[0]]):
        uses[named_meter[0]] = "meter"
    elif not named_meter and (texts := [i for i in range(width) if free(i) and cells(i) and not numeric[i]]):
        uses[texts[0]] = "meter"
    meter_col = uses.index("meter") if "meter" in uses else None
    metric_col = uses.index("metric") if "metric" in uses else None

    candidates = [i for i in range(width) if free(i) and numeric[i] and names[i].lower().strip() not in _COUNTERS]
    if metric_col is not None and candidates:
        candidates = [next((i for i in candidates if any(w in names[i].lower() for w in ("value", "數值", "讀值", "讀數", "reading"))), candidates[0])]
    rising = _rising(text, delimiter, first_row, candidates, meter_col, metric_col)

    metrics: dict[str, str] = {}
    if metric_col is not None and candidates:
        uses[candidates[0]] = "value"
        for v in distinct[metric_col] or {}:
            kind = _kind(v) or "ignore"
            metrics[v] = ("kwh_total" if rising.get((candidates[0], v), True) else "kwh_interval") if kind == "kwh" else kind
        if "kw" in metrics.values():  # the same energy twice; keep the measured demand
            metrics = {v: "ignore" if k == "kwh_interval" else k for v, k in metrics.items()}
    elif metric_col is None:
        kinds = {i: _kind(names[i]) for i in candidates}
        some_known = any(k not in ("", "ignore") for k in kinds.values())
        for i, kind in kinds.items():
            if kind == "":
                # the header names a meter, or nothing at all: only a rising register is certain
                kind = "ignore" if some_known else "kwh_total" if rising.get((i, ""), False) else ""
            elif kind == "kwh":
                kind = "kwh_total" if rising.get((i, ""), True) else "kwh_interval"
            uses[i] = kind
        if meter_col is not None and "kw" in uses and "kwh_interval" in uses:
            uses = ["ignore" if u == "kwh_interval" else u for u in uses]
    uses = [("ignore" if u == "" and i not in candidates else u) for i, u in enumerate(uses)]

    columns = [
        Column(name=n[:200], use=u, meter_id=(_meter_of(n) if has_header and i in candidates and meter_col is None else ""))
        for i, (n, u) in enumerate(zip(names, uses))
    ]
    mapping = ColumnMapping(delimiter=delimiter, first_row=first_row, columns=columns,
                            date_order=_date_order(orders), metrics=metrics)
    return {
        "mapping": mapping,
        "has_header": has_header,
        "samples": sample,
        "distinct": [list(d) if d is not None and not numeric[i] and i != t else None for i, d in enumerate(distinct)],
    }


def _rising(text: str, delimiter: str, first_row: int, cols: list[int], meter: int | None, metric: int | None) -> dict:
    """(column, metric name) -> whether the values only ever go up (or, newest first, down), as a register does."""
    last: dict[tuple, float] = {}
    up: dict[tuple, int] = {}
    down: dict[tuple, int] = {}
    steps: dict[tuple, int] = {}
    for r, row in enumerate(rows_of(text, delimiter)):
        if r < first_row:
            continue
        if r > first_row + 200_000:
            break
        who = row[meter].strip() if meter is not None and meter < len(row) else ""
        what = row[metric].strip() if metric is not None and metric < len(row) else ""
        for i in cols:
            v = number(row[i]) if i < len(row) and row[i].strip() else None
            if v is None:
                continue
            key, group = (i, who, what), (i, what)
            if key in last:
                steps[group] = steps.get(group, 0) + 1
                up[group] = up.get(group, 0) + (v >= last[key])
                down[group] = down.get(group, 0) + (v <= last[key])
            last[key] = v
    return {g: max(up[g], down[g]) >= 0.9 * n for g, n in steps.items()}


def reuse(guess: ColumnMapping, saved: ColumnMapping) -> ColumnMapping | None:
    """The mapping of an earlier import, when this file has the same columns."""
    if [c.name for c in guess.columns] != [c.name for c in saved.columns]:
        return None
    if guess.date_order and guess.date_order != saved.date_order:
        return None
    if saved.index("metric") is None:
        metrics = {}
    elif guess.index("metric") == saved.index("metric"):
        # a name that was not in the earlier file still needs an answer
        metrics = {**saved.metrics, **{v: "" for v in guess.metrics if v not in saved.metrics}}
    else:
        metrics = saved.metrics
    return saved.model_copy(update={"first_row": guess.first_row, "delimiter": guess.delimiter, "metrics": metrics})
