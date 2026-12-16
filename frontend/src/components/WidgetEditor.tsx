import { useEffect, useState } from "react";
import { Plus, Trash2 } from "lucide-react";
import { get } from "../api";
import { useHub } from "../state";
import type { Catalogue, QuerySpec, Widget, WidgetType } from "../types";
import { Sheet } from "./ui";
import { WidgetBody } from "./WidgetView";

const TYPES: { value: WidgetType; label: string }[] = [
  { value: "stat", label: "Single number" }, { value: "gauge", label: "Gauge" }, { value: "line", label: "Line chart" },
  { value: "area", label: "Area chart (stacked)" }, { value: "bar", label: "Bar chart" }, { value: "stacked_bar", label: "Stacked bars over time" },
  { value: "donut", label: "Donut" }, { value: "pie", label: "Pie" }, { value: "table", label: "Table" }, { value: "text", label: "Text / notes" },
];
const RANGES = [[1, "1 hour"], [6, "6 hours"], [24, "24 hours"], [48, "2 days"], [168, "7 days"], [720, "30 days"], [2160, "90 days"]] as const;
const AGG_LABEL: Record<string, string> = { avg: "Average", sum: "Sum", min: "Minimum", max: "Maximum", last: "Latest value", count: "Count" };

let catalogueCache: Promise<Catalogue> | null = null;
export const loadCatalogue = () => (catalogueCache ||= get<Catalogue>("/api/dashboards/catalogue"));

export function newWidget(y: number): Widget {
  return {
    id: Math.random().toString(36).slice(2, 10), type: "line", title: "New widget", x: 0, y, w: 6, h: 4,
    query: { queries: { A: { source: "site_health", metric: "wifi_clients", agg: "avg", group_by: "time", split_by: "site_id", range_hours: 24 } }, expression: null },
    options: {},
  };
}

export function WidgetEditor({ widget, onSave, onClose }: { widget: Widget | null; onSave: (w: Widget) => void; onClose: () => void }) {
  const [w, setW] = useState<Widget | null>(widget);
  const [cat, setCat] = useState<Catalogue | null>(null);
  const [preview, setPreview] = useState(0);
  useEffect(() => setW(widget ? structuredClone(widget) : null), [widget]);
  useEffect(() => { loadCatalogue().then(setCat).catch(() => {}); }, []);
  if (!w || !cat) return <Sheet open={!!widget} title="Edit widget" onClose={onClose}><span /></Sheet>;

  const set = (patch: Partial<Widget>) => setW({ ...w, ...patch });
  const setOpt = (patch: Partial<Widget["options"]>) => setW({ ...w, options: { ...w.options, ...patch } });
  const setQuery = (name: string, q: QuerySpec | null) => {
    const queries = { ...w.query.queries };
    if (q) queries[name] = q; else delete queries[name];
    setW({ ...w, query: { ...w.query, queries } });
  };
  // Pick a sensible grouping for the new visualisation so the preview works straight away.
  const changeType = (type: WidgetType) => {
    const single = type === "stat" || type === "gauge";
    const overTime = ["line", "area", "stacked_bar"].includes(type);
    const queries = Object.fromEntries(Object.entries(w.query.queries).map(([n, q]) => {
      const history = cat.sources[q.source].has_history;
      if (single) return [n, { ...q, group_by: null, split_by: null }];
      if (overTime && history && q.group_by !== "time") return [n, { ...q, group_by: "time", agg: q.agg === "last" ? "avg" : q.agg }];
      if (!overTime && q.group_by === "time") return [n, { ...q, group_by: "site_id" in cat.sources[q.source].dimensions ? "site_id" : null, split_by: null }];
      return [n, q];
    }));
    setW({ ...w, type, query: { ...w.query, queries } });
  };
  const nextName = "ABCDEF".split("").find((n) => !(n in w.query.queries));
  const timeChart = ["line", "area", "stacked_bar"].includes(w.type);

  return (
    <Sheet open={!!widget} title="Edit widget" onClose={onClose} footer={
      <>
        <button className="btn secondary" onClick={() => setPreview((p) => p + 1)}>Preview</button>
        <button className="btn ghost" onClick={onClose}>Cancel</button>
        <button className="btn" onClick={() => onSave(w)}>Apply</button>
      </>
    }>
      <div className="stack">
        <div className="grid-auto" style={{ gridTemplateColumns: "repeat(auto-fill, minmax(200px, 1fr))" }}>
          <label className="field">Title<input value={w.title} onChange={(e) => set({ title: e.target.value })} /></label>
          <label className="field">Visualisation
            <select value={w.type} onChange={(e) => changeType(e.target.value as WidgetType)}>
              {TYPES.map((t) => <option key={t.value} value={t.value}>{t.label}</option>)}
            </select>
          </label>
        </div>

        {w.type === "text" ? (
          <label className="field"><span>Text (Markdown: headings, lists, **bold**)</span><textarea rows={8} value={w.options.text || ""} onChange={(e) => setOpt({ text: e.target.value })} /></label>
        ) : (
          <>
            {timeChart && <p className="muted small" style={{ margin: 0 }}>Time charts need queries grouped by <b>Time</b>.</p>}
            {Object.entries(w.query.queries).map(([name, q]) => (
              <QueryEditor key={name} name={name} q={q} cat={cat} onChange={(nq) => setQuery(name, nq)}
                onRemove={Object.keys(w.query.queries).length > 1 ? () => setQuery(name, null) : undefined} />
            ))}
            <div className="row">
              {nextName && <button className="btn secondary sm" onClick={() => setQuery(nextName, { ...Object.values(w.query.queries)[0] })}><Plus aria-hidden />Add query {nextName}</button>}
            </div>
            {Object.keys(w.query.queries).length > 1 && (
              <label className="field"><span>Calculation (optional), e.g. <code>A / B * 100</code> or <code>A + B</code></span>
                <input value={w.query.expression || ""} placeholder="Leave empty to show queries side by side"
                  onChange={(e) => setW({ ...w, query: { ...w.query, expression: e.target.value || null } })} />
              </label>
            )}
            {Object.keys(w.query.queries).length === 1 && (
              <label className="field"><span>Calculation (optional), e.g. <code>A / 1000</code> to convert units</span>
                <input value={w.query.expression || ""} onChange={(e) => setW({ ...w, query: { ...w.query, expression: e.target.value || null } })} />
              </label>
            )}
            <div className="grid-auto" style={{ gridTemplateColumns: "repeat(auto-fill, minmax(140px, 1fr))" }}>
              <label className="field">Unit<input value={w.options.unit || ""} placeholder="%, ms, Mbps" onChange={(e) => setOpt({ unit: e.target.value || undefined })} /></label>
              <label className="field">Decimals<input type="number" min={0} max={4} value={w.options.decimals ?? ""} onChange={(e) => setOpt({ decimals: e.target.value === "" ? undefined : +e.target.value })} /></label>
              {w.type === "gauge" && <>
                <label className="field">Min<input type="number" value={w.options.min ?? ""} onChange={(e) => setOpt({ min: e.target.value === "" ? undefined : +e.target.value })} /></label>
                <label className="field">Max<input type="number" value={w.options.max ?? ""} onChange={(e) => setOpt({ max: e.target.value === "" ? undefined : +e.target.value })} /></label>
              </>}
              {w.type === "stat" && <>
                <label className="field">Warning from<input type="number" value={w.options.thresholds?.find((t) => t.level === "warning")?.value ?? ""} onChange={(e) => setOpt({ thresholds: threshold(w, "warning", e.target.value) })} /></label>
                <label className="field">Critical from<input type="number" value={w.options.thresholds?.find((t) => t.level === "critical")?.value ?? ""} onChange={(e) => setOpt({ thresholds: threshold(w, "critical", e.target.value) })} /></label>
              </>}
            </div>
          </>
        )}

        <div className="card">
          <div className="card-head"><h3>Preview</h3></div>
          <div className="widget-body" style={{ height: 240, paddingTop: 12 }}><WidgetBody widget={w} refreshKey={preview} /></div>
        </div>
      </div>
    </Sheet>
  );
}

function threshold(w: Widget, level: "warning" | "critical", value: string) {
  const rest = (w.options.thresholds || []).filter((t) => t.level !== level);
  return value === "" ? rest : [...rest, { level, value: +value }];
}

function QueryEditor({ name, q, cat, onChange, onRemove }: {
  name: string; q: QuerySpec; cat: Catalogue; onChange: (q: QuerySpec) => void; onRemove?: () => void;
}) {
  const { sites } = useHub();
  const src = cat.sources[q.source];
  const set = (patch: Partial<QuerySpec>) => onChange({ ...q, ...patch });
  const isCount = q.metric === "count";
  return (
    <div className="query-row">
      <div className="qname"><span>Query {name}</span>{onRemove && <button className="btn ghost sm icon" onClick={onRemove} aria-label={`Remove query ${name}`}><Trash2 aria-hidden /></button>}</div>
      <label className="field">Data
        <select value={q.source} onChange={(e) => {
          const s = cat.sources[e.target.value];
          const metric = Object.keys(s.metrics)[0] || "count";
          onChange({ source: e.target.value as QuerySpec["source"], metric, agg: metric === "count" ? "count" : s.default_agg,
            group_by: s.has_history ? q.group_by : null, split_by: null, range_hours: q.range_hours, site_ids: q.site_ids });
        }}>
          {Object.entries(cat.sources).map(([k, s]) => <option key={k} value={k}>{s.label}</option>)}
        </select>
      </label>
      <label className="field">Measure
        <select value={q.metric} onChange={(e) => set({ metric: e.target.value, agg: e.target.value === "count" ? "count" : q.agg === "count" ? "avg" : q.agg })}>
          <option value="count">Number of records</option>
          {Object.entries(src.metrics).map(([k, l]) => <option key={k} value={k}>{l}</option>)}
        </select>
      </label>
      {!isCount && (
        <label className="field">Aggregate
          <select value={q.agg} onChange={(e) => set({ agg: e.target.value })}>
            {["avg", "max", "min", "sum", "last"].map((a) => <option key={a} value={a}>{AGG_LABEL[a]}</option>)}
          </select>
        </label>
      )}
      <label className="field">Group by
        <select value={q.group_by || ""} onChange={(e) => set({ group_by: e.target.value || null, split_by: e.target.value === "time" ? q.split_by : null })}>
          <option value="">Nothing (one number)</option>
          {src.has_history && q.agg !== "last" && <option value="time">Time</option>}
          {Object.entries(src.dimensions).map(([k, l]) => <option key={k} value={k}>{l}</option>)}
        </select>
      </label>
      {q.group_by === "time" && (
        <>
          <label className="field">One line per
            <select value={q.split_by || ""} onChange={(e) => set({ split_by: e.target.value || null })}>
              <option value="">Combined</option>
              {Object.entries(src.dimensions).map(([k, l]) => <option key={k} value={k}>{l}</option>)}
            </select>
          </label>
          <label className="field">Interval
            <select value={q.bucket || "auto"} onChange={(e) => set({ bucket: e.target.value })}>
              <option value="auto">Automatic</option>
              {cat.buckets.map((b) => <option key={b} value={b}>{b}</option>)}
            </select>
          </label>
        </>
      )}
      {src.has_history && (
        <label className="field">Time range
          <select value={q.range_hours ?? 24} onChange={(e) => set({ range_hours: +e.target.value })}>
            {RANGES.map(([h, l]) => <option key={h} value={h}>Last {l}</option>)}
          </select>
        </label>
      )}
      <label className="field">Sites
        <select value={q.site_ids?.[0] || ""} onChange={(e) => set({ site_ids: e.target.value ? [e.target.value] : [] })}>
          <option value="">All sites</option>
          {sites.filter((s) => s.monitored).map((s) => <option key={s.id} value={s.id}>{s.display_name}</option>)}
        </select>
      </label>
      {q.source === "alarms" && (
        <label className="field">Severity
          <select value={q.filters?.severity || ""} onChange={(e) => set({ filters: e.target.value ? { ...q.filters, severity: e.target.value } : Object.fromEntries(Object.entries(q.filters || {}).filter(([k]) => k !== "severity")) })}>
            <option value="">Any</option><option value="critical">Critical</option><option value="warning">Warning</option><option value="info">Info</option>
          </select>
        </label>
      )}
    </div>
  );
}
