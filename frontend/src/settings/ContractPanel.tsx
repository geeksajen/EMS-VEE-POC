import { Fragment, useCallback, useEffect, useState } from "react";
import { api } from "../api";
import { fmtNum } from "../theme";
import type { Contract, ContractSettings, TariffPlan } from "../types";

type NumKey = Exclude<keyof Contract, "plan">;

const FIELDS: { key: NumKey; label: (p: TariffPlan) => string; hint: string; empty: number | null }[] = [
  { key: "regular_kw", label: () => "經常契約 kW", hint: "必填，帳單上的「經常契約容量」", empty: null },
  { key: "semi_kw", label: (p) => (p === "HV2" ? "非夏月契約 kW" : "半尖峰契約 kW"), hint: "沒有就留空", empty: 0 },
  { key: "sat_kw", label: () => "週六半尖峰契約 kW", hint: "沒有就留空", empty: 0 },
  { key: "offpeak_kw", label: () => "離峰契約 kW", hint: "沒有就留空", empty: 0 },
  { key: "power_factor", label: () => "功率因數 %", hint: "帳單上的平均值；留空就不調整", empty: null },
  { key: "coefficient", label: () => "電價調整係數", hint: "部分行業適用；留空為 1，只乘流動電費", empty: 1 },
];

export default function ContractPanel({ canEdit, onChanged }: { canEdit: boolean; onChanged?: () => void }) {
  const [data, setData] = useState<ContractSettings | null>(null);
  const [editing, setEditing] = useState<string | null>(null);
  const [saved, setSaved] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => api.contracts().then(setData).catch((e) => setError(e.message)), []);
  useEffect(() => { load(); }, [load]);
  const done = (text: string) => {
    setEditing(null);
    setSaved(text);
    load();
    onChanged?.();
  };

  return (
    <section className="panel overflow-x-auto p-4">
      <h2 className="text-sm font-semibold">台電契約</h2>
      <p className="mb-2 text-xs text-slate-500 dark:text-slate-400">
        月報的電費試算會用到，請照電費單填寫。目前只支援高壓用戶{data && `，電價表：${data.tariff}`}。已鎖定的月份不受影響。
      </p>
      <p className="mb-2 text-xs text-slate-500 dark:text-slate-400">
        內建單價取自轉載台電電價表的公開資料，第一次使用請用<a className="underline" href="https://www.taipower.com.tw/media/05klpxyd/1140930_114%E5%B9%B410%E6%9C%88%E9%9B%BB%E5%83%B9%E5%85%AC%E5%91%8A.pdf" target="_blank" rel="noreferrer">台電公告</a>或電費單核對。
      </p>
      {error && <p role="alert" className="text-sm text-red-700 dark:text-red-300">⚠ {error}</p>}
      {saved && <p role="status" className="mb-2 text-sm">✓ {saved}</p>}
      {data?.meters.length === 0 && <p className="text-sm text-slate-500">還沒有電錶資料。</p>}
      {!!data?.meters.length && (
        <table className="w-full text-sm">
          <tbody>
            {data.meters.map((m) => (
              <Fragment key={m.meter_id}>
                <tr className="border-t border-slate-200 dark:border-slate-800">
                  <td className="py-2">{m.name} <span className="font-mono text-xs text-slate-500">{m.meter_id}</span></td>
                  <td className="py-2 pl-3">
                    {m.contract
                      ? `${data.plans[m.contract.plan]}，經常契約 ${fmtNum(m.contract.regular_kw, 0)} kW`
                      : <span className="text-slate-500 dark:text-slate-400">尚未設定</span>}
                  </td>
                  <td className="w-24 py-1.5 text-right">
                    {canEdit && (
                      <button className="btn btn-ghost !text-xs" aria-expanded={editing === m.meter_id} aria-label={`修改 ${m.name} 的契約`}
                        onClick={() => { setEditing(editing === m.meter_id ? null : m.meter_id); setSaved(null); }}>
                        {m.contract ? "修改" : "設定"}
                      </button>
                    )}
                  </td>
                </tr>
                {editing === m.meter_id && (
                  <tr>
                    <td colSpan={3} className="pb-3">
                      <ContractForm meterId={m.meter_id} contract={m.contract} plans={data.plans}
                        onCancel={() => setEditing(null)}
                        onSaved={() => done(`已儲存「${m.name}」的契約，月報的電費試算會使用新的設定。`)}
                        onRemoved={() => done(`已移除「${m.name}」的契約設定。`)} />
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

function ContractForm({ meterId, contract, plans, onCancel, onSaved, onRemoved }: {
  meterId: string;
  contract: Contract | null;
  plans: Record<TariffPlan, string>;
  onCancel: () => void;
  onSaved: () => void;
  onRemoved: () => void;
}) {
  const [plan, setPlan] = useState<TariffPlan>(contract?.plan ?? "HV3");
  const [text, setText] = useState(() => Object.fromEntries(FIELDS.map((f) => {
    const v = contract?.[f.key] ?? null;
    return [f.key, v === null || v === f.empty ? "" : String(v)];
  })) as Record<NumKey, string>);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const act = async (fn: () => Promise<unknown>, then: () => void) => {
    setBusy(true);
    setError(null);
    try {
      await fn();
      then();
    } catch (e) {
      setError((e as Error).message);
      setBusy(false);
    }
  };

  return (
    <form
      className="space-y-3 rounded-lg border border-slate-200 p-3 dark:border-slate-700"
      onSubmit={(e) => {
        e.preventDefault();
        const values = Object.fromEntries(FIELDS.map((f) => [f.key, text[f.key].trim() === "" ? f.empty : Number(text[f.key])]));
        act(() => api.saveContract(meterId, { plan, ...values } as Contract), onSaved);
      }}
    >
      <div>
        <label className="label" htmlFor="contract-plan">電價方案</label>
        <select id="contract-plan" className="field !w-auto" value={plan} onChange={(e) => setPlan(e.target.value as TariffPlan)}>
          {(Object.keys(plans) as TariffPlan[]).map((p) => <option key={p} value={p}>{plans[p]}</option>)}
        </select>
      </div>
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-6">
        {FIELDS.map((f) => (
          <div key={f.key}>
            <label className="label" htmlFor={`contract-${f.key}`}>{f.label(plan)}</label>
            <input id={`contract-${f.key}`} type="number" step="any" min={0} className="field" required={f.key === "regular_kw"}
              aria-describedby={`contract-hint-${f.key}`} value={text[f.key]} onChange={(e) => setText({ ...text, [f.key]: e.target.value })} />
            <p id={`contract-hint-${f.key}`} className="mt-1 text-xs text-slate-500 dark:text-slate-400">{f.hint}</p>
          </div>
        ))}
      </div>
      {error && <p role="alert" className="text-sm text-red-700 dark:text-red-300">⚠ {error}</p>}
      <div className="flex items-center gap-2">
        <button className="btn btn-primary" disabled={busy}>{busy ? "處理中…" : "儲存"}</button>
        <button type="button" className="btn btn-ghost" disabled={busy} onClick={onCancel}>取消</button>
        {contract && <button type="button" className="btn btn-danger ml-auto" disabled={busy} onClick={() => act(() => api.deleteContract(meterId), onRemoved)}>移除設定</button>}
      </div>
    </form>
  );
}
