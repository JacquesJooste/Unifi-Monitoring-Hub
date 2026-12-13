export class ApiError extends Error {
  constructor(message: string, public status: number) {
    super(message);
  }
}

export async function api<T = any>(path: string, opts: RequestInit & { json?: unknown } = {}): Promise<T> {
  const { json, ...init } = opts;
  const r = await fetch(path, {
    ...init,
    headers: { "Content-Type": "application/json", ...(init.headers || {}) },
    body: json !== undefined ? JSON.stringify(json) : init.body,
  });
  if (!r.ok) {
    // A signed-out or expired session: the app swaps to the sign-in screen.
    if (r.status === 401 && !path.startsWith("/api/auth/")) window.dispatchEvent(new Event("hub:signed-out"));
    const body = await r.json().catch(() => ({}));
    const detail = Array.isArray(body.detail)
      ? body.detail.map((d: any) => d.msg).join("; ")
      : body.detail || r.statusText;
    throw new ApiError(detail, r.status);
  }
  return (r.status === 204 ? null : await r.json()) as T;
}

export const get = <T = any>(path: string) => api<T>(path);
export const post = <T = any>(path: string, json?: unknown) => api<T>(path, { method: "POST", json });
export const put = <T = any>(path: string, json?: unknown) => api<T>(path, { method: "PUT", json });
export const patch = <T = any>(path: string, json?: unknown) => api<T>(path, { method: "PATCH", json });
export const del = (path: string) => api(path, { method: "DELETE" });
