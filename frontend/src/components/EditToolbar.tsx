import { ACTION_LABEL, STATUS_COLORS, STATUS_ICON, STATUS_LABEL, fmtRange } from "../theme";
import type { EditAction, MetricType, Selection, TelemetryPoint, VeeStatus } from "../types";

interface Props {
  selection: Selection | null;
  points: TelemetryPoint[];
  metric: MetricType;
  dark: boolean;
  readOnly: boolean;
  onAction: (a: EditAction) => void;
  onClear: () => void;
}

const ACTIONS: { action: EditAction; icon: string; hint: string }[] = [
  { action: "ACCEPT_RAW", icon: "✓", hint: "誤判：將原始值改回 RAW_VALID" },
  { action: "ESTIMATE_LINEAR", icon: "⟋", hint: "以區間前後的有效值做線性內插" },
  { action: "ESTIMATE_LIKE_DAY", icon: "↻", hint: "以同類日同時段平均值補值" },
  { action: "ESTIMATE_ALLOCATE", icon: "Σ", hint: "把斷線前後的讀數差分到每個區間，總和等於電錶實際計量" },
  { action: "MANUAL_OVERRIDE", icon: "✎", hint: "輸入新數值或乘上係數" },
];

export default function EditToolbar({ selection, points, metric, dark, readOnly, onAction, onClear }: Props) {
  const C = STATUS_COLORS[dark ? "dark" : "light"];
  const counts = points.reduce<Partial<Record<VeeStatus, number>>>((acc, p) => {
    acc[p.vee_status] = (acc[p.vee_status] ?? 0) + 1;
    return acc;
  }, {});

  // only a register knows the total of an outage, and only an outage needs it
  const outage = metric === "kWh_import" && points.some((p) => p.flags.includes("MISSING") || p.flags.includes("SPIKE"));

  return (
    <div className="flex flex-wrap items-center gap-3 border-t border-slate-200 px-4 py-3 dark:border-slate-800">
      <div className="min-w-[260px] flex-1">
        {selection ? (
          <div className="flex flex-wrap items-center gap-2 text-sm">
            <span className="font-semibold">已選取</span>
            <span className="tabular-nums">{fmtRange(selection.start, selection.end)}</span>
            <span className="text-slate-500">· {points.length} 筆</span>
            {(Object.keys(counts) as VeeStatus[]).map((s) => (
              <span key={s} className="chip">
                <span style={{ color: C[s] }}>{STATUS_ICON[s]}</span>
                {STATUS_LABEL[s]} {counts[s]}
              </span>
            ))}
            <button onClick={onClear} className="text-xs text-slate-500 underline-offset-2 hover:underline">清除</button>
          </div>
        ) : (
          <p className="text-sm text-slate-500 dark:text-slate-400">
            點選圖上的資料點，或開啟「框選」拖曳選取時間區間（Shift + 點擊可延伸選取）
          </p>
        )}
      </div>
      <div className="flex flex-wrap gap-2">
        {readOnly && <span className="text-sm text-slate-500 dark:text-slate-400">你的帳號只能檢視</span>}
        {!readOnly && ACTIONS.filter((a) => a.action !== "ESTIMATE_ALLOCATE" || outage).map(({ action, icon, hint }) => (
          <button
            key={action}
            className={`btn ${action === "MANUAL_OVERRIDE" ? "btn-primary" : "btn-ghost"}`}
            disabled={!selection || points.length === 0}
            title={hint}
            onClick={() => onAction(action)}
          >
            <span aria-hidden>{icon}</span>
            {ACTION_LABEL[action]}
          </button>
        ))}
      </div>
    </div>
  );
}
