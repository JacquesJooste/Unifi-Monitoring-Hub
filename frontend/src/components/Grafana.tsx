/**
 * Grafana dashboards in the hub. Grafana keeps its own dashboards; the hub shows the ones that
 * are tagged "hub" in Grafana or pinned here, and opens them inside the hub.
 */
import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { ArrowLeft, Copy, ExternalLink, LineChart, Plus, Settings2 } from "lucide-react";
import { del, get, post } from "../api";
import { Badge, Empty, PageHead, Sheet, Spinner, useToast } from "./ui";

interface GDash {
  uid: string; title: string; path: string; folder: string; tags: string[]; tagged: boolean;
  pinned: boolean; shown: boolean; shown_because: "tag" | "pin" | null; missing?: boolean;
}
interface GStatus { ok: boolean; error: string | null; public_url: string; api_url: string; auth: string; tag: string; site_variable_sql: string }
interface GResponse { status: GStatus; dashboards: GDash[] }

function useGrafana() {
  const [data, setData] = useState<GResponse | null>(null);
  const load = () => get<GResponse>("/api/grafana/dashboards").then(setData).catch((e) =>
    setData({ status: { ok: false, error: e.message, public_url: "", api_url: "", auth: "none", tag: "hub", site_variable_sql: "" }, dashboards: [] }));
  useEffect(() => { load(); }, []);
  return { data, load };
}

/** The "From Grafana" section of the Dashboards page. */
export function GrafanaList() {
  const navigate = useNavigate();
  const { data, load } = useGrafana();
  const [manage, setManage] = useState(false);
  const shown = data?.dashboards.filter((d) => d.shown) || [];
  return (
    <>
      <div className="row" style={{ justifyContent: "space-between", margin: "28px 0 12px" }}>
        <h2 className="section-title" style={{ margin: 0 }}>From Grafana</h2>
        <div className="row">
          {data?.status.public_url && <a className="btn ghost" href={data.status.public_url} target="_blank" rel="noreferrer"><ExternalLink aria-hidden />Open Grafana</a>}
          <button className="btn secondary" onClick={() => setManage(true)}><Settings2 aria-hidden />Choose Grafana dashboards</button>
        </div>
      </div>
      {!data ? <Spinner /> : (
        <>
          {data.status.error && <div className="notice error small" style={{ marginBottom: 12 }}>{data.status.error}</div>}
          {shown.length ? (
            <div className="grid-auto">
              {shown.map((d) => (
                <a key={d.uid} href={`/dashboards/grafana/${d.uid}`} className="card card-pad" style={{ color: "inherit", textDecoration: "none" }}
                  onClick={(e) => { e.preventDefault(); navigate(`/dashboards/grafana/${encodeURIComponent(d.uid)}`); }}>
                  <div className="row" style={{ justifyContent: "space-between" }}>
                    <LineChart color="var(--ink-muted)" aria-hidden />
                    <Badge plain>{d.missing ? "Not found in Grafana" : "Grafana"}</Badge>
                  </div>
                  <h3 style={{ margin: "12px 0 4px", fontSize: "var(--text-lg)" }}>{d.title}</h3>
                  <p className="muted small" style={{ margin: 0 }}>{d.folder ? `${d.folder} · ` : ""}{d.shown_because === "tag" ? "Tagged “hub” in Grafana" : "Chosen in the hub"}</p>
                </a>
              ))}
            </div>
          ) : (
            <div className="card"><Empty title="No Grafana dashboards shown here yet">
              Dashboards built in Grafana appear here once they are tagged <code>hub</code> in Grafana, or chosen with
              {" "}<button className="btn ghost sm" onClick={() => setManage(true)}>Choose Grafana dashboards</button>.
            </Empty></div>
          )}
        </>
      )}
      <GrafanaSheet open={manage} data={data} onClose={() => setManage(false)} reload={load} />
    </>
  );
}

function GrafanaSheet({ open, data, onClose, reload }: { open: boolean; data: GResponse | null; onClose: () => void; reload: () => void }) {
  const toast = useToast();
  const [title, setTitle] = useState("");
  const [busy, setBusy] = useState(false);
  const status = data?.status;
  const toggle = async (d: GDash, on: boolean) => {
    try {
      if (on) await post("/api/grafana/pins", { uid: d.uid, title: d.title });
      else await del(`/api/grafana/pins/${encodeURIComponent(d.uid)}`);
      reload();
    } catch (e) { toast((e as Error).message); }
  };
  const create = async () => {
    setBusy(true);
    try {
      const r = await post<{ uid: string; path: string }>("/api/grafana/starter", { title: title.trim() });
      setTitle("");
      toast("Created in Grafana and shown in the hub. Opening it in Grafana to build on.");
      if (status?.public_url) window.open(`${status.public_url}${r.path}`, "_blank", "noreferrer");
      reload();
    } catch (e) { toast((e as Error).message); } finally { setBusy(false); }
  };
  const copySql = () => status && navigator.clipboard?.writeText(status.site_variable_sql).then(() => toast("Copied the site picker query"));
  return (
    <Sheet open={open} title="Grafana dashboards in the hub" onClose={onClose}>
      <div className="stack">
        <div className="card card-pad stack" style={{ gap: 8 }}>
          <b>How a Grafana dashboard gets here</b>
          <ol className="how-to small">
            <li>Build it in Grafana as usual, on the <b>Hub Postgres</b> data source, and save it.</li>
            <li>Show it in the hub: tick it below, <b>or</b> add the tag <code>{status?.tag || "hub"}</code> in Grafana (Dashboard settings → Tags). Either works; a tag travels with the dashboard.</li>
            <li>To give it the hub's site picker, add a <b>Query</b> variable named <code>site</code> with this query, and use <code>'$site'</code> in panels:
              {" "}<button className="btn ghost sm" onClick={copySql} disabled={!status?.site_variable_sql}><Copy aria-hidden />Copy query</button></li>
          </ol>
          <p className="muted xs" style={{ margin: 0 }}>Or let the hub do all three: a starter dashboard is tagged, uses the hub's data and has the site picker and two example panels to edit.</p>
          <div className="row">
            <input className="grow" value={title} maxLength={200} onChange={(e) => setTitle(e.target.value)} placeholder="New dashboard name" aria-label="New Grafana dashboard name" />
            <button className="btn" onClick={create} disabled={!title.trim() || busy || !status?.ok}><Plus aria-hidden />Start in Grafana</button>
          </div>
        </div>
        {status?.error && <div className="notice error small">{status.error}</div>}
        {!data ? <Spinner /> : data.dashboards.length === 0 ? <p className="muted small">No dashboards in Grafana yet.</p> : (
          <div className="table-wrap"><table>
            <thead><tr><th>Show in hub</th><th>Dashboard</th><th /></tr></thead>
            <tbody>{data.dashboards.map((d) => (
              <tr key={d.uid}>
                <td>{d.tagged
                  ? <span className="muted xs" title="Remove the tag in Grafana to stop showing it">Tagged “hub”</span>
                  : <label className="check"><input type="checkbox" checked={d.pinned} onChange={(e) => toggle(d, e.target.checked)} aria-label={`Show ${d.title} in the hub`} /></label>}</td>
                <td><b>{d.title}</b><div className="muted xs">{d.missing ? "Not found in Grafana any more" : [d.folder, ...d.tags.map((t) => `#${t}`)].filter(Boolean).join(" · ")}</div></td>
                <td style={{ textAlign: "right" }}>{status?.public_url && !d.missing && <a className="btn ghost sm" href={`${status.public_url}${d.path}`} target="_blank" rel="noreferrer"><ExternalLink aria-hidden />Open</a>}</td>
              </tr>
            ))}</tbody>
          </table></div>
        )}
        {status && <p className="muted xs" style={{ margin: 0 }}>The hub reads Grafana at {status.api_url || "(not set)"}{status.auth === "token" ? " with a service account token" : status.auth === "admin" ? " with Grafana's admin account" : ""}. Change this under Administration → Settings.</p>}
      </div>
    </Sheet>
  );
}

/** One Grafana dashboard, shown inside the hub. */
export function GrafanaView({ uid }: { uid: string }) {
  const navigate = useNavigate();
  const { data } = useGrafana();
  if (!data) return <Spinner />;
  const d = data.dashboards.find((x) => x.uid === uid);
  const base = data.status.public_url;
  const dark = document.documentElement.dataset.theme === "dark";
  const src = base ? `${base}${d?.path || `/d/${uid}`}?kiosk&theme=${dark ? "dark" : "light"}` : "";
  return (
    <>
      <PageHead title={d?.title || "Grafana dashboard"} sub="From Grafana. Edit it in Grafana; changes show here on reload.">
        <button className="btn ghost" onClick={() => navigate("/dashboards")}><ArrowLeft aria-hidden />Dashboards</button>
        {src && <a className="btn secondary" href={`${base}${d?.path || `/d/${uid}`}`} target="_blank" rel="noreferrer"><ExternalLink aria-hidden />Open in Grafana</a>}
      </PageHead>
      {!src ? <div className="notice error">No Grafana address is set (Administration → Settings).</div> : (
        <>
          <iframe className="grafana-frame" src={src} title={d?.title || "Grafana dashboard"} />
          <p className="muted xs">If Grafana asks you to sign in, sign in once in this browser, or ask an administrator to set <code>GRAFANA_ANONYMOUS=true</code> so anyone who can reach Grafana can view (not edit) its dashboards.</p>
        </>
      )}
    </>
  );
}
