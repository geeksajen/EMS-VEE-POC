import { useState } from "react";
import { api } from "../api";
import { fmtTime } from "../theme";
import type { Closing, ClosingEvent, ClosingStatus, ClosingStep, MonthlyReport, User } from "../types";

type Action = "submit" | ClosingStep;

const ACTIONS: Record<Action, { label: string; hint: string; danger?: boolean }> = {
  submit: { label: "送審", hint: "送審後，這個月的資料會立即凍結，由另一位操作員或管理員核准後鎖定。" },
  approve: { label: "核准並鎖定", hint: "核准後，這個月的數字與資料都會鎖定，只有管理員可以解鎖。" },
  reject: { label: "退回", hint: "退回後，這個月可以繼續修改，再重新送審。" },
  withdraw: { label: "撤回送審", hint: "撤回後，這個月可以繼續修改，再重新送審。" },
  reopen: { label: "解鎖", hint: "解鎖後資料可以再修改，修改完要重新送審與核准。已核准的版本會保留，仍可下載。", danger: true },
};

const STATUS: Record<ClosingStatus, string> = {
  SUBMITTED: "審核中",
  LOCKED: "已鎖定",
  REJECTED: "已退回",
  WITHDRAWN: "已撤回",
  REOPENED: "已解鎖",
};

function Step({ label, event }: { label: string; event: ClosingEvent | null }) {
  if (!event) return null;
  return (
    <li>
      {label}：{event.name}（{event.by}）<span className="tabular-nums text-slate-500 dark:text-slate-400"> {fmtTime(event.at)}</span>
      {event.comment && <span>　{event.comment}</span>}
    </li>
  );
}

function Steps({ closing }: { closing: Closing }) {
  const decided = closing.status === "REJECTED" ? "退回" : closing.status === "WITHDRAWN" ? "撤回" : "核准";
  return (
    <ul className="text-sm">
      <Step label="送審" event={closing.submitted} />
      <Step label={decided} event={closing.decided} />
      <Step label="解鎖" event={closing.reopened} />
    </ul>
  );
}

export default function ClosingPanel({ report, user, onChanged }: { report: MonthlyReport; user: User; onChanged: () => void }) {
  const [action, setAction] = useState<Action | null>(null);
  const [comment, setComment] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const c = report.closing;
  const canWrite = user.role !== "viewer";
  const isAdmin = user.role === "admin";
  const own = c?.submitted.by === user.username;
  const available: Action[] = !canWrite ? []
    : !c ? (report.blockers.length ? [] : ["submit"])
    : c.status === "LOCKED" ? (isAdmin ? ["reopen"] : [])
    : [...(own ? [] : ["approve", "reject"] as Action[]), ...(own || isAdmin ? ["withdraw"] as Action[] : [])];
  const past = report.closings.filter((x) => x.closing_id !== c?.closing_id);

  const needsReason = action === "reject" || action === "reopen" || (action === "submit" && report.meters_partial > 0);
  const ready = !busy && (!needsReason || comment.trim().length >= 3);

  const confirm = async () => {
    if (!action || !ready) return;
    setBusy(true);
    setError(null);
    try {
      if (action === "submit") await api.submitMonth(report.month, comment.trim());
      else await api.advanceClosing(c!.closing_id, action, comment.trim());
      setAction(null);
      setComment("");
      onChanged();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className={`panel print-keep space-y-2 p-4 ${c ? "" : "no-print"}`} aria-label="月結">
      <div className="flex flex-wrap items-center gap-3">
        <h3 className="text-sm font-semibold">
          月結：{!c ? "未月結" : c.status === "LOCKED" ? `🔒 已鎖定（第 ${c.revision} 版）` : "◆ 審核中，資料已凍結"}
        </h3>
        <div className="no-print ml-auto flex flex-wrap gap-2">
          {available.map((a) => (
            <button
              key={a}
              className={`btn ${ACTIONS[a].danger ? "btn-danger" : a === "submit" || a === "approve" ? "btn-primary" : "btn-ghost"}`}
              aria-expanded={action === a}
              disabled={busy}
              onClick={() => { setAction(action === a ? null : a); setError(null); }}
            >
              {ACTIONS[a].label}
            </button>
          ))}
        </div>
      </div>

      {c && <Steps closing={c} />}
      {!c && report.blockers.length > 0 && <p className="text-sm text-slate-600 dark:text-slate-300">還不能送審：{report.blockers.join("；")}。</p>}
      {c?.status === "SUBMITTED" && own && <p className="no-print text-sm text-slate-600 dark:text-slate-300">等待另一位操作員或管理員審核，送審的人不能核准自己的月結。</p>}
      {report.late_readings > 0 && (
        <p className="text-sm text-amber-800 dark:text-amber-300">
          ◆ 送審後又收到 {report.late_readings.toLocaleString()} 筆這個月的新讀值，未計入以上數字。{c?.status === "LOCKED" && "要納入請先解鎖。"}
        </p>
      )}

      {action && (
        <div className="no-print space-y-2 rounded-lg border border-slate-200 p-3 dark:border-slate-700">
          <p className="text-sm">{ACTIONS[action].hint}</p>
          {action === "submit" && report.meters_partial > 0 && (
            <p className="text-sm text-amber-800 dark:text-amber-300">◆ 有 {report.meters_partial} 顆電錶的資料沒有涵蓋整個月，請說明原因。</p>
          )}
          <label className="label" htmlFor="closing-comment">{needsReason ? "原因（必填，至少 3 個字）" : "備註（選填）"}</label>
          <textarea id="closing-comment" className="field" rows={2} maxLength={2000} value={comment} onChange={(e) => setComment(e.target.value)} />
          <div className="flex items-center gap-2">
            <button className={`btn ${ACTIONS[action].danger ? "btn-danger" : "btn-primary"}`} disabled={!ready} onClick={confirm}>
              {busy ? "處理中…" : `確認${ACTIONS[action].label}`}
            </button>
            <button className="btn btn-ghost" disabled={busy} onClick={() => setAction(null)}>取消</button>
          </div>
          {error && <p role="alert" className="text-sm text-red-700 dark:text-red-300">⚠ {error}</p>}
        </div>
      )}

      {past.length > 0 && (
        <details className="no-print text-sm">
          <summary className="cursor-pointer text-slate-500 dark:text-slate-400">過去的月結紀錄（{past.length}）</summary>
          <ul className="mt-2 space-y-2">
            {past.map((p) => (
              <li key={p.closing_id} className="border-t border-slate-200 pt-2 dark:border-slate-800">
                <div className="flex flex-wrap items-center gap-3">
                  <span className="font-medium">{STATUS[p.status]}{p.revision && `（第 ${p.revision} 版）`}</span>
                  {p.revision && <a className="underline" href={api.monthlyExcelUrl(p.month, p.closing_id)} download>下載這一版 Excel</a>}
                </div>
                <Steps closing={p} />
              </li>
            ))}
          </ul>
        </details>
      )}
    </section>
  );
}
