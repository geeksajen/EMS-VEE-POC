import type * as echarts from "echarts";
import { useMemo } from "react";
import { useEChart } from "../health/useEChart";
import { STATUS_COLORS, fmtNum } from "../theme";
import type { ReportDay } from "../types";

const PARTS = [
  { key: "measured", label: "實測", color: "RAW_VALID" },
  { key: "estimated", label: "推估", color: "ESTIMATED" },
  { key: "edited", label: "人工編輯", color: "EDITED" },
] as const;

/** Daily kWh of one meter, stacked by where the value comes from. */
export default function DailyChart({ days, dark }: { days: ReportDay[]; dark: boolean }) {
  const option = useMemo<echarts.EChartsOption>(() => {
    const ink = dark ? "#9d938d" : "#6b625d";
    const strong = dark ? "#e3ddd8" : "#2a221e";
    const grid = dark ? "#2a221e" : "#ebe6e2";
    const surface = dark ? "#1c1512" : "#ffffff";
    const C = STATUS_COLORS[dark ? "dark" : "light"];
    const used = PARTS.filter((p) => p.key === "measured" || days.some((d) => d[p.key] !== 0));
    const top = days.map((d) => used.reduce((k, p, i) => (d[p.key] > 0 ? i : k), 0));
    return {
      animation: false,
      grid: { left: 64, right: 16, top: used.length > 1 ? 36 : 24, bottom: 28 },
      legend: used.length > 1 ? { top: 0, right: 0, itemWidth: 10, itemHeight: 10, textStyle: { color: ink } } : undefined,
      tooltip: {
        trigger: "axis",
        axisPointer: { type: "shadow", shadowStyle: { color: dark ? "rgba(157,147,141,0.12)" : "rgba(107,98,93,0.08)" } },
        backgroundColor: surface,
        borderColor: dark ? "#3a312c" : "#e3ddd8",
        textStyle: { color: strong, fontSize: 12 },
        formatter: (ps: unknown) => {
          const d = days[(ps as { dataIndex: number }[])[0].dataIndex];
          const lines = used.map((p) => `<span style="display:inline-block;width:8px;height:8px;border-radius:2px;background:${C[p.color]}"></span> ${p.label} ${fmtNum(d[p.key], 1)}`);
          return [d.date, `<b>${fmtNum(d.measured + d.estimated + d.edited, 1)} kWh</b>`, ...lines,
            ...(d.unresolved_points ? [`▲ 未處理 ${d.unresolved_points} 個區間，未計入`] : [])].join("<br/>");
        },
      },
      xAxis: {
        type: "category",
        data: days.map((d) => String(Number(d.date.slice(8)))),
        axisLabel: { color: ink, fontSize: 11 },
        axisLine: { lineStyle: { color: grid } },
        axisTick: { show: false },
      },
      yAxis: {
        type: "value",
        name: "kWh",
        nameTextStyle: { color: ink },
        axisLabel: { color: ink },
        splitLine: { lineStyle: { color: grid } },
      },
      series: used.map((p, i) => ({
        name: p.label,
        type: "bar" as const,
        stack: "kwh",
        barMaxWidth: 24,
        color: C[p.color],
        data: days.map((d, k) => ({
          value: d[p.key],
          itemStyle: { borderRadius: top[k] === i ? [4, 4, 0, 0] : 0, borderColor: surface, borderWidth: used.length > 1 && d[p.key] > 0 ? 1 : 0 },
        })),
      })),
    };
  }, [days, dark]);
  const ref = useEChart(option);
  return <div ref={ref} className="h-64 w-full" role="img" aria-label="每日用電量長條圖，數值見下方表格" />;
}
