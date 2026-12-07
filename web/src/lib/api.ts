/**
 * The HTTP client, and the one piece of browser-side identity VEDA has.
 *
 * SESSION ID
 * ----------
 * Generated once per tab and sent on every request as X-VEDA-Session-Id. It
 * exists for project lock files: so a second tab, or a second machine on the
 * same share, is told who has a project open rather than quietly corrupting
 * a run. It is not a login and carries no authority.
 *
 * sessionStorage, not localStorage, and that is the whole design: two tabs
 * must be two sessions. localStorage would make them one, and the lock
 * would stop doing its job exactly when it matters.
 */

const SESSION_KEY = "veda-session-id";

export function sessionId(): string {
  let id = sessionStorage.getItem(SESSION_KEY);
  if (!id) {
    id = crypto.randomUUID();
    sessionStorage.setItem(SESSION_KEY, id);
  }
  return id;
}

/** Same origin in a packaged build; the Vite proxy handles dev. */
export const API_BASE = "/api";

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
    this.name = "ApiError";
  }
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const response = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      "X-VEDA-Session-Id": sessionId(),
      ...(init.headers ?? {}),
    },
  });

  if (!response.ok) {
    // The server writes its refusals for the person reading them. Show the
    // sentence it sent rather than inventing one here -- the two would
    // drift, and the server's is the one that knows why.
    let detail = `${response.status} ${response.statusText}`;
    try {
      const body = await response.json();
      if (typeof body?.detail === "string") detail = body.detail;
      else if (Array.isArray(body?.detail) && body.detail[0]?.msg) {
        detail = body.detail[0].msg;
      }
    } catch {
      /* no JSON body; the status line is all there is */
    }
    throw new ApiError(response.status, detail);
  }

  if (response.status === 204) return undefined as T;
  return response.json() as Promise<T>;
}

export const api = {
  get: <T>(path: string) => request<T>(path),
  post: <T>(path: string, body?: unknown) =>
    request<T>(path, { method: "POST", body: JSON.stringify(body ?? {}) }),
  patch: <T>(path: string, body?: unknown) =>
    request<T>(path, { method: "PATCH", body: JSON.stringify(body ?? {}) }),
  del: <T>(path: string) => request<T>(path, { method: "DELETE" }),
};

/** ws:// or wss:// against this origin, carrying the same query. */
export function socketUrl(path: string, params: Record<string, string> = {}) {
  const protocol = location.protocol === "https:" ? "wss:" : "ws:";
  const query = new URLSearchParams(params).toString();
  return `${protocol}//${location.host}${API_BASE}${path}${query ? `?${query}` : ""}`;
}
