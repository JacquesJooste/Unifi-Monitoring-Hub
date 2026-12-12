import { useEffect, useRef } from "react";
import * as echarts from "echarts/core";
import { BarChart, GaugeChart, LineChart, PieChart } from "echarts/charts";
import { GridComponent, LegendComponent, TooltipComponent } from "echarts/components";
import { CanvasRenderer } from "echarts/renderers";
import { cssVar, num } from "../format";
import type { QueryResult, Widget } from "../types";

echarts.use([BarChart, GaugeChart, LineChart, PieChart, GridComponent, LegendComponent, TooltipComponent, CanvasRenderer]);

const SERIES = Array.from({ length: 8 }, (_, i) => `--series-${i + 1}`);

function palette() {
  return SERIES.map(cssVar);
}

/** Builds an ECharts option for a widget from its query result, styled from the design tokens. */
export function chartOption(widget: Widget, result: QueryResult): echarts.EChartsCoreOption {
  const text = cssVar("--ink-muted");
  const line = cssVar("--border");
  const unit = widget.options.unit ? ` ${widget.options.unit}` : "";
  const fmt = (v: number) => num(v, widget.options.decimals) + unit;
  const base = {
    color: palette(),
    textStyle: { fontFamily: cssVar("--font-sans"), color: text },
    grid: { left: 8, right: 16, top: 28, bottom: 8, containLabel: true },
    tooltip: { trigger: "axis", valueFormatter: (v: number) => (v == null ? "–" : fmt(v)), confine: true },
    legend: { type: "scroll", top: 0, textStyle: { color: text }, icon: "roundRect", itemWidth: 10, itemHeight: 10 },
    animationDuration: 300,
  };
  const axisCommon = { axisLine: { lineStyle: { color: line } }, axisLabel: { color: text }, splitLine: { lineStyle: { color: line } } };

  if (widget.type === "gauge") {
    const value = result.kind === "value" ? result.value : null;
    const min = widget.options.min ?? 0, max = widget.options.max ?? 100;
    return {
      ...base, legend: undefined, tooltip: undefined,
      series: [{
        type: "gauge", min, max, radius: "95%", center: ["50%", "60%"], startAngle: 200, endAngle: -20,
        progress: { show: true, width: 14, itemStyle: { color: cssVar("--accent") } },
        axisLine: { lineStyle: { width: 14, color: [[1, line]] } }, pointer: { show: false },
        axisTick: { show: false }, splitLine: { show: false }, axisLabel: { show: false }, anchor: { show: false },
        title: { show: false },
        detail: { valueAnimation: true, offsetCenter: [0, "0%"], fontSize: 26, fontWeight: 650, color: cssVar("--ink"), formatter: (v: number) => fmt(v) },
        data: [{ value: value ?? 0 }],
      }],
    };
  }

  const sev: Record<string, string> = { critical: cssVar("--critical"), warning: cssVar("--warning"), info: cssVar("--info") };
  if (result.kind === "timeseries") {
    const stacked = widget.type === "stacked_bar";
    const bar = widget.type === "bar" || stacked;
    return {
      ...base,
      xAxis: { type: "time", ...axisCommon, splitLine: { show: false } },
      yAxis: { type: "value", ...axisCommon, axisLabel: { color: text, formatter: (v: number) => num(v) } },
      series: result.series.map((s) => ({
        name: s.name, type: bar ? "bar" : "line", data: s.data, showSymbol: false, smooth: 0.2,
        stack: stacked || widget.type === "area" ? "total" : undefined,
        areaStyle: widget.type === "area" ? { opacity: 0.25 } : undefined, lineStyle: { width: 2 },
        barMaxWidth: 24, emphasis: { focus: "series" },
        itemStyle: sev[s.name] ? { color: sev[s.name] } : undefined,
      })),
    };
  }

  const rows = result.kind === "categories" ? result.rows : result.kind === "value" ? [{ key: widget.title || "Value", value: result.value }] : [];
  if (widget.type === "pie" || widget.type === "donut") {
    return {
      ...base, tooltip: { trigger: "item", valueFormatter: (v: number) => fmt(v) },
      legend: { ...base.legend, top: "bottom" },
      series: [{
        type: "pie", radius: widget.type === "donut" ? ["52%", "78%"] : "78%", center: ["50%", "45%"],
        itemStyle: { borderColor: cssVar("--surface"), borderWidth: 2 }, label: { show: false },
        data: rows.map((r) => ({ name: r.key, value: r.value, itemStyle: sev[r.key] ? { color: sev[r.key] } : undefined })),
      }],
    };
  }
  // Category bar chart (horizontal reads better for long labels).
  const ordered = [...rows].reverse();
  return {
    ...base, legend: undefined, tooltip: { ...base.tooltip, trigger: "axis", axisPointer: { type: "shadow" } },
    xAxis: { type: "value", ...axisCommon, axisLabel: { color: text, formatter: (v: number) => num(v) } },
    yAxis: { type: "category", data: ordered.map((r) => r.key), ...axisCommon, axisLabel: { color: text, width: 140, overflow: "truncate" } },
    series: [{ type: "bar", data: ordered.map((r) => r.value), barMaxWidth: 22, itemStyle: { borderRadius: [0, 4, 4, 0] } }],
  };
}

export function Chart({ option }: { option: echarts.EChartsCoreOption }) {
  const el = useRef<HTMLDivElement>(null);
  const chart = useRef<echarts.ECharts | null>(null);
  useEffect(() => {
    chart.current = echarts.init(el.current!, undefined, { renderer: "canvas" });
    const ro = new ResizeObserver(() => chart.current?.resize());
    ro.observe(el.current!);
    return () => { ro.disconnect(); chart.current?.dispose(); };
  }, []);
  useEffect(() => { chart.current?.setOption(option, true); }, [option]);
  return <div ref={el} style={{ width: "100%", height: "100%" }} />;
}
