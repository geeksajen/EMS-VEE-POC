"""CSV parsing for the health check.

Readings CSV (long format, one reading per row):
    timestamp, meter_id, metric_type, value
Header names are matched case-insensitively with common aliases. Timestamps
may carry an offset (ISO 8601, `Z` allowed); naive ones are read in the site
time zone given by `tz_offset_minutes`.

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

INTERVAL_MIN = 15
SNAP_TOLERANCE = timedelta(minutes=2)
MAX_SAMPLES = 200

ALIASES = {
    "timestamp": {"timestamp", "time", "datetime", "date_time", "ts", "時間"},
    "meter_id": {"meter_id", "meter", "meterid", "device_id", "電錶", "電錶編號"},
    "metric_type": {"metric_type", "metric", "type", "measure", "指標"},
    "value": {"value", "reading", "val", "數值", "讀值"},
}
METRIC_ALIASES = {
    "kwh_import": MetricType.KWH_IMPORT.value,
    "kwh": MetricType.KWH_IMPORT.value,
    "energy": MetricType.KWH_IMPORT.value,
    "kw_demand": MetricType.KW_DEMAND.value,
    "kw": MetricType.KW_DEMAND.value,
    "demand": MetricType.KW_DEMAND.value,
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


def parse_timestamp(s: str, tz: timezone) -> datetime | None:
    s = s.strip().replace("/", "-")
    if not s:
        return None
    if s.endswith(("Z", "z")):
        s = s[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=tz)
    return dt.astimezone(timezone.utc)


def snap(dt: datetime) -> tuple[datetime, timedelta]:
    """Nearest 15-min grid point and the offset from it."""
    base = dt.replace(second=0, microsecond=0, minute=0)
    minutes = (dt - base).total_seconds() / 60
    k = round(minutes / INTERVAL_MIN)
    snapped = base + timedelta(minutes=k * INTERVAL_MIN)
    return snapped, abs(dt - snapped)


def parse_readings(text: str, tz_offset_minutes: int = 480, now: datetime | None = None) -> ParsedReadings:
    tz = timezone(timedelta(minutes=tz_offset_minutes))
    now = now or datetime.now(timezone.utc)
    issues = ImportIssues()
    series: dict[tuple[str, str], dict[datetime, float]] = {}
    seen_rows: dict[tuple[str, str, datetime], float] = {}

    reader = csv.reader(io.StringIO(text))
    header = next(reader, None)
    cols = _map_header(header or [])
    missing = [c for c in ALIASES if c not in cols]
    if missing:
        issues.add("BAD_HEADER", 1, f"缺少欄位：{', '.join(missing)}；讀到的標題：{', '.join(header or [])}")
        return ParsedReadings({}, 0, 0, issues, set())

    rows_total = rows_used = 0
    rejected: set = set()
    for line_no, row in enumerate(reader, start=2):
        if not row or all(not c.strip() for c in row):
            continue
        rows_total += 1
        raw_line = ",".join(row)
        get = lambda k: row[cols[k]].strip() if cols[k] < len(row) else ""  # noqa: E731

        meter = get("meter_id")
        if not meter:
            issues.add("MISSING_METER_ID", line_no, raw_line)
            continue
        metric = METRIC_ALIASES.get(_norm(get("metric_type")))
        if metric is None:
            issues.add("UNKNOWN_METRIC", line_no, raw_line)
            continue
        ts = parse_timestamp(get("timestamp"), tz)
        if ts is None:
            issues.add("BAD_TIMESTAMP", line_no, raw_line)
            continue
        if ts > now:
            issues.add("FUTURE_TIMESTAMP", line_no, raw_line)
            continue
        snapped, offset = snap(ts)
        if offset > SNAP_TOLERANCE:
            issues.add("OFF_GRID", line_no, raw_line)
            rejected.add((meter, metric, snapped))
            continue
        val_s = get("value")
        if not val_s:
            issues.add("EMPTY_VALUE", line_no, raw_line)
            rejected.add((meter, metric, snapped))
            continue
        try:
            val = float(val_s.replace(",", ""))
            if not math.isfinite(val):  # "nan" / "inf" parse as floats but are not readings
                raise ValueError(val_s)
        except ValueError:
            issues.add("NOT_NUMERIC", line_no, raw_line)
            rejected.add((meter, metric, snapped))
            continue
        if offset > timedelta(0):
            issues.add("CLOCK_DRIFT_SNAPPED", line_no, raw_line)

        key = (meter, metric, snapped)
        if key in seen_rows:
            same = abs(seen_rows[key] - val) < 1e-9
            issues.add("DUPLICATE_SAME" if same else "DUPLICATE_CONFLICT", line_no, raw_line)
        seen_rows[key] = val
        series.setdefault((meter, metric), {})[snapped] = val  # last one wins
        rows_used += 1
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
