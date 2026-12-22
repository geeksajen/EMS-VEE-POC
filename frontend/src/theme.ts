import type { AuditAction, EditAction, MetricType, VeeStatus } from "./types";

/**
 * Status palette – validated (lightness band, CVD separation, 3:1 contrast)
 * against white (light) and slate-900 (dark) with the dataviz validator.
 * Colour always ships with a text label / icon; it is never the only cue.
 */
export const STATUS_COLORS: Record<"light" | "dark", Record<VeeStatus, string> & { RAW: string }> = {
  light: {
    RAW_VALID: "#2563eb",
    ESTIMATED: "#ea580c",
    EDITED: "#9333ea",
    FAILED_UNRESOLVED: "#dc2626",
    RAW: "#a39a94",
  },
  dark: {
    RAW_VALID: "#3b82f6",
    ESTIMATED: "#ea580c",
    EDITED: "#a855f7",
    FAILED_UNRESOLVED: "#ef4444",
    RAW: "#6b625d",
  },
};

export const STATUS_LABEL: Record<VeeStatus, string> = {
  RAW_VALID: "正常",
  ESTIMATED: "推估",
  EDITED: "人工編輯",
  FAILED_UNRESOLVED: "未解決異常",
};

export const STATUS_ICON: Record<VeeStatus, string> = {
  RAW_VALID: "●",
  ESTIMATED: "◆",
  EDITED: "✎",
  FAILED_UNRESOLVED: "▲",
};

export const FLAG_LABEL: Record<string, string> = {
  MISSING: "缺值",
  NEGATIVE_DELTA: "負值差分 / 換表",
  SPIKE: "斷線恢復尖峰",
  FLATLINE: "凍結值",
  OUT_OF_RANGE: "超過額定",
  EST_LINEAR: "線性內插",
  EST_LIKE_DAY: "同類日平均",
  EST_ALLOCATED: "依電錶總量分攤",
  MANUAL_OVERRIDE: "手動覆寫",
  MANUAL_ACCEPT: "核准原始值",
  MANUAL_SCALED: "係數調整",
};

export const METRIC_LABEL: Record<MetricType, string> = {
  kWh_import: "kWh 區間電量",
  kW_demand: "kW 需量",
};

export const ACTION_LABEL: Record<EditAction, string> = {
  ACCEPT_RAW: "核准原始值",
  ESTIMATE_LINEAR: "套用線性內插",
  ESTIMATE_LIKE_DAY: "套用同類日平均",
  ESTIMATE_ALLOCATE: "依電錶總量分攤",
  MANUAL_OVERRIDE: "手動修改數值",
};

export const AUDIT_ACTION_LABEL: Record<AuditAction, string> = {
  ESTIMATE_AUTO: "系統自動推估",
  MANUAL_EDIT: "人工編輯",
  MANUAL_ACCEPT: "人工核准",
  BACKFILL: "補傳資料更新",
  REVALIDATE: "規則變更重新驗證",
};

/** Suggested reason code per anomaly – shown as a hint, never pre-selected. */
export const SUGGESTED_REASON: Record<string, string> = {
  MISSING: "COMM_FAILURE",
  SPIKE: "COMM_FAILURE",
  NEGATIVE_DELTA: "METER_EXCHANGE",
  FLATLINE: "DEVICE_MALFUNCTION",
  OUT_OF_RANGE: "CT_RATIO_ERROR",
};

const pad = (n: number) => String(n).padStart(2, "0");

export function fmtTime(t: string | number | Date, withDate = true): string {
  const d = new Date(t);
  const hm = `${pad(d.getHours())}:${pad(d.getMinutes())}`;
  return withDate ? `${pad(d.getMonth() + 1)}/${pad(d.getDate())} ${hm}` : hm;
}

export function fmtRange(a: string, b: string): string {
  const da = new Date(a);
  const db = new Date(b);
  const sameDay = da.toDateString() === db.toDateString();
  return a === b ? fmtTime(a) : `${fmtTime(a)} – ${fmtTime(b, !sameDay)}`;
}

export function fmtNum(v: number | null | undefined, digits = 2): string {
  if (v === null || v === undefined) return "—";
  const rounded = Number(v.toFixed(digits)) || 0; // "|| 0" turns -0 into 0
  return rounded.toLocaleString(undefined, { minimumFractionDigits: digits, maximumFractionDigits: digits });
}

export function durationLabel(points: number): string {
  const mins = points * 15;
  if (mins < 60) return `${mins} 分`;
  const h = Math.floor(mins / 60);
  const m = mins % 60;
  return m ? `${h} 時 ${m} 分` : `${h} 小時`;
}
