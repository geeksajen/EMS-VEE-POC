import type {
  AuditRecord,
  EditRequest,
  EditResult,
  ExceptionEvent,
  Kpi,
  Meta,
  Meter,
  MetricType,
  TelemetrySeries,
  VeeStatus,
  Workspace,
} from "./types";

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, {
    ...init,
    headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
  });
  if (!res.ok) {
    let msg = `${res.status} ${res.statusText}`;
    try {
      const body = await res.json();
      if (typeof body.detail === "string") msg = body.detail;
      else if (Array.isArray(body.detail))
        msg = body.detail.map((d: { msg: string }) => d.msg.replace(/^Value error, /, "")).join("; ");
    } catch {
      /* not json */
    }
    throw new Error(msg);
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

export const api = {
  meta: () => request<Meta>("/api/meta"),
  meters: () => request<Meter[]>("/api/meters"),
  workspace: () => request<Workspace>("/api/workspace"),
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
    request<{ runs: number; linear_points: number; like_day_points: number; skipped_points: number }>(
      "/api/vee/estimate",
      { method: "POST", body: "{}" },
    ),
  reset: (auto_estimate: boolean, force: boolean) =>
    request<{ seed: { raw_rows: number } }>(`/api/admin/reset${qs({ auto_estimate, force })}`, { method: "POST" }),
};
