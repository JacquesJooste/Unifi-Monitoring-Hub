const parse = (t: string) => new Date(/[zZ]|[+-]\d\d:?\d\d$/.test(t) ? t : t + "Z");

export function when(t: string | null | undefined): string {
  if (!t) return "–";
  // Brand style: 15 September 2025, 14:05
  const d = parse(t);
  return `${d.toLocaleDateString("en-ZA", { day: "numeric", month: "long", year: "numeric" })}, ${d.toLocaleTimeString("en-ZA", { hour: "2-digit", minute: "2-digit", hour12: false })}`;
}

export function ago(t: string | null | undefined): string {
  if (!t) return "";
  const s = Math.round((Date.now() - parse(t).getTime()) / 1000);
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  return `${Math.floor(s / 86400)} d ago`;
}

export function num(v: number | null | undefined, decimals?: number): string {
  if (v === null || v === undefined || Number.isNaN(v)) return "–";
  const d = decimals ?? (Math.abs(v) >= 100 || Number.isInteger(v) ? 0 : Math.abs(v) >= 10 ? 1 : 2);
  return v.toLocaleString("en-GB", { maximumFractionDigits: d, minimumFractionDigits: 0 });
}

export function severityLevel(s: string | null | undefined): "critical" | "warning" | "info" {
  return s === "critical" ? "critical" : s === "warning" ? "warning" : "info";
}

export function cssVar(name: string): string {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
}
