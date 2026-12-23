/** The online demo on the website: answers come from files written by
 *  backend/demo_snapshot.py. Nothing is sent anywhere and nothing is stored. */
import { ApiError } from "./api";
import type { AuditRecord, ExceptionEvent } from "./types";

export const DEMO_NOTICE_EVENT = "ems-vee.demo-notice";
export const REFUSED = "這是線上示範，不能上傳檔案，修改也不會保存。";
const NO_DOWNLOAD = "線上示範只能下載月報 Excel，正式系統可以下載這個檔案。";

/** The same rule as file_name() in backend/demo_snapshot.py. */
function fileName(path: string): string {
  const kind = path.includes(".xlsx?") ? "xlsx" : "json";
  return `data/${path.replace(/^\/api\//, "").replace(/[^A-Za-z0-9-]+/g, "_")}.${kind}`;
}

async function read<T>(path: string): Promise<T> {
  const res = await fetch(fileName(path)).catch(() => null);
  if (!res?.ok) throw new ApiError(res?.status ?? 0, "示範資料讀取失敗，請重新整理頁面。");
  return res.json() as Promise<T>;
}

const ALL_STATUSES = "/api/exceptions?status=RAW_VALID&status=ESTIMATED&status=EDITED&status=FAILED_UNRESOLVED";

export async function demoRequest<T>(path: string, init?: RequestInit): Promise<T> {
  const method = init?.method ?? "GET";
  const { pathname, searchParams: q } = new URL(path, "http://demo");
  if (pathname === "/api/auth/logout") {
    window.location.href = "../";
    return new Promise<T>(() => undefined); // the page is going away
  }
  // only calculates, so its result could be prepared
  if (method === "POST" && pathname === "/api/healthcheck/runs/sample") return read<T>(path);
  if (method !== "GET") throw new ApiError(403, REFUSED);

  if (pathname === "/api/exceptions") {
    const events = await read<ExceptionEvent[]>(ALL_STATUSES);
    const [meter, metric, anomaly, statuses] = [q.get("meter_id"), q.get("metric_type"), q.get("anomaly"), q.getAll("status")];
    return events.filter((e) =>
      (!meter || e.meter_id === meter) && (!metric || e.metric_type === metric) &&
      (!anomaly || (e.anomalies as string[]).includes(anomaly)) && statuses.includes(e.vee_status)) as T;
  }
  if (pathname === "/api/audit") {
    const records = await read<AuditRecord[]>(`/api/audit?meter_id=${encodeURIComponent(q.get("meter_id") ?? "")}`);
    const [metric, start, end] = [q.get("metric_type"), q.get("start"), q.get("end")];
    const t = (s: string) => new Date(s).getTime();
    return records.filter((r) =>
      (!metric || r.metric_type === metric) && (!start || t(r.target_time) >= t(start)) && (!end || t(r.target_time) <= t(end))) as T;
  }
  return read<T>(path);
}

/** Download links point to the API: the monthly Excel file is there, the others are not. */
export function handleDownloads(): () => void {
  const onClick = (e: MouseEvent) => {
    const link = (e.target as Element).closest?.<HTMLAnchorElement>('a[href^="/api/"]');
    if (!link) return;
    e.preventDefault();
    const path = link.getAttribute("href")!;
    if (!path.startsWith("/api/reports/monthly.xlsx")) {
      window.dispatchEvent(new CustomEvent(DEMO_NOTICE_EVENT, { detail: NO_DOWNLOAD }));
      return;
    }
    const a = document.createElement("a");
    a.href = fileName(path);
    a.download = `ems-report-${new URL(path, "http://demo").searchParams.get("month")}-demo.xlsx`;
    a.click();
  };
  document.addEventListener("click", onClick, true);
  return () => document.removeEventListener("click", onClick, true);
}
