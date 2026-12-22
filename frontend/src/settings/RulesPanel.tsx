import { Fragment, useCallback, useEffect, useState } from "react";
import { api } from "../api";
import type { MeterRules, RuleImpact, RuleSet } from "../types";

type Key = keyof RuleSet;

const FIELDS: { key: Key; label: string; hint: string; step: string }[] = [
  { key: "max_rated_kw", label: "額定 kW", hint: "超過就標記；留空表示未知，不檢查", step: "any" },
  { key: "flatline_min_intervals", label: "凍結值筆數", hint: "連續幾筆相同就標記；0 表示不檢查", step: "1" },
  { key: "spike_ratio", label: "尖峰倍數", hint: "斷線後第一筆 kW 超過平常幾倍就標記", step: "any" },
  { key: "kwh_range_tolerance", label: "kWh 容許倍數", hint: "區間電量可到額定的幾倍", step: "any" },
  { key: "max_linear_intervals", label: "線性內插上限", hint: "幾筆以內用線性內插，更長用同類日", step: "1" },
];

const plain = (r: RuleSet) => Object.fromEntries(FIELDS.map((f) => [f.key, r[f.key]])) as unknown as RuleSet;

function impactText(i: RuleImpact): string {
  const parts = [
    i.flagged && `${i.flagged.toLocaleString()} 個正常區間會變成待處理異常`,
    i.cleared && `${i.cleared.toLocaleString()} 個異常或推估區間會恢復原始值`,
    i.reclassified && `${i.reclassified.toLocaleString()} 個區間只改變異常類型`,
  ].filter(Boolean);
  return `${parts.join("；") || "現有資料不受影響"}。${
    i.protected ? `另有 ${i.protected.toLocaleString()} 個區間因人工決定、補傳比對或月結而維持不變。` : ""}`;
}

export default function RulesPanel({ canEdit, onChanged }: { canEdit: boolean; onChanged: () => void }) {
  const [data, setData] = useState<Awaited<ReturnType<typeof api.rules>> | null>(null);
  const [editing, setEditing] = useState<string | null>(null);
  const [saved, setSaved] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => api.rules().then(setData).catch((e) => setError(e.message)), []);
  useEffect(() => { load(); }, [load]);

  return (
    <section className="panel overflow-x-auto p-4">
      <h2 className="text-sm font-semibold">各電錶的判斷規則</h2>
      <p className="mb-2 text-xs text-slate-500 dark:text-slate-400">淺色數字是預設值，粗體是這顆電錶自己的設定。</p>
      {error && <p role="alert" className="text-sm text-red-700 dark:text-red-300">⚠ {error}</p>}
      {saved && <p role="status" className="mb-2 text-sm">✓ {saved}</p>}
      {data && (
        <table className="w-full text-sm">
          <thead className="text-right text-xs text-slate-500 dark:text-slate-400">
            <tr>
              <th className="py-1.5 text-left font-medium">電錶</th>
              {FIELDS.map((f) => <th key={f.key} className="py-1.5 pl-3 font-medium" title={f.hint}>{f.label}</th>)}
              <th className="w-24" />
            </tr>
          </thead>
          <tbody>
            {data.meters.map((m) => (
              <Fragment key={m.meter_id}>
                <tr className="border-t border-slate-200 dark:border-slate-800">
                  <td className="py-2">{m.name} <span className="font-mono text-xs text-slate-500">{m.meter_id}</span></td>
                  {FIELDS.map(({ key }) => (
                    <td key={key} className="py-2 pl-3 text-right tabular-nums">
                      {key === "max_rated_kw" ? m.max_rated_kw ?? <span className="text-slate-500 dark:text-slate-400">未知</span>
                        : m[key] !== null ? <b>{key === "flatline_min_intervals" && m[key] === 0 ? "不檢查" : m[key]}</b>
                        : <span className="text-slate-500 dark:text-slate-400">{data.defaults[key]}</span>}
                    </td>
                  ))}
                  <td className="py-1.5 text-right">
                    {canEdit && (
                      <button className="btn btn-ghost !text-xs" aria-expanded={editing === m.meter_id} aria-label={`修改 ${m.name} 的規則`}
                        onClick={() => { setEditing(editing === m.meter_id ? null : m.meter_id); setSaved(null); }}>
                        修改
                      </button>
                    )}
                  </td>
                </tr>
                {editing === m.meter_id && (
                  <tr>
                    <td colSpan={FIELDS.length + 2} className="pb-3">
                      <RuleForm
                        meter={m}
                        defaults={data.defaults}
                        onCancel={() => setEditing(null)}
                        onSaved={(r) => {
                          setEditing(null);
                          const n = r.flagged + r.cleared + r.reclassified;
                          setSaved(`已更新「${m.name}」的規則，${n ? `重新判斷了 ${n.toLocaleString()} 個區間` : "現有資料沒有改變"}。`);
                          load();
                          onChanged();
                        }}
                      />
                    </td>
                  </tr>
                )}
              </Fragment>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}

function RuleForm({ meter, defaults, onCancel, onSaved }: {
  meter: MeterRules;
  defaults: Omit<RuleSet, "max_rated_kw">;
  onCancel: () => void;
  onSaved: (r: RuleImpact) => void;
}) {
  const [text, setText] = useState<Record<Key, string>>(
    () => Object.fromEntries(FIELDS.map((f) => [f.key, meter[f.key]?.toString() ?? ""])) as Record<Key, string>,
  );
  const [impact, setImpact] = useState<RuleImpact | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const rules = Object.fromEntries(FIELDS.map((f) => [f.key, text[f.key].trim() === "" ? null : Number(text[f.key])])) as unknown as RuleSet;
  const changed = JSON.stringify(rules) !== JSON.stringify(plain(meter));

  const act = async (fn: () => Promise<void>) => {
    setBusy(true);
    setError(null);
    try {
      await fn();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <form
      className="space-y-3 rounded-lg border border-slate-200 p-3 dark:border-slate-700"
      onSubmit={(e) => {
        e.preventDefault();
        act(async () => {
          if (impact) onSaved(await api.saveRules(meter.meter_id, rules));
          else setImpact(await api.previewRules(meter.meter_id, rules));
        });
      }}
    >
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
        {FIELDS.map((f) => (
          <div key={f.key}>
            <label className="label" htmlFor={`rule-${f.key}`}>{f.label}</label>
            <input
              id={`rule-${f.key}`} type="number" step={f.step} min={0} className="field" value={text[f.key]} aria-describedby={`hint-${f.key}`}
              placeholder={f.key === "max_rated_kw" ? "未知" : `預設 ${defaults[f.key]}`}
              onChange={(e) => { setText({ ...text, [f.key]: e.target.value }); setImpact(null); }}
            />
            <p id={`hint-${f.key}`} className="mt-1 text-xs text-slate-500 dark:text-slate-400">{f.hint}</p>
          </div>
        ))}
      </div>
      {impact && <p role="status" className="text-sm"><b>儲存後：</b>{impactText(impact)}</p>}
      {error && <p role="alert" className="text-sm text-red-700 dark:text-red-300">⚠ {error}</p>}
      <div className="flex items-center gap-2">
        <button className="btn btn-primary" disabled={busy || !changed}>{busy ? "計算中…" : impact ? "儲存並套用" : "預覽影響"}</button>
        <button type="button" className="btn btn-ghost" disabled={busy} onClick={onCancel}>取消</button>
      </div>
    </form>
  );
}
