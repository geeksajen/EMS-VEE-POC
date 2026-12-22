import { useCallback, useEffect, useState } from "react";
import { api } from "../api";
import type { CalendarDay } from "../types";

const WEEKDAY = "日一二三四五六";
const weekday = (day: string) => new Date(`${day}T00:00:00Z`).getUTCDay();

/** Government files come in UTF-8 or, for older years, Big5. */
async function readText(file: File): Promise<string> {
  const bytes = await file.arrayBuffer();
  try {
    return new TextDecoder("utf-8", { fatal: true }).decode(bytes);
  } catch {
    return new TextDecoder("big5").decode(bytes);
  }
}

export default function CalendarPanel({ canEdit }: { canEdit: boolean }) {
  const [days, setDays] = useState<CalendarDay[] | null>(null);
  const [year, setYear] = useState("");
  const [day, setDay] = useState("");
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => setDays(await api.calendar()), []);
  useEffect(() => { load().catch((e) => setError(e.message)); }, [load]);

  const years = [...new Set(days?.map((d) => d.day.slice(0, 4)))].sort().reverse();
  const shownYear = years.includes(year) ? year : years[0];
  const shown = days?.filter((d) => d.day.startsWith(shownYear)) ?? [];
  const isWeekend = day !== "" && [0, 6].includes(weekday(day));

  const act = async (fn: () => Promise<string>) => {
    setBusy(true);
    setError(null);
    setMessage(null);
    try {
      const text = await fn();
      await load();
      setMessage(text);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="panel space-y-3 p-4">
      <div>
        <h2 className="text-sm font-semibold">假日行事曆</h2>
        <p className="text-xs text-slate-500 dark:text-slate-400">
          同類日推估會用放假日對放假日、上班日對上班日。週末預設放假，這裡只列例外。修改後不會自動改變已推估的值，需要時請重新套用同類日平均。
        </p>
      </div>
      {error && <p role="alert" className="text-sm text-red-700 dark:text-red-300">⚠ {error}</p>}
      {message && <p role="status" className="text-sm">✓ {message}</p>}

      {canEdit && (
        <div className="flex flex-wrap items-end gap-x-8 gap-y-3">
          <div>
            <label className="label" htmlFor="cal-file">匯入辦公日曆表 CSV（會取代檔案涵蓋的期間）</label>
            <input
              id="cal-file" type="file" accept=".csv,text/csv" className="text-sm" disabled={busy}
              onChange={(e) => {
                const input = e.target, file = input.files?.[0];
                if (!file) return;
                act(async () => {
                  try {
                    const r = await api.importCalendar(await readText(file));
                    setYear(r.last.slice(0, 4));
                    return `已匯入 ${r.first} 到 ${r.last}：平日放假 ${r.holidays} 天，週末上班 ${r.workdays} 天。`;
                  } finally {
                    input.value = "";
                  }
                });
              }}
            />
            <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
              可從<a className="underline" href="https://data.gov.tw/dataset/14718" target="_blank" rel="noreferrer">政府資料開放平臺</a>下載，請選一般版，不是 Google 行事曆專用版。
            </p>
          </div>
          <form
            className="flex flex-wrap items-end gap-3"
            onSubmit={(e) => {
              e.preventDefault();
              act(async () => {
                await api.saveDay({ day, day_off: !isWeekend, name });
                setYear(day.slice(0, 4));
                setDay("");
                setName("");
                return `已設定 ${day} 為${isWeekend ? "上班日" : "放假日"}。`;
              });
            }}
          >
            <div><label className="label" htmlFor="cal-day">單獨新增一天</label><input id="cal-day" type="date" required className="field" value={day} onChange={(e) => setDay(e.target.value)} /></div>
            <div><label className="label" htmlFor="cal-name">名稱（選填）</label><input id="cal-name" className="field" maxLength={64} placeholder="例：廠休" value={name} onChange={(e) => setName(e.target.value)} /></div>
            <button className="btn btn-primary" disabled={busy || !day}>{isWeekend ? "設為上班日" : "設為放假日"}</button>
          </form>
        </div>
      )}

      {days?.length === 0 && <p className="text-sm text-slate-500 dark:text-slate-400">還沒有設定，目前只以週末判斷放假日。</p>}
      {shown.length > 0 && (
        <>
          <div>
            <label className="label" htmlFor="cal-year">年份</label>
            <select id="cal-year" className="field !w-auto" value={shownYear} onChange={(e) => setYear(e.target.value)}>
              {years.map((y) => <option key={y}>{y}</option>)}
            </select>
          </div>
          <ul className="grid gap-x-6 text-sm sm:grid-cols-2 lg:grid-cols-3">
            {shown.map((d) => (
              <li key={d.day} className="flex items-center gap-3 border-t border-slate-200 py-1.5 dark:border-slate-800">
                <span className="tabular-nums">{d.day.slice(5).replace("-", "/")}（{WEEKDAY[weekday(d.day)]}）</span>
                <span className="chip">{d.day_off ? "放假" : "上班"}</span>
                <span className="min-w-0 flex-1 truncate" title={d.name}>{d.name}</span>
                {canEdit && (
                  <button className="text-xs text-slate-500 underline-offset-2 hover:underline dark:text-slate-400" disabled={busy} aria-label={`移除 ${d.day}`}
                    onClick={() => act(async () => { await api.deleteDay(d.day); return `已移除 ${d.day}。`; })}>
                    移除
                  </button>
                )}
              </li>
            ))}
          </ul>
        </>
      )}
    </section>
  );
}
