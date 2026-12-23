"""CSV parsing for the health check.

Readings CSV (long format, one reading per row):
    timestamp, meter_id, metric_type, value
Header names are matched case-insensitively with common aliases. Timestamps
may carry an offset (ISO 8601, `Z` allowed); naive ones are read in the site
time zone given by `tz_offset_minutes`. Files with other columns are read through
a mapping, see app.healthcheck.columns.

Meters CSV (optional):
    meter_id, name, max_rated_kw, parent_meter_id, is_main_meter, register_max

Everything that cannot be used is reported as an import issue rather than
raising – the point of a health check is to describe the data as it is.
"""
from __future__ import annotations

import csv
import io
import math
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from ..quality import MetricType
from .columns import Column, ColumnMapping, number, parse_time, rows_of, sniff_delimiter

INTERVAL_MIN = 15
SNAP_TOLERANCE = timedelta(minutes=2)
MAX_SAMPLES = 200

ALIASES = {
    "timestamp": {"timestamp", "time", "datetime", "date_time", "ts", "時間"},
    "meter_id": {"meter_id", "meter", "meterid", "device_id", "電錶", "電錶編號"},
    "metric_type": {"metric_type", "metric", "type", "measure", "指標"},
    "value": {"value", "reading", "val", "數值", "讀值"},
}
METRIC_KINDS = {
    "kwh_import": "kwh_total", "kwh": "kwh_total", "energy": "kwh_total",
    "kw_demand": "kw", "kw": "kw", "demand": "kw",
}

ISSUE_INFO = {
    # code: (label, severity) – "rejected" rows are dropped, "warning" rows are kept
    "BAD_HEADER": ("缺少必要欄位", "rejected"),
    "BAD_TIMESTAMP": ("時間格式無法解析", "rejected"),
    "FUTURE_TIMESTAMP": ("時間在未來", "rejected"),
    "OFF_GRID": ("時間偏離 15 分鐘格點超過 2 分鐘", "rejected"),
    "MISSING_METER_ID": ("缺少電錶編號", "rejected"),
    "UNKNOWN_METRIC": ("無法辨識的指標類型", "rejected"),
    "EMPTY_VALUE": ("數值為空", "rejected"),
    "NOT_NUMERIC": ("數值不是數字", "rejected"),
    "CLOCK_DRIFT_SNAPPED": ("時間偏移 ≤ 2 分鐘，已對齊格點", "warning"),
    "DUPLICATE_SAME": ("重複資料（數值相同）", "warning"),
    "DUPLICATE_CONFLICT": ("重複資料（數值不同，取最後一筆）", "warning"),
    "WRONG_STEP_REJECTED": ("電錶的資料不是每 15 分鐘一筆，無法把用電量換算成 kW", "rejected"),
    "WRONG_STEP": ("電錶的資料不是每 15 分鐘一筆，其他時段會視為缺值", "warning"),
    "BAD_METER_ROW": ("電錶主檔資料列無法解析", "warning"),
}


@dataclass
class ImportIssues:
    counts: Counter = field(default_factory=Counter)
    samples: list[dict] = field(default_factory=list)

    def add(self, code: str, row: int | None, raw: str = "") -> None:
        self.counts[code] += 1
        if len(self.samples) < MAX_SAMPLES:
            self.samples.append({"row": row, "code": code, "raw": raw[:160]})

    def as_dict(self) -> dict:
        return {
            "counts": [
                {"code": c, "label": ISSUE_INFO[c][0], "severity": ISSUE_INFO[c][1], "count": n}
                for c, n in self.counts.most_common()
            ],
            "samples": self.samples,
        }


@dataclass
class MeterInfo:
    meter_id: str
    name: str
    max_rated_kw: float | None = None
    parent_meter_id: str | None = None
    is_main_meter: bool | None = None  # None: not stated in the file
    named: bool = True  # False: the file has no name, `name` is the id
    register_max: float | None = None


@dataclass
class ParsedReadings:
    # (meter_id, metric_type) -> {utc time: value}
    series: dict[tuple[str, str], dict[datetime, float]]
    rows_total: int
    rows_used: int
    issues: ImportIssues
    # (meter_id, metric_type, utc grid time) of rows that existed but were rejected
    rejected_keys: set = field(default_factory=set)


def _norm(s: str) -> str:
    return s.strip().lstrip("﻿").lower().replace(" ", "_")


def _map_header(header: list[str]) -> dict[str, int]:
    found: dict[str, int] = {}
    for idx, col in enumerate(header):
        key = _norm(col)
        for canon, names in ALIASES.items():
            if key in names and canon not in found:
                found[canon] = idx
    return found


def snap(dt: datetime) -> tuple[datetime, timedelta]:
    """Nearest 15-min grid point and the offset from it."""
    base = dt.replace(second=0, microsecond=0, minute=0)
    minutes = (dt - base).total_seconds() / 60
    k = round(minutes / INTERVAL_MIN)
    snapped = base + timedelta(minutes=k * INTERVAL_MIN)
    return snapped, abs(dt - snapped)


def _standard(text: str) -> tuple[ColumnMapping | None, list[str]]:
    """The mapping of a file with the documented columns, or None and its header."""
    delimiter = sniff_delimiter(text)
    header = next(rows_of(text, delimiter), None) or []
    cols = _map_header(header)
    if any(c not in cols for c in ALIASES):
        return None, header
    use = {cols["timestamp"]: "time", cols["meter_id"]: "meter", cols["metric_type"]: "metric", cols["value"]: "value"}
    return ColumnMapping(
        delimiter=delimiter, first_row=1,
        columns=[Column(name=_norm(h)[:200], use=use.get(i, "ignore")) for i, h in enumerate(header)],
    ), header


def is_standard(mapping: ColumnMapping) -> bool:
    return len(_map_header([c.name for c in mapping.columns])) == len(ALIASES)


def _step_minutes(times: list[datetime]) -> int | None:
    """The usual distance between readings, in minutes."""
    ordered = sorted(set(times))
    gaps = Counter(round((b - a).total_seconds() / 60) for a, b in zip(ordered, ordered[1:]))
    return gaps.most_common(1)[0][0] if gaps else None


def parse_readings(
    text: str, tz_offset_minutes: int = 480, now: datetime | None = None, mapping: ColumnMapping | None = None
) -> ParsedReadings:
    """`mapping` says what the columns are; without it they must have the documented names."""
    tz = timezone(timedelta(minutes=tz_offset_minutes))
    now = now or datetime.now(timezone.utc)
    issues = ImportIssues()
    if mapping is None:
        mapping, header = _standard(text)
        if mapping is None:
            missing = [c for c in ALIASES if c not in _map_header(header)]
            issues.add("BAD_HEADER", 1, f"缺少欄位：{', '.join(missing)}；讀到的標題：{', '.join(header)}")
            return ParsedReadings({}, 0, 0, issues, set())

    time_col, clock_col = mapping.index("time"), mapping.index("clock")
    meter_col, metric_col = mapping.index("meter"), mapping.index("metric")
    value_cols = [(i, mapping.columns[i]) for i in mapping.values()]
    opens = timedelta(minutes=INTERVAL_MIN if mapping.stamp == "start" else 0)

    series: dict[tuple[str, str], dict[datetime, float]] = {}
    raw_times: dict[tuple[str, str], list[datetime]] = {}
    converted: set[tuple[str, str]] = set()  # series made from the kWh of each interval
    parsed_times: dict[str, datetime | None] = {}  # the meters of a file share their time stamps
    rows_total = rows_used = 0
    rejected: set = set()

    for line_no, row in enumerate(rows_of(text, mapping.delimiter), start=1):
        if line_no <= mapping.first_row or all(not c.strip() for c in row):
            continue
        raw_line = ",".join(row)
        get = lambda i: row[i].strip() if i is not None and i < len(row) else ""  # noqa: E731

        metric_name = get(metric_col)
        kind_of_row = None
        if metric_col is not None:
            kind_of_row = mapping.metrics.get(metric_name) or METRIC_KINDS.get(_norm(metric_name))
            if kind_of_row == "ignore":
                continue
        stamp = f"{get(time_col)} {get(clock_col)}" if clock_col is not None else get(time_col)
        if stamp not in parsed_times:
            parsed_times[stamp] = parse_time(stamp, tz, mapping.date_order)
        ts = parsed_times[stamp]
        problem = (
            "MISSING_METER_ID" if meter_col is not None and not get(meter_col)
            else "UNKNOWN_METRIC" if metric_col is not None and kind_of_row is None
            else "BAD_TIMESTAMP" if ts is None
            else None
        )
        if problem:
            rows_total += 1
            issues.add(problem, line_no, raw_line)
            continue

        for i, column in value_cols:
            rows_total += 1
            kind = kind_of_row or column.use
            metric = MetricType.KWH_IMPORT.value if kind == "kwh_total" else MetricType.KW_DEMAND.value
            meter = get(meter_col) if meter_col is not None else column.meter_id.strip()
            at = ts if kind == "kwh_total" else ts + opens
            if at > now:
                issues.add("FUTURE_TIMESTAMP", line_no, raw_line)
                continue
            raw_times.setdefault((meter, metric), []).append(at)
            snapped, offset = snap(at)
            key = (meter, metric, snapped)
            if offset > SNAP_TOLERANCE:
                issues.add("OFF_GRID", line_no, raw_line)
                rejected.add(key)
                continue
            val_s = get(i)
            if not val_s:
                issues.add("EMPTY_VALUE", line_no, raw_line)
                rejected.add(key)
                continue
            val = number(val_s)
            if val is None or not math.isfinite(val):  # "nan" / "inf" parse as floats but are not readings
                issues.add("NOT_NUMERIC", line_no, raw_line)
                rejected.add(key)
                continue
            if kind == "kwh_interval":
                val *= 60 / INTERVAL_MIN  # energy of 15 minutes -> average kW over them
                converted.add((meter, metric))
            if offset > timedelta(0):
                issues.add("CLOCK_DRIFT_SNAPPED", line_no, raw_line)
            points = series.setdefault((meter, metric), {})
            if snapped in points:
                same = abs(points[snapped] - val) < 1e-9
                issues.add("DUPLICATE_SAME" if same else "DUPLICATE_CONFLICT", line_no, raw_line)
            points[snapped] = val  # last one wins
            rows_used += 1

    for key, times in raw_times.items():
        step = _step_minutes(times)
        if step is None or abs(step - INTERVAL_MIN) <= 2:
            continue
        where = f"{key[0]}：每 {step} 分鐘一筆"
        if key in converted:  # the conversion to kW only holds for 15 minutes
            rows_used -= len(series.pop(key))
            issues.add("WRONG_STEP_REJECTED", None, where)
        elif key in series:
            issues.add("WRONG_STEP", None, where)
    return ParsedReadings(series, rows_total, rows_used, issues, rejected)


def _to_float(s: str) -> float | None:
    s = (s or "").strip()
    if not s:
        return None
    return float(s.replace(",", ""))


def parse_meters(text: str | None, issues: ImportIssues) -> dict[str, MeterInfo]:
    if not text or not text.strip():
        return {}
    reader = csv.DictReader(io.StringIO(text.lstrip("﻿")))
    out: dict[str, MeterInfo] = {}
    for line_no, row in enumerate(reader, start=2):
        row = {_norm(k or ""): (v or "").strip() for k, v in row.items()}
        mid = row.get("meter_id", "")
        if not mid:
            issues.add("BAD_METER_ROW", line_no, ",".join(row.values()))
            continue
        try:
            out[mid] = MeterInfo(
                meter_id=mid,
                name=row.get("name") or mid,
                max_rated_kw=_to_float(row.get("max_rated_kw", "")),
                parent_meter_id=row.get("parent_meter_id") or None,
                is_main_meter=row["is_main_meter"].lower() in {"1", "true", "yes", "y", "是"} if row.get("is_main_meter") else None,
                named=bool(row.get("name")),
                register_max=_to_float(row.get("register_max", "")),
            )
        except ValueError:
            issues.add("BAD_METER_ROW", line_no, ",".join(row.values()))
    return out
