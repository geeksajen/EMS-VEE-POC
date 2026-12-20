import type * as echarts from "echarts";
import { useMemo } from "react";
import type { Balance } from "./types";
import { useEChart } from "./useEChart";

/** Daily unmetered share (main − Σ subs) / main, with its baseline band. One series → no legend box. */
export default function BalanceChart({ b, dark }: { b: Balance; dark: boolean }) {
  const option = useMemo<echarts.EChartsOption>(() => {
    const ink = dark ? "#94a3b8" : "#64748b";
    const strong = dark ? "#e2e8f0" : "#1e293b";
    const grid = dark ? "#1e293b" : "#e5e7eb";
    const surface = dark ? "#0f172a" : "#ffffff";
    const line = dark ? "#3b82f6" : "#2563eb";
    const bad = dark ? "#ef4444" : "#dc2626";
    const base = b.baseline_pct;
    const days = b.days.map((d) => d.date.slice(5).replace("-", "/"));
    return {
      animation: false,
      grid: { left: 48, right: 24, top: 24, bottom: 32 },
      tooltip: {
        trigger: "axis",
        backgroundColor: surface,
        borderColor: dark ? "#334155" : "#e2e8f0",
        textStyle: { color: strong, fontSize: 12 },
        formatter: (ps: unknown) => {
          const i = (ps as { dataIndex: number }[])[0].dataIndex;
          const d = b.days[i];
          if (d.unmetered_pct === null)
            return `${d.date}<br/>資料不足，無法比對<br/><span style="color:${ink}">不足：${d.insufficient.join("、") || "—"}</span>`;
          return `${d.date}<br/>未計量比例 <b>${d.unmetered_pct}%</b><br/>基準 ${base}% ${d.flagged ? `<br/><span style="color:${bad}">▲ 偏離超過 ±${b.band_pp} 個百分點</span>` : ""}`;
        },
      },
      xAxis: {
        type: "category",
        data: days,
        axisLabel: { color: ink, fontSize: 11 },
        axisLine: { lineStyle: { color: grid } },
        axisTick: { show: false },
      },
      yAxis: {
        type: "value",
        name: "%",
        nameTextStyle: { color: ink },
        axisLabel: { color: ink, formatter: "{value}%" },
        splitLine: { lineStyle: { color: grid, type: "dashed" } },
      },
      series: [
        {
          type: "line",
          data: b.days.map((d) => d.unmetered_pct),
          connectNulls: false,
          symbol: "circle",
          symbolSize: 6,
          lineStyle: { color: line, width: 2 },
          itemStyle: { color: line },
          markArea:
            base === null
              ? undefined
              : {
                  silent: true,
                  itemStyle: { color: dark ? "rgba(148,163,184,0.10)" : "rgba(100,116,139,0.08)" },
                  data: [[{ yAxis: base - b.band_pp }, { yAxis: base + b.band_pp }]],
                },
          markLine:
            base === null
              ? undefined
              : {
                  silent: true,
                  symbol: "none",
                  lineStyle: { color: ink, type: "dashed", width: 1 },
                  label: { color: ink, formatter: `基準 ${base}%（± ${b.band_pp}pp）`, position: "insideEndTop" },
                  data: [{ yAxis: base }],
                },
        },
        {
          type: "scatter",
          data: b.days.map((d) => (d.flagged ? d.unmetered_pct : null)),
          symbol: "triangle",
          symbolSize: 11,
          itemStyle: { color: bad, borderColor: surface, borderWidth: 1.5 },
          z: 5,
        },
      ],
    };
  }, [b, dark]);
  const ref = useEChart(option);
  return <div ref={ref} className="h-60 w-full" />;
}
