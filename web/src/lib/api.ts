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

/** Drop the headers a caller explicitly cleared. See `api.upload`. */
function strip(headers: Record<string, unknown>) {
  return Object.fromEntries(
    Object.entries(headers).filter(([, v]) => v !== undefined),
  ) as Record<string, string>;
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const response = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers: strip({
      "Content-Type": "application/json",
      "X-VEDA-Session-Id": sessionId(),
      ...(init.headers as Record<string, unknown> ?? {}),
    }),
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

  /**
   * A multipart POST, for handing the server a file the browser made.
   *
   * `Content-Type` is deleted rather than left out: `request` sets
   * application/json for everything else, and a multipart body sent under
   * that header arrives with no boundary and parses as nothing. Passing
   * undefined makes fetch omit the header, which is what lets the browser
   * write its own.
   */
  upload: <T>(path: string, form: FormData) =>
    request<T>(path, {
      method: "POST", body: form,
      headers: { "Content-Type": undefined as unknown as string },
    }),
};

/**
 * Give a project's lock back, from a tab that may be closing.
 *
 * `keepalive` is the point: an ordinary fetch started in a `pagehide`
 * handler is cancelled when the document goes away, so the release never
 * leaves the machine and the project stays locked until the server's stale
 * window expires. A keepalive request is allowed to outlive the page.
 *
 * Not `navigator.sendBeacon`, although that is the usual advice and is what
 * the plan asked for. sendBeacon cannot set a request header, and this
 * release is authorised by `X-VEDA-Session-Id` -- without it the server
 * sees a release from nobody and correctly declines to act on it. A beacon
 * here would look like it worked and do nothing at all.
 *
 * Errors are swallowed deliberately. The caller is on its way out, there is
 * no one left to tell, and the server's stale window is the backstop.
 */
export function releaseLock(projectId: string): void {
  try {
    void fetch(`${API_BASE}/projects/${projectId}/lock`, {
      method: "DELETE",
      keepalive: true,
      headers: {
        "Content-Type": "application/json",
        "X-VEDA-Session-Id": sessionId(),
      },
    }).catch(() => { /* going anyway */ });
  } catch { /* going anyway */ }
}

/**
 * The URL of something the server streams back, for an `<a download>`.
 *
 * Downloads deliberately do not go through `request`. A fetch would buffer
 * the whole workbook in the tab before the user saw a file -- which is the
 * RAM cost Streamlit's `download_button` paid on every rerun -- while an
 * anchor lets the browser stream a FileResponse straight to disk. These
 * routes need no session header: a project is identified by its id in the
 * path, and the header only ever decided who holds the lock.
 */
export function fileUrl(path: string) {
  return `${API_BASE}${path}`;
}

/** ws:// or wss:// against this origin, carrying the same query. */
export function socketUrl(path: string, params: Record<string, string> = {}) {
  const protocol = location.protocol === "https:" ? "wss:" : "ws:";
  const query = new URLSearchParams(params).toString();
  return `${protocol}//${location.host}${API_BASE}${path}${query ? `?${query}` : ""}`;
}
