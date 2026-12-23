import { useEffect, useMemo, useState } from "react";
import { fmtTime } from "../theme";
import type { Role } from "../types";
import { hcApi } from "./api";
import BalanceChart from "./BalanceChart";
import {
  GRADE_COLORS,
  GRADE_ICON,
  GRADE_LABEL,
  METRIC_SHORT,
  anomalyLabel,
  downloadCsv,
  eventsCsv,
  seriesCsv,
} from "./format";
import ColumnMapper, { ColumnStatus } from "./ColumnMapper";
import Heatmap from "./Heatmap";
import ImportPanel from "./ImportPanel";
import { TABLE_FILES, readTable } from "./readTable";
import { openQuestions, useReadingsFile } from "./useReadingsFile";
import type { Grade, HcRun, HcRunListItem, Injection, SeriesRow } from "./types";

export const TZ_OPTIONS = [
  { v: 480, label: "UTC+8（台灣）" },
  { v: 540, label: "UTC+9" },
  { v: 420, label: "UTC+7" },
  { v: 0, label: "UTC" },
];
const DAY_OPTIONS = [14, 30, 60, 90];
const EVENT_PAGE = 60;

function GradeTag({ g, dark, size = "sm" }: { g: Grade; dark: boolean; size?: "sm" | "md" }) {
  return (
    <span className={`inline-flex items-center gap-1 font-medium ${size === "md" ? "text-sm" : "text-xs"}`}>
      <span style={{ color: GRADE_COLORS[dark ? "dark" : "light"][g] }} aria-hidden>{GRADE_ICON[g]}</span>
      {GRADE_LABEL[g]}
    </span>
  );
}

function Tile({ title, value, sub }: { title: string; value: React.ReactNode; sub?: React.ReactNode }) {
  return (
    <div className="panel flex min-w-0 flex-1 flex-col gap-1 px-4 py-3">
      <div className="text-xs font-medium text-slate-500 dark:text-slate-400">{title}</div>
      <div className="num text-3xl leading-tight tabular-nums text-slate-900 dark:text-white">{value}</div>
      {sub && <div className="truncate text-xs text-slate-500 dark:text-slate-400">{sub}</div>}
    </div>
  );
}

function Section({ title, right, children }: { title: string; right?: React.ReactNode; children: React.ReactNode }) {
  return (
    <section className="panel">
      <header className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 px-4 py-2.5 dark:border-slate-800">
        <h3 className="text-sm font-semibold">{title}</h3>
        {right}
      </header>
      <div className="p-4">{children}</div>
    </section>
  );
}

export default function HealthCheckPage({ dark, role, demo, onImported, onReview, onConflicts }: {
  dark: boolean;
  role: Role;
  /** the VEE workspace only holds demo data, which the first import replaces */
  demo: boolean;
  onImported: () => void;
  onReview: () => void;
  onConflicts: () => void;
}) {
  const [metersFile, setMetersFile] = useState<File | null>(null);
  const [tz, setTz] = useState(480);
  const [days, setDays] = useState(30);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [run, setRun] = useState<HcRun | null>(null);
  const [history, setHistory] = useState<HcRunListItem[]>([]);
  const [manifest, setManifest] = useState<Injection[] | null>(null);
  const source = useReadingsFile(() => setError(null));
  const [showFormat, setShowFormat] = useState(false);

  const canWrite = role !== "viewer";
  const refreshHistory = () => hcApi.runs().then(setHistory).catch(() => undefined);
  useEffect(() => {
    refreshHistory();
  }, []);

  const go = async (label: string, fn: () => Promise<HcRun>) => {
    setBusy(label);
    setError(null);
    try {
      const r = await fn();
      setRun(r);
      refreshHistory();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  };

  const analyzeUpload = () =>
    go("analyze", async () => {
      if (!source.file || !source.mapping) throw new Error("請先選擇讀值檔");
      const meters_csv = metersFile ? (await readTable(metersFile)).text : undefined;
      const result = await hcApi.create({
        source_name: source.name + (metersFile ? ` + ${metersFile.name}` : ""),
        readings_csv: source.text,
        meters_csv,
        tz_offset_minutes: tz,
        mapping: source.mapping,
      });
      source.setOpen(result.empty);
      return result;
    });

  const toggleManifest = async () => {
    if (manifest) return setManifest(null);
    try {
      setManifest((await hcApi.manifest(days)).injections);
    } catch (e) {
      setError((e as Error).message);
    }
  };

  const canAnalyze = !!source.mapping && openQuestions(source.mapping) === 0 && !busy;

  return (
    <div className="grid min-h-0 flex-1 grid-cols-[320px_minmax(0,1fr)] gap-4 overflow-hidden p-4">
      {/* ---------------- left: sources ---------------- */}
      <aside className="scroll-thin flex min-h-0 flex-col gap-4 overflow-y-auto pr-1">
        {canWrite && <>
        <div className="panel space-y-3 p-4">
          <h2 className="text-sm font-semibold">上傳資料</h2>
          <div>
            <label className="label" htmlFor="hc-readings">讀值檔（CSV 或 Excel） <span className="text-red-500">*</span></label>
            <input id="hc-readings" type="file" accept={TABLE_FILES} className="block w-full text-xs file:mr-2 file:rounded-md file:border-0 file:bg-slate-100 file:px-2.5 file:py-1.5 file:text-xs file:font-medium dark:file:bg-slate-800 dark:file:text-slate-200"
              onChange={(e) => source.choose(e.target.files?.[0] ?? null)} />
            <ColumnStatus source={source} />
            {source.error && <p role="alert" className="mt-1 text-xs text-red-700 dark:text-red-300">⚠ {source.error}</p>}
          </div>
          <div>
            <label className="label" htmlFor="hc-meters">電錶主檔（CSV 或 Excel，選填）</label>
            <input id="hc-meters" type="file" accept={TABLE_FILES} className="block w-full text-xs file:mr-2 file:rounded-md file:border-0 file:bg-slate-100 file:px-2.5 file:py-1.5 file:text-xs file:font-medium dark:file:bg-slate-800 dark:file:text-slate-200"
              onChange={(e) => setMetersFile(e.target.files?.[0] ?? null)} />
            <p className="mt-1 text-[11px] text-slate-500">提供額定功率與上下層關係，才會檢查超額定與總分錶平衡。</p>
          </div>
          <div>
            <label className="label" htmlFor="hc-tz">無時區的時間視為</label>
            <select id="hc-tz" className="field" value={tz} onChange={(e) => setTz(Number(e.target.value))}>
              {TZ_OPTIONS.map((o) => <option key={o.v} value={o.v}>{o.label}</option>)}
            </select>
          </div>
          <button className="btn btn-primary w-full justify-center" disabled={!canAnalyze} onClick={analyzeUpload}>
            {busy === "analyze" ? "分析中…" : "開始體檢"}
          </button>
          <button className="text-xs text-blue-600 hover:underline dark:text-blue-400" onClick={() => setShowFormat((s) => !s)}>
            {showFormat ? "收合格式說明" : "檔案格式說明"}
          </button>
          {showFormat && (
            <div className="space-y-2 rounded-lg bg-slate-50 p-3 text-[11px] leading-relaxed text-slate-600 dark:bg-slate-800/60 dark:text-slate-300">
              <p><b>讀值檔</b>：一列一筆讀值。</p>
              <pre className="overflow-x-auto font-mono">timestamp,meter_id,metric_type,value{"\n"}2026-11-20 00:15:00,MAIN-A,kWh_import,3482931.5{"\n"}2026-11-20 00:15:00,MAIN-A,kW_demand,84.2</pre>
              <p>metric_type：<code>kWh_import</code>（累積電度）或 <code>kW_demand</code>；也接受 kWh、kW。時間可含時區（如 +08:00、Z）。</p>
              <p>欄位和這裡不同也可以：選好檔案後，可以指定每一欄是什麼。</p>
              <p><b>電錶主檔</b>：</p>
              <pre className="overflow-x-auto font-mono">meter_id,name,max_rated_kw,parent_meter_id,is_main_meter,register_max</pre>
            </div>
          )}
        </div>

        <div className="panel space-y-3 p-4">
          <h2 className="text-sm font-semibold">沒有資料？用模擬資料試試</h2>
          <p className="text-xs text-slate-500 dark:text-slate-400">產生 10 顆電錶的 15 分鐘讀值，其中 8 顆各埋了一種真實會遇到的問題。</p>
          <div className="flex items-center gap-2">
            <label className="label !mb-0 shrink-0" htmlFor="hc-days">天數</label>
            <select id="hc-days" className="field" value={days} onChange={(e) => { setDays(Number(e.target.value)); setManifest(null); }}>
              {DAY_OPTIONS.map((d) => <option key={d} value={d}>{d} 天</option>)}
            </select>
          </div>
          <button className="btn btn-primary w-full justify-center" disabled={!!busy} onClick={() => go("sample", () => hcApi.sample(days))}>
            {busy === "sample" ? "產生並分析中…" : "一鍵產生並體檢"}
          </button>
          <div className="grid grid-cols-2 gap-2">
            <a className="btn btn-ghost justify-center !text-xs" href={hcApi.sampleUrl("readings", days)} download>⬇ 讀值 CSV</a>
            <a className="btn btn-ghost justify-center !text-xs" href={hcApi.sampleUrl("meters", days)} download>⬇ 電錶主檔 CSV</a>
          </div>
          <p className="text-[11px] text-slate-500">下載後可從上方「上傳資料」走一次完整流程。</p>
          <button className="text-xs text-blue-600 hover:underline dark:text-blue-400" onClick={toggleManifest}>
            {manifest ? "收合答案卷" : "看答案卷：埋了哪些問題？"}
          </button>
          {manifest && <InjectionList items={manifest} />}
        </div>
        </>}

        <div className="panel p-4">
          <h2 className="mb-2 text-sm font-semibold">歷史紀錄</h2>
          {history.length === 0 && <p className="text-xs text-slate-400">尚無體檢紀錄</p>}
          <ul className="space-y-1">
            {history.map((h) => (
              <li key={h.run_id} className={`group flex items-start gap-2 rounded-lg px-2 py-1.5 text-xs ${run?.run_id === h.run_id ? "bg-indigo-50 dark:bg-indigo-950/40" : "hover:bg-slate-50 dark:hover:bg-slate-800/60"}`}>
                <button className="min-w-0 flex-1 text-left" onClick={() => go("load", () => hcApi.run(h.run_id))}>
                  <div className="truncate font-medium" title={h.source_name}>{h.source_name}</div>
                  <div className="text-slate-500">
                    {new Date(h.created_at).toLocaleString()}
                    {h.summary?.meter_grades && (
                      <span className="ml-1.5">
                        {(["BAD", "WARN", "GOOD"] as Grade[]).map((g) => (
                          <span key={g} className="mr-1.5"><span style={{ color: GRADE_COLORS[dark ? "dark" : "light"][g] }}>{GRADE_ICON[g]}</span>{h.summary.meter_grades![g]}</span>
                        ))}
                      </span>
                    )}
                  </div>
                </button>
                {role === "admin" && <button className="invisible text-slate-400 hover:text-red-600 group-hover:visible" title="刪除"
                  onClick={async () => { await hcApi.remove(h.run_id); if (run?.run_id === h.run_id) setRun(null); refreshHistory(); }}>✕</button>}
              </li>
            ))}
          </ul>
        </div>
      </aside>

      {/* ---------------- right: report ---------------- */}
      <main className="scroll-thin min-h-0 overflow-y-auto pr-1">
        {error && (
          <div className="mb-4 rounded-lg border border-red-200 bg-red-50 px-4 py-2.5 text-sm text-red-700 dark:border-red-900 dark:bg-red-950/50 dark:text-red-300">⚠ {error}</div>
        )}
        {source.open && source.found && source.mapping && (
          <div className="panel mb-4 space-y-3 p-4">
            <ColumnMapper found={source.found} mapping={source.mapping} onChange={source.setMapping} />
            <button className="btn btn-primary" disabled={!canAnalyze} onClick={analyzeUpload}>{busy === "analyze" ? "分析中…" : "開始體檢"}</button>
          </div>
        )}
        {!run && !busy && !source.open && <EmptyState canWrite={canWrite} />}
        {busy && !run && <div className="py-24 text-center text-sm text-slate-400">分析中…</div>}
        {run && (
          <>
            {!run.empty && canWrite && (
              <ImportPanel key={run.run_id} run={run} demo={demo} onReview={onReview} onConflicts={onConflicts}
                onImported={(at) => { setRun({ ...run, imported_at: at }); onImported(); }} />
            )}
            <Report run={run} dark={dark} />
          </>
        )}
      </main>
    </div>
  );
}

function EmptyState({ canWrite }: { canWrite: boolean }) {
  return (
    <div className="panel flex flex-col items-center gap-3 px-8 py-20 text-center">
      <div className="text-4xl">🩺</div>
      <h2 className="text-lg font-semibold">電錶資料體檢</h2>
      <p className="max-w-lg text-sm text-slate-500 dark:text-slate-400">
        上傳從 EMS 匯出的 15 分鐘讀值（CSV 或 Excel），系統會用 VEE 驗證規則逐筆檢查，產出每顆電錶的健康評等、每日異常熱力圖、總分錶平衡、異常事件清單與可能原因。體檢只做分析；看完結果後，可以再決定要不要匯入 VEE 覆核。
      </p>
      <p className="text-sm text-slate-500 dark:text-slate-400">{canWrite ? "手邊沒有資料？按左側「一鍵產生並體檢」。" : "你的帳號只能檢視。請從左側的歷史紀錄選一筆體檢。"}</p>
    </div>
  );
}

function InjectionList({ items }: { items: Injection[] }) {
  return (
    <ol className="space-y-1.5 text-[11px]">
      {items.map((i, k) => (
        <li key={k} className="rounded-md bg-slate-50 px-2 py-1.5 dark:bg-slate-800/60">
          <div className="font-medium"><span className="font-mono">{i.meter_id}</span> · {i.kind} <span className="text-slate-500">（{i.metric}）</span></div>
          <div className="text-slate-500">{i.when} — {i.detail}</div>
        </li>
      ))}
    </ol>
  );
}

function Report({ run, dark }: { run: HcRun; dark: boolean }) {
  const [meterFilter, setMeterFilter] = useState("");
  const [anomalyFilter, setAnomalyFilter] = useState("");
  const [shown, setShown] = useState(EVENT_PAGE);
  const [showAnswer, setShowAnswer] = useState(false);
  useEffect(() => {
    setMeterFilter("");
    setAnomalyFilter("");
    setShown(EVENT_PAGE);
  }, [run.run_id]);

  const grouped = useMemo(() => {
    const order: Record<Grade, number> = { BAD: 0, WARN: 1, GOOD: 2 };
    const byMeter = new Map<string, SeriesRow[]>();
    (run.series ?? []).forEach((s) => byMeter.set(s.meter_id, [...(byMeter.get(s.meter_id) ?? []), s]));
    return (run.meters ?? [])
      .map((m) => ({ meter: m, rows: byMeter.get(m.meter_id) ?? [] }))
      .sort((a, b) => order[a.meter.grade] - order[b.meter.grade] || a.meter.meter_id.localeCompare(b.meter.meter_id));
  }, [run]);

  const events = useMemo(
    () => (run.events ?? []).filter((e) => (!meterFilter || e.meter_id === meterFilter) && (!anomalyFilter || e.anomalies.includes(anomalyFilter))),
    [run.events, meterFilter, anomalyFilter],
  );
  const anomalyTypes = useMemo(() => [...new Set((run.events ?? []).flatMap((e) => e.anomalies))].sort(), [run.events]);

  if (run.empty) {
    return (
      <div className="space-y-4">
        <div className="panel p-6">
          <h2 className="text-base font-semibold">無法分析：沒有可用的讀值</h2>
          <p className="mt-1 text-sm text-slate-500">請看下面的原因，並確認每一欄的用途。</p>
        </div>
        <ImportIssues run={run} />
      </div>
    );
  }

  const s = run.summary!;
  const C = GRADE_COLORS[dark ? "dark" : "light"];
  const injections = run.params.sample?.injections;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 className="text-base font-semibold">{run.source_name}</h2>
          <p className="text-xs text-slate-500 dark:text-slate-400">
            資料期間 {fmtTime(run.period!.start)} – {fmtTime(run.period!.end)}（{run.period!.days.length} 天）· {run.rows_total.toLocaleString()} 筆 · 分析於 {new Date(run.created_at).toLocaleString()}
          </p>
        </div>
        <div className="flex gap-2">
          <button className="btn btn-ghost !text-xs" onClick={() => downloadCsv("health_meter_scores.csv", seriesCsv(run.series ?? []))}>⬇ 電錶評分 CSV</button>
          <button className="btn btn-ghost !text-xs" onClick={() => downloadCsv("health_events.csv", eventsCsv(run.events ?? []))}>⬇ 異常事件 CSV</button>
        </div>
      </div>

      {injections && (
        <div className="panel px-4 py-3">
          <button className="text-sm font-medium text-blue-600 hover:underline dark:text-blue-400" onClick={() => setShowAnswer((v) => !v)}>
            {showAnswer ? "▾" : "▸"} 答案卷：這份模擬資料埋了 {injections.length} 類問題，對照看看體檢有沒有全部抓到
          </button>
          {showAnswer && <div className="mt-3"><InjectionList items={injections} /></div>}
        </div>
      )}

      <div className="flex flex-wrap gap-3">
        <Tile
          title="電錶健康評等"
          value={
            <span className="flex gap-3 text-xl">
              {(["BAD", "WARN", "GOOD"] as Grade[]).map((g) => (
                <span key={g} className="flex items-baseline gap-1 whitespace-nowrap">
                  <span style={{ color: C[g] }} className="text-base" aria-hidden>{GRADE_ICON[g]}</span>
                  {s.meter_grades[g]}
                  <span className="text-xs font-normal text-slate-500">{GRADE_LABEL[g]}</span>
                </span>
              ))}
            </span>
          }
          sub={`${s.meters} 顆電錶、${s.series} 條序列`}
        />
        <Tile title="原始到達率" value={`${s.received_pct}%`} sub={`應有 ${s.expected_points.toLocaleString()} 個區間`} />
        <Tile title="可用率" value={`${s.usable_pct}%`} sub={`${s.flagged_points.toLocaleString()} 個區間有異常`} />
        <Tile title="異常事件" value={s.events} sub={`跳變 ${s.step_changes} 次 · 總分錶失衡 ${s.balance_flagged_days} 天`} />
        <Tile title="匯入被拒收" value={`${s.rejected_rows} 筆`} sub={`${run.rows_used.toLocaleString()} / ${run.rows_total.toLocaleString()} 筆可用`} />
      </div>
      {!s.has_meter_master && (
        <p className="rounded-lg bg-amber-50 px-3 py-2 text-xs text-amber-800 dark:bg-amber-950/40 dark:text-amber-300">
          ◆ 未提供電錶主檔：已略過「超過額定」與「總分錶平衡」檢查。
        </p>
      )}

      <Section title="電錶評分">
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="text-left text-xs text-slate-500 dark:text-slate-400">
              <tr>
                <th className="py-1.5 pr-3 font-medium">評等</th>
                <th className="py-1.5 pr-3 font-medium">電錶</th>
                <th className="py-1.5 pr-3 font-medium">指標</th>
                <th className="py-1.5 pr-3 text-right font-medium">到達率</th>
                <th className="py-1.5 pr-3 text-right font-medium">可用率</th>
                <th className="py-1.5 pr-3 font-medium">最長斷線</th>
                <th className="py-1.5 font-medium">發現的問題</th>
              </tr>
            </thead>
            <tbody>
              {grouped.map(({ meter, rows }) =>
                rows.map((r, k) => (
                  <tr key={`${r.meter_id}-${r.metric_type}`} className={k === 0 ? "border-t border-slate-200 dark:border-slate-800" : ""}>
                    <td className="py-1.5 pr-3 align-top">{k === 0 && <GradeTag g={meter.grade} dark={dark} />}</td>
                    <td className="py-1.5 pr-3 align-top">
                      {k === 0 && (
                        <>
                          <div className="font-mono text-xs font-medium">{meter.meter_id}</div>
                          <div className="text-xs text-slate-500">{meter.name}{meter.max_rated_kw ? ` · ${meter.max_rated_kw} kW` : ""}</div>
                        </>
                      )}
                    </td>
                    <td className="py-1.5 pr-3 align-top text-xs"><GradeTag g={r.grade} dark={dark} /> <span className="ml-1 text-slate-500">{METRIC_SHORT[r.metric_type]}</span></td>
                    <td className="py-1.5 pr-3 text-right align-top tabular-nums">{r.received_pct.toFixed(2)}%</td>
                    <td className="py-1.5 pr-3 text-right align-top tabular-nums">{r.usable_pct.toFixed(2)}%</td>
                    <td className="py-1.5 pr-3 align-top text-xs tabular-nums">{r.longest_gap_intervals ? r.longest_gap : "—"}</td>
                    <td className="py-1.5 align-top text-xs">
                      {r.grade_reasons.length === 0 ? <span className="text-slate-400">—</span> : (
                        <ul className="space-y-0.5">{r.grade_reasons.map((x) => <li key={x}>{x}</li>)}</ul>
                      )}
                    </td>
                  </tr>
                )),
              )}
            </tbody>
          </table>
        </div>
      </Section>

      <Section title="每日異常熱力圖" right={<span className="text-xs text-slate-500">每格 = 一顆電錶的一個指標在一天中，異常區間所佔比例</span>}>
        <Heatmap run={run} dark={dark} />
      </Section>

      <div className="grid gap-4 xl:grid-cols-2">
        <Section title="總錶與分錶平衡">
          {(run.balance ?? []).length === 0 ? (
            <p className="text-sm text-slate-500">需要電錶主檔中的上下層關係（parent_meter_id）才能檢查。</p>
          ) : (
            (run.balance ?? []).map((b) => (
              <div key={b.parent_meter_id}>
                <p className="mb-2 text-xs text-slate-500 dark:text-slate-400">
                  {b.parent_name}（{b.parent_meter_id}）−「{b.children.join("、")}」的每日差額佔總錶比例；只比對所有電錶同時有效的時段。
                  {b.flagged_days > 0 && <span className="ml-1 font-medium text-slate-700 dark:text-slate-200">{b.flagged_days} 天偏離基準超過 ±{b.band_pp} 個百分點。</span>}
                </p>
                <BalanceChart b={b} dark={dark} />
              </div>
            ))
          )}
        </Section>
        <div className="space-y-4">
          <Section title="用電量跳變（疑似倍率或單位變更）">
            {(run.step_changes ?? []).length === 0 ? (
              <p className="text-sm text-slate-500">未發現。</p>
            ) : (
              <ul className="space-y-1.5 text-sm">
                {run.step_changes!.map((x) => (
                  <li key={`${x.meter_id}-${x.metric_type}`}>
                    <span className="font-mono text-xs font-medium">{x.meter_id}</span> {x.meter_name} · {METRIC_SHORT[x.metric_type]}：
                    自 <b>{x.date}</b> 起約為先前的 <b>{x.ratio} 倍</b>
                  </li>
                ))}
              </ul>
            )}
          </Section>
          <ImportIssues run={run} />
        </div>
      </div>

      <Section
        title={`異常事件（${events.length}）`}
        right={
          <div className="flex gap-2">
            <select className="field !w-auto !py-1 text-xs" value={meterFilter} onChange={(e) => { setMeterFilter(e.target.value); setShown(EVENT_PAGE); }}>
              <option value="">全部電錶</option>
              {(run.meters ?? []).map((m) => <option key={m.meter_id} value={m.meter_id}>{m.meter_id}</option>)}
            </select>
            <select className="field !w-auto !py-1 text-xs" value={anomalyFilter} onChange={(e) => { setAnomalyFilter(e.target.value); setShown(EVENT_PAGE); }}>
              <option value="">全部類型</option>
              {anomalyTypes.map((a) => <option key={a} value={a}>{anomalyLabel(a)}</option>)}
            </select>
          </div>
        }
      >
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="text-left text-xs text-slate-500 dark:text-slate-400">
              <tr>
                <th className="py-1.5 pr-3 font-medium">開始</th>
                <th className="py-1.5 pr-3 font-medium">電錶</th>
                <th className="py-1.5 pr-3 font-medium">時長</th>
                <th className="py-1.5 pr-3 font-medium">異常類型</th>
                <th className="py-1.5 font-medium">可能原因</th>
              </tr>
            </thead>
            <tbody>
              {events.slice(0, shown).map((e, k) => (
                <tr key={k} className="border-t border-slate-100 align-top dark:border-slate-800">
                  <td className="py-1.5 pr-3 text-xs tabular-nums">{fmtTime(e.start)}</td>
                  <td className="py-1.5 pr-3 text-xs"><span className="font-mono font-medium">{e.meter_id}</span> <span className="text-slate-500">{METRIC_SHORT[e.metric_type]}</span></td>
                  <td className="py-1.5 pr-3 text-xs tabular-nums">{e.duration}</td>
                  <td className="py-1.5 pr-3"><div className="flex flex-wrap gap-1">{e.anomalies.map((a) => <span key={a} className="chip">{anomalyLabel(a)}</span>)}</div></td>
                  <td className="py-1.5 text-xs text-slate-600 dark:text-slate-300">{e.hint ?? <span className="text-slate-400">—</span>}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {events.length > shown && (
            <button className="mt-2 text-xs text-blue-600 hover:underline dark:text-blue-400" onClick={() => setShown((n) => n + EVENT_PAGE * 3)}>
              再顯示更多（尚有 {events.length - shown} 筆）
            </button>
          )}
          {run.events_truncated && <p className="mt-2 text-xs text-slate-500">事件過多，僅保留前 2,000 筆。</p>}
        </div>
      </Section>
    </div>
  );
}

export function ImportIssues({ run }: { run: HcRun }) {
  const [open, setOpen] = useState(false);
  const counts = run.import_issues.counts;
  return (
    <Section title="匯入品質">
      {counts.length === 0 ? (
        <p className="text-sm text-slate-500">所有資料列都可用，沒有格式、重複或時間問題。</p>
      ) : (
        <>
          <table className="w-full text-sm">
            <tbody>
              {counts.map((c) => (
                <tr key={c.code} className="border-t border-slate-100 first:border-0 dark:border-slate-800">
                  <td className="py-1 pr-2 text-xs">
                    <span className={c.severity === "rejected" ? "text-red-600 dark:text-red-400" : "text-slate-400"} aria-hidden>{c.severity === "rejected" ? "✕" : "!"}</span>{" "}
                    {c.label}
                  </td>
                  <td className="py-1 pr-2 text-xs text-slate-500">{c.severity === "rejected" ? "拒收" : "已處理"}</td>
                  <td className="py-1 text-right text-xs tabular-nums">{c.count.toLocaleString()} 筆</td>
                </tr>
              ))}
            </tbody>
          </table>
          <button className="mt-2 text-xs text-blue-600 hover:underline dark:text-blue-400" onClick={() => setOpen((v) => !v)}>
            {open ? "收合範例" : `查看問題資料列範例（${run.import_issues.samples.length}）`}
          </button>
          {open && (
            <div className="scroll-thin mt-2 max-h-56 overflow-y-auto rounded-lg bg-slate-50 p-2 font-mono text-[11px] dark:bg-slate-800/60">
              {run.import_issues.samples.map((x, k) => (
                <div key={k} className="truncate"><span className="text-slate-400">#{x.row ?? "—"} {x.code}</span> {x.raw}</div>
              ))}
            </div>
          )}
        </>
      )}
    </Section>
  );
}
