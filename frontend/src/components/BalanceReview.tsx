import { type ReactNode, useState } from "react";
import { api } from "../api";
import { STATUS_COLORS, fmtNum, fmtTime } from "../theme";
import type { BalanceDecision, BalanceEvent, BalanceGroup } from "../types";
import BalanceChart from "./BalanceChart";

const md = (day: string) => day.slice(5).replace("-", "/");
const range = (e: { start_day: string; end_day: string }) =>
  e.start_day === e.end_day ? md(e.start_day) : `${md(e.start_day)} – ${md(e.end_day)}`;

/** A day owns the stamps 00:15 to 24:00 of site time (UTC+8). */
const firstStamp = (day: string) => new Date(`${day}T00:15:00+08:00`).toISOString();
const lastStamp = (day: string) => new Date(new Date(`${day}T00:00:00+08:00`).getTime() + 86_400_000).toISOString();

const headline = (e: BalanceEvent) =>
  e.unmetered_pct === null ? "總錶沒有計到電"
    : e.unmetered_pct < 0 ? "分錶加總大於總錶"
    : e.direction === "LOW" ? "分錶加總偏多"
    : "分錶加總偏少";

function find(groups: BalanceGroup[] | null, id: string | null) {
  for (const g of groups ?? []) for (const e of g.events) if (e.event_id === id) return { group: g, event: e };
  return null;
}

/** Without a choice, start with the latest open event. */
function current(groups: BalanceGroup[] | null, id: string | null) {
  const open = (groups ?? []).flatMap((group) => group.events.filter((e) => e.status === "OPEN").map((event) => ({ group, event })));
  open.sort((a, b) => b.event.end_day.localeCompare(a.event.end_day));
  return find(groups, id) ?? open[0] ?? (groups?.length ? { group: groups[0], event: null } : null);
}

export function BalanceQueue({ groups, activeId, onPick, dark, tabs }: {
  groups: BalanceGroup[] | null;
  activeId: string | null;
  onPick: (id: string) => void;
  dark: boolean;
  tabs: ReactNode;
}) {
  const active = current(groups, activeId)?.event?.event_id;
  const items = (groups ?? []).flatMap((g) => g.events.map((e) => ({ g, e })));
  items.sort((a, b) => Number(a.e.status !== "OPEN") - Number(b.e.status !== "OPEN") || b.e.end_day.localeCompare(a.e.end_day));
  const bad = STATUS_COLORS[dark ? "dark" : "light"].FAILED_UNRESOLVED;
  return (
    <aside className="panel flex min-h-0 flex-col">
      {tabs}
      <ul className="scroll-thin min-h-0 flex-1 space-y-1.5 overflow-y-auto p-2">
        {!groups && <li className="px-3 py-10 text-center text-sm text-slate-400">計算中…</li>}
        {groups && items.length === 0 && (
          <li className="px-3 py-10 text-center text-sm text-slate-500">
            {groups.length ? "沒有發現不平衡" : "沒有上下層關係的電錶，無法比對"}
          </li>
        )}
        {items.map(({ g, e }) => (
          <li key={e.event_id}>
            <button
              onClick={() => onPick(e.event_id)}
              aria-current={e.event_id === active || undefined}
              className={`w-full rounded-lg border px-3 py-2 text-left transition ${
                e.event_id === active
                  ? "border-indigo-400 bg-indigo-50 ring-1 ring-indigo-400 dark:border-indigo-500 dark:bg-indigo-950/40"
                  : "border-slate-200 hover:border-slate-300 hover:bg-slate-50 dark:border-slate-800 dark:hover:border-slate-700 dark:hover:bg-slate-800/60"
              }`}
            >
              <div className="flex items-center justify-between gap-2 text-xs">
                <span className="font-semibold">
                  {e.status === "OPEN" ? <span style={{ color: bad }}>▲ </span> : <span className="text-slate-500">◆ </span>}
                  {e.status === "OPEN" ? "待確認" : "已說明"}
                </span>
                <span className="tabular-nums text-slate-500 dark:text-slate-400">{range(e)} · {e.days} 天</span>
              </div>
              <div className="mt-1 text-sm font-medium">{g.parent_name}：{headline(e)}</div>
              {e.suspects[0] && <div className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">可能是 {e.suspects[0].name}</div>}
            </button>
          </li>
        ))}
      </ul>
    </aside>
  );
}

export function BalancePanel({ groups, activeId, canWrite, dark, onChanged, onShow }: {
  groups: BalanceGroup[] | null;
  activeId: string | null;
  canWrite: boolean;
  dark: boolean;
  onChanged: (message: string) => void;
  onShow: (meterId: string, start: string, end: string) => void;
}) {
  const [parent, setParent] = useState("");
  const chosen = current(groups, activeId);
  if (!groups || !chosen) {
    return (
      <section className="panel flex items-center justify-center p-8 text-center text-sm text-slate-500">
        {groups ? "電錶主檔要填寫「parent_meter_id」（上層電錶），才能比對總錶與分錶。" : "計算中…"}
      </section>
    );
  }
  // without any event the reader can still look at each main meter
  const group = chosen.event ? chosen.group : groups.find((g) => g.parent_meter_id === parent) ?? chosen.group;
  const { event } = chosen;
  return (
    <section className="panel scroll-thin min-h-0 space-y-4 overflow-y-auto p-4">
      <div>
        {event || groups.length === 1 ? (
          <h2 className="text-base font-semibold">{group.parent_name}{event && `：${range(event)} ${headline(event)}`}</h2>
        ) : (
          <select className="field !w-auto" aria-label="選擇總錶" value={group.parent_meter_id} onChange={(e) => setParent(e.target.value)}>
            {groups.map((g) => <option key={g.parent_meter_id} value={g.parent_meter_id}>{g.parent_name}</option>)}
          </select>
        )}
        <p className="text-xs text-slate-500 dark:text-slate-400" title={group.children.map((c) => c.name).join("、")}>
          未計量比例＝（總錶 − {group.children.length} 顆分錶加總）÷ 總錶。只比對每顆電錶都有數值的時段，偏離平常超過 {group.band_pp} 個百分點就列出。
        </p>
      </div>
      {group.no_data.length > 0 && (
        <p className="rounded-lg bg-amber-50 px-3 py-2 text-sm text-amber-800 dark:bg-amber-950/40 dark:text-amber-300">
          ◆ {group.no_data.join("、")} 完全沒有 kWh 資料，所以這顆總錶無法比對。
        </p>
      )}
      {event && <Finding key={event.event_id + event.status} group={group} event={event} canWrite={canWrite} onChanged={onChanged} onShow={onShow} />}
      {group.days.length > 0 && <BalanceChart days={group.days} event={event} dark={dark} />}
      {event && <DayTable group={group} event={event} />}
      <Notes group={group} canWrite={canWrite} onChanged={onChanged} />
    </section>
  );
}

function Finding({ group, event: e, canWrite, onChanged, onShow }: {
  group: BalanceGroup;
  event: BalanceEvent;
  canWrite: boolean;
  onChanged: (message: string) => void;
  onShow: (meterId: string, start: string, end: string) => void;
}) {
  const [decision, setDecision] = useState<BalanceDecision | null>(null);
  const [comment, setComment] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const submit = async () => {
    if (!decision) return;
    setBusy(true);
    setError(null);
    try {
      await api.addBalanceNote({
        parent_meter_id: group.parent_meter_id, start_day: e.start_day, end_day: e.end_day, decision, comment: comment.trim(),
      });
      onChanged(decision === "EXPLAINED" ? "已記錄原因" : `已從 ${md(e.start_day)} 起改用新的基準`);
    } catch (err) {
      setError((err as Error).message);
      setBusy(false);
    }
  };

  const show = (meterId: string) => onShow(meterId, firstStamp(e.start_day), lastStamp(e.end_day));
  const names = Object.fromEntries([[group.parent_meter_id, group.parent_name], ...group.children.map((c) => [c.meter_id, c.name])]);

  return (
    <div className="space-y-3 rounded-lg border border-slate-200 p-3 text-sm dark:border-slate-800">
      <p>
        {e.unmetered_pct === null
          ? "總錶的用電量是 0，但分錶有用電。"
          : <>未計量比例為 <b>{fmtNum(e.unmetered_pct, 1)}%</b>，平常約 {fmtNum(e.baseline_pct, 1)}%。</>}
        與平常的比例相比，分錶加總{e.excess_kwh > 0 ? "多" : "少"}了 <b>{fmtNum(Math.abs(e.excess_kwh), 0)} kWh</b>。
      </p>
      {e.suspects.length ? (
        <ul className="space-y-1.5">
          {e.suspects.map((s) => (
            <li key={s.meter_id} className="flex flex-wrap items-center gap-x-3 gap-y-1">
              <span>
                可能是 <b>{s.name}</b>（{s.meter_id}）：
                {s.kind === "STOPPED"
                  ? "用電量幾乎是 0，但平常有用電，可能停止計量或漏接。"
                  : <>讀數約為應有的 {fmtNum(s.factor, 2)} 倍，而且和它自己平常的用電量相比，變化也大致吻合。可能是 CT 倍率或接線錯誤。</>}
              </span>
              <button className="btn btn-ghost !py-1" onClick={() => show(s.meter_id)}>看它的曲線</button>
            </li>
          ))}
        </ul>
      ) : (
        <p>看不出是哪一顆電錶造成的。請檢查倍率、接線，以及電錶主檔的上下層關係。</p>
      )}
      {e.not_measured.length > 0 && (
        <p className="text-slate-500 dark:text-slate-400">
          這段期間，{e.not_measured.map((m) => names[m]).join("、")}有不少推估或人工編輯的數值，也可能影響比對。
        </p>
      )}
      {canWrite && e.status === "OPEN" && (
        <div className="space-y-2 border-t border-slate-200 pt-3 dark:border-slate-800">
          <p className="text-slate-500 dark:text-slate-400">如果是讀數錯誤，請到曲線上修正，改正後這一項會自動消失。如果讀數沒有錯：</p>
          <div className="flex flex-wrap gap-2">
            {([["EXPLAINED", "說明原因"], ["NEW_BASELINE", "改用新的基準"]] as const).map(([d, label]) => (
              <button key={d} className={`btn ${decision === d ? "btn-primary" : "btn-ghost"}`} aria-pressed={decision === d} onClick={() => setDecision(d)}>{label}</button>
            ))}
          </div>
          {decision && (
            <div className="space-y-2">
              <label className="block" htmlFor="balance-comment">
                {decision === "EXPLAINED"
                  ? "只有這幾天是特殊狀況。說明後不再列為待確認；這幾天的資料若再改變，會重新列出。"
                  : `從 ${md(e.start_day)} 起，這個比例就是正常的（例如新增或移除分錶、加裝太陽能）。之後的日子會和新的比例比對。`}
              </label>
              <textarea id="balance-comment" className="field" rows={2} placeholder="原因（必填，至少 3 個字）" value={comment} onChange={(ev) => setComment(ev.target.value)} />
              <button className="btn btn-primary" disabled={busy || comment.trim().length < 3} onClick={submit}>{busy ? "儲存中…" : "確定"}</button>
            </div>
          )}
          {error && <p role="alert" className="text-red-700 dark:text-red-300">⚠ {error}</p>}
        </div>
      )}
    </div>
  );
}

const num = "py-1.5 pl-3 text-right tabular-nums";

function DayTable({ group, event }: { group: BalanceGroup; event: BalanceEvent }) {
  const days = group.days.filter((d) => d.date >= event.start_day && d.date <= event.end_day);
  return (
    <details>
      <summary className="cursor-pointer text-sm font-medium">這段期間的每日數值</summary>
      <table className="mt-2 w-full text-sm">
        <thead className="text-right text-xs text-slate-500 dark:text-slate-400">
          <tr>{["日期", "總錶 kWh", "分錶加總 kWh", "未計量", "平常"].map((h, i) => <th key={h} className={`py-1.5 font-medium ${i ? "pl-3" : "text-left"}`}>{h}</th>)}</tr>
        </thead>
        <tbody>
          {days.map((d) => (
            <tr key={d.date} className="border-t border-slate-200 dark:border-slate-800">
              <td className="py-1.5">{d.date}{d.day_off && "（假日）"}</td>
              {d.status === "INSUFFICIENT" ? (
                <td colSpan={4} className="py-1.5 pl-3 text-right text-slate-500 dark:text-slate-400">資料不足，沒有比對：{d.insufficient.join("、")}</td>
              ) : (
                <>
                  <td className={num}>{fmtNum(d.main_kwh, 1)}</td>
                  <td className={num}>{fmtNum(d.sub_kwh, 1)}</td>
                  <td className={num}>{d.unmetered_pct === null ? "—" : `${fmtNum(d.unmetered_pct, 1)}%`}</td>
                  <td className={num}>{d.baseline_pct === null ? "—" : `${fmtNum(d.baseline_pct, 1)}%`}</td>
                </>
              )}
            </tr>
          ))}
        </tbody>
      </table>
    </details>
  );
}

function Notes({ group, canWrite, onChanged }: { group: BalanceGroup; canWrite: boolean; onChanged: (message: string) => void }) {
  const [error, setError] = useState<string | null>(null);
  if (!group.notes.length) return null;
  const revoke = (id: number) => {
    setError(null);
    api.revokeBalanceNote(id).then(() => onChanged("已撤銷")).catch((e) => setError(e.message));
  };
  return (
    <div className="text-sm">
      <h3 className="mb-1 font-semibold">說明紀錄</h3>
      {error && <p role="alert" className="text-red-700 dark:text-red-300">⚠ {error}</p>}
      <ul className="space-y-1.5">
        {group.notes.map((n) => (
          <li key={n.note_id} className="flex flex-wrap items-center gap-x-3">
            <span className={n.revoked_at ? "text-slate-500 line-through dark:text-slate-400" : ""}>
              {n.decision === "EXPLAINED" ? range(n) : `${md(n.start_day)} 起改用新的基準`}：{n.comment}
            </span>
            <span className="text-xs text-slate-500 dark:text-slate-400">
              {n.actor_name}，{fmtTime(n.created_at)}{n.revoked_at && `；${n.revoked_by} 於 ${fmtTime(n.revoked_at)} 撤銷`}
            </span>
            {canWrite && !n.revoked_at && <button className="text-xs underline" onClick={() => revoke(n.note_id)}>撤銷</button>}
          </li>
        ))}
      </ul>
    </div>
  );
}
