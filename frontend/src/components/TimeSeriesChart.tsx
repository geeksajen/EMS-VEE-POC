import * as echarts from "echarts";
import { useEffect, useMemo, useRef } from "react";
import { FLAG_LABEL, STATUS_COLORS, STATUS_ICON, STATUS_LABEL, fmtNum, fmtTime } from "../theme";
import type { FocusRequest, Selection, TelemetryPoint, TelemetrySeries, VeeStatus } from "../types";

export interface Layers {
  raw: boolean;
  effective: boolean;
  unresolved: boolean;
  limit: boolean;
}

interface Props {
  series: TelemetrySeries | null;
  dark: boolean;
  layers: Layers;
  selection: Selection | null;
  brushMode: boolean;
  focus: FocusRequest | null;
  onSelect: (sel: Selection | null) => void;
}

const STEP = 15 * 60 * 1000;
const LINE_STATUSES: VeeStatus[] = ["RAW_VALID", "ESTIMATED", "EDITED"];

function quantile(sorted: number[], q: number): number {
  if (!sorted.length) return 0;
  const pos = (sorted.length - 1) * q;
  const lo = Math.floor(pos);
  const hi = Math.ceil(pos);
  return sorted[lo] + (sorted[hi] - sorted[lo]) * (pos - lo);
}

/** Robust y-range so a -480 000 kWh rollover doesn't flatten the whole chart. */
function computeScale(points: TelemetryPoint[], limit: number | null) {
  const eff = points.map((p) => p.value).filter((v): v is number => v !== null);
  const raw = points.map((p) => p.raw_value).filter((v): v is number => v !== null);
  const ref = quantile([...(eff.length ? eff : raw)].sort((a, b) => a - b), 0.95) || 1;
  const hiCap = Math.max(5 * ref, (limit ?? 0) * 1.6);
  const loCap = -0.5 * ref;
  const inScale = (v: number) => v >= loCap && v <= hiCap;
  const cands = [...eff, ...raw.filter(inScale)];
  if (limit !== null) cands.push(limit);
  let max = Math.max(...cands, 0);
  let min = Math.min(...cands, 0);
  max = max * 1.08;
  min = min < 0 ? min * 1.08 : 0;
  return { min, max, inScale };
}

function runs<T>(items: T[], pred: (x: T) => boolean): [number, number][] {
  const out: [number, number][] = [];
  let s = -1;
  items.forEach((x, i) => {
    if (pred(x)) {
      if (s < 0) s = i;
    } else if (s >= 0) {
      out.push([s, i - 1]);
      s = -1;
    }
  });
  if (s >= 0) out.push([s, items.length - 1]);
  return out;
}

export default function TimeSeriesChart({ series, dark, layers, selection, brushMode, focus, onSelect }: Props) {
  const elRef = useRef<HTMLDivElement>(null);
  const chartRef = useRef<echarts.ECharts | null>(null);
  const zoomRef = useRef<{ start: number; end: number } | null>(null);
  const appliedFocusKey = useRef<number | null>(null);
  const latest = useRef({ points: [] as TelemetryPoint[], times: [] as number[], onSelect, brushMode, selection });

  const points = series?.points ?? [];
  const times = useMemo(() => points.map((p) => new Date(p.time).getTime()), [points]);
  latest.current = { points, times, onSelect, brushMode, selection };

  // ---- init once ------------------------------------------------------------
  useEffect(() => {
    const chart = echarts.init(elRef.current!, undefined, { renderer: "canvas" });
    chartRef.current = chart;
    const ro = new ResizeObserver(() => chart.resize());
    ro.observe(elRef.current!);

    chart.on("datazoom", () => {
      const dz = (chart.getOption().dataZoom as { startValue?: number; endValue?: number }[] | undefined)?.[0];
      if (dz?.startValue !== undefined && dz?.endValue !== undefined)
        zoomRef.current = { start: dz.startValue, end: dz.endValue };
    });

    chart.on("brushEnd", (params: unknown) => {
      const areas = (params as { areas?: { coordRange: [number, number] }[] }).areas;
      const range = areas?.[0]?.coordRange;
      if (!range) return;
      const { points: pts, times: ts, onSelect: cb } = latest.current;
      const idx = ts.map((t, i) => [t, i] as const).filter(([t]) => t >= range[0] && t <= range[1]);
      chart.dispatchAction({ type: "brush", areas: [] });
      if (!idx.length) return cb(null);
      cb({ start: pts[idx[0][1]].time, end: pts[idx[idx.length - 1][1]].time });
    });

    chart.getZr().on("click", (e) => {
      const { points: pts, times: ts, onSelect: cb, brushMode: bm, selection: sel } = latest.current;
      if (bm || !pts.length) return;
      const px: [number, number] = [e.offsetX, e.offsetY];
      if (!chart.containPixel("grid", px)) return;
      const [xv] = chart.convertFromPixel({ gridIndex: 0 }, px) as number[];
      const i = Math.min(pts.length - 1, Math.max(0, Math.round((xv - ts[0]) / STEP)));
      const shift = (e.event as MouseEvent | undefined)?.shiftKey;
      if (shift && sel) {
        const all = [sel.start, sel.end, pts[i].time].map((t) => new Date(t).getTime());
        const lo = Math.min(...all);
        const hi = Math.max(...all);
        cb({ start: pts[ts.indexOf(lo)].time, end: pts[ts.indexOf(hi)].time });
      } else {
        cb({ start: pts[i].time, end: pts[i].time });
      }
    });

    return () => {
      ro.disconnect();
      chart.dispose();
      chartRef.current = null;
    };
  }, []);

  // ---- (re)build option -----------------------------------------------------
  useEffect(() => {
    const chart = chartRef.current;
    if (!chart || !series) return;
    const C = STATUS_COLORS[dark ? "dark" : "light"];
    const ink = dark ? "#9d938d" : "#6b625d";
    const inkStrong = dark ? "#e3ddd8" : "#2a221e";
    const grid = dark ? "#2a221e" : "#ebe6e2";
    const surface = dark ? "#1c1512" : "#ffffff";
    const isKw = series.metric_type === "kW_demand";
    const rated = series.meter.max_rated_kw;
    const limit = layers.limit && rated !== null ? (isKw ? rated : rated * 0.25) : null;
    const { min, max, inScale } = computeScale(points, limit);
    const unit = series.unit;

    const s: echarts.SeriesOption[] = [];

    // Selection band
    if (selection) {
      s.push({
        id: "selection",
        type: "line",
        data: [],
        silent: true,
        markArea: {
          silent: true,
          itemStyle: { color: dark ? "rgba(244,239,236,0.14)" : "rgba(11,11,11,0.07)", borderColor: "#6b625d", borderWidth: 1 },
          data: [[{ xAxis: new Date(selection.start).getTime() - STEP / 2 }, { xAxis: new Date(selection.end).getTime() + STEP / 2 }]],
        },
      });
    }

    // Unresolved shading (covers missing intervals that have no value to draw)
    if (layers.unresolved) {
      const failedRuns = runs(points, (p) => p.vee_status === "FAILED_UNRESOLVED");
      s.push({
        id: "failed-area",
        type: "line",
        data: [],
        silent: true,
        markArea: {
          silent: true,
          itemStyle: { color: dark ? "rgba(239,68,68,0.12)" : "rgba(220,38,38,0.07)" },
          data: failedRuns.map(([a, b]) => [{ xAxis: times[a] - STEP / 2 }, { xAxis: times[b] + STEP / 2 }]),
        },
      });
    }

    if (layers.raw) {
      s.push({
        id: "raw",
        name: "原始資料",
        type: "line",
        showSymbol: false,
        connectNulls: false,
        lineStyle: { color: C.RAW, width: 1.5, type: "dashed" },
        itemStyle: { color: C.RAW },
        data: points.map((p, i) => [times[i], p.raw_value !== null && inScale(p.raw_value) ? p.raw_value : null]),
        z: 2,
      });
    }

    if (layers.effective) {
      LINE_STATUSES.forEach((status, k) => {
        s.push({
          id: `eff-${status}`,
          name: `生效值・${STATUS_LABEL[status]}`,
          type: "line",
          showSymbol: status !== "RAW_VALID",
          symbol: "circle",
          symbolSize: 4,
          connectNulls: false,
          lineStyle: { color: C[status], width: 2 },
          itemStyle: { color: C[status] },
          // include the neighbouring point so each coloured run joins the line around it
          data: points.map((p, i) => {
            const on =
              p.vee_status === status ||
              points[i - 1]?.vee_status === status ||
              points[i + 1]?.vee_status === status;
            return [times[i], on && p.value !== null ? p.value : null];
          }),
          z: 3 + k,
        });
      });
    }

    if (layers.unresolved) {
      s.push({
        id: "failed-points",
        name: "未解決異常",
        type: "scatter",
        symbol: "triangle",
        symbolSize: 10,
        itemStyle: { color: C.FAILED_UNRESOLVED, borderColor: surface, borderWidth: 1.5 },
        data: points
          .map((p, i) => [times[i], p.raw_value, p.vee_status] as const)
          .filter(([, v, st]) => st === "FAILED_UNRESOLVED" && v !== null && inScale(v))
          .map(([t, v]) => [t, v]),
        z: 10,
      });
      const outliers = points
        .map((p, i) => ({ t: times[i], v: p.raw_value }))
        .filter((o): o is { t: number; v: number } => o.v !== null && !inScale(o.v));
      s.push({
        id: "out-of-scale",
        name: "超出刻度",
        type: "scatter",
        symbol: "pin",
        symbolSize: 22,
        itemStyle: { color: C.FAILED_UNRESOLVED, borderColor: surface, borderWidth: 1.5 },
        label: {
          show: true,
          color: inkStrong,
          fontSize: 11,
          formatter: (prm: { data: unknown }) => {
            const v = (prm.data as [number, number, number])[2];
            return `${v < 0 ? "↓" : "↑"} 原始 ${fmtNum(v, 0)}`;
          },
          position: "right",
        },
        data: outliers.map((o) => [o.t, o.v < 0 ? min : max, o.v]),
        z: 11,
      });
    }

    if (limit !== null) {
      s.push({
        id: "limit",
        type: "line",
        data: [],
        silent: true,
        markLine: {
          silent: true,
          symbol: "none",
          lineStyle: { color: C.FAILED_UNRESOLVED, type: [6, 4], width: 1, opacity: 0.6 },
          label: { color: ink, formatter: `額定上限 ${fmtNum(limit, 1)} ${isKw ? "kW" : "kWh"}`, position: "insideEndTop" },
          data: [{ yAxis: limit }],
        },
      });
    }

    const index = new Map(times.map((t, i) => [t, i]));
    const tooltipFormatter = (params: unknown) => {
      const arr = params as { axisValue: number }[];
      const i = index.get(arr[0]?.axisValue);
      if (i === undefined) return "";
      const p = points[i];
      const row = (k: string, v: string) =>
        `<div style="display:flex;justify-content:space-between;gap:16px"><span style="color:${ink}">${k}</span><span>${v}</span></div>`;
      const flags = p.flags.map((f) => FLAG_LABEL[f] ?? f).join("、") || "—";
      return [
        `<div style="font-weight:600;margin-bottom:4px">${fmtTime(p.time)}</div>`,
        row("原始值", `${fmtNum(p.raw_value, 3)} ${unit}`),
        p.raw_register !== null ? row("電度暫存器", `${fmtNum(p.raw_register, 1)} kWh`) : "",
        row("生效值", `${fmtNum(p.value, 3)} ${unit}`),
        row(
          "狀態",
          `<span style="color:${C[p.vee_status]}">${STATUS_ICON[p.vee_status]}</span> ${STATUS_LABEL[p.vee_status]}`,
        ),
        row("品質旗標", flags),
        row("版本", `v${p.version}`),
      ].join("");
    };

    // zoom window: a new focus request wins, otherwise keep what the user had
    let zoom = zoomRef.current;
    if (focus && focus.key !== appliedFocusKey.current) {
      zoom = { start: focus.start, end: focus.end };
      appliedFocusKey.current = focus.key;
      zoomRef.current = zoom;
    }

    chart.setOption(
      {
        animation: false,
        backgroundColor: "transparent",
        textStyle: { fontFamily: "'Instrument Sans', 'Noto Sans TC', system-ui, sans-serif" },
        grid: { left: 64, right: 28, top: 28, bottom: 72 },
        tooltip: {
          trigger: "axis",
          axisPointer: { type: "line", lineStyle: { color: ink, type: "solid", width: 1 } },
          backgroundColor: surface,
          borderColor: dark ? "#3a312c" : "#e3ddd8",
          textStyle: { color: inkStrong, fontSize: 12 },
          extraCssText: "box-shadow:0 4px 16px rgba(0,0,0,.12);border-radius:8px;min-width:220px",
          formatter: tooltipFormatter,
        },
        legend: { show: false },
        xAxis: {
          type: "time",
          axisLine: { lineStyle: { color: grid } },
          axisTick: { show: false },
          axisLabel: { color: ink, hideOverlap: true, formatter: (v: number) => fmtTime(v).replace(" ", "\n") },
          splitLine: { show: false },
        },
        yAxis: {
          type: "value",
          name: unit,
          nameTextStyle: { color: ink, align: "left" },
          min,
          max,
          axisLabel: { color: ink, formatter: (v: number) => fmtNum(v, 0) },
          splitLine: { lineStyle: { color: grid, type: "dashed" } },
        },
        dataZoom: [
          { id: "dz-inside", type: "inside", xAxisIndex: 0, filterMode: "none", ...(zoom ? { startValue: zoom.start, endValue: zoom.end } : {}) },
          {
            id: "dz-slider",
            type: "slider",
            xAxisIndex: 0,
            filterMode: "none",
            height: 22,
            bottom: 12,
            borderColor: grid,
            textStyle: { color: ink },
            labelFormatter: (v: number) => fmtTime(v),
            ...(zoom ? { startValue: zoom.start, endValue: zoom.end } : {}),
          },
        ],
        brush: {
          xAxisIndex: 0,
          brushType: "lineX",
          brushMode: "single",
          transformable: false,
          throttleType: "debounce",
          throttleDelay: 150,
          brushStyle: { color: "rgba(11,11,11,0.08)", borderColor: "#6b625d", borderWidth: 1 },
        },
        series: s,
      },
      { replaceMerge: ["series"] },
    );
    applyBrushCursor(chart, brushMode);
  }, [series, points, times, dark, layers, selection, focus, brushMode]);

  return <div ref={elRef} className="h-full w-full" />;
}

function applyBrushCursor(chart: echarts.ECharts, on: boolean) {
  chart.dispatchAction({
    type: "takeGlobalCursor",
    key: "brush",
    brushOption: on ? { brushType: "lineX", brushMode: "single" } : { brushType: false },
  });
}
