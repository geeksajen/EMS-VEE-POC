import { useEffect, useMemo, useState } from "react";
import {
  ACTION_LABEL,
  FLAG_LABEL,
  METRIC_LABEL,
  STATUS_COLORS,
  STATUS_ICON,
  STATUS_LABEL,
  SUGGESTED_REASON,
  fmtNum,
  fmtRange,
  fmtTime,
} from "../theme";
import type { EditAction, EditRequest, Meter, MetricType, Selection, TelemetryPoint } from "../types";

interface Props {
  action: EditAction;
  meter: Meter;
  metric: MetricType;
  unit: string;
  selection: Selection;
  points: TelemetryPoint[];
  reasonCodes: { code: string; label: string }[];
  dark: boolean;
  onClose: () => void;
  onSubmit: (req: EditRequest) => Promise<void>;
}

const ACTOR_KEY = "ems-vee.actor";

const DESCRIPTION: Record<EditAction, string> = {
  ACCEPT_RAW: "將選取區間的原始讀值直接寫入生效表，狀態改回 RAW_VALID（適用於誤判的異常）。缺值的區間會被略過。",
  ESTIMATE_LINEAR: "以選取區間「前一個」與「後一個」可用值為錨點，依時間比例做線性內插。",
  ESTIMATE_LIKE_DAY: "以同類日（平日／假日）相同時段、狀態為正常或人工編輯的值取平均，最多參考 5 天。",
  MANUAL_OVERRIDE: "直接指定新數值，或將原始值／目前生效值乘上係數（例如 CT 倍率錯誤修正）。",
};

export default function EditDialog({ action, meter, metric, unit, selection, points, reasonCodes, dark, onClose, onSubmit }: Props) {
  const C = STATUS_COLORS[dark ? "dark" : "light"];
  const [reason, setReason] = useState("");
  const [comment, setComment] = useState("");
  const [actor, setActor] = useState(() => localStorage.getItem(ACTOR_KEY) ?? "operator.demo");
  const [mode, setMode] = useState<"value" | "scale">("value");
  const [value, setValue] = useState("");
  const [scale, setScale] = useState("1");
  const [scaleBase, setScaleBase] = useState<"RAW" | "CURRENT">("RAW");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const anomalies = useMemo(() => {
    const s = new Set<string>();
    points.forEach((p) => p.flags.forEach((f) => FLAG_LABEL[f] && ["MISSING", "NEGATIVE_DELTA", "SPIKE", "FLATLINE", "OUT_OF_RANGE"].includes(f) && s.add(f)));
    return [...s];
  }, [points]);

  const suggested = useMemo(() => {
    if (action === "ACCEPT_RAW") return anomalies.includes("OUT_OF_RANGE") ? "INRUSH_EVENT" : "VERIFIED_FIELD_CHECK";
    const first = anomalies.find((a) => SUGGESTED_REASON[a]);
    return first ? SUGGESTED_REASON[first] : null;
  }, [action, anomalies]);

  const num = (s: string) => (s.trim() === "" ? NaN : Number(s));
  const preview = (p: TelemetryPoint): number | null | "server" => {
    switch (action) {
      case "ACCEPT_RAW":
        return p.raw_value;
      case "MANUAL_OVERRIDE":
        if (mode === "value") return Number.isFinite(num(value)) ? num(value) : null;
        {
          const base = scaleBase === "RAW" ? p.raw_value : p.value;
          return base !== null && Number.isFinite(num(scale)) ? base * num(scale) : null;
        }
      default:
        return "server";
    }
  };

  const manualValid =
    action !== "MANUAL_OVERRIDE" || (mode === "value" ? Number.isFinite(num(value)) : Number.isFinite(num(scale)) && num(scale) > 0);
  const canSubmit = !!reason && comment.trim().length >= 3 && actor.trim().length > 0 && manualValid && !busy;

  const submit = async () => {
    if (!canSubmit) return;
    setBusy(true);
    setError(null);
    localStorage.setItem(ACTOR_KEY, actor.trim());
    const req: EditRequest = {
      meter_id: meter.meter_id,
      metric_type: metric,
      start_time: selection.start,
      end_time: selection.end,
      action,
      reason_code: reason,
      comment: comment.trim(),
      actor_id: actor.trim(),
    };
    if (action === "MANUAL_OVERRIDE") {
      if (mode === "value") req.value = num(value);
      else {
        req.scale_factor = num(scale);
        req.scale_base = scaleBase;
      }
    }
    try {
      await onSubmit(req);
    } catch (e) {
      setError((e as Error).message);
      setBusy(false);
    }
  };

  const shown = points.slice(0, 8);

  return (
    <div className="fixed inset-0 z-40 flex items-center justify-center bg-slate-900/50 p-4 backdrop-blur-sm" onMouseDown={onClose}>
      <div
        role="dialog"
        aria-modal="true"
        className="panel flex max-h-[90vh] w-full max-w-2xl flex-col overflow-hidden shadow-2xl"
        onMouseDown={(e) => e.stopPropagation()}
      >
        <header className="border-b border-slate-200 px-5 py-4 dark:border-slate-800">
          <h3 className="text-base font-semibold">{ACTION_LABEL[action]}</h3>
          <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">{DESCRIPTION[action]}</p>
        </header>

        <div className="scroll-thin flex-1 space-y-4 overflow-y-auto px-5 py-4">
          <div className="grid grid-cols-3 gap-3 rounded-lg bg-slate-50 p-3 text-sm dark:bg-slate-800/60">
            <div><div className="label">電錶</div>{meter.name}</div>
            <div><div className="label">指標</div>{METRIC_LABEL[metric]}</div>
            <div><div className="label">區間</div><span className="tabular-nums">{fmtRange(selection.start, selection.end)}</span>（{points.length} 筆）</div>
          </div>

          {action === "MANUAL_OVERRIDE" && (
            <div className="space-y-2">
              <div className="flex gap-4 text-sm">
                <label className="flex items-center gap-1.5"><input type="radio" checked={mode === "value"} onChange={() => setMode("value")} />指定數值</label>
                <label className="flex items-center gap-1.5"><input type="radio" checked={mode === "scale"} onChange={() => setMode("scale")} />乘上係數 scale_factor</label>
              </div>
              {mode === "value" ? (
                <div className="flex items-center gap-2">
                  <input className="field max-w-48" type="number" step="any" placeholder="新數值" value={value} onChange={(e) => setValue(e.target.value)} autoFocus />
                  <span className="text-sm text-slate-500">{unit}</span>
                </div>
              ) : (
                <div className="flex items-center gap-2">
                  <input className="field max-w-32" type="number" step="any" value={scale} onChange={(e) => setScale(e.target.value)} autoFocus />
                  <span className="text-sm text-slate-500">×</span>
                  <select className="field max-w-48" value={scaleBase} onChange={(e) => setScaleBase(e.target.value as "RAW" | "CURRENT")}>
                    <option value="RAW">原始值 (RAW)</option>
                    <option value="CURRENT">目前生效值 (CURRENT)</option>
                  </select>
                </div>
              )}
            </div>
          )}

          <div className="overflow-hidden rounded-lg border border-slate-200 dark:border-slate-800">
            <table className="w-full text-xs tabular-nums">
              <thead className="bg-slate-50 text-slate-500 dark:bg-slate-800/60 dark:text-slate-400">
                <tr>
                  <th className="px-3 py-1.5 text-left font-medium">時間</th>
                  <th className="px-3 py-1.5 text-left font-medium">狀態</th>
                  <th className="px-3 py-1.5 text-right font-medium">原始值</th>
                  <th className="px-3 py-1.5 text-right font-medium">目前生效值</th>
                  <th className="px-3 py-1.5 text-right font-medium">新值（預覽）</th>
                </tr>
              </thead>
              <tbody>
                {shown.map((p) => {
                  const nv = preview(p);
                  return (
                    <tr key={p.time} className="border-t border-slate-100 dark:border-slate-800">
                      <td className="px-3 py-1.5">{fmtTime(p.time)}</td>
                      <td className="px-3 py-1.5"><span style={{ color: C[p.vee_status] }}>{STATUS_ICON[p.vee_status]}</span> {STATUS_LABEL[p.vee_status]}</td>
                      <td className="px-3 py-1.5 text-right">{fmtNum(p.raw_value, 3)}</td>
                      <td className="px-3 py-1.5 text-right">{fmtNum(p.value, 3)}</td>
                      <td className="px-3 py-1.5 text-right font-semibold">{nv === "server" ? <span className="font-normal text-slate-400">由引擎計算</span> : nv === null ? <span className="font-normal text-slate-400">略過</span> : fmtNum(nv, 3)}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
            {points.length > shown.length && (
              <div className="border-t border-slate-100 px-3 py-1.5 text-xs text-slate-400 dark:border-slate-800">…另有 {points.length - shown.length} 筆</div>
            )}
          </div>

          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="label" htmlFor="reason">原因代碼 reason_code <span className="text-red-500">*</span></label>
              <select id="reason" className="field" value={reason} onChange={(e) => setReason(e.target.value)}>
                <option value="" disabled>請選擇…</option>
                {reasonCodes.map((r) => (
                  <option key={r.code} value={r.code}>{r.code} — {r.label}</option>
                ))}
              </select>
              {suggested && reason !== suggested && (
                <button className="mt-1 text-xs text-blue-600 hover:underline dark:text-blue-400" onClick={() => setReason(suggested)}>
                  建議：{reasonCodes.find((r) => r.code === suggested)?.label ?? suggested}（點擊套用）
                </button>
              )}
            </div>
            <div>
              <label className="label" htmlFor="actor">操作人員 actor_id <span className="text-red-500">*</span></label>
              <input id="actor" className="field" value={actor} onChange={(e) => setActor(e.target.value)} />
            </div>
          </div>
          <div>
            <label className="label" htmlFor="comment">備註 comment <span className="text-red-500">*</span>（至少 3 字）</label>
            <textarea id="comment" className="field min-h-20" value={comment} onChange={(e) => setComment(e.target.value)} placeholder="例：現場確認 HVAC 冰水主機啟動，屬實際負載" />
          </div>
          {error && <div className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700 dark:border-red-900 dark:bg-red-950/50 dark:text-red-300">⚠ {error}</div>}
        </div>

        <footer className="flex items-center justify-between gap-2 border-t border-slate-200 px-5 py-3 dark:border-slate-800">
          <span className="text-xs text-slate-500">所有變更將寫入 telemetry_audit_log，無法刪除。</span>
          <div className="flex gap-2">
            <button className="btn btn-ghost" onClick={onClose}>取消</button>
            <button className="btn btn-primary" disabled={!canSubmit} onClick={submit}>{busy ? "處理中…" : "確認送出"}</button>
          </div>
        </footer>
      </div>
    </div>
  );
}
