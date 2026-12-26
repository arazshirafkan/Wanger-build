export type Rec = Record<string, any>;
export interface Page { items: Rec[]; total: number; page: number; page_size: number; refs: Record<string, string> }
export interface Detail { record: Rec; refs: Record<string, string>; can_edit: boolean; can_delete: boolean; actions: string[] }

export class ApiError extends Error {
  constructor(public status: number, public code: string, message: string, public details?: any, public requestId?: string) {
    super(message);
  }
  /** Field-level messages from a validation error, keyed by field name. */
  get fields(): Record<string, string> {
    if (Array.isArray(this.details)) return Object.fromEntries(this.details.map((d: any) => [d.field, d.message]));
    return this.details?.field ? { [this.details.field]: this.message } : {};
  }
}

/** The request never reached the server (offline, DNS, dropped connection). */
export class NetworkError extends Error {}

export const BASE = "/api/v1";
const listeners = new Set<() => void>();
export const onSignedOut = (fn: () => void) => { listeners.add(fn); return () => { listeners.delete(fn); }; };

export async function api<T = any>(method: string, path: string, body?: unknown): Promise<T> {
  const form = body instanceof FormData;
  let response: Response;
  try {
    response = await fetch(BASE + path, {
      method, credentials: "same-origin",
      headers: { "X-Wanger-Client": "web", ...(body && !form ? { "Content-Type": "application/json" } : {}) },
      body: form ? body : body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new NetworkError("No connection to the server");
  }
  if (response.status === 204) return undefined as T;
  const json = response.headers.get("content-type")?.includes("json") ? await response.json().catch(() => null) : null;
  if (!response.ok) {
    // A proxy answering for an unreachable API is a connection problem, not an answer from the application.
    if (!json?.error && response.status >= 502) throw new NetworkError("The server is not reachable");
    if (response.status === 401 && !path.startsWith("/auth/")) listeners.forEach((fn) => fn());
    const e = json?.error;
    throw new ApiError(response.status, e?.code ?? "error", e?.message ?? `HTTP ${response.status}`, e?.details, e?.request_id);
  }
  return json as T;
}

/** A file from the API with the name the server gave it. */
export async function fetchFile(path: string): Promise<{ blob: Blob; name: string }> {
  let response: Response;
  try { response = await fetch(BASE + path, { credentials: "same-origin", headers: { "X-Wanger-Client": "web" } }); } catch { throw new NetworkError("No connection to the server"); }
  if (!response.ok) {
    const e = (await response.json().catch(() => null))?.error;
    if (!e && response.status >= 502) throw new NetworkError("The server is not reachable");
    if (response.status === 401) listeners.forEach((fn) => fn());
    throw new ApiError(response.status, e?.code ?? "error", e?.message ?? `HTTP ${response.status}`, e?.details, e?.request_id);
  }
  const name = /filename\*=UTF-8''([^;]+)/.exec(response.headers.get("content-disposition") ?? "")?.[1];
  return { blob: await response.blob(), name: name ? decodeURIComponent(name) : "export" };
}

export const get = <T = any>(path: string) => api<T>("GET", path);
export const post = <T = any>(path: string, body: unknown = {}) => api<T>("POST", path, body);
export const patch = <T = any>(path: string, body: unknown) => api<T>("PATCH", path, body);
export const put = <T = any>(path: string, body: unknown) => api<T>("PUT", path, body);
export const del = (path: string) => api<void>("DELETE", path);

export function query(params: Record<string, string | number | null | undefined>): string {
  const q = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== null && v !== undefined && v !== "") q.set(k, String(v));
  const text = q.toString();
  return text ? `?${text}` : "";
}
