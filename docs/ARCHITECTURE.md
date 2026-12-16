# UniFi Monitoring Hub: architecture and stack

This document explains what the hub covers, which stack it uses and why, and
what comes next. Running and maintaining an instance is in [OPERATIONS.md](OPERATIONS.md).

## Goals

A self-hosted hub that combines three data/intelligence sources for one UniFi
console up to a multi-site estate:

1. **UniFi alarm webhooks** received, mapped to clean columns and stored.
2. **UniFi Site Manager REST API**: given an API key, discover consoles
   (hosts) and sites, let the operator pick which sites to monitor, and poll
   them for site health, devices and ISP metrics.
3. **An LLM layer** with pluggable providers (Claude, OpenAI, Ollama) and
   agents that use tools over the hub's own data.

On top of those: template dashboards now, a custom dashboard builder and
workflows (trigger, AI step, alert) later.

## Scope (release 1.0)

| Area | Now | Later |
|---|---|---|
| Webhook intake | `POST /api/webhooks/unifi/{token}`, raw payload kept, key fields mapped, de-duplication | Per-site tokens, HMAC signatures, payload mappers per UniFi app (Network, Protect, Access) |
| REST connector | Connections (API key, encrypted at rest), discovery of hosts and sites, select sites to monitor, scheduled polling of sites, devices and ISP metrics (Site Manager API v1.0.0) | UniFi Network API v11.1.61 via the cloud connector or direct: clients, per-device statistics, WANs, networks, Wi-Fi, firewall |
| Dashboards | Native dashboards in the hub (grid of widgets, calculated queries, templates; see [DASHBOARDS.md](DASHBOARDS.md)). Grafana kept as an optional tool | Dashboard-wide filters, client sharing |
| Monitoring | Priority view: issues across sites ranked critical → warning → info, from site health, consoles, devices, ISP quality and recent alarms | Acknowledging issues, alert rules |
| AI | Provider abstraction for Claude, OpenAI and Ollama with tool calling. One agent, "Site summariser", that reads alarms, health snapshots, devices and ISP metrics for a time window | Agent builder UI, MCP servers as tool sources, skills, scheduled reports |
| Alerts and workflows | Not yet | Rules engine: trigger (webhook/threshold/schedule), AI step, actions (email, outgoing webhook/HTTP) |
| UI | React + TypeScript single-page app (Vite), served by the hub; mobile tab bar; all styling from design tokens in `frontend/src/styles/tokens.css` | Brand guide applied |

## Stack choice

| Concern | Choice | Why |
|---|---|---|
| Runtime | **Docker Compose** | One command self-hosting for clients; each component swappable. |
| Backend | **Python 3.12 + FastAPI** | Fast to build, async HTTP, first-class SDKs for Anthropic, OpenAI and MCP; good for data processing. |
| Database | **PostgreSQL 16** | Clean relational tables, JSONB for raw payloads, native Grafana data source. TimescaleDB is a drop-in upgrade if time-series volume grows. SQLite works for local dev and tests. |
| Scheduling | **APScheduler** inside the API process (one worker) | Polling and retention; move to a worker queue when workflows arrive. |
| Schema | **Alembic** migrations, run on start | Existing proof-of-concept databases are stamped at the baseline and upgraded in place. |
| Access | Per-user accounts with roles (Configuration, Grafana, Administration permissions); scrypt password hashes; server-side sessions in an HttpOnly, SameSite=Lax cookie; HTTP Basic for scripts; webhooks authenticated by URL token | SSO (OIDC) if a client needs it. |
| Settings | `.env` supplies starting values; administrators override polling, retention, webhook token, UniFi API address, AI providers and the Grafana address in the hub (`app_settings` table, secrets encrypted), applied live | |
| Dashboards | **React + react-grid-layout + Apache ECharts** in the hub; **Grafana OSS** optional | Branded, mobile-friendly, no extra service; queries are validated server-side (no SQL from the browser). Grafana stays for ad-hoc SQL exploration; it is AGPLv3 and runs unmodified. |
| LLM | Own thin provider layer: **Anthropic SDK** for Claude, **OpenAI Responses API** for OpenAI, OpenAI SDK pointed at Ollama's chat-completions-compatible `/v1` endpoint for local models | Provider-specific tool-calling loops, no heavy framework lock-in. Hub data is exposed as tools, so the same tools can later be published as an MCP server. |
| Secrets | API keys encrypted at rest with Fernet (`HUB_SECRET_KEY`) | Keeps client keys out of plain text in the DB. |

### Dashboards

Grafana covered dashboards during the proof of concept. The hub now has its own builder on
the same tables; the reasoning is in [DASHBOARDS.md](DASHBOARDS.md).

## Components

```
 UniFi console ──alarm webhook──►  FastAPI hub  ◄──poll── UniFi Site Manager API (api.ui.com)
                                      │
                                      ▼
                                  PostgreSQL  ◄── Grafana (template dashboards)
                                      ▲
                     LLM agents (Claude / OpenAI / Ollama) via tools
```

## Data model

- `connections`: name, encrypted API key, base URL.
- `hosts`: UniFi consoles discovered per connection (id, name, type, IP, firmware, last seen, raw).
- `sites`: sites per host (hub key `<siteId>@<hostId>`, UniFi site ID, name, description, timezone, `monitored` flag, raw).
- `site_snapshots`: time series of site health per poll (devices total/offline, clients wifi/wired/guest, critical notifications, WAN uptime %, ISP).
- `devices`: latest device inventory per host (MAC, name, model, product line, status, firmware, update available).
- `isp_metrics`: ISP latency, packet loss, throughput and uptime samples per site.
- `alarm_events`: every received webhook: received/event time, alarm name, event key, severity, device MAC/name, site/host, message, raw payload, payload hash.
- `alarm_comments` and `investigation_cases`: local notes on alarms, and case reports built from snapshots of hub evidence.
- `hosts.model`: the gateway's model (e.g. "UCG Ultra"), from the console device in the inventory, else the hardware the console reports. Sites show it in place of UniFi's site name, which is "Default" on almost every console.
- The hub layer (`overlays`, `site_comments`, `mutes`, `alarm_rules`): see [The hub layer](#the-hub-layer-over-unifi-data).
- `grafana_links`: Grafana dashboards pinned to the hub's Dashboards page.
- `dashboards`: native dashboards (widgets with grid position, queries and options); templates carry a `template_key`.
- `agents` and `agent_runs`: agent definitions (provider, model, system prompt, tools) and every run with its output and tool calls.

## Assumptions and open questions

- **Webhook payload shape**: mapping follows UniFi's documented alarm webhook
  (`alarm.name`, `alarm.conditions[]`, `alarm.triggers[].key/device`, `timestamp`),
  verified against the sample in UniFi's docs, with fallbacks for legacy event
  fields (`key`, `msg`, `subsystem`, `site_id`). The raw payload is always kept.
- **Observed Network webhook**: `High Internet Traffic Detected` has a flat
  `name`, `message`, `app`, `deviceEventClassId`, numeric `severity`, `version`,
  `alarm_id` and `parameters`. Observed parameters include `UNIFIcategory`,
  `UNIFIhost`, device MAC/name/model/IP/version, client alias/hostname/IP/MAC,
  reporting period, link speed, network name/subnet/VLAN, and `UNIFIutcTime`.
  The mapper uses the device MAC/name and UTC time; all other fields remain in
  the raw payload. The host name is not assumed to be a host ID, and numeric
  severity meanings are not yet verified (text-based inference is used).
  This is one observed event, not a complete catalogue of webhook groups.
- **Investigation cases**: server-stored cases contain user-edited text, images
  and evidence snapshots. A revision prevents accidental overwrites by another
  editor. Hub-native site cards, alarms (with raw webhook and local comments)
  and AI runs can be added; Grafana panels require manual screenshots. Cases
  and comments are visible to anyone who can sign in to the hub.
- **Chat direction**: a global, persistent-in-navigation chat panel can reuse
  the current agent-run API and conversation state. Context selection and an
  explicit indication of data sent to the chosen provider should precede
  adding page- or alarm-specific context; it is not implemented yet.
- **Devices to sites**: the Site Manager devices endpoint is grouped by host,
  not site. Devices are attached to a site when the host has exactly one site,
  otherwise they stay host-level.
- **ISP metrics** come from `GET /v1/isp-metrics/5m?duration=24h` (one call for all sites, filtered to monitored ones). The `POST .../query` variant returned no data for a valid site in live testing.
- **Site keys**: UniFi site IDs are only unique per console (several consoles in the live account share one), so the hub keys sites as `<siteId>@<hostId>`. Webhook `?site=` accepts either form.
- **Network API (v11.1.61)**: the detailed layer (clients, device statistics, WANs, networks, Wi-Fi, firewall) is reached through the cloud connector at `/v1/connector/consoles/{hostId}/proxy/network/integration/v1/...` or directly on the console. Its site IDs are not the same as Site Manager site IDs, so the next step maps them per console.
- Sign-in is a single shared operator account (HTTP Basic). Run the hub on a trusted network or behind an HTTPS reverse proxy.

## The hub layer over UniFi data

UniFi is the source of truth: the hub never edits a synced row or a received alarm. Operators
work on a separate layer (`backend/app/hublayer.py`) that the hub applies on top when it shows
data, in increasing order of influence:

| Level | What | Scope | Who |
|---|---|---|---|
| 1 | **Comments** | a site or an alarm | everyone |
| 2 | **Alarm rules**: display name, severity, description, which details show, which payload field names the console/site or device | an alarm type, past and future | Configuration |
| 3 | **Overlays**: a name and description in the hub | a site or an alarm | Configuration |
| 3 | **Flags**: "needs attention" (warning or critical) with a note; shows under Needs attention whatever UniFi reports | a site or an alarm | everyone |
| 4 | **Mutes**: hide an issue from Monitor and from site health | one issue, an alarm type at every site, or everything at a site | Configuration |

Mutes have three durations: **until it clears** (a state issue such as packet loss clears when it
is no longer present; an alarm clears after an hour without a new event, and its next event shows
again), **until a date**, and **permanently** (ignore every future occurrence). A scheduled job
re-evaluates them every minute. Muted issues stay listed under Monitor → Muted, the alarm log
keeps every alarm (marked muted), and every view keeps UniFi's own name and severity beside the
hub's. Every Monitor issue carries a `fingerprint` (`kind|site|detail`) that mutes refer to;
mutes may use `*` (`alarm|*|<type>`, `*|<site>|*`).

### Where an alarm happened

`webhooks.resolve_location` fills in an alarm's site, console and device from, in order: a
`?site=` / payload site value that names exactly one hub site (UniFi's `default` names many, so
it is only used together with a console); any MAC in the payload that the device inventory knows
(the alarm's device, then any `*Mac` parameter); the console named in the payload (`UNIFIhost` in
UniFi Network's webhooks, or the field an alarm rule names); and a console with a single site.
UniFi Network alarms such as *Device IP Address Conflict* carry client MACs the inventory doesn't
know and no site, so the console name is what places them. **Alarms → Alarm types → Look for their
sites again** re-runs this for alarms that still have none (only empty columns are filled).

## Grafana and the hub

Grafana keeps its dashboards in its own database. The hub lists them through Grafana's API
(`GRAFANA_API_URL`, `http://grafana:3000` in docker compose; a service account token set under
Administration → Settings, or Grafana's admin password from `.env`) and shows a dashboard on its
Dashboards page when it is **tagged `hub` in Grafana** or **chosen in the hub** (Dashboards →
Choose Grafana dashboards). Opening one embeds Grafana's own page. **Start in Grafana** creates a
dashboard that is already tagged, uses the hub's data source and has the hub's site picker
(`site` variable: the hub's site name and gateway model), then opens it in Grafana to build on.
