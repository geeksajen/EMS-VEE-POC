import type { Grade, HcEvent, SeriesRow } from "./types";
import { FLAG_LABEL, fmtTime } from "../theme";

/**
 * Status palette for health grades – always shown with an icon (● ◆ ▲) + label,
 * never colour alone. Validated: light passes all checks; dark passes CVD
 * separation, its yellow sits slightly above the lightness band (labels carry it).
 */
export const GRADE_COLORS: Record<"light" | "dark", Record<Grade, string>> = {
  light: { GOOD: "#15803d", WARN: "#ca8a04", BAD: "#dc2626" },
  dark: { GOOD: "#16a34a", WARN: "#eab308", BAD: "#ef4444" },
};
export const GRADE_LABEL: Record<Grade, string> = { GOOD: "健康", WARN: "注意", BAD: "異常" };
export const GRADE_ICON: Record<Grade, string> = { GOOD: "●", WARN: "◆", BAD: "▲" };
export const METRIC_SHORT: Record<string, string> = { kWh_import: "kWh", kW_demand: "kW" };

export const anomalyLabel = (a: string) => FLAG_LABEL[a] ?? a;

function toCsv(rows: (string | number | null)[][]): string {
  const esc = (v: string | number | null) => {
    const s = v === null || v === undefined ? "" : String(v);
    return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
  };
  return "﻿" + rows.map((r) => r.map(esc).join(",")).join("\n");
}

export function downloadCsv(filename: string, rows: (string | number | null)[][]) {
  const blob = new Blob([toCsv(rows)], { type: "text/csv;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
}

export function eventsCsv(events: HcEvent[]) {
  return [
    ["電錶", "名稱", "指標", "開始", "結束", "筆數", "時長", "異常類型", "可能原因"],
    ...events.map((e) => [
      e.meter_id, e.meter_name, METRIC_SHORT[e.metric_type], fmtTime(e.start), fmtTime(e.end),
      e.points, e.duration, e.anomalies.map(anomalyLabel).join(" / "), e.hint,
    ]),
  ];
}

export function seriesCsv(series: SeriesRow[]) {
  return [
    ["電錶", "名稱", "指標", "評等", "應有筆數", "到達率%", "可用率%", "最長斷線", "異常事件數", "異常明細", "評等原因"],
    ...series.map((s) => [
      s.meter_id, s.meter_name, METRIC_SHORT[s.metric_type], GRADE_LABEL[s.grade], s.expected, s.received_pct,
      s.usable_pct, s.longest_gap, s.events,
      Object.entries(s.anomaly_counts).map(([k, v]) => `${anomalyLabel(k)} ${v}`).join(" / "),
      s.grade_reasons.join("；"),
    ]),
  ];
}
