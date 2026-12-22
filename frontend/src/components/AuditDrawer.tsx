import { useEffect, useMemo, useState } from "react";
import { api } from "../api";
import {
  AUDIT_ACTION_LABEL,
  METRIC_LABEL,
  STATUS_COLORS,
  STATUS_ICON,
  STATUS_LABEL,
  fmtNum,
  fmtRange,
  fmtTime,
} from "../theme";
import type { AuditAction, AuditRecord, Meter, MetricType, Selection } from "../types";

interface Props {
  open: boolean;
  meter: Meter | null;
  metric: MetricType;
  selection: Selection | null;
  refreshKey: number;
  reasonLabels: Record<string, string>;
  dark: boolean;
  onClose: () => void;
  onFocus: (metric: MetricType, start: string, end: string) => void;
}

interface Batch {
  key: string;
  records: AuditRecord[]; // newest first
  first: AuditRecord;
  start: string;
  end: string;
}

const ACTION_COLOR: Record<AuditAction, "ESTIMATED" | "EDITED" | "RAW_VALID"> = {
  ESTIMATE_AUTO: "ESTIMATED",
  MANUAL_EDIT: "EDITED",
  MANUAL_ACCEPT: "RAW_VALID",
  BACKFILL: "RAW_VALID",
  REVALIDATE: "EDITED",
};

export default function AuditDrawer({ open, meter, metric, selection, refreshKey, reasonLabels, dark, onClose, onFocus }: Props) {
  const C = STATUS_COLORS[dark ? "dark" : "light"];
  const [scope, setScope] = useState<"metric" | "all">("all");
  const [onlySel, setOnlySel] = useState(false);
  const [records, setRecords] = useState<AuditRecord[]>([]);
  const [expanded, setExpanded] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!open || !meter) return;
    api
      .audit({
        meter_id: meter.meter_id,
        metric_type: scope === "metric" ? metric : undefined,
        start: onlySel && selection ? selection.start : undefined,
        end: onlySel && selection ? selection.end : undefined,
      })
      .then((r) => {
        setRecords(r);
        setError(null);
      })
      .catch((e) => setError((e as Error).message));
  }, [open, meter, metric, scope, onlySel, selection, refreshKey]);

  const batches = useMemo<Batch[]>(() => {
    const map = new Map<string, AuditRecord[]>();
    for (const r of records) {
      const k = r.batch_id ?? `a${r.audit_id}`;
      if (!map.has(k)) map.set(k, []);
      map.get(k)!.push(r);
    }
    return [...map.entries()].map(([key, recs]) => {
      const sorted = [...recs].sort((a, b) => a.target_time.localeCompare(b.target_time));
      return { key, records: sorted, first: recs[0], start: sorted[0].target_time, end: sorted[sorted.length - 1].target_time };
    });
  }, [records]);

  return (
    <>
      <div
        className={`fixed inset-0 z-30 bg-slate-900/30 transition-opacity ${open ? "opacity-100" : "pointer-events-none opacity-0"}`}
        onClick={onClose}
      />
      <aside
        className={`fixed right-0 top-0 z-30 flex h-full w-[520px] max-w-full flex-col border-l border-slate-200 bg-white shadow-2xl transition-transform dark:border-slate-800 dark:bg-slate-900 ${
          open ? "translate-x-0" : "translate-x-full"
        }`}
        aria-hidden={!open}
      >
        <header className="border-b border-slate-200 px-5 py-4 dark:border-slate-800">
          <div className="flex items-start justify-between">
            <div>
              <h3 className="text-base font-semibold">稽核歷史 Audit Trail</h3>
              <p className="text-sm text-slate-500 dark:text-slate-400">{meter?.name}</p>
            </div>
            <button className="btn btn-ghost !px-2" onClick={onClose} aria-label="關閉">✕</button>
          </div>
          <div className="mt-3 flex flex-wrap items-center gap-3 text-xs">
            <div className="flex overflow-hidden rounded-lg border border-slate-200 dark:border-slate-700">
              {(["all", "metric"] as const).map((s) => (
                <button
                  key={s}
                  onClick={() => setScope(s)}
                  className={`px-2.5 py-1 ${scope === s ? "bg-slate-800 text-white dark:bg-slate-200 dark:text-slate-900" : "hover:bg-slate-50 dark:hover:bg-slate-800"}`}
                >
                  {s === "all" ? "全部指標" : METRIC_LABEL[metric]}
                </button>
              ))}
            </div>
            <label className={`flex items-center gap-1.5 ${selection ? "" : "opacity-40"}`}>
              <input type="checkbox" disabled={!selection} checked={onlySel && !!selection} onChange={(e) => setOnlySel(e.target.checked)} />
              僅顯示選取區間
            </label>
            <span className="ml-auto text-slate-500">{batches.length} 次操作 · {records.length} 筆紀錄</span>
          </div>
        </header>

        <div className="scroll-thin flex-1 overflow-y-auto px-5 py-4">
          {error && <p className="text-sm text-red-600">{error}</p>}
          {!error && batches.length === 0 && <p className="py-10 text-center text-sm text-slate-400">尚無稽核紀錄</p>}
          <ol className="relative ml-2 border-l border-slate-200 dark:border-slate-700">
            {batches.map((b) => {
              const r = b.first;
              const color = C[ACTION_COLOR[r.action_type]];
              const isOpen = expanded === b.key;
              const single = b.records.length === 1;
              return (
                <li key={b.key} className="mb-5 ml-5">
                  <span
                    className="absolute -left-[7px] mt-1.5 h-3.5 w-3.5 rounded-full ring-4 ring-white dark:ring-slate-900"
                    style={{ background: color }}
                    aria-hidden
                  />
                  <div className="flex flex-wrap items-baseline justify-between gap-x-2">
                    <span className="text-sm font-semibold">{AUDIT_ACTION_LABEL[r.action_type]}</span>
                    <time className="text-xs tabular-nums text-slate-500">{new Date(r.created_at).toLocaleString()}</time>
                  </div>
                  <div className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">
                    👤 <span className="font-medium text-slate-700 dark:text-slate-300">{r.actor_id}</span>
                    {" · "}{METRIC_LABEL[r.metric_type]}
                    {" · "}<span className="tabular-nums">{fmtRange(b.start, b.end)}</span>（{b.records.length} 筆）
                  </div>
                  <div className="mt-2 rounded-lg border border-slate-200 bg-slate-50 p-2.5 text-sm dark:border-slate-800 dark:bg-slate-800/50">
                    <div className="flex flex-wrap items-center gap-1.5 text-xs">
                      <span className="chip !bg-white ring-1 ring-slate-200 dark:!bg-slate-900 dark:ring-slate-700">{r.reason_code}</span>
                      <span className="text-slate-500">{reasonLabels[r.reason_code]}</span>
                    </div>
                    <p className="mt-1.5 whitespace-pre-wrap break-words text-slate-700 dark:text-slate-300">{r.comment}</p>
                    {single && (
                      <div className="mt-2 flex flex-wrap items-center gap-2 text-xs tabular-nums">
                        <StatusTag s={r.old_status} C={C} /> <span className="text-slate-500">{fmtNum(r.old_value, 3)}</span>
                        <span className="text-slate-400">→</span>
                        <StatusTag s={r.new_status} C={C} /> <span className="font-semibold">{fmtNum(r.new_value, 3)}</span>
                        <span className="text-slate-400">v{r.version}</span>
                      </div>
                    )}
                  </div>
                  <div className="mt-1.5 flex gap-3 text-xs">
                    <button className="text-blue-600 hover:underline dark:text-blue-400" onClick={() => onFocus(r.metric_type, b.start, b.end)}>在圖上查看</button>
                    {!single && (
                      <button className="text-slate-500 hover:underline" onClick={() => setExpanded(isOpen ? null : b.key)}>
                        {isOpen ? "收合明細" : `展開 ${b.records.length} 筆明細`}
                      </button>
                    )}
                  </div>
                  {isOpen && (
                    <table className="mt-2 w-full text-xs tabular-nums">
                      <thead className="text-slate-500">
                        <tr>
                          <th className="py-1 text-left font-medium">時間</th>
                          <th className="py-1 text-right font-medium">舊值</th>
                          <th className="py-1 text-right font-medium">新值</th>
                          <th className="py-1 text-right font-medium">狀態</th>
                          <th className="py-1 text-right font-medium">版本</th>
                        </tr>
                      </thead>
                      <tbody>
                        {b.records.map((x) => (
                          <tr key={x.audit_id} className="border-t border-slate-100 dark:border-slate-800">
                            <td className="py-1">{fmtTime(x.target_time)}</td>
                            <td className="py-1 text-right text-slate-500">{fmtNum(x.old_value, 3)}</td>
                            <td className="py-1 text-right font-medium">{fmtNum(x.new_value, 3)}</td>
                            <td className="py-1 text-right">
                              <span style={{ color: C[x.old_status] }}>{STATUS_ICON[x.old_status]}</span>→
                              <span style={{ color: C[x.new_status] }}>{STATUS_ICON[x.new_status]}</span>
                            </td>
                            <td className="py-1 text-right text-slate-500">v{x.version}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  )}
                </li>
              );
            })}
          </ol>
        </div>
      </aside>
    </>
  );
}

function StatusTag({ s, C }: { s: AuditRecord["old_status"]; C: Record<string, string> }) {
  return (
    <span className="chip">
      <span style={{ color: C[s] }}>{STATUS_ICON[s]}</span>
      {STATUS_LABEL[s]}
    </span>
  );
}
