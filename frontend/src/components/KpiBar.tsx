import { STATUS_COLORS, STATUS_ICON, fmtNum } from "../theme";
import type { Kpi } from "../types";

interface Props {
  kpi: Kpi | null;
  dark: boolean;
  scope: "all" | "meter";
  meterName?: string;
  meterCount: number;
  onScope: (s: "all" | "meter") => void;
}

function Tile({ title, value, sub, accent, icon, bar }: {
  title: string;
  value: string;
  sub: string;
  accent: string;
  icon: string;
  bar?: number;
}) {
  return (
    <div className="panel flex min-w-0 flex-1 flex-col gap-1 px-4 py-3">
      <div className="flex items-center gap-1.5 text-xs font-medium text-slate-500 dark:text-slate-400">
        <span style={{ color: accent }} aria-hidden>{icon}</span>
        {title}
      </div>
      <div className="num text-3xl leading-tight tabular-nums text-slate-900 dark:text-white">{value}</div>
      {bar !== undefined && (
        <div className="h-1.5 w-full overflow-hidden rounded-full bg-slate-100 dark:bg-slate-800">
          <div className="h-full rounded-full" style={{ width: `${Math.min(100, bar)}%`, background: accent }} />
        </div>
      )}
      <div className="truncate text-xs text-slate-500 dark:text-slate-400">{sub}</div>
    </div>
  );
}

export default function KpiBar({ kpi, dark, scope, meterName, meterCount, onScope }: Props) {
  const C = STATUS_COLORS[dark ? "dark" : "light"];
  return (
    <div className="flex items-stretch gap-3 px-4 pt-4">
      <div className="panel flex w-40 shrink-0 flex-col justify-center gap-1.5 px-3 py-2 text-xs">
        <span className="font-medium text-slate-500 dark:text-slate-400">KPI 範圍</span>
        <div className="flex overflow-hidden rounded-lg border border-slate-200 dark:border-slate-700">
          {(["all", "meter"] as const).map((s) => (
            <button
              key={s}
              onClick={() => onScope(s)}
              className={`flex-1 px-2 py-1 ${scope === s ? "bg-slate-800 text-white dark:bg-slate-200 dark:text-slate-900" : "hover:bg-slate-50 dark:hover:bg-slate-800"}`}
            >
              {s === "all" ? "全部電錶" : "目前電錶"}
            </button>
          ))}
        </div>
        <span className="truncate text-slate-400" title={meterName}>{scope === "meter" ? meterName : `${meterCount} 顆電錶`}</span>
      </div>
      <Tile
        title="資料完整率 Completeness"
        icon={STATUS_ICON.RAW_VALID}
        accent={C.RAW_VALID}
        value={kpi ? `${fmtNum(kpi.completeness_pct, 2)}%` : "—"}
        bar={kpi?.completeness_pct}
        sub={kpi ? `原始到達率 ${fmtNum(kpi.raw_received_pct, 2)}% · 共 ${kpi.total_points.toLocaleString()} 個區間` : ""}
      />
      <Tile
        title="推估資料佔比 Estimated"
        icon={STATUS_ICON.ESTIMATED}
        accent={C.ESTIMATED}
        value={kpi ? `${fmtNum(kpi.estimated_pct, 2)}%` : "—"}
        sub={kpi ? `${kpi.estimated_points} 筆推估值` : ""}
      />
      <Tile
        title="人工編輯佔比 Edited"
        icon={STATUS_ICON.EDITED}
        accent={C.EDITED}
        value={kpi ? `${fmtNum(kpi.edited_pct, 2)}%` : "—"}
        sub={kpi ? `${kpi.edited_points} 筆人工覆寫` : ""}
      />
      <Tile
        title="待處理異常 Unresolved"
        icon={STATUS_ICON.FAILED_UNRESOLVED}
        accent={C.FAILED_UNRESOLVED}
        value={kpi ? `${kpi.unresolved_events} 件` : "—"}
        sub={kpi ? `${kpi.unresolved_points} 個區間未解決` : ""}
      />
    </div>
  );
}
