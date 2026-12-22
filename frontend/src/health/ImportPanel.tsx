import { useState } from "react";
import { hcApi } from "./api";
import type { HcRun, ImportResult } from "./types";

const ACTOR_KEY = "ems-vee.actor"; // shared with the edit dialog

interface Props {
  run: HcRun;
  demo: boolean;
  onImported: (at: string) => void;
  onReview: () => void;
}

/** Loads the CSV behind a health check into the VEE review workspace. */
export default function ImportPanel({ run, demo, onImported, onReview }: Props) {
  const [open, setOpen] = useState(false);
  const [actor, setActor] = useState(() => localStorage.getItem(ACTOR_KEY) ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<ImportResult | null>(null);

  const submit = async () => {
    setBusy(true);
    setError(null);
    try {
      localStorage.setItem(ACTOR_KEY, actor.trim());
      const res = await hcApi.importRun(run.run_id, { actor_id: actor.trim(), replace_demo: demo });
      setResult(res);
      setOpen(false);
      onImported(res.created_at);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="panel mb-4 space-y-3 px-4 py-3" aria-label="匯入 VEE">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="min-w-0 text-sm">
          <span className="font-semibold">匯入 VEE 覆核</span>
          <span className="ml-2 text-xs text-slate-500 dark:text-slate-400">
            {!run.importable
              ? "這筆體檢沒有保存原始檔案，請重新上傳 CSV 體檢後再匯入。"
              : run.imported_at
                ? `已於 ${new Date(run.imported_at).toLocaleString()} 匯入。`
                : "把這份資料放進覆核後台，逐筆處理異常。"}
          </span>
        </div>
        <div className="flex gap-2">
          {run.imported_at && <button className="btn btn-primary" onClick={onReview}>前往覆核</button>}
          {run.importable && !open && (
            <button className={`btn ${run.imported_at ? "btn-ghost" : "btn-primary"}`} onClick={() => setOpen(true)}>
              {run.imported_at ? "再匯入一次" : "匯入 VEE"}
            </button>
          )}
        </div>
      </div>

      {open && (
        <div className="space-y-3 border-t border-slate-200 pt-3 dark:border-slate-800">
          <p className={`text-sm ${demo ? "text-amber-800 dark:text-amber-300" : "text-slate-600 dark:text-slate-300"}`}>
            {demo
              ? "◆ 覆核後台目前是模擬資料。匯入會先清除模擬資料，以及你在上面做過的編輯與稽核紀錄。"
              : "資料會加到目前已匯入的資料中。相同的讀值會略過，補到的缺值會自動更新，人工編輯過的值不會被覆蓋。"}
          </p>
          <div className="flex flex-wrap items-end gap-2">
            <div>
              <label className="label" htmlFor="import-actor">操作人員 <span className="text-red-500">*</span></label>
              <input id="import-actor" className="field" maxLength={64} value={actor} onChange={(e) => setActor(e.target.value)} />
            </div>
            <button className="btn btn-primary" disabled={busy || !actor.trim()} onClick={submit}>
              {busy ? "匯入並驗證中…" : demo ? "清除模擬資料並匯入" : "確認匯入"}
            </button>
            <button className="btn btn-ghost" disabled={busy} onClick={() => setOpen(false)}>取消</button>
          </div>
        </div>
      )}

      {error && <p role="alert" className="text-sm text-red-700 dark:text-red-300">⚠ 匯入失敗：{error}</p>}
      {result && (
        <div role="status" className="border-t border-slate-200 pt-3 text-sm dark:border-slate-800">
          <p>
            ✓ {result.meters} 顆電錶，新增 {result.raw_added.toLocaleString()} 筆原始讀值
            {result.raw_unchanged > 0 && `（略過相同的 ${result.raw_unchanged.toLocaleString()} 筆）`}，建立 {result.inserted.toLocaleString()} 個區間，其中 {result.flagged.toLocaleString()} 個有異常待處理
            {result.backfilled > 0 && `；補傳更新 ${result.backfilled.toLocaleString()} 個既有區間`}。
          </p>
          {result.warnings.length > 0 && (
            <ul className="mt-1 space-y-0.5 text-xs text-amber-800 dark:text-amber-300">
              {result.warnings.map((w) => <li key={w}>◆ {w}</li>)}
            </ul>
          )}
        </div>
      )}
    </section>
  );
}
