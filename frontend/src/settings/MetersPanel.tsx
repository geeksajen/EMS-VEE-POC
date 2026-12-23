import { useCallback, useEffect, useState } from "react";
import { api } from "../api";
import { fmtNum } from "../theme";
import type { Meter, MeterEdit, MetersSaved } from "../types";

interface Row {
  name: string;
  /** "main", "" (not decided) or "p:" + id of the meter above */
  place: string;
  rated: string;
}

const toRow = (m: Meter): Row => ({
  name: m.name,
  place: m.parent_meter_id !== null ? `p:${m.parent_meter_id}` : m.is_main_meter ? "main" : "",
  rated: m.max_rated_kw?.toString() ?? "",
});

const toEdit = (id: string, r: Row): MeterEdit => ({
  meter_id: id,
  name: r.name,
  is_main_meter: r.place === "main",
  parent_meter_id: r.place.startsWith("p:") ? r.place.slice(2) : null,
  max_rated_kw: r.rated.trim() === "" ? null : Number(r.rated),
});

const same = (a: Row, b: Row) => a.name === b.name && a.place === b.place && a.rated === b.rated;

export default function MetersPanel({ canEdit, onChanged }: { canEdit: boolean; onChanged?: () => void }) {
  const [meters, setMeters] = useState<Meter[] | null>(null);
  const [rows, setRows] = useState<Record<string, Row>>({});
  const [busy, setBusy] = useState(false);
  const [saved, setSaved] = useState<MetersSaved | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    const ms = await api.meters();
    setMeters(ms);
    setRows(Object.fromEntries(ms.map((m) => [m.meter_id, toRow(m)])));
  }, []);
  useEffect(() => { load().catch((e) => setError(e.message)); }, [load]);

  const dirty = meters?.filter((m) => !same(rows[m.meter_id], toRow(m))) ?? [];
  const mains = meters?.filter((m) => rows[m.meter_id].place === "main") ?? [];
  const undecided = meters?.filter((m) => rows[m.meter_id].place === "") ?? [];
  const set = (id: string, patch: Partial<Row>) => {
    setRows((r) => ({ ...r, [id]: { ...r[id], ...patch } }));
    setSaved(null);
  };

  const save = async () => {
    setBusy(true);
    setError(null);
    try {
      const result = await api.saveMeters(dirty.map((m) => toEdit(m.meter_id, rows[m.meter_id])));
      await load();
      setSaved(result);
      onChanged?.();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="panel space-y-3 p-4">
      <div>
        <h2 className="text-sm font-semibold">電錶資料</h2>
        <p className="text-xs text-slate-500 dark:text-slate-400">
          接台電的電錶選「總錶」，其他電錶選它上面的那一顆。額定 kW 用來檢查超過額定的讀值，留空就不檢查。
        </p>
      </div>
      {meters?.length === 0 && <p className="text-sm text-slate-500">還沒有電錶資料。</p>}
      {!!meters?.length && (
        <form onSubmit={(e) => { e.preventDefault(); save(); }} className="space-y-3">
          <div>
            <table className="w-full text-sm">
              <thead className="text-left text-xs text-slate-500 dark:text-slate-400">
                <tr>{["編號", "名稱", "位置", "額定 kW"].map((h) => <th key={h} className="py-1.5 pr-3 font-medium">{h}</th>)}</tr>
              </thead>
              <tbody>
                {meters.map((m) => {
                  const r = rows[m.meter_id];
                  return (
                    <tr key={m.meter_id} className="border-t border-slate-200 dark:border-slate-800">
                      <td className="py-1.5 pr-3 font-mono text-xs">{m.meter_id}</td>
                      <td className="py-1.5 pr-3">
                        <input className="field" aria-label={`${m.meter_id} 的名稱`} maxLength={128} required disabled={!canEdit} value={r.name} onChange={(e) => set(m.meter_id, { name: e.target.value })} />
                      </td>
                      <td className="py-1.5 pr-3">
                        <select className="field" aria-label={`${m.meter_id} 的位置`} disabled={!canEdit} value={r.place} onChange={(e) => set(m.meter_id, { place: e.target.value })}>
                          <option value="">尚未設定</option>
                          <option value="main">總錶</option>
                          {meters.filter((o) => o.meter_id !== m.meter_id).map((o) => (
                            <option key={o.meter_id} value={`p:${o.meter_id}`}>在「{rows[o.meter_id].name}」之下</option>
                          ))}
                        </select>
                      </td>
                      <td className="w-36 py-1.5">
                        <input className="field text-right" type="number" step="any" min={0} aria-label={`${m.meter_id} 的額定 kW`} placeholder="未知" disabled={!canEdit}
                          value={r.rated} onChange={(e) => set(m.meter_id, { rated: e.target.value })} />
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          {canEdit && (
            <div className="sticky bottom-0 flex flex-wrap items-center gap-2 bg-white py-2 dark:bg-slate-900">
              <button className="btn btn-primary" disabled={busy || !dirty.length}>{busy ? "儲存中…" : dirty.length ? `儲存 ${dirty.length} 顆電錶` : "儲存"}</button>
              {mains.length === 1 && undecided.length > 0 && (
                <button type="button" className="btn btn-ghost" disabled={busy}
                  onClick={() => undecided.forEach((m) => set(m.meter_id, { place: `p:${mains[0].meter_id}` }))}>
                  把其餘 {undecided.length} 顆都放在「{rows[mains[0].meter_id].name}」之下
                </button>
              )}
            </div>
          )}
        </form>
      )}
      {error && <p role="alert" className="text-sm text-red-700 dark:text-red-300">⚠ {error}</p>}
      {saved && <Saved result={saved} />}
    </section>
  );
}

/** Says at once whether the hierarchy fits the data. */
function Saved({ result: r }: { result: MetersSaved }) {
  return (
    <div role="status" className="space-y-1 text-sm">
      <p>
        ✓ 已更新 {r.changed} 顆電錶。
        {r.flagged > 0 && `依新的額定值，${r.flagged.toLocaleString()} 個區間變成待處理異常。`}
        {r.cleared > 0 && `${r.cleared.toLocaleString()} 個區間恢復正常。`}
      </p>
      {r.balance.map((b) => {
        const odd = b.unmetered_pct !== null && (b.unmetered_pct < -2 || b.unmetered_pct > 50);
        return (
          <p key={b.parent_name} className={odd || b.no_data.length ? "text-amber-800 dark:text-amber-300" : ""}>
            {odd || b.no_data.length ? "◆ " : ""}
            {b.no_data.length ? `「${b.parent_name}」無法比對：${b.no_data.join("、")} 沒有 kWh 資料。`
              : b.unmetered_pct === null ? `「${b.parent_name}」的資料還不足以比對分錶。`
              : `「${b.parent_name}」下的 ${b.children} 顆分錶加總約為總錶的 ${fmtNum(100 - b.unmetered_pct, 0)}%${
                b.unmetered_pct < -2 ? "，分錶不應該比總錶多，請檢查上下層關係或倍率。"
                  : odd ? "，差距很大，請確認是否有漏放的分錶。" : "，看起來合理。"}`}
          </p>
        );
      })}
    </div>
  );
}
