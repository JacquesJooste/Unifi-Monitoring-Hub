export type Level = "critical" | "warning" | "info" | "ok";

export interface Config {
  grafana_url: string;
  webhook_path: string;
  poll_interval_seconds: number;
  version: string;
  warnings: string[];
  providers: Record<string, { configured: boolean; default_model: string }>;
}

export interface Issue {
  level: "critical" | "warning" | "info";
  kind: string;
  title: string;
  detail: string;
  site_id: string | null;
  site_name: string | null;
  since: string | null;
  count: number | null;
  target: string | null;
}

export interface Priority {
  generated_at: string;
  overall: "critical" | "warning" | "ok";
  counts: { critical: number; warning: number; info: number };
  sites: { total: number; critical: number; warning: number; ok: number };
  site_levels: Record<string, "critical" | "warning" | "ok">;
  issues: Issue[];
}

export interface SiteLatest {
  ts: string;
  total_devices: number | null;
  offline_devices: number | null;
  wifi_clients: number | null;
  wired_clients: number | null;
  guest_clients: number | null;
  critical_notifications: number | null;
  wan_uptime_pct: number | null;
  isp_name: string | null;
}

export interface Site {
  id: string;
  unifi_site_id: string;
  host_id: string | null;
  host_name: string | null;
  connection_id: number;
  name: string | null;
  description: string | null;
  timezone: string | null;
  monitored: boolean;
  latest: SiteLatest | null;
}

export interface Alarm {
  id: number;
  received_at: string;
  event_time: string | null;
  source: string | null;
  alarm_name: string | null;
  event_key: string | null;
  severity: string | null;
  device_mac: string | null;
  device_name: string | null;
  site_id: string | null;
  host_id: string | null;
  message: string | null;
  link: string | null;
  raw?: Record<string, unknown>;
}

export interface CaseBlock {
  /** Stable identity used to distinguish concurrent appends from edits to this block. */
  id: string;
  kind: "evidence" | "text" | "image";
  /** Origin of evidence: decides how it is laid out in the report. Empty for notes and images. */
  source?: "" | "alarm" | "site" | "ai_summary" | "ai_conversation";
  title: string;
  group: string;
  content: string;
  note?: string;
  added_by?: string;
  added_at?: string;
}

export interface Case {
  id: number;
  title: string;
  labels: string;
  summary: string;
  blocks: CaseBlock[];
  revision: number;
  created_by: string | null;
  created_at: string;
  updated_at: string;
}

export interface Run {
  id: number;
  agent_id: number;
  provider: string;
  model: string | null;
  site_id: string | null;
  window_start: string | null;
  window_end: string | null;
  prompt: string;
  status: string;
  output: string | null;
  tool_calls: { name: string }[];
  error: string | null;
  created_at: string;
  finished_at: string | null;
}

export interface QuerySpec {
  source: "site_health" | "isp" | "alarms" | "devices";
  metric: string;
  agg: string;
  group_by?: string | null;
  split_by?: string | null;
  bucket?: string;
  range_hours?: number;
  site_ids?: string[];
  filters?: Record<string, string>;
  limit?: number;
}

export type WidgetType = "stat" | "gauge" | "line" | "area" | "bar" | "stacked_bar" | "pie" | "donut" | "table" | "text";

export interface Widget {
  id: string;
  type: WidgetType;
  title: string;
  x: number;
  y: number;
  w: number;
  h: number;
  query: { queries: Record<string, QuerySpec>; expression?: string | null };
  options: {
    unit?: string;
    decimals?: number;
    min?: number;
    max?: number;
    thresholds?: { value: number; level: "warning" | "critical" }[];
    text?: string;
  };
}

export interface Dashboard {
  id: number;
  name: string;
  description: string;
  widgets: Widget[];
  template_key: string | null;
  updated_at: string;
}

export type QueryResult =
  | { kind: "value"; value: number | null }
  | { kind: "categories"; rows: { key: string; value: number | null }[] }
  | { kind: "timeseries"; bucket_seconds: number; series: { name: string; data: [string, number | null][] }[] };

export interface Catalogue {
  sources: Record<string, { label: string; metrics: Record<string, string>; dimensions: Record<string, string>; has_history: boolean; default_agg: string }>;
  buckets: string[];
  aggregations: string[];
}

export type Permission = "configure" | "grafana" | "admin";

export interface User {
  id: number;
  username: string;
  display_name: string;
  role: string;
  permissions: Permission[];
}
