import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import ReactGridLayout, { type Layout } from "react-grid-layout";
import "react-grid-layout/css/styles.css";
import { Copy, ExternalLink, GripVertical, LayoutDashboard, Pencil, Plus, RefreshCw, Trash2 } from "lucide-react";
import { del, get, post, put } from "../api";
import { Badge, Empty, PageHead, Spinner, useToast } from "../components/ui";
import { newWidget, WidgetEditor } from "../components/WidgetEditor";
import { WidgetBody } from "../components/WidgetView";
import { ago } from "../format";
import { useHub } from "../state";
import type { Dashboard, Widget } from "../types";

interface Summary { id: number; name: string; description: string; template_key: string | null; updated_at: string; widgets: number }

export default function Dashboards() {
  const { id } = useParams();
  return id ? <DashboardView id={Number(id)} /> : <DashboardList />;
}

function DashboardList() {
  const [list, setList] = useState<Summary[] | null>(null);
  const navigate = useNavigate();
  const { config } = useHub();
  useEffect(() => { get<Summary[]>("/api/dashboards").then(setList).catch(() => setList([])); }, []);
  const create = async () => {
    const d = await post<Dashboard>("/api/dashboards", { name: "New dashboard", widgets: [] });
    navigate(`/dashboards/${d.id}?edit=1`);
  };
  return (
    <>
      <PageHead title="Dashboards" sub="Templates ship with the hub. Copy one, or start from scratch, to build your own.">
        {config?.grafana_url && <a className="btn secondary" href={config.grafana_url} target="_blank" rel="noreferrer"><ExternalLink aria-hidden />Grafana</a>}
        <button className="btn" onClick={create}><Plus aria-hidden />New dashboard</button>
      </PageHead>
      {!list ? <Spinner /> : (
        <div className="grid-auto">
          {list.map((d) => (
            <a key={d.id} href={`/dashboards/${d.id}`} className="card card-pad" style={{ color: "inherit", textDecoration: "none" }}
              onClick={(e) => { e.preventDefault(); navigate(`/dashboards/${d.id}`); }}>
              <div className="row" style={{ justifyContent: "space-between" }}>
                <LayoutDashboard color="var(--ink-muted)" aria-hidden />
                {d.template_key ? <Badge plain>Template</Badge> : <span className="muted xs">Edited {ago(d.updated_at)}</span>}
              </div>
              <h3 style={{ margin: "12px 0 4px", fontSize: "var(--text-lg)" }}>{d.name}</h3>
              <p className="muted small" style={{ margin: 0 }}>{d.description || `${d.widgets} widgets`}</p>
            </a>
          ))}
          {list.length === 0 && <div className="card"><Empty title="No dashboards" /></div>}
        </div>
      )}
    </>
  );
}

function useNarrow() {
  const [narrow, setNarrow] = useState(() => window.matchMedia("(max-width: 760px)").matches);
  useEffect(() => {
    const m = window.matchMedia("(max-width: 760px)");
    const on = () => setNarrow(m.matches);
    m.addEventListener("change", on);
    return () => m.removeEventListener("change", on);
  }, []);
  return narrow;
}

/** Width of an element, kept current as the window or sidebar changes size. */
function useWidth() {
  const ref = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(0);
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    const ro = new ResizeObserver(([e]) => setWidth(Math.floor(e.contentRect.width)));
    ro.observe(el);
    setWidth(Math.floor(el.getBoundingClientRect().width));
    return () => ro.disconnect();
  });
  return { ref, width };
}

function DashboardView({ id }: { id: number }) {
  const navigate = useNavigate();
  const toast = useToast();
  const narrow = useNarrow();
  const [dash, setDash] = useState<Dashboard | null>(null);
  const [draft, setDraft] = useState<Dashboard | null>(null);
  const [editing, setEditing] = useState<Widget | null>(null);
  const [refreshKey, setRefreshKey] = useState(0);
  const [error, setError] = useState("");
  const { ref: containerRef, width } = useWidth();

  useEffect(() => {
    get<Dashboard>(`/api/dashboards/${id}`).then((d) => {
      setDash(d);
      if (new URLSearchParams(location.search).get("edit") && !d.template_key) setDraft(structuredClone(d));
    }).catch((e) => setError(e.message));
  }, [id]);
  useEffect(() => { const t = window.setInterval(() => setRefreshKey((k) => k + 1), 60000); return () => window.clearInterval(t); }, []);

  if (error) return <div className="notice error">{error}</div>;
  if (!dash) return <Spinner />;
  const view = draft || dash;
  const widgets = [...view.widgets].sort((a, b) => a.y - b.y || a.x - b.x);

  const copy = async () => {
    const d = await post<Dashboard>("/api/dashboards", { name: `${dash.name} (copy)`, description: dash.description, widgets: dash.widgets });
    toast("Copied. You can now edit it.");
    navigate(`/dashboards/${d.id}?edit=1`);
  };
  const save = async () => {
    try { const d = await put<Dashboard>(`/api/dashboards/${id}`, draft); setDash(d); setDraft(null); toast("Dashboard saved"); }
    catch (e) { toast((e as Error).message); }
  };
  const remove = async () => {
    if (!confirm(`Delete the dashboard "${dash.name}"? This cannot be undone.`)) return;
    await del(`/api/dashboards/${id}`); navigate("/dashboards");
  };
  const onLayout = (layout: Layout) => {
    if (!draft) return;
    setDraft({ ...draft, widgets: draft.widgets.map((w) => {
      const l = layout.find((x) => x.i === w.id);
      return l ? { ...w, x: l.x, y: l.y, w: l.w, h: l.h } : w;
    }) });
  };
  const applyWidget = (w: Widget) => {
    if (!draft) return;
    const exists = draft.widgets.some((x) => x.id === w.id);
    setDraft({ ...draft, widgets: exists ? draft.widgets.map((x) => (x.id === w.id ? w : x)) : [...draft.widgets, w] });
    setEditing(null);
  };

  return (
    <>
      <PageHead title={draft ? "" : dash.name} sub={draft ? undefined : dash.description}>
        {draft ? (
          <>
            <button className="btn secondary" onClick={() => setEditing(newWidget(Math.max(0, ...draft.widgets.map((w) => w.y + w.h))))}><Plus aria-hidden />Add widget</button>
            <button className="btn ghost" onClick={() => setDraft(null)}>Cancel</button>
            <button className="btn" onClick={save}>Save</button>
          </>
        ) : (
          <>
            <button className="btn ghost icon" onClick={() => setRefreshKey((k) => k + 1)} aria-label="Refresh"><RefreshCw aria-hidden /></button>
            <button className="btn secondary" onClick={copy}><Copy aria-hidden />{dash.template_key ? "Copy to edit" : "Duplicate"}</button>
            {!dash.template_key && <button className="btn danger icon" onClick={remove} aria-label="Delete dashboard"><Trash2 aria-hidden /></button>}
            {!dash.template_key && !narrow && <button className="btn" onClick={() => setDraft(structuredClone(dash))}><Pencil aria-hidden />Edit</button>}
          </>
        )}
      </PageHead>
      {draft && (
        <div className="card card-pad" style={{ marginBottom: 16 }}>
          <div className="grid-auto" style={{ gridTemplateColumns: "minmax(200px, 1fr) minmax(200px, 2fr)" }}>
            <label className="field">Name<input value={draft.name} onChange={(e) => setDraft({ ...draft, name: e.target.value })} /></label>
            <label className="field">Description<input value={draft.description} onChange={(e) => setDraft({ ...draft, description: e.target.value })} /></label>
          </div>
          <p className="muted small" style={{ margin: "8px 0 0" }}>Drag widgets by their handle and resize them from the corner. Changes apply when you save.</p>
        </div>
      )}

      {widgets.length === 0 && <div className="card"><Empty title="No widgets yet">{draft ? "Add a widget to start." : "Edit the dashboard to add widgets."}</Empty></div>}

      {narrow ? (
        <div className="dash-stack">
          {widgets.map((w) => (
            <div key={w.id} className="card widget">
              <div className="widget-head"><h3>{w.title}</h3></div>
              <div className={`widget-body ${["stat", "table", "text"].includes(w.type) ? "stat" : "chart"}`}><WidgetBody widget={w} refreshKey={refreshKey} /></div>
            </div>
          ))}
        </div>
      ) : (
        <div ref={containerRef}>
          {width > 0 && (
            <ReactGridLayout
              width={width}
              layout={view.widgets.map((w) => ({ i: w.id, x: w.x, y: w.y, w: w.w, h: w.h, minW: 2, minH: 2 }))}
              gridConfig={{ cols: 12, rowHeight: 64, margin: [16, 16], containerPadding: [0, 0] }}
              dragConfig={{ enabled: !!draft, handle: ".handle" }}
              resizeConfig={{ enabled: !!draft }}
              onLayoutChange={onLayout}
            >
              {view.widgets.map((w) => (
                <div key={w.id} className="card widget">
                  <div className="widget-head">
                    {draft && <GripVertical className="handle" aria-label="Drag to move" size={16} />}
                    <h3 title={w.title}>{w.title}</h3>
                    {draft && <>
                      <button className="btn ghost sm icon" onClick={() => setEditing(w)} aria-label={`Edit ${w.title}`}><Pencil aria-hidden /></button>
                      <button className="btn ghost sm icon" onClick={() => setDraft({ ...draft, widgets: draft.widgets.filter((x) => x.id !== w.id) })} aria-label={`Remove ${w.title}`}><Trash2 aria-hidden /></button>
                    </>}
                  </div>
                  <div className="widget-body"><WidgetBody widget={w} refreshKey={refreshKey} /></div>
                </div>
              ))}
            </ReactGridLayout>
          )}
        </div>
      )}
      <WidgetEditor widget={editing} onClose={() => setEditing(null)} onSave={applyWidget} />
    </>
  );
}
