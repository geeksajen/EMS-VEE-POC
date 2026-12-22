import type { HcRun, HcRunListItem, ImportResult, Injection } from "./types";

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, { ...init, headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) } });
  if (!res.ok) {
    let msg = `${res.status} ${res.statusText}`;
    try {
      const body = await res.json();
      if (typeof body.detail === "string") msg = body.detail;
      else if (Array.isArray(body.detail)) msg = body.detail.map((d: { msg: string }) => d.msg).join("; ");
    } catch {
      /* not json */
    }
    throw new Error(msg);
  }
  return res.json() as Promise<T>;
}

export const hcApi = {
  runs: () => req<HcRunListItem[]>("/api/healthcheck/runs"),
  run: (id: string) => req<HcRun>(`/api/healthcheck/runs/${id}`),
  remove: (id: string) => req<{ deleted: string }>(`/api/healthcheck/runs/${id}`, { method: "DELETE" }),
  create: (body: { source_name: string; readings_csv: string; meters_csv?: string; tz_offset_minutes: number }) =>
    req<HcRun>("/api/healthcheck/runs", { method: "POST", body: JSON.stringify(body) }),
  importRun: (id: string, body: { actor_id: string; replace_demo: boolean }) =>
    req<ImportResult>(`/api/healthcheck/runs/${id}/import`, { method: "POST", body: JSON.stringify(body) }),
  sample: (days: number) => req<HcRun>(`/api/healthcheck/runs/sample?days=${days}`, { method: "POST" }),
  manifest: (days: number) => req<{ injections: Injection[] }>(`/api/healthcheck/sample/manifest?days=${days}`),
  sampleUrl: (kind: "readings" | "meters", days: number) => `/api/healthcheck/sample/${kind}.csv?days=${days}`,
};
