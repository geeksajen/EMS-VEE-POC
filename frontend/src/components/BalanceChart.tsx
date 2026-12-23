import type * as echarts from "echarts";
import { useMemo } from "react";
import { useEChart } from "../health/useEChart";
import { fmtNum } from "../theme";
import type { BalanceDay, BalanceEvent } from "../types";

const DAYS_SHOWN = 60;
/** a wrong unit can be a factor of 1000: keep the usual level readable */
const clamp = (v: number | null) => (v === null ? null : Math.max(-100, Math.min(100, v)));

/** Unmetered share per day against its usual level. */
export default function BalanceChart({ days, event, dark }: { days: BalanceDay[]; event: BalanceEvent | null; dark: boolean }) {
  const option = useMemo<echarts.EChartsOption>(() => {
    const ink = dark ? "#9d938d" : "#6b625d";
    const strong = dark ? "#e3ddd8" : "#2a221e";
    const grid = dark ? "#2a221e" : "#ebe6e2";
    const surface = dark ? "#1c1512" : "#ffffff";
    const line = dark ? "#3b82f6" : "#2563eb";
    const bad = dark ? "#ef4444" : "#dc2626";
    const at = event ? days.findIndex((d) => d.date === event.end_day) : days.length - 1;
    const last = Math.min(days.length - 1, at + 10);
    const mark = (status: BalanceDay["status"]) =>
      days.map((d) => (d.status !== status ? null : clamp(d.unmetered_pct ?? 0)));
    return {
      animation: false,
      grid: { left: 52, right: 16, top: 36, bottom: 64 },
      legend: { top: 0, right: 0, textStyle: { color: ink }, data: ["未計量比例", "平常的比例", "不平衡", "已說明"] },
      tooltip: {
        trigger: "axis",
        backgroundColor: surface,
        borderColor: dark ? "#3a312c" : "#e3ddd8",
        textStyle: { color: strong, fontSize: 12 },
        formatter: (ps: unknown) => {
          const d = days[(ps as { dataIndex: number }[])[0].dataIndex];
          if (d.status === "INSUFFICIENT") return `${d.date}<br/>資料不足，沒有比對`;
          return [
            d.date + (d.day_off ? "（假日）" : ""),
            d.unmetered_pct === null ? "總錶用電量為 0" : `未計量 <b>${fmtNum(d.unmetered_pct, 1)}%</b>，平常 ${fmtNum(d.baseline_pct, 1)}%`,
            `總錶 ${fmtNum(d.main_kwh, 0)} kWh`,
            `分錶加總 ${fmtNum(d.sub_kwh, 0)} kWh`,
          ].join("<br/>");
        },
      },
      dataZoom: [{
        type: "slider", height: 18, bottom: 8, brushSelect: false, borderColor: grid, textStyle: { color: ink },
        startValue: Math.max(0, last - DAYS_SHOWN + 1), endValue: last,
      }],
      xAxis: {
        type: "category",
        data: days.map((d) => d.date.slice(5).replace("-", "/")),
        axisLabel: { color: ink, fontSize: 11 },
        axisLine: { onZero: false, lineStyle: { color: grid } },
        axisTick: { show: false },
      },
      yAxis: {
        type: "value",
        axisLabel: { color: ink, formatter: "{value}%" },
        splitLine: { lineStyle: { color: grid } },
      },
      series: [
        {
          name: "平常的比例", type: "line", data: days.map((d) => d.baseline_pct), symbol: "none", color: ink,
          lineStyle: { color: ink, width: 1.5, type: "dashed" },
          markArea: event
            ? {
                silent: true,
                itemStyle: { color: dark ? "rgba(157,147,141,0.16)" : "rgba(107,98,93,0.10)" },
                data: [[{ xAxis: days.findIndex((d) => d.date === event.start_day) }, { xAxis: at }]],
              }
            : undefined,
        },
        {
          name: "未計量比例", type: "line", data: days.map((d) => clamp(d.unmetered_pct)), color: line,
          symbol: "circle", symbolSize: 5, lineStyle: { width: 2 },
        },
        { name: "不平衡", type: "scatter", data: mark("OPEN"), symbol: "triangle", symbolSize: 12, color: bad, itemStyle: { borderColor: surface, borderWidth: 1.5 }, z: 5 },
        { name: "已說明", type: "scatter", data: mark("EXPLAINED"), symbol: "diamond", symbolSize: 11, color: ink, itemStyle: { borderColor: surface, borderWidth: 1.5 }, z: 5 },
      ],
    };
  }, [days, event, dark]);
  const ref = useEChart(option);
  return <div ref={ref} className="h-72 w-full" role="img" aria-label="每日未計量比例折線圖，數值見下方表格" />;
}
