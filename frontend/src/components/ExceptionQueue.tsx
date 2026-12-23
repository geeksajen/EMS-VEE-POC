import type { ReactNode } from "react";
import { FLAG_LABEL, METRIC_LABEL, STATUS_COLORS, STATUS_ICON, STATUS_LABEL, durationLabel, fmtRange } from "../theme";
import type { ExceptionEvent, Meter, VeeStatus } from "../types";

export interface QueueFilters {
  meter_id: string;
  metric_type: string;
  anomaly: string;
  statuses: VeeStatus[];
}

interface Props {
  events: ExceptionEvent[];
  meters: Meter[];
  anomalyFlags: string[];
  filters: QueueFilters;
  onFilters: (f: QueueFilters) => void;
  activeId: string | null;
  onPick: (e: ExceptionEvent) => void;
  dark: boolean;
  tabs: ReactNode;
}

const QUEUE_STATUSES: VeeStatus[] = ["FAILED_UNRESOLVED", "ESTIMATED"];

export default function ExceptionQueue({ events, meters, anomalyFlags, filters, onFilters, activeId, onPick, dark, tabs }: Props) {
  const C = STATUS_COLORS[dark ? "dark" : "light"];
  const set = (patch: Partial<QueueFilters>) => onFilters({ ...filters, ...patch });
  const toggle = (s: VeeStatus) =>
    set({
      statuses: filters.statuses.includes(s) ? filters.statuses.filter((x) => x !== s) : [...filters.statuses, s],
    });
  const counts = QUEUE_STATUSES.map((s) => events.filter((e) => e.vee_status === s).length);

  return (
    <aside className="panel flex min-h-0 flex-col">
      {tabs}
      <div className="border-b border-slate-200 px-4 py-3 dark:border-slate-800">
        <div className="mb-2 flex items-center justify-between">
          <h2 className="text-sm font-semibold">異常佇列 Exception Queue</h2>
          <span className="text-xs text-slate-500">{events.length} 件</span>
        </div>
        <div className="mb-2 flex gap-1.5">
          {QUEUE_STATUSES.map((s, i) => {
            const on = filters.statuses.includes(s);
            return (
              <button
                key={s}
                onClick={() => toggle(s)}
                aria-pressed={on}
                className={`flex flex-1 items-center justify-center gap-1.5 rounded-lg border px-2 py-1 text-xs font-medium transition ${
                  on
                    ? "border-slate-300 bg-slate-100 text-slate-800 dark:border-slate-600 dark:bg-slate-800 dark:text-slate-100"
                    : "border-dashed border-slate-200 text-slate-400 dark:border-slate-700"
                }`}
              >
                <span style={{ color: C[s] }}>{STATUS_ICON[s]}</span>
                {STATUS_LABEL[s]}
                <span className="tabular-nums text-slate-500">{on ? counts[i] : ""}</span>
              </button>
            );
          })}
        </div>
        <div className="grid grid-cols-3 gap-1.5">
          <select className="field !px-1.5 text-xs" value={filters.meter_id} onChange={(e) => set({ meter_id: e.target.value })}>
            <option value="">全部電錶</option>
            {meters.map((m) => (
              <option key={m.meter_id} value={m.meter_id}>{m.meter_id}</option>
            ))}
          </select>
          <select className="field !px-1.5 text-xs" value={filters.metric_type} onChange={(e) => set({ metric_type: e.target.value })}>
            <option value="">全部指標</option>
            <option value="kWh_import">kWh</option>
            <option value="kW_demand">kW</option>
          </select>
          <select className="field !px-1.5 text-xs" value={filters.anomaly} onChange={(e) => set({ anomaly: e.target.value })}>
            <option value="">全部類型</option>
            {anomalyFlags.map((f) => (
              <option key={f} value={f}>{FLAG_LABEL[f] ?? f}</option>
            ))}
          </select>
        </div>
      </div>

      <ul className="scroll-thin min-h-0 flex-1 space-y-1.5 overflow-y-auto p-2">
        {events.length === 0 && (
          <li className="px-3 py-10 text-center text-sm text-slate-400">沒有符合條件的異常事件 🎉</li>
        )}
        {events.map((e) => {
          const active = e.event_id === activeId;
          return (
            <li key={e.event_id}>
              <button
                onClick={() => onPick(e)}
                className={`w-full rounded-lg border px-3 py-2 text-left transition ${
                  active
                    ? "border-indigo-400 bg-indigo-50 ring-1 ring-indigo-400 dark:border-indigo-500 dark:bg-indigo-950/40"
                    : "border-slate-200 hover:border-slate-300 hover:bg-slate-50 dark:border-slate-800 dark:hover:border-slate-700 dark:hover:bg-slate-800/60"
                }`}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="flex items-center gap-1.5 text-xs font-semibold">
                    <span style={{ color: C[e.vee_status] }} aria-hidden>{STATUS_ICON[e.vee_status]}</span>
                    {STATUS_LABEL[e.vee_status]}
                  </span>
                  <span className="text-[11px] tabular-nums text-slate-500">{durationLabel(e.point_count)} · {e.point_count} 筆</span>
                </div>
                <div className="mt-1 truncate text-sm font-medium" title={e.meter_name}>{e.meter_name}</div>
                <div className="mt-0.5 flex items-center justify-between text-xs text-slate-500 dark:text-slate-400">
                  <span>{METRIC_LABEL[e.metric_type]}</span>
                  <span className="tabular-nums">{fmtRange(e.start_time, e.end_time)}</span>
                </div>
                <div className="mt-1.5 flex flex-wrap gap-1">
                  {e.anomalies.map((a) => (
                    <span key={a} className="chip">{FLAG_LABEL[a] ?? a}</span>
                  ))}
                  {e.methods.map((m) => (
                    <span key={m} className="chip !bg-transparent ring-1 ring-slate-200 dark:ring-slate-700">→ {FLAG_LABEL[m] ?? m}</span>
                  ))}
                </div>
              </button>
            </li>
          );
        })}
      </ul>
    </aside>
  );
}
