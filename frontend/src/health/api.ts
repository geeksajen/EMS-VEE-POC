import { request as req } from "../api";
import type { ColumnMapping, Inspection, HcRun, HcRunListItem, ImportResult, Injection } from "./types";

export const hcApi = {
  runs: () => req<HcRunListItem[]>("/api/healthcheck/runs"),
  run: (id: string) => req<HcRun>(`/api/healthcheck/runs/${id}`),
  remove: (id: string) => req<{ deleted: string }>(`/api/healthcheck/runs/${id}`, { method: "DELETE" }),
  excel: (file: File, sheet?: string) =>
    req<{ sheets: string[]; sheet: string; csv: string }>(`/api/healthcheck/excel${sheet ? `?sheet=${encodeURIComponent(sheet)}` : ""}`, {
      method: "POST", body: file, headers: { "Content-Type": "application/octet-stream" },
    }),
  inspect: (readings_csv: string) =>
    req<Inspection>("/api/healthcheck/inspect", { method: "POST", body: JSON.stringify({ readings_csv }) }),
  create: (body: { source_name: string; readings_csv: string; meters_csv?: string; tz_offset_minutes: number; mapping?: ColumnMapping }) =>
    req<HcRun>("/api/healthcheck/runs", { method: "POST", body: JSON.stringify(body) }),
  importRun: (id: string, body: { replace_demo: boolean }) =>
    req<ImportResult>(`/api/healthcheck/runs/${id}/import`, { method: "POST", body: JSON.stringify(body) }),
  sample: (days: number) => req<HcRun>(`/api/healthcheck/runs/sample?days=${days}`, { method: "POST" }),
  manifest: (days: number) => req<{ injections: Injection[] }>(`/api/healthcheck/sample/manifest?days=${days}`),
  sampleUrl: (kind: "readings" | "meters", days: number) => `/api/healthcheck/sample/${kind}.csv?days=${days}`,
};
