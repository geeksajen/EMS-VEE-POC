import type {
  Automation,
  AutomationSettings,
  AuditRecord,
  BalanceDecision,
  BalanceGroup,
  CalendarDay,
  ClosingStep,
  Contract,
  ContractSettings,
  Conflict,
  EditRequest,
  EditResult,
  ExceptionEvent,
  Kpi,
  Meta,
  Meter,
  MeterEdit,
  MeterRules,
  MetersSaved,
  MetricType,
  MonthlyReport,
  ReportMonth,
  Role,
  RuleImpact,
  RuleSet,
  SecurityEvent,
  SetupStatus,
  SetupStep,
  TelemetrySeries,
  User,
  VeeStatus,
  Workspace,
} from "./types";

/** Fired when the server no longer accepts the session; AuthGate shows the login page. */
export const SIGNED_OUT_EVENT = "ems-vee.signed-out";

export class ApiError extends Error {
  constructor(readonly status: number, message: string) {
    super(message);
  }
}

export async function request<T>(path: string, init?: RequestInit): Promise<T> {
  if (import.meta.env.MODE === "demo") return (await import("./demo")).demoRequest<T>(path, init);
  const res = await fetch(path, {
    ...init,
    headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
  });
  if (!res.ok) {
    if (res.status === 401 && !path.startsWith("/api/auth/")) window.dispatchEvent(new Event(SIGNED_OUT_EVENT));
    let msg = `${res.status} ${res.statusText}`;
    try {
      const body = await res.json();
      if (typeof body.detail === "string") msg = body.detail;
      else if (Array.isArray(body.detail))
        msg = body.detail.map((d: { msg: string }) => d.msg.replace(/^Value error, /, "")).join("; ");
    } catch {
      /* not json */
    }
    throw new ApiError(res.status, msg);
  }
  return res.json() as Promise<T>;
}

function qs(params: Record<string, string | number | boolean | string[] | undefined | null>): string {
  const sp = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v === undefined || v === null || v === "") continue;
    if (Array.isArray(v)) v.forEach((x) => sp.append(k, x));
    else sp.set(k, String(v));
  }
  const s = sp.toString();
  return s ? `?${s}` : "";
}

const post = <T>(path: string, body: unknown, method = "POST") =>
  request<T>(path, { method, body: JSON.stringify(body) });

export const authApi = {
  me: () => request<User>("/api/auth/me"),
  login: (username: string, password: string) => post<User>("/api/auth/login", { username, password }),
  logout: () => post<unknown>("/api/auth/logout", {}),
  changePassword: (current_password: string, new_password: string) =>
    post<User>("/api/auth/password", { current_password, new_password }),
  users: () => request<User[]>("/api/users"),
  createUser: (body: { username: string; display_name: string; role: Role; password: string }) =>
    post<User>("/api/users", body),
  updateUser: (username: string, body: { role?: Role; active?: boolean }) =>
    post<User>(`/api/users/${encodeURIComponent(username)}`, body, "PATCH"),
  resetPassword: (username: string, password: string) =>
    post<User>(`/api/users/${encodeURIComponent(username)}/password`, { password }),
  securityLog: () => request<SecurityEvent[]>("/api/security-log"),
};

export const api = {
  meta: () => request<Meta>("/api/meta"),
  meters: () => request<Meter[]>("/api/meters"),
  saveMeters: (meters: MeterEdit[]) => post<MetersSaved>("/api/meters", { meters }, "PUT"),
  setup: () => request<SetupStatus>("/api/setup"),
  skipStep: (step: SetupStep, skip: boolean) => request<unknown>(`/api/setup/${step}/skip`, { method: skip ? "POST" : "DELETE" }),
  workspace: () => request<Workspace>("/api/workspace"),
  conflicts: (resolved: boolean) => request<{ total: number; items: Conflict[] }>(`/api/conflicts${qs({ resolved })}`),
  resolveConflicts: (conflict_ids: number[], decision: "KEEP" | "ADOPT", comment: string) =>
    post<{ resolved: number }>("/api/conflicts/resolve", { conflict_ids, decision, comment }),
  balance: () => request<BalanceGroup[]>("/api/balance"),
  addBalanceNote: (body: { parent_meter_id: string; start_day: string; end_day: string; decision: BalanceDecision; comment: string }) =>
    post<unknown>("/api/balance/notes", body),
  revokeBalanceNote: (note_id: number) => post<unknown>(`/api/balance/notes/${note_id}/revoke`, {}),
  reportMonths: () => request<ReportMonth[]>("/api/reports/months"),
  monthlyReport: (month: string) => request<MonthlyReport>(`/api/reports/monthly${qs({ month })}`),
  monthlyExcelUrl: (month: string, closing_id?: number) => `/api/reports/monthly.xlsx${qs({ month, closing_id })}`,
  submitMonth: (month: string, comment: string) => post<unknown>("/api/closings", { month, comment }),
  advanceClosing: (closing_id: number, step: ClosingStep, comment: string) =>
    post<unknown>(`/api/closings/${closing_id}/${step}`, { comment }),
  exportUrl: (p: { start: string; end: string; meter_id?: string; metric_type?: string }) =>
    `/api/export/telemetry.csv${qs(p)}`,
  rules: () => request<{ defaults: Omit<RuleSet, "max_rated_kw">; meters: MeterRules[] }>("/api/rules"),
  previewRules: (meter_id: string, r: RuleSet) => post<RuleImpact>(`/api/rules/${encodeURIComponent(meter_id)}/preview`, r),
  saveRules: (meter_id: string, r: RuleSet) => post<RuleImpact>(`/api/rules/${encodeURIComponent(meter_id)}`, r, "PUT"),
  contracts: () => request<ContractSettings>("/api/contracts"),
  saveContract: (meter_id: string, c: Contract) => post<Contract>(`/api/contracts/${encodeURIComponent(meter_id)}`, c, "PUT"),
  deleteContract: (meter_id: string) => request<unknown>(`/api/contracts/${encodeURIComponent(meter_id)}`, { method: "DELETE" }),
  calendar: () => request<CalendarDay[]>("/api/calendar"),
  saveDay: (d: CalendarDay) => post<CalendarDay>("/api/calendar", d, "PUT"),
  deleteDay: (day: string) => request<unknown>(`/api/calendar/${day}`, { method: "DELETE" }),
  importCalendar: (csv: string) =>
    post<{ first: string; last: string; holidays: number; workdays: number }>("/api/calendar/import", { csv }),
  automation: () => request<Automation>("/api/automation"),
  saveAutomation: (s: AutomationSettings) => post<Automation>("/api/automation", s, "PUT"),
  testMail: () => post<{ sent: string[]; warning: string | null }>("/api/automation/test-mail", {}),
  kpi: (meter_id?: string) => request<Kpi>(`/api/kpi${qs({ meter_id })}`),
  exceptions: (p: { meter_id?: string; metric_type?: string; anomaly?: string; status?: VeeStatus[] }) =>
    request<ExceptionEvent[]>(`/api/exceptions${qs(p)}`),
  telemetry: (meter_id: string, metric_type: MetricType) =>
    request<TelemetrySeries>(`/api/telemetry${qs({ meter_id, metric_type })}`),
  audit: (p: { meter_id?: string; metric_type?: string; start?: string; end?: string }) =>
    request<AuditRecord[]>(`/api/audit${qs(p)}`),
  edit: (body: EditRequest) => request<EditResult>("/api/edits", { method: "POST", body: JSON.stringify(body) }),
  validate: () => request<{ inserted: number; flagged: number }>("/api/vee/validate", { method: "POST" }),
  estimate: () =>
    request<{ runs: number; allocated_points: number; linear_points: number; like_day_points: number; skipped_points: number }>(
      "/api/vee/estimate",
      { method: "POST", body: "{}" },
    ),
  reset: (auto_estimate: boolean, force: boolean) =>
    request<{ seed: { raw_rows: number } }>(`/api/admin/reset${qs({ auto_estimate, force })}`, { method: "POST" }),
};
