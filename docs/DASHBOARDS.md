# Native dashboards: findings and design

## The question

Can Grafana-style dashboard building live inside the hub instead of a separate Grafana?

## Options considered

| Option | Verdict |
|---|---|
| **Embed Grafana** (what the proof of concept did) | Works, but it is a second app with its own login, look and navigation, it can't be themed to the brand, it needs anonymous access to embed, and it is AGPLv3. Kept as an optional power-user tool. |
| **Fork or embed Grafana's panel code** (`@grafana/ui`, scenes) | Built for Grafana's own data-source and plugin runtime; pulling it into another app is heavy and couples the hub to Grafana's release cycle. Not worth it. |
| **Other dashboard products** (Metabase, Superset, Redash) | Same problem as Grafana: a second product to run and brand, aimed at SQL analysts rather than network operators. |
| **Build on open-source libraries** ✅ | `react-grid-layout` (MIT) for the drag-and-resize grid, Apache **ECharts** (Apache-2.0) for charts, and a small query engine in the hub. Fully branded, mobile friendly, no extra service. |

## What was built

- **Grid**: 12-column layout, drag by the handle and resize from the corner. On phones,
  widgets stack in one column and editing is desktop-only.
- **Widgets**: single number (with warning/critical thresholds and a sparkline), gauge,
  line, stacked area, bar (by category), stacked bars over time, pie, donut, table and
  Markdown text.
- **Queries**: each widget has up to six queries (A–F). A query picks a data source
  (site health, ISP quality, alarms, device inventory), a measure, an aggregation
  (average, min, max, sum, latest, count), a grouping (time, site, severity, model, …),
  an optional "one line per" split, a time range, sites and an alarm-severity filter.
- **Calculated widgets**: an expression combines queries, for example `A + B`
  (Wi-Fi plus wired clients), `A / B * 100` (share of critical alarms) or `A / 1000`
  (kbps to Mbps). Only numbers, query names and `+ - * / ( )` are accepted.
- **Templates**: "Estate overview" and "ISP quality" ship with the hub and update with
  it. Copy one to customise it.
- **Safety**: the browser never sends SQL. Queries are validated against a fixed catalogue
  (`backend/app/dashboards/query.py`) and built server-side, on PostgreSQL and SQLite.

## Grafana

Grafana still runs (`docker compose`) for ad-hoc SQL exploration and is linked from the
Dashboards page. It can be removed from `docker-compose.yml` if nobody uses it.

## Possible next steps (not built)

- Dashboard-wide time-range and site pickers that override every widget.
- More sources as the hub collects them (Network API client and per-device statistics).
- Sharing a read-only dashboard link with a client.
