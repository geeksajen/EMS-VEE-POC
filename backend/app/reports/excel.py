"""The monthly report as an Excel workbook."""
from __future__ import annotations

import io
from datetime import datetime

from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.styles import Alignment, Font, PatternFill

from ..quality import REASON_CODES, SYSTEM_REASON_CODES, MetricType
from .monthly import SITE_TZ

HEAD = PatternFill("solid", fgColor="2A221E")
METRIC = {MetricType.KWH_IMPORT.value: "kWh", MetricType.KW_DEMAND.value: "kW"}
STATUS = {"RAW_VALID": "正常", "ESTIMATED": "推估", "EDITED": "人工編輯"}


class _Sheet:
    def __init__(self, wb: Workbook, title: str, widths: list[int]):
        self.ws = wb.create_sheet(title)
        for i, w in enumerate(widths):
            self.ws.column_dimensions[chr(65 + i)].width = w

    def freeze(self, cell: str) -> None:
        self.ws.freeze_panes = cell

    def row(self, *values, bold: bool = False) -> None:
        self.ws.append([self._cell(v, bold) for v in values])

    def head(self, *values) -> None:
        cells = []
        for v in values:
            c = self._cell(v, True)
            c.font, c.fill = Font(bold=True, color="FFFFFF"), HEAD
            c.alignment = Alignment(wrap_text=True, vertical="center")
            cells.append(c)
        self.ws.append(cells)

    def _cell(self, v, bold: bool) -> WriteOnlyCell:
        if isinstance(v, datetime):
            v = v.astimezone(SITE_TZ).replace(tzinfo=None)  # Excel has no time zones
        c = WriteOnlyCell(self.ws, value=v)
        if isinstance(v, str):
            c.data_type = "s"  # names and comments are text, even if they start with "="
        elif isinstance(v, datetime):
            c.number_format = "yyyy-mm-dd hh:mm"
        elif isinstance(v, float):
            c.number_format = "#,##0.000"
        if bold:
            c.font = Font(bold=True)
        return c


def state_text(r: dict) -> str:
    if r["final"]:
        return "資料已全部處理完成"
    why = []
    if not r["month_ended"]:
        why.append("本月尚未結束")
    elif r["meters_partial"]:
        why.append(f"{r['meters_partial']} 顆電錶的資料沒有涵蓋整個月")
    if r["unresolved_points"]:
        why.append(f"{r['unresolved_points']:,} 個區間的異常未處理，未計入用電量")
    if r["open_conflicts"]:
        why.append(f"{r['open_conflicts']:,} 筆補傳資料待比對")
    approved = (r.get("closing") or {}).get("revision")
    return ("注意：" if approved else "暫定：") + "；".join(why or ["本月沒有資料"])


def closing_text(c: dict | None) -> str:
    if c is None:
        return "未月結"
    def who(step: str) -> str:
        return f"{c[step]['name']}（{c[step]['by']}）{c[step]['at'].astimezone(SITE_TZ):%Y-%m-%d %H:%M}"
    if not c["revision"]:
        return f"審核中：由 {who('submitted')} 送審"
    text = f"第 {c['revision']} 版：由 {who('submitted')} 送審，{who('decided')} 核准"
    return text + (f"；已由 {who('reopened')} 解鎖，此版本不再是最新" if c["reopened"] else "，已鎖定")


def workbook(r: dict) -> bytes:
    wb = Workbook(write_only=True)

    s = _Sheet(wb, "摘要", [26, 14, 14, 14, 14, 14, 14, 14, 14, 18, 12, 12, 12, 12, 40])
    s.row(f"{r['month']} 用電月報", bold=True)
    s.row("資料狀態", state_text(r))
    s.row("月結", closing_text(r.get("closing")))
    s.row("最上層電錶合計 kWh", r["top_level"]["kwh"], "、".join(r["top_level"]["meters"]))
    s.row("其中推估與人工編輯 kWh", r["top_level"]["kwh_not_measured"])
    if r.get("imbalanced_days"):  # absent in reports stored before this check existed
        s.row("總分錶平衡", f"有 {r['imbalanced_days']} 天總錶與分錶加總不符，尚未確認原因")
    s.row("產生時間", r["generated_at"], r["timezone"])
    s.row("時間標示", "每個區間以結束時間標示；每月 1 日 00:00 的讀數屬於前一個月")
    s.row()
    s.head("電錶", "編號", "上層電錶", "用電量 kWh", "實測 kWh", "推估 kWh", "人工編輯 kWh", "起始讀數", "結束讀數",
           "讀數差 kWh", "與讀數差異 kWh", "最高需量 kW", "涵蓋率 %", "未處理區間", "最高需量時間與備註")
    for m in r["meters"]:
        src = m["kwh_by_source"] if m["kwh"] is not None else dict.fromkeys(("measured", "estimated", "edited"))
        note = [f"{m['peak_at'].astimezone(SITE_TZ):%Y-%m-%d %H:%M}（{STATUS[m['peak_status']]}）"] if m["peak_at"] else []
        note += [m["register_note"]] if m["register_note"] else []
        s.row(m["name"], m["meter_id"], m["parent_meter_id"], m["kwh"], src["measured"], src["estimated"], src["edited"],
              m["register_start"], m["register_end"], m["register_kwh"], m["register_gap_kwh"], m["peak_kw"],
              m["coverage_pct"], m["unresolved_points"], "；".join(note))

    s = _Sheet(wb, "每日用電", [12, 26, 14, 14, 14, 14, 14, 12])
    s.freeze("A2")
    s.head("日期", "電錶", "編號", "用電量 kWh", "實測 kWh", "推估 kWh", "人工編輯 kWh", "未處理區間")
    for m in r["meters"]:
        for d in m["daily"]:
            s.row(d["date"].isoformat(), m["name"], m["meter_id"], round(d["measured"] + d["estimated"] + d["edited"], 3),
                  d["measured"], d["estimated"], d["edited"], d["unresolved_points"])

    if r.get("bills"):  # absent in reports stored before the estimate existed
        s = _Sheet(wb, "電費試算", [30, 12, 16, 8, 14, 16, 60])
        for b in r["bills"]:
            s.row(f"{b['name']}（{b['meter_id']}）", bold=True)
            s.row("電價", b["plan_label"], b["tariff"])
            s.head("項目", "季節", "數量", "單位", "單價（元）", "金額（元，含稅）", "說明")
            for x in b["lines"]:
                s.row(x["label"], x["season"], x["quantity"], x["unit"], x["rate"], x["amount"],
                      f"占本月天數 {x['share']:.0%}" if x["unit"] == "kW" and x["share"] < 1 else None)
            s.row("功率因數調整", None, None, None, None, b["power_factor_amount"])
            s.row("合計", None, b["kwh"], "kWh", b["average"], b["total"], "試算結果，實際金額以台電帳單為準", bold=True)
            for note in b["notes"]:
                s.row(note)
            s.row()

    s = _Sheet(wb, "異常統計", [26, 14, 8, 24, 10])
    s.freeze("A2")
    s.head("電錶", "編號", "指標", "異常類型", "區間數")
    for a in r["anomalies"]:
        s.row(a["name"], a["meter_id"], METRIC[a["metric_type"]], a["label"], a["points"])

    s = _Sheet(wb, "人工處理", [18, 16, 26, 8, 18, 18, 8, 14, 24, 60])
    s.freeze("A2")
    s.head("處理時間", "操作人員", "電錶", "指標", "區間開始", "區間結束", "筆數", "電量變化 kWh", "原因", "說明")
    labels = {**REASON_CODES, **SYSTEM_REASON_CODES}
    for c in r["changes"]:
        s.row(c["changed_at"], c["actor_name"], c["name"], METRIC[c["metric_type"]], c["start"], c["end"], c["points"],
              c["kwh_change"], labels.get(c["reason_code"], c["reason_code"]), c["comment"])

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
