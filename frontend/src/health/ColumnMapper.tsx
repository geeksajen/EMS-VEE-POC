import type { ColumnMapping, ColumnUse, Inspection, MetricKind } from "./types";
import { isValue, openQuestions, type useReadingsFile } from "./useReadingsFile";

const KINDS: { v: MetricKind; label: string }[] = [
  { v: "kwh_total", label: "累積電度（kWh）" },
  { v: "kwh_interval", label: "每 15 分鐘用電量（kWh）" },
  { v: "kw", label: "需量或功率（kW）" },
];
const ORDERS = [
  { v: "ymd", label: "年/月/日（含民國年）" },
  { v: "mdy", label: "月/日/年" },
  { v: "dmy", label: "日/月/年" },
];
/** at most one column each */
const SINGLE: ColumnUse[] = ["time", "clock", "meter", "metric", "value"];

const asking = "!border-amber-500 !bg-amber-50 dark:!bg-amber-950/40";

/** Which worksheet is read; only shown when an Excel file has several. */
function SheetPicker({ source: s }: { source: ReturnType<typeof useReadingsFile> }) {
  if (s.sheets.length < 2 || !s.sheet) return null;
  return (
    <label className="flex flex-wrap items-center gap-2 text-xs">
      <span>這個檔案有 {s.sheets.length} 個工作表，讀取</span>
      <select className="field !w-auto max-w-full" aria-label="工作表" value={s.sheet} onChange={(e) => s.choose(s.file, e.target.value)}>
        {s.sheets.map((n) => <option key={n} value={n}>{n}</option>)}
      </select>
    </label>
  );
}

export function ColumnStatus({ source }: { source: ReturnType<typeof useReadingsFile> }) {
  return (
    <div className="space-y-1.5 empty:hidden">
      <SheetPicker source={source} />
      <Understood source={source} />
    </div>
  );
}

/** One line when the columns are understood, the form when they are not. */
function Understood({ source: s }: { source: ReturnType<typeof useReadingsFile> }) {
  if (s.reading) return <p role="status" className="text-xs text-slate-500">讀取檔案中…</p>;
  if (!s.found || s.open) return null;
  return (
    <p role="status" className="text-xs text-slate-500 dark:text-slate-400">
      ✓ {s.found.remembered ? "欄位沿用上次匯入的設定。" : "欄位已自動對上。"}
      <button type="button" className="ml-1 text-blue-600 hover:underline dark:text-blue-400" onClick={() => s.setOpen(true)}>查看或修改</button>
    </p>
  );
}

export default function ColumnMapper({ found, mapping: m, onChange }: { found: Inspection; mapping: ColumnMapping; onChange: (m: ColumnMapping) => void }) {
  const uses = m.columns.map((c) => c.use);
  const hasMetric = uses.includes("metric");
  const hasMeter = uses.includes("meter");
  const values = m.columns.filter((c) => isValue(c.use) || c.use === "");
  const asksStamp = [...uses, ...(hasMetric ? Object.values(m.metrics) : [])].some((u) => u === "kw" || u === "kwh_interval");
  const left = openQuestions(m);

  const setUse = (i: number, use: ColumnUse) => {
    let metrics = m.metrics;
    let columns = m.columns.map((c, k) =>
      k === i ? { ...c, use, meter_id: c.meter_id || (isValue(use) && found.has_header ? c.name.slice(0, 64) : "") }
        : SINGLE.includes(use) && c.use === use ? { ...c, use: "ignore" as const } : c);
    if (use === "metric") {
      metrics = Object.fromEntries((found.distinct[i] ?? []).map((v) => [v, found.mapping.metrics[v] ?? ""]));
      // the metric column names what the one value column holds
      const value = columns.findIndex((c) => isValue(c.use) || c.use === "");
      columns = columns.map((c, k) => (k === value ? { ...c, use: "value" as const } : isValue(c.use) || c.use === "" ? { ...c, use: "ignore" as const } : c));
    } else if (!columns.some((c) => c.use === "metric")) {
      columns = columns.map((c) => (c.use === "value" ? { ...c, use: "" as const } : c));
    }
    onChange({ ...m, columns, metrics });
  };
  const setAll = (use: MetricKind) => onChange({ ...m, columns: m.columns.map((c) => (isValue(c.use) || c.use === "" ? { ...c, use } : c)) });

  return (
    <div className="space-y-3">
      <div>
        <h3 className="text-sm font-semibold">對應欄位</h3>
        <p className="text-xs text-slate-500 dark:text-slate-400">
          系統先依欄名和內容猜了一次，請確認每一欄的用途。下次匯入相同欄位的檔案會自動沿用。
        </p>
      </div>
      {!hasMetric && values.length > 2 && (
        <div className="flex flex-wrap items-center gap-2 text-xs">
          <span>把 {values.length} 個讀數欄都設成</span>
          {KINDS.map((k) => <button key={k.v} type="button" className="btn btn-ghost !text-xs" onClick={() => setAll(k.v)}>{k.label}</button>)}
        </div>
      )}
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead className="text-left text-xs text-slate-500 dark:text-slate-400">
            <tr>{["檔案中的欄位", "前幾筆內容", "用途", "電錶編號或格式"].map((h) => <th key={h} className="py-1.5 pr-3 font-medium">{h}</th>)}</tr>
          </thead>
          <tbody>
            {m.columns.map((c, i) => (
              <tr key={i} className={`border-t border-slate-200 align-top dark:border-slate-800 ${c.use === "ignore" ? "text-slate-400" : ""}`}>
                <td className="py-2 pr-3 font-medium">{c.name}</td>
                <td className="max-w-64 truncate py-2 pr-3 font-mono text-xs leading-6" title={found.samples[i].join("\n")}>{found.samples[i].join("、") || "（空白）"}</td>
                <td className="w-60 py-1.5 pr-3">
                  <select className={`field ${c.use === "" ? asking : ""}`} aria-label={`「${c.name}」的用途`} value={c.use} onChange={(e) => setUse(i, e.target.value as ColumnUse)}>
                    {c.use === "" && <option value="">請選擇</option>}
                    <option value="ignore">不匯入</option>
                    <option value="time">時間（或日期）</option>
                    <option value="clock">時刻（日期在另一欄）</option>
                    <option value="meter">電錶編號</option>
                    {found.distinct[i] && <option value="metric">量測項目（說明數值是什麼）</option>}
                    {hasMetric ? <option value="value">數值</option> : KINDS.map((k) => <option key={k.v} value={k.v}>{k.label}</option>)}
                  </select>
                </td>
                <td className="w-72 py-1.5">
                  {c.use === "time" && (
                    <select className={`field ${m.date_order ? "" : asking}`} aria-label="日期的順序" value={m.date_order} onChange={(e) => onChange({ ...m, date_order: e.target.value as ColumnMapping["date_order"] })}>
                      {!m.date_order && <option value="">請選擇日期的順序</option>}
                      {ORDERS.map((o) => <option key={o.v} value={o.v}>{o.label}</option>)}
                    </select>
                  )}
                  {isValue(c.use) && !hasMeter && (
                    <input className={`field ${c.meter_id.trim() ? "" : asking}`} aria-label={`「${c.name}」是哪一顆電錶`} placeholder="電錶編號，例如 MAIN-A" maxLength={64}
                      value={c.meter_id} onChange={(e) => onChange({ ...m, columns: m.columns.map((x, k) => (k === i ? { ...x, meter_id: e.target.value } : x)) })} />
                  )}
                  {c.use === "metric" && (
                    <div className="space-y-1.5">
                      {Object.entries(m.metrics).map(([name, kind]) => (
                        <label key={name} className="flex items-center gap-2 text-xs">
                          <span className="w-24 shrink-0 truncate" title={name}>{name}</span>
                          <select className={`field ${kind === "" ? asking : ""}`} aria-label={`量測項目「${name}」的意思`} value={kind}
                            onChange={(e) => onChange({ ...m, metrics: { ...m.metrics, [name]: e.target.value as ColumnMapping["metrics"][string] } })}>
                            {kind === "" && <option value="">請選擇</option>}
                            <option value="ignore">不匯入</option>
                            {KINDS.map((k) => <option key={k.v} value={k.v}>{k.label}</option>)}
                          </select>
                        </label>
                      ))}
                    </div>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {asksStamp && (
        <div className="flex flex-wrap items-center gap-2 text-sm">
          <label htmlFor="map-stamp">kW 與用電量標示的時間是這 15 分鐘的</label>
          <select id="map-stamp" className="field !w-auto" value={m.stamp} onChange={(e) => onChange({ ...m, stamp: e.target.value as "end" | "start" })}>
            <option value="end">結束（00:15 代表 00:00–00:15）</option>
            <option value="start">開始（00:00 代表 00:00–00:15）</option>
          </select>
        </div>
      )}
      <p className="text-xs text-slate-500 dark:text-slate-400">
        累積電度是電錶上一直增加的讀數；每 15 分鐘用電量會換算成平均 kW 再匯入。單位必須是 kWh 或 kW。
      </p>
      {left > 0 && <p role="status" className="text-sm text-amber-800 dark:text-amber-300">◆ 還有 {left} 個地方要填。</p>}
    </div>
  );
}
