import { useEffect, useMemo, useState } from "react";
import { post } from "../api";
import { num } from "../format";
import { Markdown } from "../markdown";
import type { QueryResult, Widget } from "../types";
import { Chart, chartOption } from "./Chart";
import { Spinner } from "./ui";

export function useWidgetData(widget: Widget, refreshKey: number) {
  const [result, setResult] = useState<QueryResult | null>(null);
  const [error, setError] = useState("");
  const key = JSON.stringify(widget.query);
  useEffect(() => {
    if (widget.type === "text" || !Object.keys(widget.query.queries || {}).length) return;
    let live = true;
    setError("");
    post<QueryResult>("/api/dashboards/query", widget.query)
      .then((r) => live && setResult(r))
      .catch((e) => live && setError(e.message));
    return () => { live = false; };
  }, [key, refreshKey, widget.type]); // eslint-disable-line react-hooks/exhaustive-deps
  return { result, error };
}

function level(widget: Widget, value: number | null): string {
  if (value == null) return "";
  let out = "";
  for (const t of [...(widget.options.thresholds || [])].sort((a, b) => a.value - b.value)) {
    if (value >= t.value) out = t.level;
  }
  return out;
}

export function WidgetBody({ widget, refreshKey }: { widget: Widget; refreshKey: number }) {
  const { result, error } = useWidgetData(widget, refreshKey);
  const option = useMemo(() => (result && !["stat", "table", "text"].includes(widget.type) ? chartOption(widget, result) : null), [result, widget]);

  if (widget.type === "text") return <Markdown text={widget.options.text || ""} />;
  if (!Object.keys(widget.query.queries || {}).length) return <div className="muted small">No query yet. Edit the widget to choose data.</div>;
  if (error) return <div className="error-text small">{error}</div>;
  if (!result) return <div style={{ display: "grid", placeItems: "center", height: "100%" }}><Spinner /></div>;

  if (widget.type === "stat") {
    const value = result.kind === "value" ? result.value
      : result.kind === "timeseries" ? (result.series[0]?.data.at(-1)?.[1] ?? null)
      : result.rows.reduce((s, r) => s + (r.value || 0), 0);
    const spark = result.kind === "timeseries" ? result.series[0]?.data : null;
    return (
      <div>
        <span className={`stat-value ${level(widget, value)}`}>{num(value, widget.options.decimals)}</span>
        {widget.options.unit && value != null && <span className="stat-unit">{widget.options.unit}</span>}
        {spark && spark.length > 1 && <div style={{ height: 40 }}><Chart option={sparkOption(spark)} /></div>}
      </div>
    );
  }
  if (widget.type === "table") {
    const rows = result.kind === "categories" ? result.rows
      : result.kind === "value" ? [{ key: widget.title, value: result.value }]
      : result.series.map((s) => ({ key: s.name, value: s.data.at(-1)?.[1] ?? null }));
    return (
      <div className="table-wrap" style={{ height: "100%", overflow: "auto" }}>
        <table><tbody>{rows.map((r) => <tr key={r.key}><td>{r.key}</td><td style={{ textAlign: "right", fontVariantNumeric: "tabular-nums" }}>{num(r.value, widget.options.decimals)}{widget.options.unit ? ` ${widget.options.unit}` : ""}</td></tr>)}</tbody></table>
        {!rows.length && <div className="muted small">No data in this range.</div>}
      </div>
    );
  }
  const empty = (result.kind === "timeseries" && !result.series.length) || (result.kind === "categories" && !result.rows.length);
  if (empty) return <div className="muted small">No data in this range yet.</div>;
  return option ? <Chart option={option} /> : null;
}

function sparkOption(data: [string, number | null][]) {
  return {
    grid: { left: 0, right: 0, top: 4, bottom: 0 }, xAxis: { type: "time", show: false }, yAxis: { type: "value", show: false, scale: true },
    series: [{ type: "line", data, showSymbol: false, lineStyle: { width: 1.5 }, areaStyle: { opacity: 0.15 } }],
    animation: false,
  };
}
