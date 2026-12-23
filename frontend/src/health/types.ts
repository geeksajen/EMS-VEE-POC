export type MetricKind = "kwh_total" | "kwh_interval" | "kw";
/** "" = not decided yet */
export type ColumnUse = "" | "ignore" | "time" | "clock" | "meter" | "metric" | "value" | MetricKind;

export interface ColumnMapping {
  delimiter: string;
  first_row: number;
  columns: { name: string; use: ColumnUse; meter_id: string }[];
  date_order: "" | "ymd" | "mdy" | "dmy";
  metrics: Record<string, "" | "ignore" | MetricKind>;
  stamp: "end" | "start";
}

export interface Inspection {
  mapping: ColumnMapping;
  has_header: boolean;
  samples: string[][];
  /** the values of a text column with few different ones */
  distinct: (string[] | null)[];
  /** nobody needs to look at the mapping */
  ready: boolean;
  remembered: boolean;
}

export type Grade = "GOOD" | "WARN" | "BAD";

export interface Injection {
  meter_id: string;
  metric: string;
  kind: string;
  when: string;
  detail: string;
}

export interface SeriesRow {
  meter_id: string;
  meter_name: string;
  metric_type: "kWh_import" | "kW_demand";
  expected: number;
  received: number;
  usable: number;
  received_pct: number;
  usable_pct: number;
  anomaly_counts: Record<string, number>;
  longest_gap_intervals: number;
  longest_gap: string;
  events: number;
  typical_value: number | null;
  grade: Grade;
  grade_reasons: string[];
}

export interface HcEvent {
  meter_id: string;
  meter_name: string;
  metric_type: "kWh_import" | "kW_demand";
  start: string;
  end: string;
  points: number;
  duration: string;
  anomalies: string[];
  hint: string | null;
}

export interface BalanceDay {
  date: string;
  unmetered_pct: number | null;
  insufficient: string[];
  flagged: boolean;
}

export interface Balance {
  parent_meter_id: string;
  parent_name: string;
  children: string[];
  baseline_pct: number | null;
  band_pp: number;
  flagged_days: number;
  days: BalanceDay[];
}

export interface HeatCell {
  received_pct: number | null;
  problem_pct: number | null;
  flagged: number;
}

export interface IssueCount {
  code: string;
  label: string;
  severity: "rejected" | "warning";
  count: number;
}

export interface Summary {
  meters: number;
  series: number;
  expected_points: number;
  received_pct: number;
  usable_pct: number;
  flagged_points: number;
  events: number;
  step_changes: number;
  balance_flagged_days: number;
  rejected_rows: number;
  meter_grades: Record<Grade, number>;
  has_meter_master: boolean;
}

export interface ImportResult {
  import_id: string;
  created_at: string;
  meters: number;
  new_meters: number;
  raw_added: number;
  raw_unchanged: number;
  inserted: number;
  flagged: number;
  backfilled: number;
  conflicts: number;
  demo_replaced: boolean;
  warnings: string[];
}

export interface HcRun {
  /** false for empty runs and for runs saved before the CSV was kept */
  importable: boolean;
  imported_at: string | null;
  run_id: string;
  created_at: string;
  source_name: string;
  params: { tz_offset_minutes: number; has_meters_csv: boolean; sample?: { days: number; seed: number; injections: Injection[] } };
  empty: boolean;
  rows_total: number;
  rows_used: number;
  import_issues: { counts: IssueCount[]; samples: { row: number | null; code: string; raw: string }[] };
  period?: { start: string; end: string; days: string[]; tz_offset_minutes: number };
  summary?: Summary;
  meters?: { meter_id: string; name: string; max_rated_kw: number | null; parent_meter_id: string | null; grade: Grade }[];
  series?: SeriesRow[];
  heatmap?: { days: string[]; rows: { meter_id: string; meter_name: string; metric_type: string; cells: HeatCell[] }[] };
  events?: HcEvent[];
  events_truncated?: boolean;
  step_changes?: { meter_id: string; meter_name: string; metric_type: string; date: string; ratio: number }[];
  balance?: Balance[];
}

export interface HcRunListItem {
  run_id: string;
  created_at: string;
  source_name: string;
  summary: Partial<Summary>;
}
