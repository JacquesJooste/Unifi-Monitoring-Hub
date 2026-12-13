import { useEffect, useMemo, useState } from "react";
import { Copy, RefreshCw, Trash2 } from "lucide-react";
import { Link } from "react-router-dom";
import { useAuth } from "../auth";
import { del, get, patch, post } from "../api";
import { Badge, Empty, PageHead, Spinner, useToast } from "../components/ui";
import { ago, when } from "../format";
import { useHub } from "../state";

interface Conn { id: number; name: string; last_sync_at: string | null; last_error: string | null }
interface Discovery { hosts: { name: string; type?: string; ipAddress?: string; sites: { name: string; siteId: string; unifiName?: string }[] }[] }

export default function Setup() {
  const { config, sites, refresh } = useHub();
  const { can } = useAuth();
  const toast = useToast();
  const [conns, setConns] = useState<Conn[] | null>(null);
  const [name, setName] = useState("");
  const [key, setKey] = useState("");
  const [result, setResult] = useState<{ error?: string; preview?: Discovery; saved?: string } | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [filter, setFilter] = useState("");

  const load = () => get<Conn[]>("/api/connections").then(setConns).catch(() => setConns([]));
  useEffect(() => { load(); }, []);
  const webhook = config ? location.origin + config.webhook_path : "";
  const shown = useMemo(() => sites.filter((s) => !filter || `${s.name} ${s.host_name} ${s.unifi_site_id}`.toLowerCase().includes(filter.toLowerCase())), [sites, filter]);

  const preview = async () => {
    setBusy("preview");
    try { setResult({ preview: await post<Discovery>("/api/discover", { api_key: key }) }); }
    catch (e) { setResult({ error: (e as Error).message }); } finally { setBusy(null); }
  };
  const save = async () => {
    setBusy("save");
    try {
      const c = await post("/api/connections", { name: name || "UniFi account", api_key: key });
      setKey(""); setName("");
      setResult(c.discovered.error ? { error: c.discovered.error } : { saved: `Found ${c.discovered.hosts} consoles and ${c.discovered.sites} sites. Choose the sites to monitor below.` });
      await Promise.all([load(), refresh()]);
    } catch (e) { setResult({ error: (e as Error).message }); } finally { setBusy(null); }
  };
  const sync = async (id: number) => {
    setBusy(`sync${id}`);
    try { await post(`/api/connections/${id}/sync`); toast("Sync complete"); } catch (e) { toast((e as Error).message); }
    await Promise.all([load(), refresh()]); setBusy(null);
  };
  const remove = async (c: Conn) => {
    if (!confirm(`Remove the account “${c.name}”? Its consoles and sites leave the hub. Stored history and alarms are kept.`)) return;
    try { await del(`/api/connections/${c.id}`); toast(`Removed ${c.name}`); } catch (e) { toast((e as Error).message); }
    await Promise.all([load(), refresh()]);
  };
  const toggle = async (id: string, monitored: boolean) => {
    try { await patch(`/api/sites/${encodeURIComponent(id)}`, { monitored }); await refresh(); } catch (e) { toast((e as Error).message); }
  };

  return (
    <>
      <PageHead title="Setup" sub="Connect UniFi accounts, choose the sites to monitor and point UniFi alarms at the hub." />
      {!!config?.warnings.length && (
        <div className="notice error" style={{ marginBottom: 16 }}>
          <b>Check the hub's configuration{can("admin") ? <> under <Link to="/admin">Administration</Link></> : null}:</b>
          <ul style={{ margin: "6px 0 0", paddingLeft: 18 }}>{config.warnings.map((w) => <li key={w}>{w}</li>)}</ul>
        </div>
      )}

      <div className="grid-auto" style={{ gridTemplateColumns: "repeat(auto-fill, minmax(min(100%, 420px), 1fr))" }}>
        <section className="card">
          <div className="card-head"><h2>Add a UniFi account</h2></div>
          <div className="card-pad stack">
            <p className="muted small" style={{ margin: 0 }}>Paste a Site Manager API key (unifi.ui.com → API). The hub finds every console and site the key can see. Keys are encrypted at rest.</p>
            <label className="field">Name<input value={name} onChange={(e) => setName(e.target.value)} placeholder="e.g. Client A" /></label>
            <label className="field">API key<input type="password" value={key} onChange={(e) => setKey(e.target.value)} autoComplete="off" /></label>
            <div className="row">
              <button className="btn secondary" onClick={preview} disabled={!key || !!busy}>{busy === "preview" ? <Spinner /> : null}Preview</button>
              <button className="btn" onClick={save} disabled={!key || !!busy}>{busy === "save" ? <Spinner /> : null}Save and discover</button>
            </div>
            {result?.error && <div className="notice error">{result.error}</div>}
            {result?.saved && <div className="notice" style={{ background: "var(--ok-soft)" }}>{result.saved}</div>}
            {result?.preview && (result.preview.hosts.length ? result.preview.hosts.map((h, i) => (
              <div key={i} className="case-block"><b>{h.name}</b><span className="muted xs">{h.type} {h.ipAddress}</span>
                <ul style={{ margin: 0, paddingLeft: 18 }}>{h.sites.map((s) => <li key={s.siteId}>{s.name} <span className="muted xs">{s.unifiName && s.unifiName !== s.name ? `UniFi site “${s.unifiName}” · ` : ""}{s.siteId}</span></li>)}</ul></div>
            )) : <p className="muted">No consoles found for this key.</p>)}
          </div>
        </section>

        <section className="card">
          <div className="card-head"><h2>UniFi alarm webhook</h2></div>
          <div className="card-pad stack">
            <p className="muted small" style={{ margin: 0 }}>In UniFi, create an alarm with a <b>Webhook</b> action (POST) pointing at the URL below, with the hub's webhook token in place of the placeholder{can("admin") ? <> (set it under <Link to="/admin">Administration</Link>)</> : null}. Add <code>?site=&lt;siteId&gt;</code> to tag alarms with a site.</p>
            <div className="row"><code className="grow" style={{ padding: 10, background: "var(--surface-subtle)", borderRadius: 6, overflowWrap: "anywhere" }}>{webhook}</code>
              <button className="btn secondary icon" aria-label="Copy URL" onClick={() => navigator.clipboard?.writeText(webhook).then(() => toast("Copied"))}><Copy aria-hidden /></button></div>
            <p className="muted xs" style={{ margin: 0 }}>Webhooks don't need the hub sign-in; the token in the URL authenticates them.</p>
          </div>
        </section>
      </div>

      <h2 className="section-title">Accounts</h2>
      <section className="card">
        {!conns ? <div className="card-pad"><Spinner /></div> : conns.length === 0 ? <Empty title="No accounts yet">Add a UniFi API key above.</Empty> : (
          <div className="table-wrap"><table>
            <thead><tr><th>Name</th><th>Last sync</th><th>Status</th><th /></tr></thead>
            <tbody>{conns.map((c) => (
              <tr key={c.id}>
                <td><b>{c.name}</b></td>
                <td title={when(c.last_sync_at)}>{c.last_sync_at ? ago(c.last_sync_at) : "Never"}</td>
                <td>{c.last_error ? <span className="error-text small">{c.last_error}</span> : <Badge level="ok">OK</Badge>}</td>
                <td style={{ textAlign: "right", whiteSpace: "nowrap" }}><button className="btn secondary sm" onClick={() => sync(c.id)} disabled={!!busy}>{busy === `sync${c.id}` ? <Spinner /> : <RefreshCw aria-hidden />}Sync now</button>{" "}
                  <button className="btn ghost sm icon" onClick={() => remove(c)} disabled={!!busy} aria-label={`Remove ${c.name}`}><Trash2 aria-hidden /></button></td>
              </tr>
            ))}</tbody>
          </table></div>
        )}
      </section>

      <div className="row" style={{ justifyContent: "space-between", margin: "24px 0 12px" }}>
        <h2 className="section-title" style={{ margin: 0 }}>Sites · {sites.filter((s) => s.monitored).length} of {sites.length} monitored</h2>
        {sites.length > 8 && <input type="search" placeholder="Filter sites" value={filter} onChange={(e) => setFilter(e.target.value)} aria-label="Filter sites" />}
      </div>
      <section className="card">
        {sites.length === 0 ? <Empty title="No sites discovered yet" /> : (
          <div className="table-wrap"><table>
            <thead><tr><th>Monitor</th><th>Site</th><th>Console</th><th>Timezone</th><th>Site ID</th></tr></thead>
            <tbody>{shown.map((s) => (
              <tr key={s.id}>
                <td><label className="check"><input type="checkbox" checked={s.monitored} onChange={(e) => toggle(s.id, e.target.checked)} aria-label={`Monitor ${s.name}`} /></label></td>
                <td><b>{s.name}</b>{s.description && s.description !== s.name && <div className="muted xs">UniFi site “{s.description}”</div>}</td>
                <td>{s.host_name || s.host_id}</td><td>{s.timezone || "–"}</td><td className="muted xs">{s.unifi_site_id}</td>
              </tr>
            ))}</tbody>
          </table></div>
        )}
      </section>
    </>
  );
}
