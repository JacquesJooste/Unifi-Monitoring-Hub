import { useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { AlertOctagon, AlertTriangle, BellOff, CheckCircle2, ChevronDown, ChevronRight, Flag, MessageSquare, RefreshCw } from "lucide-react";
import { del, get } from "../api";
import { useAuth } from "../auth";
import { useCases } from "../cases";
import { CommentThread, FlagBanner, HubEdits, MuteSheet, muteLabel, SourceNote, type Muteable } from "../components/Layer";
import { Badge, Empty, PageHead, Segmented, Sheet, Spinner, useToast } from "../components/ui";
import { ago, num, severityLevel, when } from "../format";
import { useHub } from "../state";
import type { SiteEvidence } from "../report";
import type { Issue, Site } from "../types";

const RANK = { critical: 0, warning: 1, ok: 2, nodata: 3 } as const;

export default function Monitor() {
  const { priority, sites, alarms, refresh } = useHub();
  const { can } = useAuth();
  const toast = useToast();
  const navigate = useNavigate();
  const [filter, setFilter] = useState<"all" | "critical" | "warning">("all");
  const [showInfo, setShowInfo] = useState(false);
  const [showMuted, setShowMuted] = useState(false);
  const [openSiteId, setOpenSiteId] = useState<string | null>(null);
  const [muting, setMuting] = useState<Muteable | null>(null);
  const [busy, setBusy] = useState(false);
  const openSite = sites.find((s) => s.id === openSiteId) || null;

  const monitored = useMemo(() => {
    const lv = priority?.site_levels || {};
    const key = (s: Site) => (s.latest ? lv[s.id] || "ok" : "nodata") as keyof typeof RANK;
    return sites.filter((s) => s.monitored).map((s) => ({ site: s, level: key(s) }))
      .sort((a, b) => RANK[a.level] - RANK[b.level] || a.site.display_name.localeCompare(b.site.display_name));
  }, [sites, priority]);

  if (!priority) return <><PageHead title="Monitor" /><Spinner /></>;

  const urgent = priority.issues.filter((i) => i.level !== "info" && (filter === "all" || i.level === filter));
  const info = priority.issues.filter((i) => i.level === "info");
  const muted = priority.muted || [];
  const open = (i: Issue) => {
    if (i.target?.startsWith("alarm:")) navigate(`/alarms?id=${i.target.slice(6)}`);
    else if (i.target?.startsWith("site:")) setOpenSiteId(i.target.slice(5));
    else if (i.target === "setup") navigate("/setup");
  };
  const reload = async () => { setBusy(true); try { await refresh(); } finally { setBusy(false); } };
  const canMute = can("configure");
  const unmute = async (i: Issue) => {
    if (!i.mute) return;
    try { await del(`/api/mutes/${i.mute.id}`); toast("Unmuted"); await refresh(); } catch (e) { toast((e as Error).message); }
  };

  return (
    <>
      <PageHead title="Monitor" sub={`What needs attention across ${priority.sites.total} monitored site${priority.sites.total === 1 ? "" : "s"}, most urgent first.`}>
        <span className="muted small">Updated {ago(priority.generated_at)}</span>
        <button className="btn secondary" onClick={reload} disabled={busy}><RefreshCw aria-hidden />Refresh</button>
      </PageHead>

      <StatusHero overall={priority.overall} counts={priority.counts} sites={priority.sites} />

      {priority.sites.total === 0 ? (
        <div className="card" style={{ marginTop: 16 }}>
          <Empty title="No sites monitored yet">Add a UniFi account and choose sites to monitor under <a href="/setup" onClick={(e) => { e.preventDefault(); navigate("/setup"); }}>Setup</a>.</Empty>
        </div>
      ) : (
        <div className="two-col" style={{ marginTop: 16 }}>
          <section className="card" aria-labelledby="attention">
            <div className="card-head">
              <h2 id="attention">Needs attention</h2>
              <Segmented label="Filter issues" value={filter} onChange={setFilter} options={[
                { value: "all", label: `All ${priority.counts.critical + priority.counts.warning}` },
                { value: "critical", label: `Critical ${priority.counts.critical}` },
                { value: "warning", label: `Warning ${priority.counts.warning}` },
              ]} />
            </div>
            {urgent.length ? urgent.map((i) => <IssueRow key={i.fingerprint} issue={i} onOpen={() => open(i)} onMute={canMute ? () => setMuting(i) : undefined} />)
              : <Empty title="Nothing urgent" icon={<CheckCircle2 color="var(--ok)" />}>No critical or warning issues right now.</Empty>}
            {info.length > 0 && (
              <>
                <button className="btn ghost fold" onClick={() => setShowInfo((v) => !v)} aria-expanded={showInfo}>
                  {showInfo ? <ChevronDown aria-hidden /> : <ChevronRight aria-hidden />}For information ({info.length})
                </button>
                {showInfo && info.map((i) => <IssueRow key={i.fingerprint} issue={i} onOpen={() => open(i)} onMute={canMute ? () => setMuting(i) : undefined} />)}
              </>
            )}
            {muted.length > 0 && (
              <>
                <button className="btn ghost fold" onClick={() => setShowMuted((v) => !v)} aria-expanded={showMuted}>
                  {showMuted ? <ChevronDown aria-hidden /> : <ChevronRight aria-hidden />}<BellOff aria-hidden />Muted ({muted.length})
                </button>
                {showMuted && muted.map((i) => (
                  <IssueRow key={i.fingerprint} issue={i} onOpen={() => open(i)} mutedNote={i.mute && `${muteLabel(i.mute)}${i.mute.reason ? ` · ${i.mute.reason}` : ""}${i.mute.created_by ? ` · ${i.mute.created_by}` : ""}`}
                    onUnmute={canMute ? () => unmute(i) : undefined} />
                ))}
              </>
            )}
          </section>

          <div className="stack">
            <section className="card" aria-labelledby="latest">
              <div className="card-head"><h2 id="latest">Latest alarms</h2><a href="/alarms" onClick={(e) => { e.preventDefault(); navigate("/alarms"); }} className="small">View all</a></div>
              {alarms.filter((a) => !a.muted).length ? alarms.filter((a) => !a.muted).slice(0, 6).map((a) => (
                <div key={a.id} className={`issue ${severityLevel(a.display_severity)}`} onClick={() => navigate(`/alarms?id=${a.id}`)}>
                  <div className="bar" />
                  <div><h4>{a.overlay?.flagged && <Flag className="inline-icon" aria-label="Flagged" />}{a.display_name}</h4>
                    <div className="meta">{a.details.map((d) => d.value).slice(0, 2).join(" · ")}</div></div>
                  <div className="when">{ago(a.received_at)}</div>
                </div>
              )) : <Empty title="No alarms yet">Alarms appear here as UniFi sends them.</Empty>}
            </section>
          </div>
        </div>
      )}

      {monitored.length > 0 && (
        <>
          <h2 className="section-title">Sites</h2>
          <div className="grid-auto">
            {monitored.map(({ site, level }) => <SiteTile key={site.id} site={site} level={level} onOpen={() => setOpenSiteId(site.id)} />)}
          </div>
        </>
      )}

      <SiteSheet site={openSite} level={openSite ? priority.site_levels[openSite.id] : undefined}
        issues={openSite ? priority.issues.filter((i) => i.site_id === openSite.id) : []}
        mutedIssues={openSite ? muted.filter((i) => i.site_id === openSite.id) : []}
        onMute={canMute ? setMuting : undefined} onClose={() => setOpenSiteId(null)} />
      <MuteSheet issue={muting} onClose={() => setMuting(null)} onDone={() => refresh()} />
    </>
  );
}

function StatusHero({ overall, counts, sites }: { overall: string; counts: { critical: number; warning: number; muted: number }; sites: { total: number; ok: number } }) {
  const Icon = overall === "critical" ? AlertOctagon : overall === "warning" ? AlertTriangle : CheckCircle2;
  const headline = overall === "critical" ? `${counts.critical} critical issue${counts.critical === 1 ? "" : "s"} need action`
    : overall === "warning" ? `${counts.warning} warning${counts.warning === 1 ? "" : "s"} to review` : "All monitored sites are healthy";
  return (
    <div className={`status-hero ${overall}`} role="status">
      <div className="ring"><Icon aria-hidden /></div>
      <div>
        <h2>{headline}</h2>
        <div className="muted small">Based on site health, device state, ISP quality and alarms from the last hour, plus anything flagged in the hub.
          {counts.muted ? ` ${counts.muted} muted issue${counts.muted === 1 ? " is" : "s are"} not counted.` : ""}</div>
      </div>
      <div className="tallies">
        <div className={`tally ${counts.critical ? "critical" : ""}`}><b>{counts.critical}</b><span>Critical</span></div>
        <div className={`tally ${counts.warning ? "warning" : ""}`}><b>{counts.warning}</b><span>Warnings</span></div>
        <div className="tally"><b>{sites.ok}/{sites.total}</b><span>Sites healthy</span></div>
      </div>
    </div>
  );
}

function IssueRow({ issue, onOpen, onMute, onUnmute, mutedNote }: {
  issue: Issue; onOpen: () => void; onMute?: () => void; onUnmute?: () => void; mutedNote?: string | null;
}) {
  return (
    <div className={`issue ${mutedNote ? "info is-muted" : issue.level}`} role="button" tabIndex={0} onClick={onOpen} onKeyDown={(e) => e.key === "Enter" && onOpen()}>
      <div className="bar" />
      <div style={{ minWidth: 0 }}>
        <h4>{issue.kind === "flag" && <Flag className="inline-icon" aria-label="Flagged" />}{issue.title}</h4>
        <div className="meta">{[issue.site_name, issue.detail].filter(Boolean).join(" · ")}</div>
        {mutedNote && <div className="meta"><BellOff className="inline-icon" aria-hidden />{mutedNote}</div>}
      </div>
      <div className="issue-side">
        <div className="when">{issue.since ? ago(issue.since) : ""}</div>
        {onMute && issue.kind !== "flag" && (
          <button className="btn ghost sm icon" title="Mute" aria-label={`Mute ${issue.title}`} onClick={(e) => { e.stopPropagation(); onMute(); }}><BellOff aria-hidden /></button>
        )}
        {onUnmute && <button className="btn secondary sm" onClick={(e) => { e.stopPropagation(); onUnmute(); }}>Unmute</button>}
      </div>
    </div>
  );
}

function SiteTile({ site, level, onOpen }: { site: Site; level: string; onOpen: () => void }) {
  const l = site.latest;
  const clients = l ? (l.wifi_clients || 0) + (l.wired_clients || 0) : null;
  return (
    <div className={`card site-tile ${level}`} role="button" tabIndex={0} onClick={onOpen} onKeyDown={(e) => e.key === "Enter" && onOpen()}>
      <div className="row" style={{ justifyContent: "space-between", alignItems: "flex-start" }}>
        <div style={{ minWidth: 0 }}>
          <h3>{site.overlay?.flagged && <Flag className="inline-icon" aria-label="Flagged" />}{site.display_name}</h3>
          <div className="muted xs">{site.gateway_model || "Gateway model not reported yet"}</div>
        </div>
        <Badge level={level === "nodata" ? "info" : level}>{level === "nodata" ? "No data yet" : level === "ok" ? "Healthy" : level === "critical" ? "Critical" : "Warning"}</Badge>
      </div>
      <div className="metrics">
        <div className={`metric ${l?.offline_devices ? "bad" : ""}`}><b>{l ? `${num(l.offline_devices)}` : "–"}</b><span>offline of {num(l?.total_devices)}</span></div>
        <div className="metric"><b>{num(clients)}</b><span>clients</span></div>
        <div className={`metric ${l?.wan_uptime_pct != null && l.wan_uptime_pct < 99 ? "bad" : ""}`}><b>{l?.wan_uptime_pct != null ? `${num(l.wan_uptime_pct, 1)}%` : "–"}</b><span>WAN uptime</span></div>
      </div>
      <div className="muted xs row" style={{ justifyContent: "space-between" }}>
        <span>{l ? `Polled ${ago(l.ts)}${l.isp_name ? ` · ${l.isp_name}` : ""}` : "Waiting for the first poll"}</span>
        {site.comment_count > 0 && <span title="Comments"><MessageSquare className="inline-icon" aria-hidden />{site.comment_count}</span>}
      </div>
    </div>
  );
}

function SiteSheet({ site, level, issues, mutedIssues, onMute, onClose }: {
  site: Site | null; level?: string; issues: Issue[]; mutedIssues: Issue[]; onMute?: (i: Issue) => void; onClose: () => void;
}) {
  const { addEvidence } = useCases();
  const { refresh } = useHub();
  const navigate = useNavigate();
  const [offline, setOffline] = useState<{ name: string; model: string }[] | null>(null);
  const l = site?.latest;
  const siteId = site?.id;
  useEffect(() => {
    setOffline(null);
    if (!siteId) return;
    get<any[]>(`/api/devices?site_id=${encodeURIComponent(siteId)}`)
      .then((d) => setOffline(d.filter((x) => x.status === "offline"))).catch(() => setOffline([]));
  }, [siteId]);
  const base = site ? `/api/sites/${encodeURIComponent(site.id)}` : "";
  return (
    <Sheet open={!!site} title={site?.display_name || ""} onClose={onClose} footer={site && (
      <>
        <button className="btn secondary" onClick={() => addEvidence("site", `Site snapshot: ${site.display_name}`, site.display_name, {
          site: { name: site.display_name, unifi_name: site.description, console: site.host_name, timezone: site.timezone,
            gateway_model: site.gateway_model, notes: site.overlay?.description ?? null },
          captured_at: new Date().toISOString(), level: level && level !== "nodata" ? level : null, latest: l ?? null,
          issues: issues.map((i) => ({ level: i.level, title: i.title, detail: i.detail, since: i.since })),
          offline_devices: (offline || []).map((d) => ({ name: d.name, model: d.model })),
        } satisfies SiteEvidence)}>Add to case</button>
        <button className="btn" onClick={() => navigate(`/assistant?site=${encodeURIComponent(site.id)}`)}>Ask AI about this site</button>
      </>
    )}>
      {site && (
        <div className="stack">
          <SourceNote value={site.name} shown={site.display_name} />
          <div className="row"><Badge level={level || "info"}>{level || "no data"}</Badge>
            <span className="muted small">{[site.gateway_model, site.timezone || "timezone unknown"].filter(Boolean).join(" · ")}</span></div>
          <FlagBanner overlay={site.overlay} />
          {issues.length > 0 && <div className="card">{issues.map((i) => (
            <IssueRow key={i.fingerprint} issue={i} onOpen={() => {}} onMute={onMute ? () => onMute(i) : undefined} />))}</div>}
          {mutedIssues.length > 0 && <p className="muted small" style={{ margin: 0 }}><BellOff className="inline-icon" aria-hidden />
            {mutedIssues.length} muted issue{mutedIssues.length === 1 ? "" : "s"} here: {mutedIssues.map((i) => i.title).join(", ")}.</p>}
          <dl className="kv">
            <dt>Gateway</dt><dd>{site.gateway_model || "–"}</dd>
            <dt>Console</dt><dd>{site.host_name || "–"}</dd>
            <dt>Devices</dt><dd>{num(l?.total_devices)}</dd>
            <dt>Offline</dt><dd>{num(l?.offline_devices)}</dd>
            <dt>Clients (Wi-Fi / wired / guest)</dt><dd>{num(l?.wifi_clients)} / {num(l?.wired_clients)} / {num(l?.guest_clients)}</dd>
            <dt>WAN uptime</dt><dd>{l?.wan_uptime_pct != null ? `${num(l.wan_uptime_pct, 2)}%` : "–"}</dd>
            <dt>Critical notifications</dt><dd>{num(l?.critical_notifications)}</dd>
            <dt>ISP</dt><dd>{l?.isp_name || "–"}</dd>
            <dt>Last poll</dt><dd>{when(l?.ts)}</dd>
          </dl>
          {offline && offline.length > 0 && (
            <div><h3 className="section-title" style={{ marginTop: 0 }}>Offline devices</h3>
              <ul style={{ margin: 0, paddingLeft: 18 }}>{offline.map((d, i) => <li key={i}>{d.name} <span className="muted">({d.model})</span></li>)}</ul></div>
          )}
          <HubEdits base={base} overlay={site.overlay} sourceName={site.name || site.unifi_site_id} noun="site" onSaved={() => refresh()} />
          <CommentThread base={base} onAdded={() => refresh()} />
        </div>
      )}
    </Sheet>
  );
}
