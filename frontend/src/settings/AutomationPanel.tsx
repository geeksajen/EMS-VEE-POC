import { useCallback, useEffect, useState } from "react";
import { api } from "../api";
import type { Automation } from "../types";

const REFRESH_MS = 15_000;
const OUTAGE_OPTIONS = [2, 6, 12, 24, 36, 48, 72, 168];
const MAIL_OPTIONS = [
  { v: 0, label: "有狀況就寄" },
  { v: 1, label: "最多每小時一封" },
  { v: 4, label: "最多每 4 小時一封" },
  { v: 24, label: "最多每天一封" },
];
const KIND_LABEL: Record<Automation["alerts"][number]["kind"], string> = {
  IMPORT_FAILED: "匯入失敗", ANOMALY: "資料異常", OUTAGE: "沒有新資料", RECOVERED: "已恢復",
};
const hoursLabel = (h: number) => (h >= 48 && h % 24 === 0 ? `${h / 24} 天` : `${h} 小時`);
const when = (t: string) => new Date(t).toLocaleString();

interface Form { enabled: boolean; outage_hours: number; mail_every_hours: number; recipients: string }
const toForm = (a: Automation): Form => ({
  enabled: a.enabled, outage_hours: a.outage_hours, mail_every_hours: a.mail_every_hours, recipients: a.recipients.join("\n"),
});

export default function AutomationPanel({ canEdit }: { canEdit: boolean }) {
  const [data, setData] = useState<Automation | null>(null);
  const [form, setForm] = useState<Form | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);

  // the form is only filled once: a refresh must not undo what is being typed
  const load = useCallback(() => api.automation().then((a) => { setData(a); setForm((f) => f ?? toForm(a)); }), []);
  useEffect(() => {
    load().catch((e) => setError(e.message));
    const id = setInterval(() => load().catch(() => undefined), REFRESH_MS);
    return () => clearInterval(id);
  }, [load]);

  const act = async (fn: () => Promise<string>) => {
    setBusy(true);
    setError(null);
    setNote(null);
    try {
      setNote(await fn());
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  if (!data || !form) return error ? <section className="panel p-4"><p role="alert" className="text-sm text-red-700 dark:text-red-300">⚠ {error}</p></section> : null;

  const set = (patch: Partial<Form>) => { setForm({ ...form, ...patch }); setNote(null); };
  const dirty = JSON.stringify(form) !== JSON.stringify(toForm(data));
  const save = () => act(async () => {
    const a = await api.saveAutomation({
      ...form, recipients: form.recipients.split(/[\s,;，；、]+/).filter(Boolean), site_url: window.location.origin,
    });
    setData(a);
    setForm(toForm(a));
    return a.enabled ? "已儲存，自動匯入開啟中。" : "已儲存，自動匯入已關閉。";
  });
  const test = () => act(async () => {
    const r = await api.testMail();
    return r.warning ?? `已寄出測試信給 ${r.sent.join("、")}，請確認收得到。`;
  });

  return (
    <section className="panel space-y-3 p-4">
      <div>
        <h2 className="text-sm font-semibold">自動匯入與通知</h2>
        <p className="text-xs text-slate-500 dark:text-slate-400">
          新檔案放進指定資料夾後會自動匯入。匯入失敗、出現新異常，或太久沒有新資料時寄信通知。
        </p>
      </div>

      <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); save(); }}>
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" disabled={!canEdit} checked={form.enabled} onChange={(e) => set({ enabled: e.target.checked })} />
          開啟自動匯入
        </label>
        <div className="space-y-1 rounded-lg bg-slate-50 p-3 text-xs dark:bg-slate-800/60">
          <p>資料夾（在執行後端的主機上）：<code className="break-all font-mono">{data.folder}</code></p>
          <p className="text-slate-500 dark:text-slate-400">
            CSV 或 Excel 放進去約 1 分鐘內處理，完成後移到 <code>done</code>，不能匯入的移到 <code>failed</code>。欄位要和手動匯入過的檔案相同；新的格式請先在「資料體檢」匯入一次。
          </p>
          {data.folder_problem && <p role="alert" className="text-red-700 dark:text-red-300">⚠ {data.folder_problem}</p>}
          {data.waiting.length > 0 && <p>等待處理：{data.waiting.join("、")}</p>}
          {data.ignored.length > 0 && <p className="text-amber-800 dark:text-amber-300">◆ 不是 CSV 或 Excel，不會處理：{data.ignored.join("、")}</p>}
        </div>

        <div className="grid gap-3 lg:grid-cols-3">
          <div>
            <label className="label" htmlFor="auto-outage">超過多久沒有新資料就通知</label>
            <select id="auto-outage" className="field" disabled={!canEdit} value={form.outage_hours} onChange={(e) => set({ outage_hours: Number(e.target.value) })}>
              {[...new Set([...OUTAGE_OPTIONS, form.outage_hours])].sort((a, b) => a - b).map((h) => <option key={h} value={h}>{hoursLabel(h)}</option>)}
            </select>
            <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">以每顆電錶最後一筆讀值計算。檔案每天送一次時，建議 36 小時以上。</p>
          </div>
          <div>
            <label className="label" htmlFor="auto-every">寄信頻率</label>
            <select id="auto-every" className="field" disabled={!canEdit} value={form.mail_every_hours} onChange={(e) => set({ mail_every_hours: Number(e.target.value) })}>
              {MAIL_OPTIONS.map((o) => <option key={o.v} value={o.v}>{o.label}</option>)}
            </select>
            <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">期間內的狀況會合併成一封。</p>
          </div>
          <div>
            <label className="label" htmlFor="auto-to">收件人（一行一個）</label>
            {canEdit
              ? <textarea id="auto-to" className="field" rows={3} placeholder="name@example.com" value={form.recipients} onChange={(e) => set({ recipients: e.target.value })} />
              : <p id="auto-to" className="text-sm">{data.recipient_count} 位</p>}
          </div>
        </div>

        {!data.mail_configured ? (
          <p className="text-xs text-amber-800 dark:text-amber-300">
            ◆ 還沒有設定寄信主機，目前只會記錄在下方，不會寄信。請在後端設定環境變數 <code>EMS_SMTP_HOST</code> 等項目後重新啟動，見 README。
          </p>
        ) : canEdit && <p className="text-xs text-slate-500 dark:text-slate-400">寄件人：{data.mail_from}{data.mailed_at && `，上次通知 ${when(data.mailed_at)}`}</p>}
        {data.mail_error && <p role="alert" className="text-xs text-red-700 dark:text-red-300">⚠ 上次寄信有問題：{data.mail_error}</p>}

        {canEdit && (
          <div className="flex flex-wrap items-center gap-2">
            <button className="btn btn-primary" disabled={busy || !dirty}>{busy ? "處理中…" : "儲存"}</button>
            <button type="button" className="btn btn-ghost" disabled={busy || dirty || !data.mail_configured || !data.recipient_count} onClick={test}>寄測試信</button>
          </div>
        )}
        {error && <p role="alert" className="text-sm text-red-700 dark:text-red-300">⚠ {error}</p>}
        {note && <p role="status" className="text-sm">✓ {note}</p>}
      </form>

      <div className="grid gap-x-6 gap-y-3 lg:grid-cols-2">
        <History title="最近處理的檔案" empty="還沒有自動匯入過檔案。"
          rows={data.files.map((f) => ({ key: f.file_id, at: f.created_at, bad: !f.ok, head: f.name, text: f.message }))} />
        <History title="最近的通知" empty="目前沒有需要通知的狀況。"
          rows={data.alerts.map((a) => ({
            key: a.alert_id, at: a.created_at, bad: a.kind !== "RECOVERED" && !a.ended_at,
            head: `${KIND_LABEL[a.kind]}${a.ended_at ? "（已恢復）" : ""}${a.mailed_at ? "・已寄信" : ""}`, text: a.message,
          }))} />
      </div>
    </section>
  );
}

function History({ title, empty, rows }: { title: string; empty: string; rows: { key: number; at: string; bad: boolean; head: string; text: string }[] }) {
  return (
    <div className="min-w-0">
      <h3 className="mb-1 text-xs font-semibold">{title}</h3>
      {rows.length === 0 && <p className="text-xs text-slate-500 dark:text-slate-400">{empty}</p>}
      <ul className="scroll-thin max-h-64 overflow-y-auto">
        {rows.map((r) => (
          <li key={r.key} className="border-t border-slate-200 py-1.5 text-xs dark:border-slate-800">
            <div className="flex flex-wrap justify-between gap-x-3">
              <span className="min-w-0 break-all font-medium">{r.bad ? <span className="text-amber-700 dark:text-amber-300" aria-hidden>◆ </span> : <span aria-hidden>✓ </span>}{r.head}</span>
              <span className="text-slate-500 dark:text-slate-400">{when(r.at)}</span>
            </div>
            <p className="whitespace-pre-line break-words text-slate-600 dark:text-slate-300">{r.text}</p>
          </li>
        ))}
      </ul>
    </div>
  );
}
