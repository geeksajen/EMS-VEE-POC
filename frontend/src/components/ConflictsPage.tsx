import { useCallback, useEffect, useMemo, useState } from "react";
import { api } from "../api";
import { FLAG_LABEL, METRIC_LABEL, STATUS_COLORS, STATUS_ICON, STATUS_LABEL, fmtNum, fmtRange, fmtTime } from "../theme";
import type { Conflict, ConflictStatus, MetricType } from "../types";

const STEP = 15 * 60 * 1000;
const PREVIEW = 8;

const OUTCOME: Record<ConflictStatus, string> = {
  OPEN: "待處理",
  KEPT: "保留原值",
  ADOPTED: "採用補傳",
  EDITED: "已另行編輯",
  SUPERSEDED: "被更新的資料取代",
};

interface Group {
  key: string;
  items: Conflict[];
}

/** Consecutive intervals of one series, from one import, belong together. */
function groupRuns(items: Conflict[]): Group[] {
  const groups: Group[] = [];
  for (const c of items) {
    const last = groups[groups.length - 1]?.items;
    const prev = last?.[last.length - 1];
    const joins =
      prev && prev.meter_id === c.meter_id && prev.metric_type === c.metric_type && prev.created_at === c.created_at &&
      prev.status === c.status && prev.resolved_at === c.resolved_at &&
      new Date(c.time).getTime() - new Date(prev.time).getTime() === STEP;
    if (joins) last.push(c);
    else groups.push({ key: String(c.conflict_id), items: [c] });
  }
  return groups;
}

interface Props {
  dark: boolean;
  readOnly: boolean;
  onResolved: () => void;
  onShow: (meter: string, metric: MetricType, start: string, end: string) => void;
}

export default function ConflictsPage({ dark, readOnly, onResolved, onShow }: Props) {
  const [resolved, setResolved] = useState(false);
  const [items, setItems] = useState<Conflict[] | null>(null);
  const [total, setTotal] = useState(0);
  const [picked, setPicked] = useState<Set<number>>(new Set());
  const [open, setOpen] = useState<Set<string>>(new Set());
  const [comment, setComment] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const page = await api.conflicts(resolved);
      setItems(page.items);
      setTotal(page.total);
      setPicked(new Set());
    } catch (e) {
      setError((e as Error).message);
    }
  }, [resolved]);
  useEffect(() => {
    setItems(null);
    load();
  }, [load]);

  const groups = useMemo(() => groupRuns(items ?? []), [items]);
  const selectable = !resolved && !readOnly;

  const pick = (ids: number[], on: boolean) =>
    setPicked((cur) => {
      const next = new Set(cur);
      ids.forEach((id) => (on ? next.add(id) : next.delete(id)));
      return next;
    });

  const decide = async (decision: "KEEP" | "ADOPT") => {
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const r = await api.resolveConflicts([...picked], decision, comment.trim());
      setNotice(`${r.resolved} 筆已${decision === "KEEP" ? "保留原值" : "改用補傳的值，並寫入稽核"}。`);
      setComment("");
      onResolved();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      await load();
      setBusy(false);
    }
  };

  // For a register, one wrong reading shifts energy between two neighbouring intervals.
  const splitsEnergy = groups.some((g) => {
    const n = g.items.filter((c) => picked.has(c.conflict_id)).length;
    return g.items[0].metric_type === "kWh_import" && n > 0 && n < g.items.length;
  });
  const canDecide = picked.size > 0 && comment.trim().length >= 3 && !busy;

  return (
    <main className="flex min-h-0 flex-1 flex-col gap-4 p-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="max-w-3xl text-sm text-slate-600 dark:text-slate-300">
          補傳的資料和現有的值不一致時，系統會先保留現有的值，由你決定要用哪一個。
        </p>
        <div className="flex overflow-hidden rounded-lg border border-slate-200 text-sm dark:border-slate-700" role="group" aria-label="篩選">
          {([[false, "待處理"], [true, "已處理"]] as const).map(([v, label]) => (
            <button key={label} aria-pressed={resolved === v} onClick={() => { setResolved(v); setNotice(null); setError(null); }}
              className={`px-3 py-1.5 ${resolved === v ? "bg-slate-800 text-white dark:bg-slate-200 dark:text-slate-900" : "hover:bg-slate-50 dark:hover:bg-slate-800"}`}>
              {label}
            </button>
          ))}
        </div>
      </div>
      {error && <p role="alert" className="text-sm text-red-700 dark:text-red-300">⚠ {error}</p>}
      {notice && <p role="status" className="text-sm">✓ {notice}</p>}

      <div className="scroll-thin min-h-0 flex-1 space-y-3 overflow-y-auto pr-1">
        {items === null && !error && <p className="py-12 text-center text-sm text-slate-400">載入中…</p>}
        {items?.length === 0 && (
          <div className="panel px-6 py-16 text-center text-sm text-slate-500">
            {resolved ? "還沒有處理過的項目。" : "目前沒有需要比對的補傳資料。"}
          </div>
        )}
        {items && items.length < total && <p className="text-xs text-slate-500">共 {total.toLocaleString()} 筆，先顯示 {items.length.toLocaleString()} 筆。</p>}
        {groups.map((g) => (
          <GroupCard key={g.key} group={g} dark={dark} selectable={selectable} picked={picked} onPick={pick} onShow={onShow}
            expanded={open.has(g.key)}
            onExpand={() => setOpen((cur) => { const n = new Set(cur); if (!n.delete(g.key)) n.add(g.key); return n; })} />
        ))}
      </div>

      {selectable && items && items.length > 0 && (
        <div className="panel flex flex-wrap items-end gap-3 px-4 py-3">
          <label className="flex items-center gap-2 pb-1.5 text-sm">
            <input type="checkbox" checked={picked.size === items.length} onChange={(e) => pick(items.map((c) => c.conflict_id), e.target.checked)} />
            全選（已選 {picked.size} 筆）
          </label>
          <div className="min-w-60 flex-1">
            <label className="label" htmlFor="conflict-comment">備註 <span className="text-red-500">*</span>（至少 3 字）</label>
            <input id="conflict-comment" className="field" value={comment} onChange={(e) => setComment(e.target.value)} placeholder="例：廠商確認 12/18 的讀值已更正" />
          </div>
          <button className="btn btn-ghost" disabled={!canDecide} onClick={() => decide("KEEP")}>保留現有的值</button>
          <button className="btn btn-primary" disabled={!canDecide} onClick={() => decide("ADOPT")}>採用補傳的值</button>
          {splitsEnergy && (
            <p className="w-full text-xs text-amber-800 dark:text-amber-300">
              ◆ 你只選了同一段 kWh 的一部分。累積電度更正時，相鄰區間會一增一減，分開決定會讓總電量對不上。
            </p>
          )}
        </div>
      )}
    </main>
  );
}

function GroupCard({ group, dark, selectable, picked, expanded, onPick, onExpand, onShow }: {
  group: Group;
  dark: boolean;
  selectable: boolean;
  picked: Set<number>;
  expanded: boolean;
  onPick: (ids: number[], on: boolean) => void;
  onExpand: () => void;
  onShow: Props["onShow"];
}) {
  const C = STATUS_COLORS[dark ? "dark" : "light"];
  const { items } = group;
  const first = items[0];
  const last = items[items.length - 1];
  const ids = items.map((c) => c.conflict_id);
  const n = ids.filter((id) => picked.has(id)).length;
  const shown = expanded ? items : items.slice(0, PREVIEW);
  const label = `${first.meter_name} ${METRIC_LABEL[first.metric_type]} ${fmtRange(first.time, last.time)}`;

  return (
    <section className="panel" aria-label={label}>
      <header className="flex flex-wrap items-center gap-3 border-b border-slate-200 px-4 py-2.5 text-sm dark:border-slate-800">
        {selectable && (
          <input type="checkbox" aria-label={`選取整段：${label}`} checked={n === ids.length}
            ref={(el) => { if (el) el.indeterminate = n > 0 && n < ids.length; }}
            onChange={(e) => onPick(ids, e.target.checked)} />
        )}
        <span className="font-semibold">{first.meter_name}</span>
        <span>{METRIC_LABEL[first.metric_type]}</span>
        <span className="tabular-nums text-slate-500">{fmtRange(first.time, last.time)} · {items.length} 筆</span>
        {first.source_name && <span className="truncate text-xs text-slate-500" title={first.source_name}>來自 {first.source_name}</span>}
        <button className="btn btn-ghost ml-auto !text-xs" onClick={() => onShow(first.meter_id, first.metric_type, first.time, last.time)}>在圖上查看</button>
      </header>
      {first.status !== "OPEN" && (
        <p className="px-4 pt-2 text-xs text-slate-500 dark:text-slate-400">
          <b>{OUTCOME[first.status]}</b>
          {first.resolved_at && ` · ${fmtTime(first.resolved_at)}`}
          {first.resolved_by && ` · ${first.resolved_by}`}
          {first.comment && ` · ${first.comment}`}
        </p>
      )}
      <table className="w-full text-sm">
        <thead className="text-xs text-slate-500 dark:text-slate-400">
          <tr>
            {selectable && <th className="w-10" />}
            <th className="px-4 py-1.5 text-left font-medium">時間</th>
            <th className="px-4 py-1.5 text-right font-medium">{first.status === "OPEN" ? "現有的值" : "當時的值"}</th>
            <th className="px-4 py-1.5 text-right font-medium">補傳的值</th>
            <th className="px-4 py-1.5 text-right font-medium">差異</th>
            <th className="px-4 py-1.5 text-left font-medium">補傳資料的疑慮</th>
          </tr>
        </thead>
        <tbody>
          {shown.map((c) => {
            const diff = c.current_value !== null && c.incoming_value !== null ? c.incoming_value - c.current_value : null;
            return (
              <tr key={c.conflict_id} className="border-t border-slate-100 dark:border-slate-800">
                {selectable && (
                  <td className="pl-4">
                    <input type="checkbox" aria-label={`選取 ${fmtTime(c.time)}`} checked={picked.has(c.conflict_id)} onChange={(e) => onPick([c.conflict_id], e.target.checked)} />
                  </td>
                )}
                <td className="px-4 py-1.5 tabular-nums">{fmtTime(c.time)}</td>
                <td className="px-4 py-1.5 text-right tabular-nums">
                  <span className="mr-2 text-xs text-slate-500"><span style={{ color: C[c.current_status] }}>{STATUS_ICON[c.current_status]}</span> {STATUS_LABEL[c.current_status]}</span>
                  {fmtNum(c.current_value, 3)}
                </td>
                <td className="px-4 py-1.5 text-right font-semibold tabular-nums">{fmtNum(c.incoming_value, 3)}</td>
                <td className="px-4 py-1.5 text-right tabular-nums">{diff === null ? "—" : `${diff > 0 ? "+" : ""}${fmtNum(diff, 3)}`}</td>
                <td className="px-4 py-1.5">
                  {c.incoming_flags.length ? c.incoming_flags.map((f) => <span key={f} className="chip mr-1">{FLAG_LABEL[f] ?? f}</span>) : <span className="text-xs text-slate-400">無</span>}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
      {items.length > PREVIEW && (
        <button className="px-4 py-2 text-xs text-blue-600 hover:underline dark:text-blue-400" onClick={onExpand}>
          {expanded ? "收合" : `顯示全部 ${items.length} 筆`}
        </button>
      )}
    </section>
  );
}
