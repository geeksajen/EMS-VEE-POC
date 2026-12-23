import { fmtNum } from "../theme";
import type { Bill } from "../types";

const num = "py-1.5 pl-3 text-right tabular-nums";

export default function BillPanel({ bill: b }: { bill: Bill }) {
  const seasons = new Set(b.lines.map((l) => l.season)).size;
  const saving = b.total - b.other_total;
  return (
    <section className="panel print-keep space-y-3 p-4">
      <div>
        <h3 className="text-sm font-semibold">電費試算：{b.name}</h3>
        <p className="text-xs text-slate-500 dark:text-slate-400">
          {b.plan_label}，經常契約 {fmtNum(b.regular_kw, 0)} kW{b.assumed && "（假設）"}，本月最高需量 {fmtNum(b.peak_kw, 1)} kW。電價表：{b.tariff}。
        </p>
      </div>
      <div className="flex flex-wrap items-baseline gap-x-8 gap-y-2">
        <div>
          <div className="text-xs text-slate-500 dark:text-slate-400">估計電費（含稅）</div>
          <div className="num text-4xl">{fmtNum(b.total, 0)} <span className="text-base font-normal">元</span></div>
        </div>
        <div>
          <div className="text-xs text-slate-500 dark:text-slate-400">平均每度</div>
          <div className="num text-2xl">{fmtNum(b.average, 2)} <span className="text-sm font-normal">元</span></div>
        </div>
        <div>
          <div className="text-xs text-slate-500 dark:text-slate-400">超約附加費</div>
          <div className="num text-2xl">{fmtNum(b.over, 0)} <span className="text-sm font-normal">元</span></div>
        </div>
      </div>
      <div className="overflow-x-auto">
        <table className="w-full max-w-4xl text-sm">
          <thead className="text-right text-xs text-slate-500 dark:text-slate-400">
            <tr>{["項目", "數量", "單價（元）", "金額（元）"].map((h, i) => <th key={h} className={`py-1.5 font-medium ${i ? "pl-3" : "text-left"}`}>{h}</th>)}</tr>
          </thead>
          <tbody>
            {b.lines.map((l, i) => (
              <tr key={i} className="border-t border-slate-200 dark:border-slate-800">
                <td className="py-1.5">
                  {l.label}
                  {seasons > 1 && <span className="text-xs text-slate-500 dark:text-slate-400">（{l.season}{l.unit === "kW" && `，占 ${fmtNum(l.share * 100, 0)}% 天數`}）</span>}
                </td>
                <td className={num}>{fmtNum(l.quantity, l.unit === "kW" ? 1 : 0)} {l.unit}</td>
                <td className={num}>{fmtNum(l.rate, 2)}</td>
                <td className={num}>{fmtNum(l.amount, 0)}</td>
              </tr>
            ))}
            {b.power_factor_amount !== 0 && (
              <tr className="border-t border-slate-200 dark:border-slate-800">
                <td className="py-1.5">功率因數調整（{b.power_factor_pct}%）</td><td /><td />
                <td className={num}>{fmtNum(b.power_factor_amount, 0)}</td>
              </tr>
            )}
            <tr className="border-t border-slate-300 font-semibold dark:border-slate-700">
              <td className="py-1.5">合計</td><td className={num}>{fmtNum(b.kwh, 0)} kWh</td><td />
              <td className={num}>{fmtNum(b.total, 0)}</td>
            </tr>
          </tbody>
        </table>
      </div>
      <p className="text-sm">
        同樣的用電與契約容量改用{b.other_plan}，估計 {fmtNum(b.other_total, 0)} 元，
        {saving === 0 ? "金額相同" : <>{saving > 0 ? "少" : "多"} <b>{fmtNum(Math.abs(saving), 0)} 元</b></>}。
      </p>
      <ul className="list-disc space-y-0.5 pl-5 text-xs text-slate-600 dark:text-slate-300">
        {b.notes.map((n) => <li key={n}>{n}。</li>)}
        <li>這是以日曆月計算的估計值，實際金額以台電帳單為準。</li>
      </ul>
    </section>
  );
}
