import { useEffect, useMemo, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { Bot } from "lucide-react";
import { get, post } from "../api";
import { useCases } from "../cases";
import { Badge, Empty, PageHead, Segmented, Sheet, Spinner } from "../components/ui";
import { ago, severityLevel, when } from "../format";
import { useHub } from "../state";
import type { AlarmEvidence } from "../report";
import type { Alarm } from "../types";

export default function Alarms() {
  const { alarms, live, seenAlarms, siteName, sites } = useHub();
  const [params, setParams] = useSearchParams();
  const [sev, setSev] = useState<"all" | "critical" | "warning" | "info">("all");
  const [site, setSite] = useState("");
  const [q, setQ] = useState("");
  useEffect(() => { seenAlarms(); }, [alarms.length]); // eslint-disable-line react-hooks/exhaustive-deps

  const rows = useMemo(() => alarms.filter((a) =>
    (sev === "all" || severityLevel(a.severity) === sev) && (!site || a.site_id === site) &&
    (!q || [a.alarm_name, a.event_key, a.device_name, a.device_mac, a.message].some((v) => v?.toLowerCase().includes(q.toLowerCase())))), [alarms, sev, site, q]);
  const openId = Number(params.get("id")) || null;
  const close = () => { params.delete("id"); setParams(params, { replace: true }); };
  const openAlarm = (id: number) => setParams({ id: String(id) });

  return (
    <>
      <PageHead title="Alarms" sub="Every alarm UniFi sends to the hub, newest first.">
        <Badge level={live === "live" ? "ok" : "warning"}>{live === "live" ? "Live" : live === "connecting" ? "Connecting…" : "Reconnecting…"}</Badge>
      </PageHead>
      <div className="row" style={{ marginBottom: 16 }}>
        <Segmented label="Severity" value={sev} onChange={setSev} options={[
          { value: "all", label: "All" }, { value: "critical", label: "Critical" }, { value: "warning", label: "Warning" }, { value: "info", label: "Info" }]} />
        <select value={site} onChange={(e) => setSite(e.target.value)} aria-label="Site">
          <option value="">All sites</option>
          {sites.map((s) => <option key={s.id} value={s.id}>{s.name || s.id}</option>)}
        </select>
        <input type="search" placeholder="Search alarms, devices, messages" value={q} onChange={(e) => setQ(e.target.value)} className="grow" style={{ minWidth: 200 }} aria-label="Search" />
      </div>

      <div className="card">
        {rows.length === 0 ? <Empty title={alarms.length ? "No alarms match" : "No alarms received yet"}>{alarms.length ? "Try another filter." : "Point a UniFi alarm webhook at the hub (see Setup)."}</Empty> : (
          <>
            <div className="table-wrap alarm-table">
              <table>
                <thead><tr><th>Received</th><th>Severity</th><th>Alarm</th><th>Device</th><th>Site</th><th>Message</th></tr></thead>
                <tbody>
                  {rows.map((a) => (
                    <tr key={a.id} className="alarm-row" onClick={() => openAlarm(a.id)}>
                      <td title={when(a.received_at)} style={{ whiteSpace: "nowrap" }}>{ago(a.received_at)}</td>
                      <td><Badge level={severityLevel(a.severity)}>{a.severity || "info"}</Badge></td>
                      <td><b>{a.alarm_name || a.event_key}</b></td>
                      <td>{a.device_name || a.device_mac || "–"}</td>
                      <td>{siteName(a.site_id)}</td>
                      <td className="muted" style={{ maxWidth: 420 }}>{a.message || ""}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <div className="alarm-cards">
              {rows.map((a) => (
                <div key={a.id} className={`issue ${severityLevel(a.severity)}`} onClick={() => openAlarm(a.id)}>
                  <div className="bar" />
                  <div style={{ minWidth: 0 }}><h4>{a.alarm_name || a.event_key}</h4>
                    <div className="meta">{[a.device_name || a.device_mac, siteName(a.site_id)].filter((x) => x && x !== "–").join(" · ")}</div>
                    {a.message && <div className="meta">{a.message}</div>}</div>
                  <div className="when">{ago(a.received_at)}</div>
                </div>
              ))}
            </div>
          </>
        )}
      </div>
      <AlarmSheet id={openId} onClose={close} />
    </>
  );
}

function AlarmSheet({ id, onClose }: { id: number | null; onClose: () => void }) {
  const { siteName } = useHub();
  const { addEvidence } = useCases();
  const navigate = useNavigate();
  const [alarm, setAlarm] = useState<Alarm | null>(null);
  const [comments, setComments] = useState<{ id: number; text: string; author: string | null; created_at: string }[]>([]);
  const [text, setText] = useState("");
  const [err, setErr] = useState("");
  useEffect(() => {
    setAlarm(null); setComments([]); setErr("");
    if (!id) return;
    get<Alarm>(`/api/alarms/${id}`).then(setAlarm).catch((e) => setErr(e.message));
    get(`/api/alarms/${id}/comments`).then(setComments).catch(() => {});
  }, [id]);
  const addComment = async () => {
    if (!text.trim() || !id) return;
    try { const c = await post(`/api/alarms/${id}/comments`, { text }); setComments((cs) => [...cs, c]); setText(""); }
    catch (e) { setErr((e as Error).message); }
  };
  return (
    <Sheet open={!!id} title={alarm?.alarm_name || alarm?.event_key || "Alarm"} onClose={onClose} footer={alarm && (
      <>
        <button className="btn secondary" onClick={() => addEvidence("alarm", alarm.alarm_name || alarm.event_key || `Alarm ${alarm.id}`,
          alarm.site_id ? siteName(alarm.site_id) : "Alarms", alarmEvidence(alarm, siteName(alarm.site_id), comments))}>Add to case</button>
        <button className="btn" onClick={() => navigate(`/assistant?alarm=${alarm.id}`)}><Bot aria-hidden />Ask AI about this alarm</button>
      </>
    )}>
      {err && <div className="notice error">{err}</div>}
      {!alarm ? <Spinner /> : (
        <div className="stack">
          <div className="row"><Badge level={severityLevel(alarm.severity)}>{alarm.severity || "info"}</Badge><span className="muted small">{when(alarm.received_at)}</span></div>
          {alarm.message && <p style={{ margin: 0 }}>{alarm.message}</p>}
          <dl className="kv">
            <dt>Device</dt><dd>{alarm.device_name || "–"} {alarm.device_mac && <span className="muted">({alarm.device_mac})</span>}</dd>
            <dt>Site</dt><dd>{siteName(alarm.site_id)}</dd>
            <dt>Event key</dt><dd>{alarm.event_key || "–"}</dd>
            <dt>Event time</dt><dd>{when(alarm.event_time)}</dd>
            <dt>Source</dt><dd>{alarm.source || "–"}</dd>
          </dl>
          {alarm.link && <a href={alarm.link} target="_blank" rel="noreferrer">Open in UniFi ↗</a>}
          <div>
            <h3 className="section-title" style={{ marginTop: 0 }}>Comments</h3>
            {comments.length === 0 && <p className="muted small" style={{ marginTop: 0 }}>No comments yet. Comments stay in the hub; they are not sent to UniFi.</p>}
            {comments.map((c) => <div key={c.id} className="bubble" style={{ marginBottom: 8 }}><div className="xs muted">{c.author ? `${c.author} · ` : ""}{when(c.created_at)}</div>{c.text}</div>)}
            <div className="row"><textarea rows={2} className="grow" value={text} onChange={(e) => setText(e.target.value)} placeholder="Add a comment" aria-label="Comment" />
              <button className="btn" onClick={addComment} disabled={!text.trim()}>Add</button></div>
          </div>
          <details><summary className="small">Raw webhook payload</summary><pre style={{ marginTop: 8 }}>{JSON.stringify(alarm.raw, null, 2)}</pre></details>
        </div>
      )}
    </Sheet>
  );
}

function alarmEvidence(a: Alarm, site: string, comments: { text: string; author: string | null; created_at: string }[]): AlarmEvidence {
  return {
    alarm: {
      id: a.id, name: a.alarm_name, severity: a.severity, message: a.message, event_key: a.event_key, device_name: a.device_name,
      device_mac: a.device_mac, site_name: a.site_id ? site : null, event_time: a.event_time, received_at: a.received_at,
      source: a.source, link: a.link,
    },
    comments: comments.map(({ text, author, created_at }) => ({ text, author, created_at })),
  };
}
