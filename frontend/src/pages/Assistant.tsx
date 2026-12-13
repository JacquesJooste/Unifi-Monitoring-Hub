import { useEffect, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { Play, RotateCcw, Send } from "lucide-react";
import { get, post } from "../api";
import { useCases } from "../cases";
import { Badge, Empty, PageHead, Spinner } from "../components/ui";
import { ago, when } from "../format";
import { Markdown } from "../markdown";
import { useHub } from "../state";
import type { Run } from "../types";

interface Agent { id: number; name: string; description: string | null }
interface ChatContext { agent_id: number; site_id: string | null; start: string; end: string; provider: string | null; model: string | null; findings: string | null; runId?: number }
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
  const [params] = useSearchParams();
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
  const log = useRef<HTMLDivElement>(null);

  const loadRuns = () => get<Run[]>("/api/runs").then(setRuns).catch(() => {});
  useEffect(() => {
    get<Agent[]>("/api/agents").then((a) => { setAgents(a); setAgent(a[0]?.id || 0); });
    loadRuns();
  }, []);
  useEffect(() => { log.current?.scrollTo({ top: log.current.scrollHeight }); }, [msgs]);

  const anyProvider = config && Object.values(config.providers).some((p) => p.configured);

  const show = (r: Run) => {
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
      setCtx(c);
    }
    const history = [...msgs, { role: "user" as const, content: q }];
    setMsgs(history); setQuestion(""); setBusy(true); setStatus("Thinking…");
    try {
      const prompt = "Answer the last user question using the following findings and conversation as context:\n" + JSON.stringify({ findings: c.findings, messages: history });
      const r0 = await post<Run>(`/api/agents/${c.agent_id}/run`, { site_id: c.site_id, start: c.start, end: c.end, provider: c.provider, model: c.model, prompt, chat: true });
      const r = await waitForRun(r0.id);
      if (r.status !== "succeeded") throw new Error(r.error || `Run ${r.status}`);
      setCtx({ ...c, provider: r.provider, model: r.model });
      setMsgs([...history, { role: "assistant", content: r.output || "" }]); setStatus(""); loadRuns();
    } catch (err) { setStatus((err as Error).message); setMsgs(msgs); setQuestion(q); } finally { setBusy(false); }
  };

  return (
    <>
      <PageHead title="AI assistant" sub="Summarise a site's health over a time window, then ask follow-up questions." />
      {config && !anyProvider && <div className="notice" style={{ marginBottom: 16 }}>No AI provider is configured. Add <code>ANTHROPIC_API_KEY</code> or <code>OPENAI_API_KEY</code> to <code>.env</code>, or run Ollama.</div>}

      <div className="card card-pad" style={{ marginBottom: 16 }}>
        <div className="grid-auto" style={{ gridTemplateColumns: "repeat(auto-fill, minmax(170px, 1fr))", alignItems: "end" }}>
          <label className="field">Agent<select value={agent} onChange={(e) => setAgent(+e.target.value)}>{agents.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}</select></label>
          <label className="field">Site<select value={site} onChange={(e) => setSite(e.target.value)}>
            <option value="">All monitored sites</option>{sites.map((s) => <option key={s.id} value={s.id}>{s.name || s.id}{s.monitored ? "" : " (not monitored)"}</option>)}</select></label>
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
                {run?.status === "succeeded" && <button className="btn secondary sm" onClick={() => addEvidence(`AI summary #${run.id}`, siteName(run.site_id), { run: run.id, window: [run.window_start, run.window_end], provider: run.provider, model: run.model, summary: run.output })}>Add to case</button>}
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
              <button className="btn ghost sm" onClick={() => { setCtx(null); setMsgs([]); setRun(null); }} disabled={busy}><RotateCcw aria-hidden />New</button>
            </div>
            <p className="muted small" style={{ margin: 0, padding: "12px 16px 0" }}>
              {ctx?.runId ? `Discussing summary #${ctx.runId}. Its site, window and provider are fixed for this conversation.`
                : ctx ? `Conversation about ${siteName(ctx.site_id) === "–" ? "all monitored sites" : siteName(ctx.site_id)}.`
                : "Ask anything about your sites using the selections above, or summarise first and discuss the findings."}
            </p>
            <div className="chat-log" ref={log} aria-live="polite">
              {msgs.map((m, i) => <div key={i} className={`bubble ${m.role}`}>{m.role === "assistant" ? <Markdown text={m.content} /> : m.content}</div>)}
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
