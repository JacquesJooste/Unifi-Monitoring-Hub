import { useEffect, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { AlertTriangle, FolderPlus, Play, RotateCcw, Send, X } from "lucide-react";
import { useAuth } from "../auth";
import { get, post } from "../api";
import { useCases } from "../cases";
import { Badge, Empty, PageHead, Spinner } from "../components/ui";
import { ago, when } from "../format";
import { Markdown } from "../markdown";
import { useHub } from "../state";
import type { AiConversationEvidence, AiSummaryEvidence } from "../report";
import type { Alarm, Run } from "../types";

interface Agent { id: number; name: string; description: string | null }
interface ChatContext {
  agent_id: number; site_id: string | null; start: string; end: string; provider: string | null; model: string | null;
  findings: string | null; runId?: number; alarm?: Alarm | null; selectionsCaptured?: boolean;
}
interface Msg { role: "user" | "assistant"; content: string }

const PROVIDERS = [["", "Agent default"], ["anthropic", "Claude"], ["openai", "OpenAI"], ["ollama", "Ollama (local)"]];
const WINDOWS = [[6, "Last 6 hours"], [24, "Last 24 hours"], [168, "Last 7 days"], [720, "Last 30 days"]] as const;

async function waitForRun(id: number): Promise<Run> {
  for (;;) {
    await new Promise((r) => setTimeout(r, 2000));
    const r = await get<Run>(`/api/runs/${id}`);
    if (!["queued", "running"].includes(r.status)) return r;
  }
}

export default function Assistant() {
  const { sites, siteName, config } = useHub();
  const { addEvidence } = useCases();
  const { can } = useAuth();
  const [params, setParams] = useSearchParams();
  const [agents, setAgents] = useState<Agent[]>([]);
  const [agent, setAgent] = useState<number>(0);
  const [site, setSite] = useState(params.get("site") || "");
  const [hours, setHours] = useState(24);
  const [provider, setProvider] = useState("");
  const [model, setModel] = useState("");
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState("");
  const [run, setRun] = useState<Run | null>(null);
  const [runs, setRuns] = useState<Run[]>([]);
  const [ctx, setCtx] = useState<ChatContext | null>(null);
  const [msgs, setMsgs] = useState<Msg[]>([]);
  const [question, setQuestion] = useState("");
  const [alarm, setAlarm] = useState<Alarm | null>(null);
  const log = useRef<HTMLDivElement>(null);

  const loadRuns = () => get<Run[]>("/api/runs").then(setRuns).catch(() => {});
  useEffect(() => {
    get<Agent[]>("/api/agents").then((a) => { setAgents(a); setAgent(a[0]?.id || 0); });
    loadRuns();
  }, []);
  useEffect(() => { log.current?.scrollTo({ top: log.current.scrollHeight }); }, [msgs]);

  // "Ask AI about this alarm": discuss one alarm, with the data window around when it happened.
  const alarmParam = params.get("alarm");
  useEffect(() => {
    if (!alarmParam) { setAlarm(null); return; }
    get<Alarm>(`/api/alarms/${alarmParam}`).then((a) => {
      setAlarm(a); setRun(null); setMsgs([]);
      if (a.site_id) setSite(a.site_id);
      const t = new Date(a.event_time || a.received_at).getTime();
      const end = new Date(Math.min(Date.now(), t + 12 * 3600000)), start = new Date(t - 12 * 3600000);
      setCtx({ agent_id: agent, site_id: a.site_id, start: start.toISOString(), end: end.toISOString(), provider: null, model: null, findings: null, alarm: a, selectionsCaptured: false });
      setQuestion("What most likely caused this alarm, is it still a problem, and what should we do about it?");
    }).catch(() => setAlarm(null));
  }, [alarmParam, agent]); // eslint-disable-line react-hooks/exhaustive-deps
  const clearAlarm = () => { setParams({}); setCtx(null); setMsgs([]); setQuestion(""); };

  const anyProvider = config && Object.values(config.providers).some((p) => p.configured);

  const show = (r: Run) => {
    if (params.get("alarm")) setParams({});
    setRun(r);
    if (r.status === "succeeded") {
      setCtx({ agent_id: r.agent_id, site_id: r.site_id, start: r.window_start!, end: r.window_end!, provider: r.provider, model: r.model, findings: r.output, runId: r.id });
      setMsgs([]);
    }
  };

  const summarise = async () => {
    setBusy(true); setStatus("The agent is gathering data and writing a summary…");
    try {
      const r0 = await post<Run>(`/api/agents/${agent}/run`, { site_id: site || null, hours, provider: provider || null, model: model || null });
      const r = await waitForRun(r0.id);
      show(r); setStatus(r.status === "succeeded" ? "" : `Run ${r.status}`); loadRuns();
    } catch (e) { setStatus((e as Error).message); } finally { setBusy(false); }
  };

  const ask = async (e: React.FormEvent) => {
    e.preventDefault();
    const q = question.trim();
    if (!q || busy) return;
    let c = ctx;
    if (!c) {
      const end = new Date(), start = new Date(end.getTime() - hours * 3600000);
      c = { agent_id: agent, site_id: site || null, start: start.toISOString(), end: end.toISOString(), provider: provider || null, model: model || null, findings: null };
    }
    if (c.alarm && !c.selectionsCaptured) c = { ...c, provider: provider || null, model: model || null, selectionsCaptured: true };
    setCtx(c);
    const history = [...msgs, { role: "user" as const, content: q }];
    setMsgs(history); setQuestion(""); setBusy(true); setStatus("Thinking…");
    try {
      const about = c.alarm ? {
        alarm: { name: c.alarm.alarm_name, severity: c.alarm.severity, message: c.alarm.message, event_key: c.alarm.event_key,
          device: c.alarm.device_name, device_mac: c.alarm.device_mac, site: siteName(c.alarm.site_id), time: c.alarm.event_time || c.alarm.received_at },
      } : {};
      const prompt = "Answer the last user question using the following " + (c.alarm ? "alarm, " : "") + "findings and conversation as context:\n"
        + JSON.stringify({ ...about, findings: c.findings, messages: history });
      const r0 = await post<Run>(`/api/agents/${c.agent_id}/run`, { site_id: c.site_id, start: c.start, end: c.end, provider: c.provider, model: c.model, prompt, chat: true });
      const r = await waitForRun(r0.id);
      if (r.status !== "succeeded") throw new Error(r.error || `Run ${r.status}`);
      setCtx({ ...c, provider: r.provider, model: r.model });
      setMsgs([...history, { role: "assistant", content: r.output || "" }]); setStatus(""); loadRuns();
    } catch (err) { setStatus((err as Error).message); setMsgs(msgs); setQuestion(q); } finally { setBusy(false); }
  };

  const scopeName = (id: string | null | undefined) => (siteName(id) === "–" ? "All monitored sites" : siteName(id));
  const addSummary = (r: Run) => addEvidence("ai_summary", `AI summary: ${scopeName(r.site_id)}`, r.site_id ? siteName(r.site_id) : "All sites", {
    run_id: r.id, site_name: scopeName(r.site_id), window: { start: r.window_start, end: r.window_end }, provider: r.provider, model: r.model,
    summary: r.output || "", data_used: [...new Set((r.tool_calls || []).map((t) => t.name))],
  } satisfies AiSummaryEvidence);
  const addConversation = (messages: Msg[]) => {
    if (!ctx) return;
    const first = messages.find((m) => m.role === "user")?.content || "";
    const title = ctx.alarm ? `AI on alarm: ${ctx.alarm.alarm_name || ctx.alarm.event_key || `#${ctx.alarm.id}`}`
      : `AI Q&A: ${first.length > 70 ? `${first.slice(0, 70)}…` : first}`;
    addEvidence("ai_conversation", title, ctx.site_id ? siteName(ctx.site_id) : "All sites", {
      site_name: scopeName(ctx.site_id), window: { start: ctx.start, end: ctx.end }, provider: ctx.provider, model: ctx.model,
      summary_run_id: ctx.runId ?? null, alarm: ctx.alarm ? { id: ctx.alarm.id, name: ctx.alarm.alarm_name || ctx.alarm.event_key } : null, messages,
    } satisfies AiConversationEvidence);
  };
  const answered = msgs.some((m) => m.role === "assistant");

  return (
    <>
      <PageHead title="AI assistant" sub="Summarise a site's health over a time window, then ask follow-up questions." />
      {config && !anyProvider && <div className="notice" style={{ marginBottom: 16 }}>No AI provider is configured. {can("admin") ? <>Add an Anthropic or OpenAI key, or an Ollama address, under <Link to="/admin">Administration → Settings</Link>.</> : "Ask a hub administrator to add an AI provider key."}</div>}

      <div className="card card-pad" style={{ marginBottom: 16 }}>
        <div className="grid-auto" style={{ gridTemplateColumns: "repeat(auto-fill, minmax(170px, 1fr))", alignItems: "end" }}>
          <label className="field">Agent<select value={agent} onChange={(e) => setAgent(+e.target.value)}>{agents.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}</select></label>
          <label className="field">Site<select value={site} onChange={(e) => setSite(e.target.value)}>
            <option value="">All monitored sites</option>{sites.map((s) => <option key={s.id} value={s.id}>{s.display_name}{s.monitored ? "" : " (not monitored)"}</option>)}</select></label>
          <label className="field">Window<select value={hours} onChange={(e) => setHours(+e.target.value)}>{WINDOWS.map(([h, l]) => <option key={h} value={h}>{l}</option>)}</select></label>
          <label className="field">Provider<select value={provider} onChange={(e) => setProvider(e.target.value)}>{PROVIDERS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></label>
          <label className="field">Model<input value={model} onChange={(e) => setModel(e.target.value)} placeholder="Default" /></label>
          <button className="btn" onClick={summarise} disabled={busy || !agent}><Play aria-hidden />Summarise</button>
        </div>
      </div>

      <div className="two-col">
        <div className="stack">
          {(run || busy) && (
            <section className="card">
              <div className="card-head">
                <h2>{run ? `Summary · ${siteName(run.site_id) === "–" ? "All sites" : siteName(run.site_id)}` : "Summary"}</h2>
                {run?.status === "succeeded" && <button className="btn secondary sm" onClick={() => addSummary(run)}><FolderPlus aria-hidden />Add to case</button>}
              </div>
              <div className="card-pad">
                {busy && !run ? <div className="row"><Spinner />{status}</div>
                  : run?.error ? <div className="error-text">{run.error}</div>
                  : <><Markdown text={run?.output} />{!!run?.tool_calls?.length && <p className="muted xs">Data used: {[...new Set(run.tool_calls.map((c) => c.name))].join(", ")}</p>}</>}
              </div>
            </section>
          )}

          <section className="card">
            <div className="card-head">
              <h2>Conversation</h2>
              <div className="row">
                {answered && <button className="btn secondary sm" onClick={() => addConversation(msgs)} disabled={busy} title="Add the whole conversation to the open case"><FolderPlus aria-hidden />Add to case</button>}
                <button className="btn ghost sm" onClick={() => { if (alarm) clearAlarm(); setCtx(null); setMsgs([]); setRun(null); }} disabled={busy}><RotateCcw aria-hidden />New</button>
              </div>
            </div>
            {ctx?.alarm && (
              <div className="alarm-context">
                <AlertTriangle aria-hidden />
                <div className="grow"><b>{ctx.alarm.alarm_name || ctx.alarm.event_key || `Alarm #${ctx.alarm.id}`}</b>
                  <div className="muted xs">{[ctx.alarm.device_name, siteName(ctx.alarm.site_id) === "–" ? null : siteName(ctx.alarm.site_id), when(ctx.alarm.event_time || ctx.alarm.received_at)].filter(Boolean).join(" · ")}</div></div>
                <button className="btn ghost sm icon" onClick={clearAlarm} aria-label="Stop discussing this alarm" disabled={busy}><X aria-hidden /></button>
              </div>
            )}
            <p className="muted small" style={{ margin: 0, padding: "12px 16px 0" }}>
              {ctx?.alarm ? "Discussing this alarm, with hub data from 12 hours either side of it."
                : ctx?.runId ? `Discussing summary #${ctx.runId}. Its site, window and provider are fixed for this conversation.`
                : ctx ? `Conversation about ${siteName(ctx.site_id) === "–" ? "all monitored sites" : siteName(ctx.site_id)}.`
                : "Ask anything about your sites using the selections above, or summarise first and discuss the findings."}
            </p>
            <div className="chat-log" ref={log} aria-live="polite">
              {msgs.map((m, i) => (
                <div key={i} className={`bubble ${m.role}`}>
                  {m.role === "assistant" ? <>
                    <Markdown text={m.content} />
                    <button className="bubble-action" onClick={() => addConversation(msgs.slice(Math.max(0, i - 1), i + 1))} disabled={busy}>
                      <FolderPlus aria-hidden />Add this answer to case</button>
                  </> : m.content}
                </div>
              ))}
              {busy && msgs.length > 0 && <div className="row muted small"><Spinner />{status}</div>}
            </div>
            <form onSubmit={ask} className="row" style={{ padding: 16, borderTop: "1px solid var(--border)" }}>
              <textarea rows={2} className="grow" value={question} onChange={(e) => setQuestion(e.target.value)} placeholder="Ask about outages, ISP quality, noisy devices…" aria-label="Question"
                onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); (e.currentTarget.form as HTMLFormElement).requestSubmit(); } }} />
              <button className="btn" type="submit" disabled={busy || !question.trim()} aria-label="Send"><Send aria-hidden /></button>
            </form>
            {status && !busy && <div className="error-text small" style={{ padding: "0 16px 12px" }}>{status}</div>}
          </section>
        </div>

        <section className="card">
          <div className="card-head"><h2>Recent runs</h2></div>
          {runs.length === 0 ? <Empty title="No runs yet" /> : runs.map((r) => (
            <div key={r.id} className={`issue ${r.status === "failed" ? "critical" : "info"}`} onClick={() => !busy && show(r)}>
              <div className="bar" />
              <div style={{ minWidth: 0 }}>
                <h4>#{r.id} · {siteName(r.site_id) === "–" ? "All sites" : siteName(r.site_id)}</h4>
                <div className="meta">{r.provider}{r.model ? ` · ${r.model}` : ""} · {when(r.created_at)}</div>
              </div>
              <div className="when"><Badge level={r.status === "succeeded" ? "ok" : r.status === "failed" ? "critical" : "info"}>{r.status}</Badge><div>{ago(r.created_at)}</div></div>
            </div>
          ))}
        </section>
      </div>
    </>
  );
}
