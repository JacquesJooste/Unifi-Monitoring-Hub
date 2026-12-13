/**
 * Case evidence and the printed case report.
 *
 * "Add to case" stores a structured snapshot of what the user was looking at, tagged with its
 * origin (an alarm, a site, an AI summary or an AI conversation). Each origin has its own layout
 * here, shared by the case editor and the report, so the report reads as a document rather than
 * a data dump: the facts that matter up front, supporting detail beneath, raw identifiers left out.
 */
import { Component, type ReactNode } from "react";
import { AlertTriangle, Bot, FileText, Image as ImageIcon, MapPin, MessagesSquare, StickyNote } from "lucide-react";
import { num, severityLevel, when } from "./format";
import { Markdown } from "./markdown";
import type { Case, CaseBlock, SiteLatest } from "./types";

// -- evidence shapes -----------------------------------------------------------------------
export interface AlarmEvidence {
  alarm: {
    id: number; name: string | null; severity: string | null; message: string | null; event_key: string | null;
    device_name: string | null; device_mac: string | null; site_name: string | null; event_time: string | null;
    received_at: string; source: string | null; link: string | null;
  };
  comments: { author: string | null; text: string; created_at: string }[];
}

export interface SiteEvidence {
  site: { name: string; unifi_name: string | null; console: string | null; timezone: string | null };
  captured_at: string;
  level: string | null;
  latest: SiteLatest | null;
  issues: { level: string; title: string; detail: string; since: string | null }[];
  offline_devices: { name: string; model: string | null }[];
}

export interface AiSummaryEvidence {
  run_id: number; site_name: string; window: { start: string | null; end: string | null };
  provider: string; model: string | null; summary: string; data_used: string[];
}

export interface AiConversationEvidence {
  site_name: string; window: { start: string | null; end: string | null }; provider: string | null; model: string | null;
  summary_run_id: number | null; alarm: { id: number; name: string | null } | null;
  messages: { role: "user" | "assistant"; content: string }[];
}

export type EvidenceSource = "alarm" | "site" | "ai_summary" | "ai_conversation";

const KINDS: Record<string, { label: string; icon: typeof FileText }> = {
  alarm: { label: "Alarm", icon: AlertTriangle },
  site: { label: "Site snapshot", icon: MapPin },
  ai_summary: { label: "AI summary", icon: Bot },
  ai_conversation: { label: "AI conversation", icon: MessagesSquare },
  evidence: { label: "Evidence", icon: FileText },
  text: { label: "Notes", icon: StickyNote },
  image: { label: "Image", icon: ImageIcon },
};

export function blockKind(b: CaseBlock) {
  return KINDS[b.kind === "evidence" ? b.source || "evidence" : b.kind] || KINDS.evidence;
}

export const safeImage = (src: string) => /^data:image\/(png|jpeg|gif|webp);base64,[a-z0-9+/=]+$/i.test(src);

function parse<T>(content: string): T | null {
  try { return JSON.parse(content) as T; } catch { return null; }
}

const range = (w: { start: string | null; end: string | null }) => `${when(w.start)} to ${when(w.end)}`;
const providerName = (p: string | null | undefined, m: string | null | undefined) =>
  [{ anthropic: "Claude", openai: "OpenAI", ollama: "Ollama" }[p || ""] || p, m].filter(Boolean).join(" · ");
const LEVEL_TEXT: Record<string, string> = { critical: "Critical", warning: "Needs attention", ok: "Healthy", info: "Info" };

function Facts({ rows }: { rows: [string, ReactNode][] }) {
  const shown = rows.filter(([, v]) => v !== null && v !== undefined && v !== "" && v !== "–");
  if (!shown.length) return null;
  return <dl className="r-facts">{shown.map(([k, v]) => <div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}</dl>;
}

function Level({ level, children }: { level: string | null | undefined; children?: ReactNode }) {
  const l = level || "info";
  return <span className={`r-level ${l}`}>{children ?? LEVEL_TEXT[l] ?? l}</span>;
}

// -- per-origin layouts ----------------------------------------------------------------------
function AlarmView({ d }: { d: AlarmEvidence }) {
  const a = d.alarm;
  return (
    <>
      <p className="r-lead"><Level level={severityLevel(a.severity)}>{a.severity || "info"}</Level>{a.message || a.name || a.event_key}</p>
      <Facts rows={[
        ["Site", a.site_name],
        ["Device", a.device_name ? <>{a.device_name}{a.device_mac && <span className="r-muted"> · {a.device_mac}</span>}</> : a.device_mac],
        ["Occurred", a.event_time ? when(a.event_time) : null],
        ["Received by the hub", when(a.received_at)],
        ["Event", a.event_key],
        ["Reported by", a.source],
      ]} />
      {d.comments.length > 0 && (
        <div className="r-sub">
          <h5>Comments</h5>
          <ul className="r-comments">{d.comments.map((c, i) => (
            <li key={i}><span className="r-muted">{c.author || "Someone"} · {when(c.created_at)}</span>{c.text}</li>
          ))}</ul>
        </div>
      )}
      {a.link && <p className="r-link"><a href={a.link} target="_blank" rel="noreferrer">Open this alarm in UniFi</a></p>}
    </>
  );
}

function SiteView({ d }: { d: SiteEvidence }) {
  const l = d.latest;
  const clients = l ? (l.wifi_clients || 0) + (l.wired_clients || 0) + (l.guest_clients || 0) : null;
  return (
    <>
      <p className="r-lead">{d.level && <Level level={d.level} />}Snapshot taken {when(d.captured_at)}{l?.ts ? `, from the poll at ${when(l.ts)}` : ""}.</p>
      {l ? (
        <div className="r-metrics">
          <div><b>{num(l.total_devices)}</b><span>Devices</span></div>
          <div className={l.offline_devices ? "bad" : ""}><b>{num(l.offline_devices)}</b><span>Offline</span></div>
          <div><b>{num(clients)}</b><span>Clients</span><small>{num(l.wifi_clients)} Wi-Fi · {num(l.wired_clients)} wired · {num(l.guest_clients)} guest</small></div>
          <div className={l.wan_uptime_pct != null && l.wan_uptime_pct < 99 ? "bad" : ""}><b>{l.wan_uptime_pct != null ? `${num(l.wan_uptime_pct, 2)}%` : "–"}</b><span>WAN uptime</span></div>
          <div className={l.critical_notifications ? "bad" : ""}><b>{num(l.critical_notifications)}</b><span>Critical notices</span></div>
        </div>
      ) : <p className="r-muted">No health data had been polled for this site yet.</p>}
      <Facts rows={[
        ["Console", d.site.console],
        ["UniFi site", d.site.unifi_name && d.site.unifi_name !== d.site.name && d.site.unifi_name.toLowerCase() !== "default" ? d.site.unifi_name : null],
        ["Internet provider", l?.isp_name],
        ["Timezone", d.site.timezone],
      ]} />
      {d.issues.length > 0 && (
        <div className="r-sub">
          <h5>Open issues at the time</h5>
          <ul className="r-issues">{d.issues.map((i, n) => (
            <li key={n}><Level level={i.level} /><span><b>{i.title}</b>{i.detail && <span className="r-muted"> {i.detail}</span>}</span></li>
          ))}</ul>
        </div>
      )}
      {d.offline_devices.length > 0 && (
        <div className="r-sub">
          <h5>Offline devices</h5>
          <p className="r-inline-list">{d.offline_devices.map((x) => `${x.name}${x.model ? ` (${x.model})` : ""}`).join(", ")}</p>
        </div>
      )}
    </>
  );
}

function AiSummaryView({ d }: { d: AiSummaryEvidence }) {
  return (
    <>
      <Facts rows={[["Scope", d.site_name], ["Period", range(d.window)], ["Model", providerName(d.provider, d.model)]]} />
      <div className="r-ai"><Markdown text={d.summary} /></div>
      <p className="r-provenance">Written by AI from the hub's monitoring data{d.data_used.length ? ` (${d.data_used.join(", ").replace(/_/g, " ")})` : ""}. Check key facts before acting on them.</p>
    </>
  );
}

function AiConversationView({ d }: { d: AiConversationEvidence }) {
  return (
    <>
      <Facts rows={[
        ["About", d.alarm ? `Alarm: ${d.alarm.name || `#${d.alarm.id}`}` : d.summary_run_id ? `AI summary #${d.summary_run_id}` : null],
        ["Scope", d.site_name], ["Period", range(d.window)], ["Model", providerName(d.provider, d.model)],
      ]} />
      <div className="r-chat">{d.messages.map((m, i) => (
        <div key={i} className={`r-turn ${m.role}`}>
          <span className="r-who">{m.role === "user" ? "Question" : "Answer"}</span>
          {m.role === "user" ? <p>{m.content}</p> : <Markdown text={m.content} />}
        </div>
      ))}</div>
      <p className="r-provenance">Answers written by AI from the hub's monitoring data. Check key facts before acting on them.</p>
    </>
  );
}

/** Evidence added before evidence had an origin: shown as a readable list of its fields. */
function GenericView({ content }: { content: string }) {
  const value = parse<unknown>(content);
  if (value === null || typeof value !== "object") return <p className="r-text">{content}</p>;
  const label = (k: string) => k.replace(/([a-z])([A-Z])/g, "$1 $2").replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase());
  const render = (v: unknown): ReactNode =>
    v === null || v === undefined || v === "" ? "–"
      : Array.isArray(v) ? (v.every((x) => typeof x !== "object") ? v.join(", ") : <ul>{v.map((x, i) => <li key={i}>{render(x)}</li>)}</ul>)
      : typeof v === "object" ? <dl className="r-facts nested">{Object.entries(v as object).map(([k, x]) => <div key={k}><dt>{label(k)}</dt><dd>{render(x)}</dd></div>)}</dl>
      : /^\d{4}-\d\d-\d\dT/.test(String(v)) ? when(String(v)) : String(v);
  return <>{render(value)}</>;
}

export function EvidenceView({ block }: { block: CaseBlock }) {
  if (block.kind === "text") return block.content.trim() ? <p className="r-text">{block.content}</p> : <p className="r-muted">Empty note</p>;
  if (block.kind === "image") return safeImage(block.content) ? <img className="r-image" alt={block.title} src={block.content} /> : <p className="r-muted">Invalid image data</p>;
  const d = parse<any>(block.content);
  if (d && block.source === "alarm" && d.alarm) return <EvidenceBoundary key={block.content} fallback={<GenericView content={block.content} />}><AlarmView d={d} /></EvidenceBoundary>;
  if (d && block.source === "site" && d.site) return <EvidenceBoundary key={block.content} fallback={<GenericView content={block.content} />}><SiteView d={d} /></EvidenceBoundary>;
  if (d && block.source === "ai_summary" && typeof d.summary === "string") return <EvidenceBoundary key={block.content} fallback={<GenericView content={block.content} />}><AiSummaryView d={d} /></EvidenceBoundary>;
  if (d && block.source === "ai_conversation" && Array.isArray(d.messages)) return <EvidenceBoundary key={block.content} fallback={<GenericView content={block.content} />}><AiConversationView d={d} /></EvidenceBoundary>;
  return <GenericView content={block.content} />;
}

class EvidenceBoundary extends Component<{ fallback: ReactNode; children: ReactNode }, { failed: boolean }> {
  state = { failed: false };

  static getDerivedStateFromError() {
    return { failed: true };
  }

  render() {
    return this.state.failed ? this.props.fallback : this.props.children;
  }
}

// -- the report ------------------------------------------------------------------------------
function ReportItem({ block, index }: { block: CaseBlock; index: string }) {
  const kind = blockKind(block);
  const Icon = kind.icon;
  return (
    <article className={`r-item kind-${block.kind === "evidence" ? block.source || "evidence" : block.kind}`}>
      <header>
        <span className="r-kind"><Icon aria-hidden />{kind.label}</span>
        <h4><span className="r-num">{index}</span>{block.title || kind.label}</h4>
      </header>
      <div className="r-body"><EvidenceView block={block} /></div>
      {block.note?.trim() && <aside className="r-note"><b>Analyst note</b><p>{block.note}</p></aside>}
      {block.added_by && <footer className="r-added">Added by {block.added_by}{block.added_at ? `, ${when(block.added_at)}` : ""}</footer>}
    </article>
  );
}

export function groupBlocks(blocks: CaseBlock[]): [string, CaseBlock[]][] {
  const groups = new Map<string, CaseBlock[]>();
  for (const b of blocks) {
    const g = b.group.trim() || "General";
    groups.set(g, [...(groups.get(g) || []), b]);
  }
  return [...groups];
}

export function CaseReport({ c, id }: { c: Case; id?: string }) {
  const groups = groupBlocks(c.blocks);
  const counts = c.blocks.reduce<Record<string, number>>((acc, b) => { const k = blockKind(b).label; acc[k] = (acc[k] || 0) + 1; return acc; }, {});
  const labels = c.labels.split(",").map((x) => x.trim()).filter(Boolean);
  return (
    <div className="report" id={id}>
      <header className="r-cover">
        <div className="r-brand"><img src="/logo-badge.svg" alt="" /><span>Elevate Living<small>Network monitoring</small></span></div>
        <p className="r-eyebrow">Investigation report · Case {c.id}</p>
        <h1>{c.title}</h1>
        {labels.length > 0 && <div className="r-tags">{labels.map((l) => <span key={l}>{l}</span>)}</div>}
        <dl className="r-meta">
          {c.created_by && <div><dt>Prepared by</dt><dd>{c.created_by}</dd></div>}
          <div><dt>Opened</dt><dd>{when(c.created_at)}</dd></div>
          <div><dt>Last updated</dt><dd>{when(c.updated_at)}</dd></div>
          <div><dt>Contains</dt><dd>{Object.entries(counts).map(([k, n]) => `${n} × ${k}`).join(", ") || "Nothing yet"}</dd></div>
        </dl>
      </header>

      {c.summary?.trim() && (
        <section className="r-summary">
          <h2>Summary</h2>
          <p className="r-text">{c.summary}</p>
        </section>
      )}

      {groups.length > 1 && (
        <nav className="r-contents" aria-label="Contents">
          <h2>Contents</h2>
          <ol>{groups.map(([g, bs], gi) => <li key={g}><span>{gi + 1}. {g}</span><span className="r-muted">{bs.length} item{bs.length === 1 ? "" : "s"}</span></li>)}</ol>
        </nav>
      )}

      {groups.map(([g, bs], gi) => (
        <section key={g} className="r-section">
          <h2><span className="r-num">{gi + 1}</span>{g}</h2>
          {bs.map((b, i) => <ReportItem key={i} block={b} index={`${gi + 1}.${i + 1}`} />)}
        </section>
      ))}

      {c.blocks.length === 0 && <p className="r-muted">This case has no evidence or notes yet.</p>}
      <footer className="r-footer">Generated by the Elevate Living network monitoring hub · {when(new Date().toISOString())} · Times are local to the reader's device.</footer>
    </div>
  );
}
