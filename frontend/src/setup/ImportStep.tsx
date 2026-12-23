import { useState } from "react";
import { hcApi } from "../health/api";
import { ImportIssues, TZ_OPTIONS } from "../health/HealthCheckPage";
import ColumnMapper, { ColumnStatus } from "../health/ColumnMapper";
import ImportPanel from "../health/ImportPanel";
import type { HcRun } from "../health/types";
import { TABLE_FILES, readTable } from "../health/readTable";
import { openQuestions, useReadingsFile } from "../health/useReadingsFile";

/** Upload, look at what was understood, then import. */
export default function ImportStep({ demo, onImported, onConflicts }: { demo: boolean; onImported: () => void; onConflicts: () => void }) {
  const [meters, setMeters] = useState<File | null>(null);
  const [tz, setTz] = useState(480);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [run, setRun] = useState<HcRun | null>(null);
  const source = useReadingsFile(() => { setRun(null); setError(null); });

  const check = async () => {
    if (!source.file || !source.mapping) return;
    setBusy(true);
    setError(null);
    setRun(null);
    try {
      const meters_csv = meters ? (await readTable(meters)).text : undefined;
      setRun(await hcApi.create({
        source_name: source.name + (meters ? ` + ${meters.name}` : ""), readings_csv: source.text, meters_csv, tz_offset_minutes: tz, mapping: source.mapping,
      }));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  // 00:00 closes the day before, as everywhere else in the application
  const siteDay = (t: number) => new Date(t + 8 * 3_600_000).toISOString().slice(0, 10);
  const period = run?.period && { first: siteDay(Date.parse(run.period.start)), last: siteDay(Date.parse(run.period.end) - 1) };
  const checkButton = (
    <button className="btn btn-primary" disabled={!source.mapping || openQuestions(source.mapping) > 0 || busy} onClick={check}>{busy ? "檢查中…" : "檢查檔案"}</button>
  );
  return (
    <div className="space-y-4">
      <div className="panel space-y-3 p-4 text-sm">
        <p>選一個 15 分鐘讀值的 CSV 或 Excel 檔。欄位不必和下面的範例一樣，選好檔案後可以指定每一欄是什麼。</p>
        <pre className="overflow-x-auto rounded-lg bg-slate-50 p-3 font-mono text-xs dark:bg-slate-800/60">timestamp,meter_id,metric_type,value{"\n"}2026-11-20 00:15:00,MAIN-A,kWh,3482931.5{"\n"}2026-11-20 00:15:00,MAIN-A,kW,84.2</pre>
        <p className="text-xs text-slate-500 dark:text-slate-400">
          每顆電錶一欄、日期和時刻分開、只有 kWh 或只有 kW 也可以。可以參考
          <a className="mx-1 underline" href={hcApi.sampleUrl("readings", 14)} download>讀值範例</a>和
          <a className="mx-1 underline" href={hcApi.sampleUrl("meters", 14)} download>電錶主檔範例</a>。
        </p>
        <div className="flex flex-wrap items-end gap-x-6 gap-y-3">
          <div>
            <label className="label" htmlFor="setup-readings">讀值檔（必填）</label>
            <input id="setup-readings" type="file" accept={TABLE_FILES} onChange={(e) => source.choose(e.target.files?.[0] ?? null)} />
          </div>
          <div>
            <label className="label" htmlFor="setup-meters">電錶主檔（選填，也可以在下一步填寫）</label>
            <input id="setup-meters" type="file" accept={TABLE_FILES} onChange={(e) => { setMeters(e.target.files?.[0] ?? null); setRun(null); }} />
          </div>
          <div>
            <label className="label" htmlFor="setup-tz">沒有標示時區的時間</label>
            <select id="setup-tz" className="field !w-auto" value={tz} onChange={(e) => { setTz(Number(e.target.value)); setRun(null); }}>
              {TZ_OPTIONS.map((o) => <option key={o.v} value={o.v}>{o.label}</option>)}
            </select>
          </div>
          {!source.open && checkButton}
        </div>
        <ColumnStatus source={source} />
        {source.error && <p role="alert" className="text-red-700 dark:text-red-300">⚠ {source.error}</p>}
        {!source.open && error && <p role="alert" className="text-red-700 dark:text-red-300">⚠ {error}</p>}
      </div>

      {source.open && source.found && source.mapping && (
        <div className="panel space-y-3 p-4">
          <ColumnMapper found={source.found} mapping={source.mapping} onChange={source.setMapping} />
          {checkButton}
          {error && <p role="alert" className="text-sm text-red-700 dark:text-red-300">⚠ {error}</p>}
        </div>
      )}

      {run?.empty && (
        <p role="alert" className="rounded-lg bg-amber-50 px-3 py-2 text-sm text-amber-800 dark:bg-amber-950/40 dark:text-amber-300">
          ◆ 讀不到可用的讀值。請看下面的原因，並確認每一欄的用途。
        </p>
      )}
      {run && !run.empty && period && (
        <>
          <p role="status" className="text-sm">
            讀到 <b>{run.summary!.meters} 顆電錶</b>，{period.first} 到 {period.last}。應有的資料收到 {run.summary!.received_pct}%{run.summary!.rejected_rows > 0 && `，有 ${run.summary!.rejected_rows.toLocaleString()} 筆無法使用`}。請確認電錶數與日期正確，再匯入。
          </p>
          <ImportPanel key={run.run_id} run={run} demo={demo} onConflicts={onConflicts}
            onImported={(at) => { setRun({ ...run, imported_at: at }); onImported(); }} />
        </>
      )}
      {run && run.import_issues.counts.length > 0 && <ImportIssues run={run} />}
    </div>
  );
}
