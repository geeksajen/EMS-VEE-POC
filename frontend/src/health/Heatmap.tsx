import type * as echarts from "echarts";
import { useMemo } from "react";
import { METRIC_SHORT } from "./format";
import type { HcRun } from "./types";
import { useEChart } from "./useEChart";

/**
 * Meter-series x day matrix of "problem share" (flagged intervals / expected).
 * Magnitude -> one sequential hue (light = fine, dark = bad), piecewise so the
 * bands read as categories a reviewer can act on.
 */
const PIECES = [
  { min: 0, max: 0, label: "0%（正常）" },
  { min: 0.01, max: 2, label: "≤ 2%" },
  { min: 2.01, max: 10, label: "2–10%" },
  { min: 10.01, max: 50, label: "10–50%" },
  { min: 50.01, max: 100, label: "> 50%" },
];
const RAMP = {
  light: ["#f4f1ee", "#fed7aa", "#fb923c", "#ea580c", "#9a3412"],
  dark: ["#2a221e", "#7c2d12", "#c2410c", "#f97316", "#fdba74"],
};

export default function Heatmap({ run, dark }: { run: HcRun; dark: boolean }) {
  const hm = run.heatmap!;
  const rows = hm.rows;
  const option = useMemo<echarts.EChartsOption>(() => {
    const ink = dark ? "#9d938d" : "#6b625d";
    const strong = dark ? "#e3ddd8" : "#2a221e";
    const surface = dark ? "#1c1512" : "#ffffff";
    const data: [number, number, number | null][] = [];
    rows.forEach((r, y) => r.cells.forEach((c, x) => data.push([x, y, c.problem_pct])));
    return {
      animation: false,
      grid: { left: 150, right: 16, top: 8, bottom: 64 },
      graphic: [{ type: "text", left: 16, bottom: 8, style: { text: "每日異常區間比例", fill: ink, fontSize: 11 } }],
      tooltip: {
        backgroundColor: surface,
        borderColor: dark ? "#3a312c" : "#e3ddd8",
        textStyle: { color: strong, fontSize: 12 },
        formatter: (p: unknown) => {
          const [x, y] = (p as { data: [number, number] }).data;
          const r = rows[y];
          const c = r.cells[x];
          if (c.problem_pct === null) return `${r.meter_id} · ${hm.days[x]}<br/>無資料`;
          return `<b>${r.meter_id} ${r.meter_name} · ${METRIC_SHORT[r.metric_type]}</b><br/>${hm.days[x]}<br/>原始到達率 ${c.received_pct}%<br/>異常區間 ${c.flagged} 筆（${c.problem_pct}%）`;
        },
      },
      xAxis: {
        type: "category",
        data: hm.days.map((d) => d.slice(5).replace("-", "/")),
        axisLabel: { color: ink, fontSize: 11, interval: Math.max(0, Math.ceil(hm.days.length / 16) - 1) },
        axisLine: { show: false },
        axisTick: { show: false },
        splitArea: { show: false },
      },
      yAxis: {
        type: "category",
        inverse: true,
        data: rows.map((r) => `${r.meter_id} · ${METRIC_SHORT[r.metric_type]}`),
        axisLabel: { color: strong, fontSize: 11.5 },
        axisLine: { show: false },
        axisTick: { show: false },
      },
      visualMap: {
        type: "piecewise",
        pieces: PIECES.map((p, i) => ({ ...p, color: RAMP[dark ? "dark" : "light"][i] })),
        orient: "horizontal",
        left: 150,
        bottom: 8,
        itemWidth: 14,
        itemHeight: 10,
        itemGap: 14,
        showLabel: true,
        textStyle: { color: ink, fontSize: 11 },
        outOfRange: { color: dark ? "#3a312c" : "#e3ddd8" },
      },
      series: [
        {
          type: "heatmap",
          data,
          itemStyle: { borderColor: surface, borderWidth: 2, borderRadius: 3 },
          emphasis: { itemStyle: { borderColor: strong, borderWidth: 1 } },
        },
      ],
    };
  }, [rows, hm.days, dark]);
  const ref = useEChart(option);
  return <div ref={ref} style={{ height: rows.length * 24 + 80 }} className="w-full" />;
}
