/* Minimal API client. Same-origin /api in the browser; the mobile app sets its own base URL. */

const TOKEN_KEY = "flo-token";
let base = (import.meta.env.VITE_API_BASE as string | undefined) ?? "";

export function setApiBase(url: string) {
  base = url.replace(/\/$/, "");
}

export function getToken(): string | null {
  try {
    return localStorage.getItem(TOKEN_KEY);
  } catch {
    return null;
  }
}

/** When a sign-in token stops working (ms since epoch), read from its own payload; 0 if it can't be read. */
export function tokenExpiry(token: string | null): number {
  if (!token) return 0;
  try {
    const payload = token.split(".")[0].replace(/-/g, "+").replace(/_/g, "/");
    const exp = Number(JSON.parse(atob(payload + "=".repeat((4 - (payload.length % 4)) % 4))).exp);
    return Number.isFinite(exp) ? exp * 1000 : 0;
  } catch {
    return 0;
  }
}

/** Where the last data shown is saved in this browser (see main.tsx). Removed with the sign-in. */
export const PERSIST_KEY = "flo-data";

export function setToken(token: string | null) {
  try {
    if (token) localStorage.setItem(TOKEN_KEY, token);
    else {
      localStorage.removeItem(TOKEN_KEY);
      localStorage.removeItem(PERSIST_KEY);
    }
  } catch {
    /* storage blocked: the session still works until reload */
  }
}

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

export type Params = Record<string, string | number | string[] | undefined | null>;

export function toQuery(params: Params = {}): string {
  const q = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v === undefined || v === null || v === "") continue;
    if (Array.isArray(v)) v.forEach((x) => q.append(k, x));
    else q.append(k, String(v));
  }
  const s = q.toString();
  return s ? `?${s}` : "";
}

/** POSTs `body` and calls `onLine` with each JSON line of the answer as it arrives (see /api/chat/stream).
 *  Throws ApiError like api() when the request fails before anything arrives. */
export async function apiStream(path: string, body: unknown, onLine: (line: Record<string, unknown>) => void): Promise<void> {
  const headers: Record<string, string> = { Accept: "application/x-ndjson", "Content-Type": "application/json" };
  const token = getToken();
  if (token) headers.Authorization = `Bearer ${token}`;
  let res: Response;
  try {
    res = await fetch(`${base}/api${path}`, { method: "POST", headers, body: JSON.stringify(body) });
  } catch {
    throw new ApiError(0, "Can't reach the server. Check your connection and try again.");
  }
  if (!res.ok || !res.body) {
    if (res.status === 401) window.dispatchEvent(new Event("flo:signed-out"));
    throw new ApiError(res.status, `The server answered ${res.status}.`);
  }
  const reader = res.body.getReader();
  const dec = new TextDecoder();
  let buf = "";
  for (;;) {
    const { value, done } = await reader.read();
    buf += dec.decode(value ?? new Uint8Array(), { stream: !done });
    let nl: number;
    while ((nl = buf.indexOf("\n")) >= 0) {
      const line = buf.slice(0, nl).trim();
      buf = buf.slice(nl + 1);
      if (line) onLine(JSON.parse(line));
    }
    if (done) break;
  }
}

export async function api<T>(path: string, params?: Params, init?: RequestInit): Promise<T> {
  const headers: Record<string, string> = { Accept: "application/json" };
  const token = getToken();
  if (token) headers.Authorization = `Bearer ${token}`;
  if (init?.body) headers["Content-Type"] = "application/json";
  let res: Response;
  try {
    res = await fetch(`${base}/api${path}${toQuery(params)}`, { ...init, headers: { ...headers, ...(init?.headers ?? {}) } });
  } catch {
    throw new ApiError(0, "Can't reach the server. Check your connection; the dashboard will retry by itself.");
  }
  if (!res.ok) {
    let msg = `The server answered ${res.status}.`;
    try {
      const body = await res.json();
      if (body?.detail) msg = typeof body.detail === "string" ? body.detail : msg;
    } catch {
      /* not JSON */
    }
    if (res.status === 401) window.dispatchEvent(new Event("flo:signed-out"));
    throw new ApiError(res.status, msg);
  }
  return (await res.json()) as T;
}

/** Full address of a server path that starts with /api (images the API signs, such as design photos). */
export function apiUrl(path: string): string {
  return `${base}${path}`;
}

/** Downloads a file the API makes (e.g. a PDF report) with the sign-in token, and saves it under the name the
 *  server gives. A plain link cannot send the token, so the file is fetched and handed to the browser as a blob. */
export async function download(path: string, params: Params | undefined, fallbackName: string): Promise<void> {
  const headers: Record<string, string> = {};
  const token = getToken();
  if (token) headers.Authorization = `Bearer ${token}`;
  let res: Response;
  try {
    res = await fetch(`${base}/api${path}${toQuery(params)}`, { headers });
  } catch {
    throw new ApiError(0, "Can't reach the server. Check your connection and try again.");
  }
  if (!res.ok) {
    let msg = `The server answered ${res.status}.`;
    try {
      const body = await res.json();
      if (body?.detail && typeof body.detail === "string") msg = body.detail;
    } catch {
      /* not JSON */
    }
    if (res.status === 401) window.dispatchEvent(new Event("flo:signed-out"));
    throw new ApiError(res.status, msg);
  }
  const blob = await res.blob();
  const cd = res.headers.get("Content-Disposition") ?? "";
  const m = /filename="?([^";]+)"?/i.exec(cd);
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = m?.[1] ?? fallbackName;
  document.body.appendChild(a);
  a.click();
  a.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 10_000);
}
