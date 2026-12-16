import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { get } from "./api";
import type { Alarm, Config, Priority, Site } from "./types";

interface HubState {
  config: Config | null;
  sites: Site[];
  priority: Priority | null;
  alarms: Alarm[];
  live: "connecting" | "live" | "reconnecting";
  newAlarms: number;
  seenAlarms: () => void;
  refresh: () => Promise<void>;
  refreshConfig: () => Promise<void>;
  /** Reload the alarm list, e.g. after a rename, rule or mute changes how alarms show. */
  reloadAlarms: () => Promise<void>;
  siteName: (id: string | null | undefined) => string;
}

const Ctx = createContext<HubState>(null as unknown as HubState);
export const useHub = () => useContext(Ctx);

export function HubProvider({ children }: { children: ReactNode }) {
  const [config, setConfig] = useState<Config | null>(null);
  const [sites, setSites] = useState<Site[]>([]);
  const [priority, setPriority] = useState<Priority | null>(null);
  const [alarms, setAlarms] = useState<Alarm[]>([]);
  const [live, setLive] = useState<HubState["live"]>("connecting");
  const [newAlarms, setNew] = useState(0);
  const pending = useRef<number>(undefined);

  const refreshConfig = useCallback(async () => {
    setConfig(await get<Config>("/api/config"));
  }, []);

  const reloadAlarms = useCallback(async () => {
    const rows = await get<Alarm[]>("/api/alarms?limit=200");
    // Keep alarms that arrived over the live feed since; replace the rest with the fresh view.
    setAlarms((prev) => [...prev.filter((a) => a.id > (rows[0]?.id || 0)), ...rows].slice(0, 500));
  }, []);

  const refresh = useCallback(async () => {
    const [s, p] = await Promise.all([get<Site[]>("/api/sites"), get<Priority>("/api/monitoring/priority")]);
    setSites(s);
    setPriority(p);
  }, []);

  useEffect(() => {
    refreshConfig().catch(() => {});
    refresh().catch(() => {});
    const t = window.setInterval(() => refresh().catch(() => {}), 30000);
    let es: EventSource | null = null;
    get<Alarm[]>("/api/alarms?limit=200").then((rows) => {
      setAlarms(rows);
      es = new EventSource("/api/alarms-stream?after_id=" + (rows[0]?.id || 0));
      es.onopen = () => setLive("live");
      es.onerror = () => setLive("reconnecting");
      es.onmessage = (e) => {
        const a = JSON.parse(e.data) as Alarm;
        setAlarms((prev) => [a, ...prev].slice(0, 500));
        setNew((n) => n + 1);
        // New alarms change priorities; refresh once the burst settles.
        window.clearTimeout(pending.current);
        pending.current = window.setTimeout(() => refresh().catch(() => {}), 1500);
      };
    }).catch(() => setLive("reconnecting"));
    return () => { window.clearInterval(t); es?.close(); };
  }, [refresh, refreshConfig]);

  const siteName = useCallback(
    (id: string | null | undefined) => (id ? sites.find((s) => s.id === id)?.display_name || id : "–"),
    [sites],
  );

  return (
    <Ctx.Provider value={{ config, sites, priority, alarms, live, newAlarms, seenAlarms: () => setNew(0), refresh, refreshConfig, reloadAlarms, siteName }}>
      {children}
    </Ctx.Provider>
  );
}
