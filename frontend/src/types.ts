export type MetricType = "kWh_import" | "kW_demand";
export type VeeStatus = "RAW_VALID" | "ESTIMATED" | "EDITED" | "FAILED_UNRESOLVED";
export type EditAction = "ACCEPT_RAW" | "ESTIMATE_LINEAR" | "ESTIMATE_LIKE_DAY" | "ESTIMATE_ALLOCATE" | "MANUAL_OVERRIDE";
export type AuditAction = "ESTIMATE_AUTO" | "MANUAL_EDIT" | "MANUAL_ACCEPT" | "BACKFILL" | "REVALIDATE";

export interface Meter {
  meter_id: string;
  name: string;
  site: string;
  max_rated_kw: number | null;
  is_main_meter: boolean;
  parent_meter_id: string | null;
  ct_ratio: number;
}

/** null = site default; for max_rated_kw null = unknown */
export interface RuleSet {
  max_rated_kw: number | null;
  flatline_min_intervals: number | null;
  spike_ratio: number | null;
  kwh_range_tolerance: number | null;
  max_linear_intervals: number | null;
}

export interface MeterRules extends RuleSet {
  meter_id: string;
  name: string;
  updated_by: string | null;
  updated_at: string | null;
}

export interface RuleImpact {
  changed: string[];
  flagged: number;
  cleared: number;
  reclassified: number;
  protected: number;
}

export interface CalendarDay {
  day: string;
  day_off: boolean;
  name: string;
}

export type BalanceDecision = "EXPLAINED" | "NEW_BASELINE";

export interface BalanceDay {
  date: string;
  day_off: boolean;
  status: "OK" | "INSUFFICIENT" | "OPEN" | "EXPLAINED";
  main_kwh: number;
  sub_kwh: number;
  /** share of the main meter that no sub-meter measures; null: not comparable or the main meter stands still */
  unmetered_pct: number | null;
  baseline_pct: number | null;
  insufficient: string[];
}

export interface BalanceEvent {
  event_id: string;
  status: "OPEN" | "EXPLAINED";
  start_day: string;
  end_day: string;
  days: number;
  /** unmetered share above or below the usual level */
  direction: "HIGH" | "LOW";
  unmetered_pct: number | null;
  baseline_pct: number | null;
  /** > 0: the sub-meters add up to this much too much */
  excess_kwh: number;
  suspects: { kind: "FACTOR" | "STOPPED"; meter_id: string; name: string; factor: number }[];
  not_measured: string[];
  note_id: number | null;
}

export interface BalanceNote {
  note_id: number;
  start_day: string;
  end_day: string;
  decision: BalanceDecision;
  comment: string;
  actor_name: string;
  created_at: string;
  revoked_by: string | null;
  revoked_at: string | null;
}

export interface BalanceGroup {
  parent_meter_id: string;
  parent_name: string;
  children: { meter_id: string; name: string }[];
  band_pp: number;
  baseline_pct: number | null;
  no_data: string[];
  days: BalanceDay[];
  events: BalanceEvent[];
  notes: BalanceNote[];
}

export type SetupStep = "import" | "meters" | "contracts" | "calendar";

export interface SetupStatus {
  steps: { step: SetupStep; done: boolean; skipped: boolean }[];
  remaining: number;
  demo: boolean;
  meters: number;
  first_day: string | null;
  last_day: string | null;
  /** neither a main meter nor below one */
  unplaced: string[];
  unrated: string[];
  mains: number;
  missing_calendar_years: number[];
}

export type MeterEdit = Pick<Meter, "meter_id" | "name" | "is_main_meter" | "parent_meter_id" | "max_rated_kw">;

export interface MetersSaved {
  changed: number;
  flagged: number;
  cleared: number;
  balance: { parent_name: string; children: number; unmetered_pct: number | null; no_data: string[] }[];
}

export interface AutomationSettings {
  enabled: boolean;
  outage_hours: number;
  /** 0 = after every import */
  mail_every_hours: number;
  recipients: string[];
  site_url: string;
}

export interface Automation extends Omit<AutomationSettings, "site_url"> {
  /** the addresses themselves are only sent to admins */
  recipient_count: number;
  folder: string;
  folder_problem: string | null;
  waiting: string[];
  ignored: string[];
  mail_configured: boolean;
  mail_from: string;
  mailed_at: string | null;
  mail_error: string | null;
  files: { file_id: number; created_at: string; name: string; ok: boolean; message: string }[];
  alerts: { alert_id: number; created_at: string; kind: "IMPORT_FAILED" | "ANOMALY" | "OUTAGE" | "RECOVERED"; message: string; mailed_at: string | null; ended_at: string | null }[];
}

export interface Workspace {
  /** true while the VEE tables only hold generated demo data */
  demo: boolean;
  open_conflicts: number;
  /** months waiting for a second person */
  pending_closings: number;
  import_count: number;
  /** the latest ones */
  imports: { import_id: string; created_at: string; run_id: string; source_name: string; actor_id: string }[];
}

export interface ReportDay {
  date: string;
  measured: number;
  estimated: number;
  edited: number;
  unresolved_points: number;
}

export interface ReportMeter {
  meter_id: string;
  name: string;
  parent_meter_id: string | null;
  kwh: number | null;
  kwh_by_source: { measured: number; estimated: number; edited: number };
  register_kwh: number | null;
  register_gap_kwh: number | null;
  register_note: string | null;
  peak_kw: number | null;
  peak_at: string | null;
  peak_status: VeeStatus | null;
  coverage_pct: number;
  unresolved_points: number;
  estimated_points: number;
  edited_points: number;
  daily: ReportDay[];
}

export type ClosingStatus = "SUBMITTED" | "LOCKED" | "REJECTED" | "WITHDRAWN" | "REOPENED";
export type ClosingStep = "approve" | "reject" | "withdraw" | "reopen";

export interface ClosingEvent {
  by: string;
  name: string;
  at: string;
  comment: string;
}

export interface Closing {
  closing_id: number;
  month: string;
  status: ClosingStatus;
  /** 1, 2, ... once approved */
  revision: number | null;
  submitted: ClosingEvent;
  decided: ClosingEvent | null;
  reopened: ClosingEvent | null;
}

export interface ReportMonth {
  month: string;
  closing: "SUBMITTED" | "LOCKED" | null;
}

export type TariffPlan = "HV2" | "HV3";

export interface Contract {
  plan: TariffPlan;
  regular_kw: number;
  /** HV2: outside summer only; HV3: semi-peak contract */
  semi_kw: number;
  sat_kw: number;
  offpeak_kw: number;
  power_factor: number | null;
  coefficient: number;
}

export interface ContractSettings {
  tariff: string;
  plans: Record<TariffPlan, string>;
  meters: { meter_id: string; name: string; contract: Contract | null }[];
}

export interface Bill {
  meter_id: string;
  name: string;
  plan_label: string;
  assumed: boolean;
  regular_kw: number;
  power_factor_pct: number | null;
  tariff: string;
  peak_kw: number;
  kwh: number;
  lines: {
    kind: "BASIC" | "ENERGY" | "OVER";
    label: string;
    season: string;
    /** share of the month's days, for the items per kW */
    share: number;
    quantity: number;
    unit: "kW" | "kWh";
    rate: number;
    amount: number;
  }[];
  basic: number;
  energy: number;
  over: number;
  power_factor_amount: number;
  total: number;
  average: number | null;
  other_plan: string;
  other_total: number;
  notes: string[];
}

export interface MonthlyReport {
  /** absent in reports stored before the estimate existed */
  bills?: Bill[];
  closing: Closing | null;
  closings: Closing[];
  /** what has to be done before the month can be submitted */
  blockers: string[];
  /** readings that arrived after the figures were fixed */
  late_readings: number;
  month: string;
  generated_at: string;
  final: boolean;
  month_ended: boolean;
  meters_partial: number;
  unresolved_points: number;
  open_conflicts: number;
  /** absent in reports stored before this check existed */
  imbalanced_days?: number;
  top_level: { meters: string[]; kwh: number | null; kwh_not_measured: number };
  meters: ReportMeter[];
  changes: {
    changed_at: string;
    actor_name: string;
    meter_id: string;
    name: string;
    metric_type: MetricType;
    start: string;
    end: string;
    points: number;
    kwh_change: number | null;
    reason_code: string;
    comment: string;
  }[];
}

export type ConflictStatus = "OPEN" | "KEPT" | "ADOPTED" | "EDITED" | "SUPERSEDED";

export interface Conflict {
  conflict_id: number;
  created_at: string;
  source_name: string | null;
  meter_id: string;
  meter_name: string;
  metric_type: MetricType;
  time: string;
  current_value: number | null;
  current_status: VeeStatus;
  incoming_value: number | null;
  incoming_flags: string[];
  status: ConflictStatus;
  resolved_at: string | null;
  resolved_by: string | null;
  comment: string | null;
}

export type Role = "viewer" | "operator" | "admin";

export interface User {
  username: string;
  display_name: string;
  role: Role;
  active: boolean;
  must_change_password: boolean;
  created_at: string;
}

export interface SecurityEvent {
  log_id: number;
  created_at: string;
  event: string;
  username: string;
  actor_id: string;
  detail: string;
}

export interface Meta {
  metric_types: { value: MetricType; unit: string }[];
  reason_codes: { code: string; label: string }[];
  system_reason_codes: { code: string; label: string }[];
  quality_flags: { name: string; bit: number; label: string }[];
  anomaly_flags: string[];
  rules: Record<string, number>;
}

export interface TelemetryPoint {
  time: string;
  raw_value: number | null;
  raw_register: number | null;
  value: number | null;
  vee_status: VeeStatus;
  quality_code: number;
  flags: string[];
  version: number;
}

export interface TelemetrySeries {
  meter: Meter;
  metric_type: MetricType;
  unit: string;
  points: TelemetryPoint[];
}

export interface ExceptionEvent {
  event_id: string;
  meter_id: string;
  meter_name: string;
  metric_type: MetricType;
  vee_status: VeeStatus;
  start_time: string;
  end_time: string;
  point_count: number;
  anomalies: string[];
  methods: string[];
}

export interface Kpi {
  total_points: number;
  raw_received_pct: number;
  completeness_pct: number;
  estimated_pct: number;
  edited_pct: number;
  unresolved_points: number;
  unresolved_events: number;
  estimated_points: number;
  edited_points: number;
  by_status: Record<VeeStatus, number>;
}

export interface AuditRecord {
  audit_id: number;
  meter_id: string;
  metric_type: MetricType;
  target_time: string;
  version: number;
  action_type: AuditAction;
  old_value: number | null;
  new_value: number | null;
  old_status: VeeStatus;
  new_status: VeeStatus;
  reason_code: string;
  comment: string;
  actor_id: string;
  batch_id: string | null;
  created_at: string;
}

export interface EditRequest {
  meter_id: string;
  metric_type: MetricType;
  start_time: string;
  end_time: string;
  action: EditAction;
  reason_code: string;
  comment: string;
  value?: number;
  scale_factor?: number;
  scale_base?: "RAW" | "CURRENT";
}

export interface EditResult {
  batch_id: string;
  action: EditAction;
  selected: number;
  updated: number;
  skipped: { time: string; reason: string }[];
}

/** Inclusive selection on the 15-min grid (ISO strings straight from the API). */
export interface Selection {
  start: string;
  end: string;
}

export interface FocusRequest {
  start: number; // epoch ms
  end: number;
  key: number; // bump to re-apply the same window
}
