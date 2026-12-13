import { useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { AlertOctagon, AlertTriangle, CheckCircle2, ChevronDown, ChevronRight, RefreshCw } from "lucide-react";
import { get } from "../api";
import { useCases } from "../cases";
import { Badge, Empty, PageHead, Segmented, Sheet, Spinner } from "../components/ui";
import { ago, num, severityLevel, when } from "../format";
import { useHub } from "../state";
import type { SiteEvidence } from "../report";
import type { Issue, Site } from "../types";

const RANK = { critical: 0, warning: 1, ok: 2, nodata: 3 } as const;

export default function Monitor() {
  const { priority, sites, alarms, refresh, siteName } = useHub();
  const navigate = useNavigate();
  const [filter, setFilter] = useState<"all" | "critical" | "warning">("all");
  const [showInfo, setShowInfo] = useState(false);
  const [openSite, setOpenSite] = useState<Site | null>(null);
  const [busy, setBusy] = useState(false);

  const monitored = useMemo(() => {
    const lv = priority?.site_levels || {};
    const key = (s: Site) => (s.latest ? lv[s.id] || "ok" : "nodata") as keyof typeof RANK;
    return sites.filter((s) => s.monitored).map((s) => ({ site: s, level: key(s) }))
      .sort((a, b) => RANK[a.level] - RANK[b.level] || (a.site.name || "").localeCompare(b.site.name || ""));
  }, [sites, priority]);

  if (!priority) return <><PageHead title="Monitor" /><Spinner /></>;

  const urgent = priority.issues.filter((i) => i.level !== "info" && (filter === "all" || i.level === filter));
  const info = priority.issues.filter((i) => i.level === "info");
  const open = (i: Issue) => {
    if (i.target?.startsWith("alarm:")) navigate(`/alarms?id=${i.target.slice(6)}`);
    else if (i.target?.startsWith("site:")) setOpenSite(sites.find((s) => s.id === i.target!.slice(5)) || null);
    else if (i.target === "setup") navigate("/setup");
  };
  const reload = async () => { setBusy(true); try { await refresh(); } finally { setBusy(false); } };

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
            {urgent.length ? urgent.map((i, n) => <IssueRow key={n} issue={i} onOpen={() => open(i)} />)
              : <Empty title="Nothing urgent" icon={<CheckCircle2 color="var(--ok)" />}>No critical or warning issues right now.</Empty>}
            {info.length > 0 && (
              <>
                <button className="btn ghost" style={{ width: "100%", justifyContent: "flex-start", borderRadius: 0, borderTop: "1px solid var(--border)" }}
                  onClick={() => setShowInfo((v) => !v)} aria-expanded={showInfo}>
                  {showInfo ? <ChevronDown aria-hidden /> : <ChevronRight aria-hidden />}For information ({info.length})
                </button>
                {showInfo && info.map((i, n) => <IssueRow key={n} issue={i} onOpen={() => open(i)} />)}
              </>
            )}
          </section>

          <div className="stack">
            <section className="card" aria-labelledby="latest">
              <div className="card-head"><h2 id="latest">Latest alarms</h2><a href="/alarms" onClick={(e) => { e.preventDefault(); navigate("/alarms"); }} className="small">View all</a></div>
              {alarms.length ? alarms.slice(0, 6).map((a) => (
                <div key={a.id} className={`issue ${severityLevel(a.severity)}`} onClick={() => navigate(`/alarms?id=${a.id}`)}>
                  <div className="bar" />
                  <div><h4>{a.alarm_name || a.event_key || "Alarm"}</h4><div className="meta">{[siteName(a.site_id), a.device_name].filter((x) => x && x !== "–").join(" · ")}</div></div>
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
            {monitored.map(({ site, level }) => <SiteTile key={site.id} site={site} level={level} onOpen={() => setOpenSite(site)} />)}
          </div>
        </>
      )}

      <SiteSheet site={openSite} level={openSite ? priority.site_levels[openSite.id] : undefined}
        issues={openSite ? priority.issues.filter((i) => i.site_id === openSite.id) : []} onClose={() => setOpenSite(null)} />
    </>
  );
}

function StatusHero({ overall, counts, sites }: { overall: string; counts: { critical: number; warning: number }; sites: { total: number; ok: number } }) {
  const Icon = overall === "critical" ? AlertOctagon : overall === "warning" ? AlertTriangle : CheckCircle2;
  const headline = overall === "critical" ? `${counts.critical} critical issue${counts.critical === 1 ? "" : "s"} need action`
    : overall === "warning" ? `${counts.warning} warning${counts.warning === 1 ? "" : "s"} to review` : "All monitored sites are healthy";
  return (
    <div className={`status-hero ${overall}`} role="status">
      <div className="ring"><Icon aria-hidden /></div>
      <div>
        <h2>{headline}</h2>
        <div className="muted small">Based on site health, device state, ISP quality and alarms from the last hour.</div>
      </div>
      <div className="tallies">
        <div className={`tally ${counts.critical ? "critical" : ""}`}><b>{counts.critical}</b><span>Critical</span></div>
        <div className={`tally ${counts.warning ? "warning" : ""}`}><b>{counts.warning}</b><span>Warnings</span></div>
        <div className="tally"><b>{sites.ok}/{sites.total}</b><span>Sites healthy</span></div>
      </div>
    </div>
  );
}

function IssueRow({ issue, onOpen }: { issue: Issue; onOpen: () => void }) {
  return (
    <div className={`issue ${issue.level}`} role="button" tabIndex={0} onClick={onOpen} onKeyDown={(e) => e.key === "Enter" && onOpen()}>
      <div className="bar" />
      <div style={{ minWidth: 0 }}>
        <h4>{issue.title}</h4>
        <div className="meta">{[issue.site_name, issue.detail].filter(Boolean).join(" · ")}</div>
      </div>
      <div className="when">{issue.since ? ago(issue.since) : ""}</div>
    </div>
  );
}

function SiteTile({ site, level, onOpen }: { site: Site; level: string; onOpen: () => void }) {
  const l = site.latest;
  const clients = l ? (l.wifi_clients || 0) + (l.wired_clients || 0) : null;
  return (
    <div className={`card site-tile ${level}`} role="button" tabIndex={0} onClick={onOpen} onKeyDown={(e) => e.key === "Enter" && onOpen()}>
      <div className="row" style={{ justifyContent: "space-between", alignItems: "flex-start" }}>
        <div style={{ minWidth: 0 }}><h3>{site.name || site.unifi_site_id}</h3><div className="muted xs">{site.host_name || site.host_id}</div></div>
        <Badge level={level === "nodata" ? "info" : level}>{level === "nodata" ? "No data yet" : level === "ok" ? "Healthy" : level === "critical" ? "Critical" : "Warning"}</Badge>
      </div>
      <div className="metrics">
        <div className={`metric ${l?.offline_devices ? "bad" : ""}`}><b>{l ? `${num(l.offline_devices)}` : "–"}</b><span>offline of {num(l?.total_devices)}</span></div>
        <div className="metric"><b>{num(clients)}</b><span>clients</span></div>
        <div className={`metric ${l?.wan_uptime_pct != null && l.wan_uptime_pct < 99 ? "bad" : ""}`}><b>{l?.wan_uptime_pct != null ? `${num(l.wan_uptime_pct, 1)}%` : "–"}</b><span>WAN uptime</span></div>
      </div>
      <div className="muted xs">{l ? `Polled ${ago(l.ts)}${l.isp_name ? ` · ${l.isp_name}` : ""}` : "Waiting for the first poll"}</div>
    </div>
  );
}

function SiteSheet({ site, level, issues, onClose }: { site: Site | null; level?: string; issues: Issue[]; onClose: () => void }) {
  const { addEvidence } = useCases();
  const navigate = useNavigate();
  const [offline, setOffline] = useState<{ name: string; model: string }[] | null>(null);
  const l = site?.latest;
  useEffect(() => {
    setOffline(null);
    if (!site) return;
    get<any[]>(`/api/devices?site_id=${encodeURIComponent(site.id)}`)
      .then((d) => setOffline(d.filter((x) => x.status === "offline"))).catch(() => setOffline([]));
  }, [site]);
  const close = onClose;
  return (
    <Sheet open={!!site} title={site?.name || site?.unifi_site_id || ""} onClose={close} footer={site && (
      <>
        <button className="btn secondary" onClick={() => addEvidence("site", `Site snapshot: ${site.name || site.unifi_site_id}`, site.name || site.unifi_site_id, {
          site: { name: site.name || site.unifi_site_id, unifi_name: site.description, console: site.host_name, timezone: site.timezone },
          captured_at: new Date().toISOString(), level: level && level !== "nodata" ? level : null, latest: l ?? null,
          issues: issues.map((i) => ({ level: i.level, title: i.title, detail: i.detail, since: i.since })),
          offline_devices: (offline || []).map((d) => ({ name: d.name, model: d.model })),
        } satisfies SiteEvidence)}>Add to case</button>
        <button className="btn" onClick={() => navigate(`/assistant?site=${encodeURIComponent(site.id)}`)}>Ask AI about this site</button>
      </>
    )}>
      {site && (
        <div className="stack">
          <div className="row"><Badge level={level || "info"}>{level || "no data"}</Badge><span className="muted small">{site.host_name} · {site.timezone || "timezone unknown"}</span></div>
          {issues.length > 0 && <div className="card">{issues.map((i, n) => <IssueRow key={n} issue={i} onOpen={() => {}} />)}</div>}
          <dl className="kv">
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
        </div>
      )}
    </Sheet>
  );
}
