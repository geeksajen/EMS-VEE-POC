"""Health check analysis.

Runs the same validation rules as the VEE engine (app.vee.validation.evaluate)
on parsed CSV data, then adds the checks that only make sense for a
retrospective diagnosis:

* per-day completeness / problem matrix (the heatmap);
* step changes in daily consumption (CT-ratio or unit changes, V09);
* main vs sub-meter balance (V10);
* a likely cause ("hint") per anomaly event;
* a GOOD / WARN / BAD grade per series and per meter.
"""
from __future__ import annotations

import math
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from statistics import median

from ..config import INTERVAL
from ..quality import MetricType, Quality, anomaly_names
from ..vee.rules import Rules
from ..vee.series import RawPoint, derive_points
from ..vee.validation import evaluate
from .parser import MeterInfo, ParsedReadings

KWH = MetricType.KWH_IMPORT.value
KW = MetricType.KW_DEMAND.value

# grading thresholds (see VEE spec, "監控指標與告警門檻")
GOOD_RECEIVED, WARN_RECEIVED = 99.5, 98.0
GOOD_USABLE, WARN_USABLE = 99.5, 97.0
LONG_GAP_INTERVALS = 96            # >= 1 day
STEP_UP, STEP_DOWN = 1.8, 0.55
DAY_COVERAGE_STEP = 0.90
DAY_COVERAGE_BALANCE = 0.85
BALANCE_BAND_PP = 3.0
MAX_EVENTS = 2000


def _iso(t: datetime) -> str:
    return t.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _fmt_dur(n_intervals: int) -> str:
    mins = n_intervals * 15
    d, rem = divmod(mins, 1440)
    h, m = divmod(rem, 60)
    parts = [f"{d} 天" if d else "", f"{h} 小時" if h else "", f"{m} 分" if m else ""]
    return " ".join(p for p in parts if p) or "0 分"


class _Series:
    def __init__(self, meter: MeterInfo, metric: str, points: list[RawPoint], codes: list[int], tz: timezone):
        self.meter, self.metric, self.points, self.codes, self.tz = meter, metric, points, codes, tz
        self.usable_at = {p.time: p.value for p, c in zip(points, codes) if c == 0 and p.value is not None}
        self.typical = median(self.usable_at.values()) if self.usable_at else None
        self.daily: dict[date, dict] = defaultdict(lambda: {"expected": 0, "received": 0, "flagged": 0, "usable": 0, "sum": 0.0})
        for p, c in zip(points, codes):
            d = self.daily[(p.time.astimezone(tz)).date()]
            d["expected"] += 1
            d["received"] += int(not (c & Quality.MISSING))
            d["flagged"] += int(c != 0)
            if c == 0 and p.value is not None:
                d["usable"] += 1
                d["sum"] += p.value

    def day_value(self, d: date, min_coverage: float) -> float | None:
        """Daily kWh total (scaled for small gaps) or daily mean kW."""
        s = self.daily.get(d)
        if not s or not s["expected"] or s["usable"] / s["expected"] < min_coverage:
            return None
        if self.metric == KWH:
            return s["sum"] * s["expected"] / s["usable"]
        return s["sum"] / s["usable"]


def _event_hint(s: _Series, i0: int, i1: int, anomalies: list[str], rejected: set) -> str | None:
    pts = s.points
    missing_idx = [k for k in range(i0, i1 + 1) if s.codes[k] & Quality.MISSING]
    if anomalies == ["MISSING"] and all((s.meter.meter_id, s.metric, pts[k].time) in rejected for k in missing_idx):
        return "這段時間有資料列，但因格式錯誤或時間偏移被拒收（見匯入問題）"
    if "MISSING" in anomalies and "SPIKE" in anomalies:
        gap = _fmt_dur(len(missing_idx))
        if s.metric == KWH:
            return f"斷線 {gap}，恢復後第一筆差值包含整段斷線期間的累積電量，應以總量鎖定分攤"
        return f"斷線 {gap}，恢復當下數值暴衝，疑似通訊恢復時的脈衝"
    if "NEGATIVE_DELTA" in anomalies:
        i = next(k for k in range(i0, i1 + 1) if s.codes[k] & Quality.NEGATIVE_DELTA)
        new = pts[i].register
        prev = next((pts[k].register for k in range(i - 1, -1, -1) if pts[k].register is not None), None)
        rmax = s.meter.register_max
        if prev is not None and new is not None:
            if rmax and prev >= 0.95 * rmax and new <= 0.05 * rmax:
                return f"疑似暫存器溢位：{prev:,.1f} → {new:,.1f}（上限 {rmax:,.1f}），可依上限自動修正"
            if new <= 0.05 * prev:
                return f"疑似換表或電度歸零：{prev:,.1f} → {new:,.1f}，請找換表工單的拆表讀數"
            return f"累積值倒退：{prev:,.1f} → {new:,.1f}"
    if "OUT_OF_RANGE" in anomalies and s.typical:
        vals = [pts[k].value for k in range(i0, i1 + 1) if pts[k].value is not None]
        if vals:
            ratio = median(vals) / s.typical if s.typical > 0 else 0
            if 300 <= ratio <= 3000:
                return f"數值約為平常的 {ratio:,.0f} 倍，疑似單位錯誤（Wh / kWh）"
            if 1.6 <= ratio <= 3.5 and i1 - i0 >= 8:
                return f"數值約為平常的 {ratio:.1f} 倍且持續，疑似 CT 倍率設定錯誤"
            return "超過額定容量，請確認為實際負載（如啟動湧流）或量測錯誤"
    if "FLATLINE" in anomalies:
        v = pts[i0].value
        return f"數值凍結於 {v:g}，疑似通訊模組當機持續送出舊值" if v is not None else None
    if "MISSING" in anomalies and (i1 - i0 + 1) >= LONG_GAP_INTERVALS:
        return "長時間斷線（≥ 1 天），建議先確認能否從電錶記憶體補抓"
    if anomalies == ["MISSING"]:
        return f"通訊中斷 {_fmt_dur(len(missing_idx))}"
    if "SPIKE" in anomalies and s.metric == KWH:
        return "斷線恢復後的第一筆差值包含整段斷線期間的累積電量"
    return None


def _step_changes(s: _Series, days: list[date]) -> list[dict]:
    vals = [s.day_value(d, DAY_COVERAGE_STEP) for d in days]
    out, d = [], 14
    while d + 7 <= len(days):
        after = [v for v in vals[d:d + 7] if v is not None]
        before = [v for v in vals[d - 14:d] if v is not None]
        if len(after) >= 5 and len(before) >= 10 and median(before) > 0:
            base = median(before)
            ratio = median(after) / base
            if ratio > STEP_UP or ratio < STEP_DOWN:
                # pin the first day that individually crossed the threshold
                k = next(
                    (j for j in range(d, d + 7)
                     if vals[j] is not None and ((vals[j] / base > STEP_UP) if ratio > 1 else (vals[j] / base < STEP_DOWN))),
                    d,
                )
                post = [v for v in vals[k:k + 7] if v is not None]
                pre = [v for v in vals[max(0, k - 14):k] if v is not None]
                if post and pre and median(pre) > 0:
                    ratio = median(post) / median(pre)
                out.append({"date": str(days[k]), "ratio": round(ratio, 2)})
                d = k + 14
                continue
        d += 1
    return out


def _grade(received_pct: float, usable_pct: float, counts: dict, longest_gap: int, steps: list) -> tuple[str, list[str]]:
    bad, warn = [], []
    if received_pct < WARN_RECEIVED:
        bad.append(f"原始到達率 {received_pct:.1f}% < {WARN_RECEIVED}%")
    elif received_pct < GOOD_RECEIVED:
        warn.append(f"原始到達率 {received_pct:.1f}% < {GOOD_RECEIVED}%")
    if usable_pct < WARN_USABLE:
        bad.append(f"可用率 {usable_pct:.1f}% < {WARN_USABLE}%")
    elif usable_pct < GOOD_USABLE:
        warn.append(f"可用率 {usable_pct:.1f}% < {GOOD_USABLE}%")
    if longest_gap >= LONG_GAP_INTERVALS:
        bad.append(f"最長斷線 {_fmt_dur(longest_gap)}")
    for st in steps:
        bad.append(f"{st['date']} 起用電量跳變為 {st['ratio']} 倍（疑似倍率或單位變更）")
    for name, label in (("NEGATIVE_DELTA", "累積值倒退"), ("OUT_OF_RANGE", "超過額定"), ("FLATLINE", "凍結值")):
        if counts.get(name):
            warn.append(f"{label} {counts[name]} 筆")
    if bad:
        return "BAD", bad + warn
    if warn:
        return "WARN", warn
    return "GOOD", []


def _balance(series: dict[tuple[str, str], _Series], meters: dict[str, MeterInfo], days: list[date]) -> list[dict]:
    children: dict[str, list[str]] = defaultdict(list)
    for m in meters.values():
        if m.parent_meter_id:
            children[m.parent_meter_id].append(m.meter_id)
    out = []
    for parent, kids in sorted(children.items()):
        involved = [parent, *kids]
        if any((mid, KWH) not in series for mid in involved):
            continue
        # Compare only intervals where the parent AND every child have a usable
        # value, so a gap on one meter cannot skew the ratio.
        ss = [series[(mid, KWH)] for mid in involved]
        by_day: dict[date, list] = defaultdict(lambda: [0, 0, 0.0, 0.0, Counter()])  # expected, matched, parent, kids, unusable
        for p in ss[0].points:
            d = p.time.astimezone(ss[0].tz).date()
            acc = by_day[d]
            acc[0] += 1
            vals = [s.usable_at.get(p.time) for s in ss]
            if all(v is not None for v in vals):
                acc[1] += 1
                acc[2] += vals[0]
                acc[3] += sum(vals[1:])
            else:
                acc[4].update(mid for mid, v in zip(involved, vals) if v is None)
        rows, xs = [], []
        for d in days:
            expected, matched, pv, kv, unusable = by_day.get(d, [0, 0, 0.0, 0.0, Counter()])
            if not expected or matched / expected < DAY_COVERAGE_BALANCE or pv <= 0:
                worst = [mid for mid, n in unusable.most_common() if n > expected * (1 - DAY_COVERAGE_BALANCE)]
                rows.append({"date": str(d), "unmetered_pct": None, "insufficient": worst or [mid for mid, _ in unusable.most_common(3)]})
                continue
            pct = 100.0 * (pv - kv) / pv
            rows.append({"date": str(d), "unmetered_pct": round(pct, 2), "insufficient": []})
            xs.append(pct)
        base = median(xs) if xs else None
        flagged = 0
        for r in rows:
            r["flagged"] = bool(base is not None and r["unmetered_pct"] is not None and abs(r["unmetered_pct"] - base) > BALANCE_BAND_PP)
            flagged += r["flagged"]
        out.append({
            "parent_meter_id": parent,
            "parent_name": meters[parent].name if parent in meters else parent,
            "children": kids,
            "baseline_pct": round(base, 2) if base is not None else None,
            "band_pp": BALANCE_BAND_PP,
            "flagged_days": flagged,
            "days": rows,
        })
    return out


def analyze(
    parsed: ParsedReadings, meters: dict[str, MeterInfo], tz_offset_minutes: int = 480,
    overrides: dict[str, dict] | None = None,
) -> dict:
    """`overrides`: thresholds set in VEE for meters it already knows, so the
    diagnosis matches what an import will do."""
    tz = timezone(timedelta(minutes=tz_offset_minutes))
    base = {"import_issues": parsed.issues.as_dict(), "rows_total": parsed.rows_total, "rows_used": parsed.rows_used}
    if not parsed.series:
        return {**base, "empty": True}

    all_times = [t for s in parsed.series.values() for t in s]
    gstart, gend = min(all_times), max(all_times)
    # Each metric gets its own grid start: the first kWh reading only serves
    # as the baseline for the first delta.
    metric_start = {}
    for metric in (KWH, KW):
        ts = [min(s) for (_, mt), s in parsed.series.items() if mt == metric and s]
        if ts:
            metric_start[metric] = min(ts) + INTERVAL if metric == KWH else min(ts)
    first_day, last_day = gstart.astimezone(tz).date(), gend.astimezone(tz).date()
    days = [first_day + timedelta(days=i) for i in range((last_day - first_day).days + 1)]

    meter_ids = list(meters) + sorted({m for m, _ in parsed.series} - set(meters))
    info = {mid: meters.get(mid) or MeterInfo(meter_id=mid, name=mid) for mid in meter_ids}

    series: dict[tuple[str, str], _Series] = {}
    out_series, events, heat_rows, steps_all = [], [], [], []
    totals = {"expected": 0, "received": 0, "usable": 0, "flagged": 0}

    for mid in meter_ids:
        for metric in (KWH, KW):
            raw = parsed.series.get((mid, metric))
            if not raw:
                continue
            m = info[mid]
            rated = m.max_rated_kw if m.max_rated_kw else math.inf
            pts = derive_points(raw, metric, metric_start[metric], gend)
            codes = evaluate(pts, metric, Rules(rated_kw=rated).override((overrides or {}).get(mid, {})))
            s = _Series(m, metric, pts, codes, tz)
            series[(mid, metric)] = s

            n = len(pts)
            received = sum(1 for c in codes if not (c & Quality.MISSING))
            usable = sum(1 for c in codes if c == 0)
            counts: dict[str, int] = defaultdict(int)
            for c in codes:
                for a in anomaly_names(c):
                    counts[a] += 1
            longest = run = 0
            for c in codes:
                run = run + 1 if c & Quality.MISSING else 0
                longest = max(longest, run)

            # events = contiguous flagged runs
            n_events, i = 0, 0
            while i < n:
                if codes[i] == 0:
                    i += 1
                    continue
                j = i
                while j + 1 < n and codes[j + 1] != 0:
                    j += 1
                anomalies = sorted({a for k in range(i, j + 1) for a in anomaly_names(codes[k])})
                n_events += 1
                if len(events) < MAX_EVENTS:
                    events.append({
                        "meter_id": mid, "meter_name": m.name, "metric_type": metric,
                        "start": _iso(pts[i].time), "end": _iso(pts[j].time), "points": j - i + 1,
                        "duration": _fmt_dur(j - i + 1), "anomalies": anomalies,
                        "hint": _event_hint(s, i, j, anomalies, parsed.rejected_keys),
                    })
                i = j + 1

            steps = _step_changes(s, days)
            for st in steps:
                steps_all.append({"meter_id": mid, "meter_name": m.name, "metric_type": metric, **st})
            received_pct = 100.0 * received / n if n else 0.0
            usable_pct = 100.0 * usable / n if n else 0.0
            grade, reasons = _grade(received_pct, usable_pct, counts, longest, steps)
            out_series.append({
                "meter_id": mid, "meter_name": m.name, "metric_type": metric,
                "expected": n, "received": received, "usable": usable,
                "received_pct": round(received_pct, 2), "usable_pct": round(usable_pct, 2),
                "anomaly_counts": dict(counts), "longest_gap_intervals": longest,
                "longest_gap": _fmt_dur(longest), "events": n_events,
                "typical_value": round(s.typical, 3) if s.typical is not None else None,
                "grade": grade, "grade_reasons": reasons,
            })
            heat_rows.append({
                "meter_id": mid, "meter_name": m.name, "metric_type": metric,
                "cells": [
                    {
                        "received_pct": round(100.0 * s.daily[d]["received"] / s.daily[d]["expected"], 1) if s.daily[d]["expected"] else None,
                        "problem_pct": round(100.0 * s.daily[d]["flagged"] / s.daily[d]["expected"], 1) if s.daily[d]["expected"] else None,
                        "flagged": s.daily[d]["flagged"],
                    }
                    for d in days
                ],
            })
            totals["expected"] += n
            totals["received"] += received
            totals["usable"] += usable
            totals["flagged"] += n - usable

    order = {"BAD": 0, "WARN": 1, "GOOD": 2}
    meter_grades: dict[str, str] = {}
    for row in out_series:
        g = meter_grades.get(row["meter_id"])
        meter_grades[row["meter_id"]] = row["grade"] if g is None or order[row["grade"]] < order[g] else g
    events.sort(key=lambda e: (e["start"], e["meter_id"]))
    balance = _balance(series, info, days)
    rejected = sum(c["count"] for c in base["import_issues"]["counts"] if c["severity"] == "rejected")

    return {
        **base,
        "empty": False,
        "period": {"start": _iso(gstart), "end": _iso(gend), "days": [str(d) for d in days],
                   "tz_offset_minutes": tz_offset_minutes, "interval_minutes": 15},
        "summary": {
            "meters": len(meter_grades),
            "series": len(out_series),
            "expected_points": totals["expected"],
            "received_pct": round(100.0 * totals["received"] / totals["expected"], 2) if totals["expected"] else 0,
            "usable_pct": round(100.0 * totals["usable"] / totals["expected"], 2) if totals["expected"] else 0,
            "flagged_points": totals["flagged"],
            "events": sum(r["events"] for r in out_series),
            "step_changes": len(steps_all),
            "balance_flagged_days": sum(b["flagged_days"] for b in balance),
            "rejected_rows": rejected,
            "meter_grades": {g: sum(1 for v in meter_grades.values() if v == g) for g in ("GOOD", "WARN", "BAD")},
            "has_meter_master": bool(meters),
        },
        "meters": [
            {"meter_id": mid, "name": info[mid].name, "max_rated_kw": info[mid].max_rated_kw,
             "parent_meter_id": info[mid].parent_meter_id, "grade": meter_grades.get(mid)}
            for mid in meter_ids if mid in meter_grades
        ],
        "series": out_series,
        "heatmap": {"days": [str(d) for d in days], "rows": heat_rows},
        "events": events,
        "events_truncated": sum(r["events"] for r in out_series) > len(events),
        "step_changes": steps_all,
        "balance": balance,
    }
