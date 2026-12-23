import { useEffect, useMemo, useState } from "react";
import { flushSync } from "react-dom";
import { api } from "../api";
import { METRIC_SHORT } from "../health/format";
import { STATUS_LABEL, fmtNum, fmtRange, fmtTime } from "../theme";
import type { Meter, MonthlyReport, ReportMeter, ReportMonth, User } from "../types";
import BillPanel from "./BillPanel";
import ClosingPanel from "./ClosingPanel";
import DailyChart from "./DailyChart";

function stateText(r: MonthlyReport): string {
  if (r.final) return "資料已全部處理完成";
  const why: string[] = [];
  if (!r.month_ended) why.push("本月尚未結束");
  else if (r.meters_partial) why.push(`${r.meters_partial} 顆電錶的資料沒有涵蓋整個月`);
  if (r.unresolved_points) why.push(`${r.unresolved_points.toLocaleString()} 個區間的異常未處理，未計入用電量`);
  if (r.open_conflicts) why.push(`${r.open_conflicts.toLocaleString()} 筆補傳資料待比對`);
  return `${r.closing?.revision ? "注意" : "暫定"}：${why.join("；") || "本月沒有資料"}`;
}

const lastDay = (month: string) => {
  const [y, m] = month.split("-").map(Number);
  return `${month}-${String(new Date(y, m, 0).getDate()).padStart(2, "0")}`;
};

const CLOSING_SUFFIX = { SUBMITTED: "（審核中）", LOCKED: "（已鎖定）" };

export default function ReportPage({ user, dark, meters, reasonLabels, onClosing }: {
  user: User;
  dark: boolean;
  meters: Meter[];
  reasonLabels: Record<string, string>;
  /** a month was submitted, approved, ... */
  onClosing: () => void;
}) {
  const [months, setMonths] = useState<ReportMonth[] | null>(null);
  const [version, setVersion] = useState(0);
  const [month, setMonth] = useState("");
  const [report, setReport] = useState<MonthlyReport | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [chartMeter, setChartMeter] = useState("");
  const [printing, setPrinting] = useState(false);

  useEffect(() => {
    api.reportMonths().then((ms) => {
      setMonths(ms);
      // start with a month that waits for review, otherwise the latest
      setMonth((cur) => cur || (ms.find((m) => m.closing === "SUBMITTED") ?? ms[0])?.month || "");
    }).catch((e) => setError(e.message));
  }, [version]);
  useEffect(() => {
    if (!month) return;
    let current = true;
    setError(null);
    setReport((r) => (r?.month === month ? r : null)); // keep it on screen while it is only refreshed
    api.monthlyReport(month).then((r) => current && setReport(r)).catch((e) => current && setError(e.message));
    return () => { current = false; };
  }, [month, version]);

  const withKwh = useMemo(() => report?.meters.filter((m) => m.daily.length) ?? [], [report]);
  const charted = withKwh.find((m) => m.meter_id === chartMeter) ?? withKwh[0];

  // Paper is white: print the light theme, whatever the screen shows.
  const print = () => {
    const root = document.documentElement;
    const wasDark = root.classList.contains("dark");
    root.classList.remove("dark");
    flushSync(() => setPrinting(true));
    const restore = () => {
      root.classList.toggle("dark", wasDark);
      setPrinting(false);
    };
    window.addEventListener("afterprint", restore, { once: true });
    requestAnimationFrame(() => window.print());
  };

  return (
    <main className="print-flow scroll-thin min-h-0 flex-1 space-y-4 overflow-y-auto p-4">
      <div className="no-print flex flex-wrap items-end gap-3">
        <div>
          <label className="label" htmlFor="report-month">月份</label>
          <select id="report-month" className="field" value={month} disabled={!months?.length} onChange={(e) => setMonth(e.target.value)}>
            {months?.map((m) => <option key={m.month} value={m.month}>{m.month.replace("-", " 年 ")} 月{m.closing && CLOSING_SUFFIX[m.closing]}</option>)}
          </select>
        </div>
        {report && (
          <>
            <a className="btn btn-primary" href={api.monthlyExcelUrl(month)} download>⬇ 下載 Excel</a>
            <button className="btn btn-ghost" onClick={print}>列印／存成 PDF</button>
          </>
        )}
      </div>
      {error && <p role="alert" className="text-sm text-red-700 dark:text-red-300">⚠ {error}</p>}
      {months?.length === 0 && <div className="panel px-6 py-16 text-center text-sm text-slate-500">還沒有資料，請先匯入。</div>}
      {month && !report && !error && <p className="py-12 text-center text-sm text-slate-400">計算中…</p>}
      {report && (
        <>
          <section className="panel print-keep space-y-3 p-4">
            <div>
              <h2 className="text-base font-semibold">{report.month.replace("-", " 年 ")} 月用電月報</h2>
              <p className={`text-sm ${report.final ? "text-slate-600 dark:text-slate-300" : "text-amber-800 dark:text-amber-300"}`}>
                {report.final ? "✓" : "◆"} {stateText(report)}
              </p>
              {!!report.imbalanced_days && (
                <p className="text-sm text-amber-800 dark:text-amber-300">
                  ◆ 有 {report.imbalanced_days} 天總錶與分錶加總不符，尚未確認原因。請到「VEE 覆核」的「總分錶平衡」查看。
                </p>
              )}
            </div>
            <div className="flex flex-wrap items-baseline gap-x-8 gap-y-2">
              <div>
                <div className="text-xs text-slate-500 dark:text-slate-400" title={report.top_level.meters.join("、")}>
                  最上層電錶合計（{report.top_level.meters.length} 顆）
                </div>
                <div className="num text-4xl">{fmtNum(report.top_level.kwh, 0)} <span className="text-base font-normal">kWh</span></div>
              </div>
              <div>
                <div className="text-xs text-slate-500 dark:text-slate-400">其中推估與人工編輯</div>
                <div className="num text-2xl">{fmtNum(report.top_level.kwh_not_measured, 0)} <span className="text-sm font-normal">kWh</span></div>
              </div>
            </div>
          </section>

          <ClosingPanel
            key={`${report.month}-${report.closing?.closing_id}-${report.closing?.status}`}
            report={report}
            user={user}
            onChanged={() => {
              setVersion((v) => v + 1);
              onClosing();
            }}
          />

          <MeterTable report={report} />
          {report.bills?.map((b) => <BillPanel key={b.meter_id} bill={b} />)}

          {charted && (
            <section className="panel print-keep p-4">
              <div className="mb-2 flex flex-wrap items-center gap-3">
                <h3 className="text-sm font-semibold">每日用電量：{charted.name}</h3>
                <select className="no-print field !w-auto !py-1" aria-label="選擇電錶" value={charted.meter_id} onChange={(e) => setChartMeter(e.target.value)}>
                  {withKwh.map((m) => <option key={m.meter_id} value={m.meter_id}>{m.name}</option>)}
                </select>
              </div>
              <DailyChart days={charted.daily} dark={dark && !printing} />
              <DailyTable meter={charted} />
            </section>
          )}

          <Changes report={report} reasonLabels={reasonLabels} />
          <p className="text-xs text-slate-500 dark:text-slate-400">
            時間為 UTC+8。每個區間以結束時間標示，所以每月 1 日 00:00 的讀數屬於前一個月。未處理的異常不計入用電量。產生於 {new Date(report.generated_at).toLocaleString()}。
          </p>
        </>
      )}
      {month && <ExportForm key={month} month={month} meters={meters} />}
    </main>
  );
}

const num = "py-1.5 pl-3 text-right tabular-nums";

function MeterTable({ report }: { report: MonthlyReport }) {
  return (
    <section className="panel overflow-x-auto p-4">
      <h3 className="mb-2 text-sm font-semibold">各電錶</h3>
      <table className="w-full text-sm">
        <thead className="text-right text-xs text-slate-500 dark:text-slate-400">
          <tr>
            {["電錶", "用電量 kWh", "推估 kWh", "人工編輯 kWh", "讀數差 kWh", "與讀數差異", "最高需量 kW", "涵蓋率", "未處理區間"].map((h, i) => (
              <th key={h} className={`py-1.5 font-medium ${i ? "pl-3" : "text-left"}`}>{h}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {report.meters.map((m) => (
            <tr key={m.meter_id} className="border-t border-slate-200 align-top dark:border-slate-800">
              <td className="py-1.5">{m.parent_meter_id && <span className="text-slate-400">└ </span>}{m.name} <span className="font-mono text-xs text-slate-500">{m.meter_id}</span></td>
              <td className={`${num} font-semibold`}>{fmtNum(m.kwh, 1)}</td>
              <td className={num}>{fmtNum(m.kwh === null ? null : m.kwh_by_source.estimated, 1)}</td>
              <td className={num}>{fmtNum(m.kwh === null ? null : m.kwh_by_source.edited, 1)}</td>
              <td className={num} title={m.register_note ?? undefined}>{fmtNum(m.register_kwh, 1)}</td>
              <td className={num}>
                {m.register_note ? <span className="ml-auto block max-w-56 text-xs text-slate-500">{m.register_note}</span> : fmtNum(m.register_gap_kwh, 1)}
              </td>
              <td className={num}>
                {fmtNum(m.peak_kw, 1)}
                {m.peak_at && <div className="text-xs text-slate-500">{fmtTime(m.peak_at)}{m.peak_status !== "RAW_VALID" && m.peak_status && `・${STATUS_LABEL[m.peak_status]}`}</div>}
              </td>
              <td className={num}>{m.coverage_pct}%</td>
              <td className={num}>{m.unresolved_points ? <><span className="text-red-600 dark:text-red-400" aria-hidden>▲</span> {m.unresolved_points.toLocaleString()}</> : "0"}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}

function DailyTable({ meter }: { meter: ReportMeter }) {
  return (
    <details className="no-print mt-2 text-xs">
      <summary className="cursor-pointer text-slate-500">以表格查看</summary>
      <table className="mt-2 w-full max-w-2xl">
        <thead className="text-right text-slate-500"><tr>{["日期", "合計 kWh", "實測", "推估", "人工編輯", "未處理區間"].map((h, i) => <th key={h} className={`py-1 font-medium ${i ? "" : "text-left"}`}>{h}</th>)}</tr></thead>
        <tbody>
          {meter.daily.map((d) => (
            <tr key={d.date} className="border-t border-slate-100 text-right tabular-nums dark:border-slate-800">
              <td className="py-1 text-left">{d.date}</td>
              <td className="font-semibold">{fmtNum(d.measured + d.estimated + d.edited, 1)}</td>
              <td>{fmtNum(d.measured, 1)}</td><td>{fmtNum(d.estimated, 1)}</td><td>{fmtNum(d.edited, 1)}</td><td>{d.unresolved_points}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </details>
  );
}

function Changes({ report, reasonLabels }: { report: MonthlyReport; reasonLabels: Record<string, string> }) {
  return (
    <section className="panel overflow-x-auto p-4">
      <h3 className="mb-2 text-sm font-semibold">人工處理（{report.changes.length}）</h3>
      {report.changes.length === 0 ? <p className="text-sm text-slate-500">這個月沒有人工處理過的資料。</p> : (
        <table className="w-full text-sm">
          <thead className="text-left text-xs text-slate-500 dark:text-slate-400">
            <tr>{["電錶", "區間", "筆數", "電量變化 kWh", "原因", "說明", "處理人"].map((h) => <th key={h} className="py-1.5 pr-3 font-medium">{h}</th>)}</tr>
          </thead>
          <tbody>
            {report.changes.map((c, i) => (
              <tr key={i} className="border-t border-slate-200 align-top dark:border-slate-800">
                <td className="py-1.5 pr-3">{c.name} <span className="text-xs text-slate-500">{METRIC_SHORT[c.metric_type]}</span></td>
                <td className="py-1.5 pr-3 tabular-nums">{fmtRange(c.start, c.end)}</td>
                <td className="py-1.5 pr-3 tabular-nums">{c.points}</td>
                <td className="py-1.5 pr-3 tabular-nums">{c.kwh_change !== null && c.kwh_change > 0 && "+"}{fmtNum(c.kwh_change, 1)}</td>
                <td className="py-1.5 pr-3">{reasonLabels[c.reason_code] ?? c.reason_code}</td>
                <td className="py-1.5 pr-3">{c.comment}</td>
                <td className="whitespace-nowrap py-1.5 text-xs text-slate-500">{c.actor_name}<br />{fmtTime(c.changed_at)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}

function ExportForm({ month, meters }: { month: string; meters: Meter[] }) {
  const [start, setStart] = useState(`${month}-01`);
  const [end, setEnd] = useState(lastDay(month));
  const [meter, setMeter] = useState("");
  const [metric, setMetric] = useState("");
  const valid = !!start && !!end && start <= end;
  return (
    <section className="no-print panel p-4">
      <h3 className="text-sm font-semibold">匯出整理後的資料（CSV）</h3>
      <p className="mb-3 text-xs text-slate-500 dark:text-slate-400">每 15 分鐘一列，附狀態與異常標記。kWh 是每個區間的用電量，不是電錶讀數；未處理的異常會列出，但數值留空。</p>
      <div className="flex flex-wrap items-end gap-3">
        <div><label className="label" htmlFor="ex-start">開始日期</label><input id="ex-start" type="date" className="field" value={start} onChange={(e) => setStart(e.target.value)} /></div>
        <div><label className="label" htmlFor="ex-end">結束日期（含）</label><input id="ex-end" type="date" className="field" value={end} onChange={(e) => setEnd(e.target.value)} /></div>
        <div>
          <label className="label" htmlFor="ex-meter">電錶</label>
          <select id="ex-meter" className="field" value={meter} onChange={(e) => setMeter(e.target.value)}>
            <option value="">全部電錶</option>
            {meters.map((m) => <option key={m.meter_id} value={m.meter_id}>{m.name}</option>)}
          </select>
        </div>
        <div>
          <label className="label" htmlFor="ex-metric">指標</label>
          <select id="ex-metric" className="field" value={metric} onChange={(e) => setMetric(e.target.value)}>
            <option value="">kWh 與 kW</option><option value="kWh_import">只有 kWh</option><option value="kW_demand">只有 kW</option>
          </select>
        </div>
        {valid
          ? <a className="btn btn-primary" download href={api.exportUrl({ start, end, meter_id: meter, metric_type: metric })}>⬇ 下載 CSV</a>
          : <span className="pb-1.5 text-sm text-red-700 dark:text-red-300">結束日期不能早於開始日期</span>}
      </div>
    </section>
  );
}
