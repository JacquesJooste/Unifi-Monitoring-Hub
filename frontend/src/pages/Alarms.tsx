import { useEffect, useMemo, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { BellOff, Bot, Flag, MapPin, MessageSquare, SlidersHorizontal } from "lucide-react";
import { get, post, put, del } from "../api";
import { useAuth } from "../auth";
import { useCases } from "../cases";
import { CommentThread, FlagBanner, HubEdits, MuteSheet, muteLabel, SourceNote, type Muteable } from "../components/Layer";
import { Badge, Empty, PageHead, Segmented, Sheet, Spinner, useToast } from "../components/ui";
import { ago, severityLevel, when } from "../format";
import { useHub } from "../state";
import type { AlarmEvidence } from "../report";
import type { Alarm, AlarmRule } from "../types";

export default function Alarms() {
  const { alarms, live, seenAlarms, sites } = useHub();
  const { can } = useAuth();
  const [params, setParams] = useSearchParams();
  const [tab, setTab] = useState<"log" | "types">(params.get("tab") === "types" ? "types" : "log");
  const [sev, setSev] = useState<"all" | "critical" | "warning" | "info">("all");
  const [site, setSite] = useState("");
  const [q, setQ] = useState("");
  const [hideMuted, setHideMuted] = useState(false);
  useEffect(() => { seenAlarms(); }, [alarms.length]); // eslint-disable-line react-hooks/exhaustive-deps

  const rows = useMemo(() => alarms.filter((a) =>
    (sev === "all" || severityLevel(a.display_severity) === sev) && (!site || a.site_id === site) && (!hideMuted || !a.muted) &&
    (!q || [a.display_name, a.alarm_name, a.event_key, a.device_name, a.device_mac, a.message, a.site_name, ...a.details.map((d) => d.value)]
      .some((v) => v?.toLowerCase().includes(q.toLowerCase())))), [alarms, sev, site, q, hideMuted]);
  const openId = Number(params.get("id")) || null;
  const close = () => { params.delete("id"); setParams(params, { replace: true }); };
  const openAlarm = (id: number) => setParams({ id: String(id) });
  const mutedCount = alarms.filter((a) => a.muted).length;

  return (
    <>
      <PageHead title="Alarms" sub={tab === "log" ? "Every alarm UniFi sends to the hub, newest first. Nothing is ever removed from this log."
        : "How each type of alarm shows in the hub: its name, severity, which details appear and how its site is found."}>
        {can("configure") && <Segmented label="View" value={tab} onChange={setTab} options={[{ value: "log", label: "Log" }, { value: "types", label: "Alarm types" }]} />}
        <Badge level={live === "live" ? "ok" : "warning"}>{live === "live" ? "Live" : live === "connecting" ? "Connecting…" : "Reconnecting…"}</Badge>
      </PageHead>
      {tab === "types" && can("configure") ? <AlarmTypes /> : (
        <>
          <div className="row" style={{ marginBottom: 16 }}>
            <Segmented label="Severity" value={sev} onChange={setSev} options={[
              { value: "all", label: "All" }, { value: "critical", label: "Critical" }, { value: "warning", label: "Warning" }, { value: "info", label: "Info" }]} />
            <select value={site} onChange={(e) => setSite(e.target.value)} aria-label="Site">
              <option value="">All sites</option>
              {sites.map((s) => <option key={s.id} value={s.id}>{s.display_name}</option>)}
            </select>
            <input type="search" placeholder="Search alarms, devices, messages" value={q} onChange={(e) => setQ(e.target.value)} className="grow" style={{ minWidth: 200 }} aria-label="Search" />
            {mutedCount > 0 && <label className="check small"><input type="checkbox" checked={hideMuted} onChange={(e) => setHideMuted(e.target.checked)} />Hide muted ({mutedCount})</label>}
          </div>

          <div className="card">
            {rows.length === 0 ? <Empty title={alarms.length ? "No alarms match" : "No alarms received yet"}>{alarms.length ? "Try another filter." : "Point a UniFi alarm webhook at the hub (see Setup)."}</Empty> : (
              <>
                <div className="table-wrap alarm-table">
                  <table>
                    <thead><tr><th>Received</th><th>Severity</th><th>Alarm</th><th>Site</th><th>Details</th></tr></thead>
                    <tbody>
                      {rows.map((a) => (
                        <tr key={a.id} className={`alarm-row ${a.muted ? "is-muted" : ""}`} onClick={() => openAlarm(a.id)}>
                          <td title={when(a.received_at)} style={{ whiteSpace: "nowrap" }}>{ago(a.received_at)}</td>
                          <td><Badge level={severityLevel(a.display_severity)}>{a.display_severity}</Badge></td>
                          <td><b><AlarmMarks a={a} />{a.display_name}</b></td>
                          <td>{a.site_name || <span className="muted">Unknown</span>}</td>
                          <td className="muted" style={{ maxWidth: 460 }}>{a.details.filter((d) => d.key !== "site").map((d) => d.value).join(" · ")}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                <div className="alarm-cards">
                  {rows.map((a) => (
                    <div key={a.id} className={`issue ${a.muted ? "info is-muted" : severityLevel(a.display_severity)}`} onClick={() => openAlarm(a.id)}>
                      <div className="bar" />
                      <div style={{ minWidth: 0 }}><h4><AlarmMarks a={a} />{a.display_name}</h4>
                        <div className="meta">{a.details.map((d) => d.value).join(" · ")}</div></div>
                      <div className="when">{ago(a.received_at)}</div>
                    </div>
                  ))}
                </div>
              </>
            )}
          </div>
        </>
      )}
      <AlarmSheet id={openId} onClose={close} />
    </>
  );
}

function AlarmMarks({ a }: { a: Alarm }) {
  return (
    <>
      {a.overlay?.flagged && <Flag className="inline-icon" aria-label="Flagged" />}
      {a.muted && <BellOff className="inline-icon" aria-label={muteLabel(a.muted)} />}
      {a.comment_count > 0 && <MessageSquare className="inline-icon" aria-label={`${a.comment_count} comments`} />}
    </>
  );
}

function AlarmSheet({ id, onClose }: { id: number | null; onClose: () => void }) {
  const { reloadAlarms, refresh } = useHub();
  const { can } = useAuth();
  const { addEvidence } = useCases();
  const navigate = useNavigate();
  const toast = useToast();
  const [alarm, setAlarm] = useState<Alarm | null>(null);
  const [err, setErr] = useState("");
  const [muting, setMuting] = useState<Muteable | null>(null);
  const [ruleFor, setRuleFor] = useState<Alarm | null>(null);
  const load = () => id && get<Alarm>(`/api/alarms/${id}`).then(setAlarm).catch((e) => setErr(e.message));
  useEffect(() => { setAlarm(null); setErr(""); load(); }, [id]); // eslint-disable-line react-hooks/exhaustive-deps
  const changed = () => { load(); reloadAlarms().catch(() => {}); refresh().catch(() => {}); };
  const toCase = async () => {
    if (!alarm) return;
    const comments = await get<{ text: string; author: string | null; created_at: string }[]>(`/api/alarms/${alarm.id}/comments`).catch(() => []);
    addEvidence("alarm", alarm.display_name, alarm.site_name || "Alarms", alarmEvidence(alarm, comments));
  };
  const unmute = async () => {
    if (!alarm?.muted) return;
    try { await del(`/api/mutes/${alarm.muted.id}`); toast("Unmuted"); changed(); } catch (e) { toast((e as Error).message); }
  };
  return (
    <Sheet open={!!id} title={alarm?.display_name || "Alarm"} onClose={onClose} footer={alarm && (
      <>
        <button className="btn secondary" onClick={toCase}>Add to case</button>
        <button className="btn" onClick={() => navigate(`/assistant?alarm=${alarm.id}`)}><Bot aria-hidden />Ask AI about this alarm</button>
      </>
    )}>
      {err && <div className="notice error">{err}</div>}
      {!alarm ? <Spinner /> : (
        <div className="stack">
          <SourceNote value={alarm.alarm_name || alarm.event_key} shown={alarm.display_name} />
          <div className="row">
            <Badge level={severityLevel(alarm.display_severity)}>{alarm.display_severity}</Badge>
            {alarm.severity && alarm.severity !== alarm.display_severity && <span className="muted xs">UniFi: {alarm.severity}</span>}
            <span className="muted small">{when(alarm.received_at)}</span>
          </div>
          <FlagBanner overlay={alarm.overlay} />
          {alarm.muted && (
            <div className="notice row" style={{ justifyContent: "space-between" }}>
              <span className="small"><BellOff className="inline-icon" aria-hidden />{muteLabel(alarm.muted)}{alarm.muted.reason ? `: ${alarm.muted.reason}` : ""}</span>
              {can("configure") && <button className="btn secondary sm" onClick={unmute}>Unmute</button>}
            </div>
          )}
          {alarm.type_description && <div className="notice small"><b>About this alarm:</b> {alarm.type_description}</div>}
          {alarm.message && <p style={{ margin: 0 }}>{alarm.message}</p>}
          <dl className="kv">
            {alarm.details.filter((d) => d.key !== "message").map((d) => <FragmentKV key={d.key} k={d.label} v={d.value} />)}
            {!alarm.site_id && <><dt>Site</dt><dd><span className="muted">Not found in the payload.</span>{can("configure") &&
              <> <button className="btn ghost sm" onClick={() => setRuleFor(alarm)}><MapPin aria-hidden />Tell the hub where to look</button></>}</dd></>}
            <dt>Event time</dt><dd>{when(alarm.event_time)}</dd>
          </dl>
          <div className="row">
            {alarm.link && <a href={alarm.link} target="_blank" rel="noreferrer">Open in UniFi ↗</a>}
            {can("configure") && !alarm.muted && <button className="btn secondary sm" onClick={() => setMuting({
              fingerprint: alarm.fingerprint, site_id: alarm.site_id, site_name: alarm.site_name, title: alarm.display_name, kind: "alarm", type_key: alarm.type_key,
            })}><BellOff aria-hidden />Mute</button>}
            {can("configure") && <button className="btn secondary sm" onClick={() => setRuleFor(alarm)}><SlidersHorizontal aria-hidden />Customise this alarm type</button>}
          </div>
          <HubEdits base={`/api/alarms/${alarm.id}`} overlay={alarm.overlay} sourceName={alarm.alarm_name || alarm.event_key || "Alarm"} noun="alarm" onSaved={changed} />
          <CommentThread base={`/api/alarms/${alarm.id}`} onAdded={changed} />
          <details><summary className="small">UniFi's original alarm (raw webhook payload)</summary>
            <dl className="kv" style={{ marginTop: 8 }}>
              <dt>Name</dt><dd>{alarm.alarm_name || "–"}</dd><dt>Severity</dt><dd>{alarm.severity || "–"}</dd>
              <dt>Event key</dt><dd>{alarm.event_key || "–"}</dd><dt>Device</dt><dd>{alarm.device_name || "–"} {alarm.device_mac && <span className="muted">({alarm.device_mac})</span>}</dd>
              <dt>Source</dt><dd>{alarm.source || "–"}</dd>
            </dl>
            <pre style={{ marginTop: 8 }}>{JSON.stringify(alarm.raw, null, 2)}</pre></details>
        </div>
      )}
      <MuteSheet issue={muting} onClose={() => setMuting(null)} onDone={changed} />
      <RuleEditor target={ruleFor && { type_key: ruleFor.type_key, name: ruleFor.alarm_name || ruleFor.event_key || ruleFor.type_key, params: ruleFor.params || [] }}
        onClose={() => setRuleFor(null)} onSaved={changed} />
    </Sheet>
  );
}

function FragmentKV({ k, v }: { k: string; v: string }) {
  return <><dt>{k}</dt><dd>{v}</dd></>;
}

function alarmEvidence(a: Alarm, comments: { text: string; author: string | null; created_at: string }[]): AlarmEvidence {
  return {
    alarm: {
      id: a.id, name: a.display_name, severity: a.display_severity, message: a.message, event_key: a.event_key, device_name: a.device_name,
      device_mac: a.device_mac, site_name: a.site_name, event_time: a.event_time, received_at: a.received_at,
      source: a.source, link: a.link,
    },
    comments: comments.map(({ text, author, created_at }) => ({ text, author, created_at })),
  };
}

// -- alarm types and rules -------------------------------------------------------------------
interface AlarmType {
  type_key: string; name: string; event_key: string | null; count: number; unlocated: number; last_id: number | null;
  last_received_at: string | null; params: string[]; rule: AlarmRule | null;
}
interface TypesResponse { types: AlarmType[]; fields: { key: string; label: string }[]; default_fields: string[] }

function AlarmTypes() {
  const toast = useToast();
  const { reloadAlarms, refresh } = useHub();
  const [data, setData] = useState<TypesResponse | null>(null);
  const [editing, setEditing] = useState<AlarmType | null>(null);
  const load = () => get<TypesResponse>("/api/alarm-types").then(setData).catch((e) => toast(e.message));
  useEffect(() => { load(); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  const relocate = async () => {
    try { const r = await post<{ located: number }>("/api/alarms/relocate"); toast(`Found the site of ${r.located} alarm${r.located === 1 ? "" : "s"}`); load(); reloadAlarms(); }
    catch (e) { toast((e as Error).message); }
  };
  if (!data) return <Spinner />;
  const unlocated = data.types.reduce((n, t) => n + t.unlocated, 0);
  return (
    <>
      <div className="notice small" style={{ marginBottom: 16 }}>
        Rules change how the hub <b>shows</b> an alarm type; UniFi's original alarm is always kept and shown under “UniFi's original alarm”.
        An alarm's site is found from the webhook's <code>?site=</code>, any device MAC the inventory knows, or the console named in the alarm
        (<code>UNIFIhost</code>). For an alarm type that names its console or site some other way, choose that field in its rule.
      </div>
      {unlocated > 0 && (
        <div className="row" style={{ marginBottom: 16 }}>
          <span className="small">{unlocated} alarm{unlocated === 1 ? " has" : "s have"} no site.</span>
          <button className="btn secondary sm" onClick={relocate}><MapPin aria-hidden />Look for their sites again</button>
        </div>
      )}
      <div className="card">
        {data.types.length === 0 ? <Empty title="No alarms received yet" /> : (
          <div className="table-wrap"><table>
            <thead><tr><th>Alarm type</th><th>Shown as</th><th>Received</th><th>Without a site</th><th /></tr></thead>
            <tbody>{data.types.map((t) => (
              <tr key={t.type_key}>
                <td><b>{t.name}</b>{t.event_key && t.event_key !== t.name && <div className="muted xs">{t.event_key}</div>}</td>
                <td>{t.rule ? <>{t.rule.display_name || <span className="muted">Same name</span>}{t.rule.severity && <> <Badge level={t.rule.severity}>{t.rule.severity}</Badge></>}</>
                  : <span className="muted">As UniFi sends it</span>}</td>
                <td>{t.count} {t.last_received_at && <span className="muted xs">· last {ago(t.last_received_at)}</span>}</td>
                <td>{t.unlocated ? <span className="error-text">{t.unlocated}</span> : "–"}</td>
                <td style={{ textAlign: "right" }}><button className="btn secondary sm" onClick={() => setEditing(t)}><SlidersHorizontal aria-hidden />{t.rule ? "Edit rule" : "Customise"}</button></td>
              </tr>
            ))}</tbody>
          </table></div>
        )}
      </div>
      <RuleEditor target={editing} onClose={() => setEditing(null)} onSaved={() => { load(); reloadAlarms(); refresh(); }} />
    </>
  );
}

function RuleEditor({ target, onClose, onSaved }: {
  target: { type_key: string; name: string; params: string[] } | null; onClose: () => void; onSaved: () => void;
}) {
  const toast = useToast();
  const [meta, setMeta] = useState<TypesResponse | null>(null);
  const [rule, setRule] = useState<AlarmRule | null>(null);
  const [form, setForm] = useState({ display_name: "", severity: "", description: "", visible_fields: [] as string[], site_param: "", device_param: "" });
  const [params, setParams] = useState<string[]>([]);
  useEffect(() => {
    if (!target) return;
    get<TypesResponse>("/api/alarm-types").then((d) => {
      setMeta(d);
      const t = d.types.find((x) => x.type_key === target.type_key);
      const r = t?.rule || null;
      setRule(r);
      setParams([...new Set([...(target.params || []), ...(t?.params || [])])]);
      setForm({ display_name: r?.display_name || "", severity: r?.severity || "", description: r?.description || "",
        visible_fields: r?.visible_fields?.length ? r.visible_fields : d.default_fields, site_param: r?.site_param || "", device_param: r?.device_param || "" });
    }).catch((e) => toast(e.message));
  }, [target]); // eslint-disable-line react-hooks/exhaustive-deps
  const toggle = (f: string) => setForm((x) => ({ ...x, visible_fields: x.visible_fields.includes(f) ? x.visible_fields.filter((y) => y !== f) : [...x.visible_fields, f] }));
  const move = (f: string, d: -1 | 1) => setForm((x) => {
    const v = [...x.visible_fields]; const i = v.indexOf(f); const j = i + d;
    if (i < 0 || j < 0 || j >= v.length) return x;
    [v[i], v[j]] = [v[j], v[i]];
    return { ...x, visible_fields: v };
  });
  const label = (f: string) => f.startsWith("param:") ? f.slice(6) : meta?.fields.find((x) => x.key === f)?.label || f;
  const save = async () => {
    if (!target) return;
    try {
      const r = await put<{ located: number }>("/api/alarm-rules", { match_key: target.type_key, ...form });
      toast(r.located ? `Saved. Found the site of ${r.located} more alarm${r.located === 1 ? "" : "s"}.` : "Saved");
      onSaved(); onClose();
    } catch (e) { toast((e as Error).message); }
  };
  const remove = async () => {
    if (!rule || !confirm("Remove this rule? The alarm type shows as UniFi sends it again.")) return;
    try { await del(`/api/alarm-rules/${rule.id}`); toast("Rule removed"); onSaved(); onClose(); } catch (e) { toast((e as Error).message); }
  };
  const options = [...(meta?.fields.map((f) => f.key) || []), ...params.map((p) => `param:${p}`)];
  return (
    <Sheet open={!!target} title={target ? `Alarm type: ${target.name}` : ""} onClose={onClose} footer={<>
      {rule && <button className="btn ghost" onClick={remove}>Remove rule</button>}
      <button className="btn ghost" onClick={onClose}>Cancel</button>
      <button className="btn" onClick={save}>Save</button>
    </>}>
      {target && meta && (
        <div className="stack">
          <p className="muted small" style={{ margin: 0 }}>Applies to every “{target.name}” alarm, past and future. UniFi's own values stay on record.</p>
          <label className="field">Name in the hub<input value={form.display_name} placeholder={target.name} maxLength={300} onChange={(e) => setForm({ ...form, display_name: e.target.value })} /></label>
          <label className="field">Severity<select value={form.severity} onChange={(e) => setForm({ ...form, severity: e.target.value })}>
            <option value="">As UniFi sends it</option><option value="critical">Critical</option><option value="warning">Warning</option><option value="info">Info</option>
          </select></label>
          <label className="field">What it means and what to do<textarea rows={3} value={form.description} maxLength={20000}
            onChange={(e) => setForm({ ...form, description: e.target.value })} placeholder="Shown with every alarm of this type" /></label>
          <fieldset className="radio-list"><legend>Details shown with the alarm</legend>
            {options.map((f) => {
              const on = form.visible_fields.includes(f);
              return (
                <div key={f} className="row" style={{ gap: 6 }}>
                  <label className="check grow"><input type="checkbox" checked={on} onChange={() => toggle(f)} />{label(f)}
                    {f.startsWith("param:") && <span className="muted xs"> (from the payload)</span>}</label>
                  {on && <><button type="button" className="btn ghost sm icon" aria-label={`Move ${label(f)} up`} onClick={() => move(f, -1)}>↑</button>
                    <button type="button" className="btn ghost sm icon" aria-label={`Move ${label(f)} down`} onClick={() => move(f, 1)}>↓</button></>}
                </div>
              );
            })}
            {params.length === 0 && <span className="muted xs">Open an alarm of this type to choose from the fields its payload carries.</span>}
          </fieldset>
          <label className="field">Field that names the console or site<select value={form.site_param} onChange={(e) => setForm({ ...form, site_param: e.target.value })}>
            <option value="">Automatic (site hint, device MAC, UNIFIhost)</option>
            {params.map((p) => <option key={p} value={p}>{p}</option>)}
          </select></label>
          <label className="field">Field that holds the device MAC<select value={form.device_param} onChange={(e) => setForm({ ...form, device_param: e.target.value })}>
            <option value="">Automatic</option>
            {params.map((p) => <option key={p} value={p}>{p}</option>)}
          </select></label>
        </div>
      )}
    </Sheet>
  );
}
