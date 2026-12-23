import { useEffect, useRef, useState } from "react";
import { api } from "../api";
import CalendarPanel from "../settings/CalendarPanel";
import ContractPanel from "../settings/ContractPanel";
import MetersPanel from "../settings/MetersPanel";
import type { Role, SetupStatus, SetupStep } from "../types";
import ImportStep from "./ImportStep";

const STEPS: { step: SetupStep; title: string; why: string }[] = [
  { step: "import", title: "匯入資料", why: "先放進自己的讀值，後面的設定才有對象。" },
  { step: "meters", title: "設定電錶", why: "沒有上下層關係就不能比對總錶與分錶；沒有額定 kW 就抓不到超過額定的讀值。" },
  { step: "contracts", title: "填寫台電契約", why: "沒有契約，電費試算只能用假設的契約容量，也看不出超約。" },
  { step: "calendar", title: "匯入假日", why: "國定假日若當成平日，推估的用電量和平日、假日的比較都會偏掉。" },
];

function detail(step: SetupStep, s: SetupStatus): string {
  if (step === "import") return s.demo ? "目前是模擬資料" : `${s.meters} 顆電錶，${s.first_day} 到 ${s.last_day}`;
  if (s.demo) return "匯入資料後再設定";
  if (step === "meters") {
    const missing = [
      s.unplaced.length && `${s.unplaced.length} 顆沒有設定位置`,
      s.unrated.length && `${s.unrated.length} 顆沒有額定 kW`,
    ].filter(Boolean);
    return missing.join("，") || "都設定好了";
  }
  if (step === "contracts") return s.mains ? "" : "要先在上一步選出總錶";
  return s.missing_calendar_years.length ? `缺 ${s.missing_calendar_years.join("、")} 年` : "";
}

export default function SetupPage({ status, role, onChanged, onReview, onConflicts, onReport }: {
  status: SetupStatus | null;
  role: Role;
  onChanged: () => void;
  onReview: () => void;
  onConflicts: () => void;
  onReport: () => void;
}) {
  const [open, setOpen] = useState<SetupStep | "finish" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const isAdmin = role === "admin";
  const settled = (s: SetupStep) => status?.steps.some((x) => x.step === s && (x.done || x.skipped));
  const next = STEPS.find((s) => !settled(s.step))?.step ?? "finish";

  // start at the first open step, then only move when the reader asks to
  useEffect(() => { if (status && open === null) setOpen(next); }, [status, open, next]);
  const heading = useRef<HTMLHeadingElement>(null);
  const go = (s: SetupStep | "finish") => {
    setOpen(s);
    setTimeout(() => heading.current?.focus());
  };

  if (!status || open === null) return <main className="flex-1 p-12 text-center text-sm text-slate-400">載入中…</main>;

  const current = STEPS.find((s) => s.step === open);
  const state = status.steps.find((s) => s.step === open);
  const skip = (step: SetupStep, on: boolean) =>
    api.skipStep(step, on).then(() => { setError(null); onChanged(); if (on) go(after(step)); }).catch((e) => setError(e.message));
  const after = (step: SetupStep): SetupStep | "finish" => STEPS[STEPS.findIndex((s) => s.step === step) + 1]?.step ?? "finish";
  const locked = status.demo && open !== "import" && open !== "finish";

  return (
    <main className="grid min-h-0 flex-1 grid-cols-[280px_minmax(0,1fr)] gap-4 p-4">
      <nav className="panel h-fit p-2" aria-label="設定步驟">
        <ol>
          {STEPS.map((s, i) => {
            const st = status.steps.find((x) => x.step === s.step)!;
            return (
              <li key={s.step}>
                <button onClick={() => go(s.step)} aria-current={open === s.step ? "step" : undefined}
                  className={`flex w-full gap-3 rounded-lg px-3 py-2.5 text-left ${open === s.step ? "bg-slate-100 dark:bg-slate-800" : "hover:bg-slate-50 dark:hover:bg-slate-800/60"}`}>
                  <span className={`flex h-6 w-6 shrink-0 items-center justify-center rounded-full text-xs font-semibold ${
                    st.done ? "bg-slate-800 text-white dark:bg-slate-200 dark:text-slate-900" : "border border-slate-400 dark:border-slate-500"}`}>
                    {st.done ? "✓" : i + 1}
                  </span>
                  <span className="min-w-0">
                    <span className="block text-sm font-medium">{s.title}</span>
                    <span className="block text-xs text-slate-500 dark:text-slate-400">{st.done ? detail(s.step, status) || "完成" : st.skipped ? "已略過" : detail(s.step, status) || "尚未完成"}</span>
                  </span>
                </button>
              </li>
            );
          })}
          <li>
            <button onClick={() => go("finish")} aria-current={open === "finish" ? "step" : undefined}
              className={`w-full rounded-lg px-3 py-2.5 text-left text-sm font-medium ${open === "finish" ? "bg-slate-100 dark:bg-slate-800" : "hover:bg-slate-50 dark:hover:bg-slate-800/60"}`}>
              開始使用
            </button>
          </li>
        </ol>
      </nav>

      <div className="scroll-thin min-h-0 space-y-4 overflow-y-auto pr-1">
        <div>
          <h2 ref={heading} tabIndex={-1} className="text-lg font-semibold outline-none">{current?.title ?? (status.remaining ? `還有 ${status.remaining} 個步驟沒完成` : "設定完成")}</h2>
          {current && <p className="text-sm text-slate-600 dark:text-slate-300">{current.why}</p>}
        </div>
        {error && <p role="alert" className="text-sm text-red-700 dark:text-red-300">⚠ {error}</p>}
        {current && !isAdmin && open !== "import" && <p className="text-sm">◆ 這一步要由管理員設定。</p>}

        {locked ? (
          <div className="panel space-y-3 p-4 text-sm">
            <p>目前是模擬資料，匯入自己的資料時會一起清除。請先完成匯入，再設定這一步。</p>
            <button className="btn btn-primary" onClick={() => go("import")}>前往匯入資料</button>
          </div>
        ) : (
          <>
            {open === "import" && <ImportStep demo={status.demo} onImported={onChanged} onConflicts={onConflicts} />}
            {open === "meters" && <MetersPanel canEdit={isAdmin} onChanged={onChanged} />}
            {open === "contracts" && <ContractPanel canEdit={isAdmin} onChanged={onChanged} />}
            {open === "calendar" && <CalendarPanel canEdit={isAdmin} onChanged={onChanged} />}
            {open === "finish" && <Finish status={status} onReview={onReview} onReport={onReport} />}
          </>
        )}

        {current && state && !locked && (
          <div className="flex flex-wrap items-center gap-2">
            {(state.done || state.skipped) && <button className="btn btn-primary" onClick={() => go(after(current.step))}>下一步</button>}
            {isAdmin && open !== "import" && !state.done && (
              <button className="btn btn-ghost" onClick={() => skip(current.step, !state.skipped)}>{state.skipped ? "取消略過" : "先略過這一步"}</button>
            )}
          </div>
        )}
      </div>
    </main>
  );
}

function Finish({ status, onReview, onReport }: { status: SetupStatus; onReview: () => void; onReport: () => void }) {
  const names = STEPS.filter((s) => status.steps.some((x) => x.step === s.step && !x.done)).map((s) => s.title);
  return (
    <div className="panel space-y-4 p-4 text-sm">
      {names.length > 0 && <p className="text-amber-800 dark:text-amber-300">◆ 還沒完成：{names.join("、")}。可以先使用，但相關的結果會比較不準。</p>}
      <ol className="list-decimal space-y-2 pl-5">
        <li>到「VEE 覆核」按「執行自動推估」，補上斷線與異常的區間。</li>
        <li>查看「總分錶平衡」，確認沒有漏接或倍率設錯的電錶。</li>
        <li>到「月報與匯出」看用電量與電費試算，再送審鎖定。</li>
      </ol>
      <div className="flex gap-2">
        <button className="btn btn-primary" onClick={onReview}>前往 VEE 覆核</button>
        <button className="btn btn-ghost" onClick={onReport}>前往月報</button>
      </div>
      <p className="text-xs text-slate-500 dark:text-slate-400">之後可以從「設定」分頁修改這些資料，或重新打開這份引導。</p>
    </div>
  );
}
