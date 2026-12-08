import { afterEach, vi } from "vitest";
import { cleanup } from "@testing-library/react";

afterEach(() => {
  cleanup();
  sessionStorage.clear();
  FakeSocket.opened = [];
});

// jsdom has no crypto.randomUUID in every version; the session id needs one.
if (!globalThis.crypto?.randomUUID) {
  Object.defineProperty(globalThis, "crypto", {
    value: { ...globalThis.crypto, randomUUID: () => "test-session" },
    configurable: true,
  });
}

/**
 * ResizeObserver, which jsdom does not implement.
 *
 * Only needed once a tooltip actually opens: Radix measures the arrow so it
 * can point at the middle of the trigger. Nothing observed here changes
 * size, so a stub that never fires is the whole of it -- and the
 * alternative, not opening tooltips in tests, means the hover text is
 * never checked by anything.
 */
if (!("ResizeObserver" in globalThis)) {
  Object.defineProperty(globalThis, "ResizeObserver", {
    value: class {
      observe() { /* nothing here ever resizes */ }
      unobserve() { /* ditto */ }
      disconnect() { /* ditto */ }
    },
    configurable: true, writable: true,
  });
}

/**
 * A WebSocket stand-in.
 *
 * jsdom has no WebSocket, and a real one would make these tests depend on a
 * running server. What the tests need to see is the URL the component asks
 * for -- the telemetry interval travels in the query string -- and a way to
 * push a sample in.
 */
export class FakeSocket {
  static opened: FakeSocket[] = [];
  static get last() { return FakeSocket.opened[FakeSocket.opened.length - 1]; }

  url: string;
  readyState = 0;
  onopen: (() => void) | null = null;
  onmessage: ((event: { data: string }) => void) | null = null;
  onclose: (() => void) | null = null;
  onerror: (() => void) | null = null;

  constructor(url: string) {
    this.url = url;
    FakeSocket.opened.push(this);
    queueMicrotask(() => {
      this.readyState = 1;
      this.onopen?.();
    });
  }

  send() { /* the resources socket is server-push only */ }

  close() {
    this.readyState = 3;
    this.onclose?.();
  }

  deliver(sample: unknown) {
    this.onmessage?.({ data: JSON.stringify(sample) });
  }
}

Object.defineProperty(globalThis, "WebSocket", {
  value: FakeSocket, configurable: true, writable: true,
});

/**
 * Route fetches by method and path.
 *
 * Each handler gets the parsed URL and the JSON body, and returns either a
 * value (200) or a Refusal. Refusals carry the server's own sentence,
 * because half of what these tests check is that the sentence survives the
 * trip to the screen rather than being replaced by one of ours.
 */
export class Refusal {
  status: number;
  detail: string;
  constructor(status: number, detail: string) {
    this.status = status;
    this.detail = detail;
  }
}

type Handler = (ctx: { url: URL; body: any }) => unknown;

/** A multipart body, kept as itself. See `parse` below. */
function parse(body: unknown) {
  if (body === undefined || body === null) return undefined;
  // The figure grid POSTs a rendered PNG as FormData. Parsing that as JSON
  // would throw, and a test that cannot see the upload cannot check that
  // the browser is the thing doing the rendering.
  if (typeof FormData !== "undefined" && body instanceof FormData) {
    return body;
  }
  return JSON.parse(String(body));
}

export function routes(table: Record<string, Handler>) {
  const calls: { method: string; path: string; body: any }[] = [];
  const fetchMock = vi.fn(async (input: any, init: any = {}) => {
    const raw = String(input);
    const url = new URL(raw, "http://localhost");
    const method = (init.method ?? "GET").toUpperCase();
    const body = parse(init.body);
    const key = `${method} ${url.pathname}`;
    calls.push({ method, path: url.pathname, body });
    const handler = table[key];
    if (!handler) {
      return jsonResponse(404, { detail: `no stub for ${key}` });
    }
    const out = handler({ url, body });
    if (out instanceof Refusal) {
      return jsonResponse(out.status, { detail: out.detail });
    }
    return jsonResponse(200, out);
  });
  vi.stubGlobal("fetch", fetchMock);
  return { calls, fetchMock };
}

function jsonResponse(status: number, body: unknown) {
  return {
    ok: status < 400,
    status,
    statusText: String(status),
    json: async () => body,
  } as unknown as Response;
}

/**
 * A stand-in for EventSource, which jsdom does not provide.
 *
 * The step panel's live state comes over SSE, and the hook that reads it
 * treats a *closed* stream as the normal end of an idle step rather than as
 * a fault. That behaviour is only testable if the test can close a stream,
 * so this records every instance and lets a test deliver events to it or
 * fail it.
 */
export class FakeEventSource {
  static opened: FakeEventSource[] = [];

  url: string;
  closed = false;
  onerror: ((e: unknown) => void) | null = null;
  private listeners = new Map<string, ((e: unknown) => void)[]>();

  constructor(url: string) {
    this.url = url;
    FakeEventSource.opened.push(this);
  }

  addEventListener(name: string, fn: (e: unknown) => void) {
    const list = this.listeners.get(name) ?? [];
    list.push(fn);
    this.listeners.set(name, list);
  }

  removeEventListener() { /* not needed: close() is what tests assert on */ }

  close() { this.closed = true; }

  /** Deliver one named event, as the server would. */
  deliver(name: string, data: unknown) {
    const payload = { data: JSON.stringify(data) };
    for (const fn of this.listeners.get(name) ?? []) fn(payload);
  }

  /** Deliver a raw string, for the log stream which is not JSON. */
  deliverRaw(name: string, data: string) {
    for (const fn of this.listeners.get(name) ?? []) fn({ data });
  }

  fail() { this.onerror?.(new Error("stream closed")); }

  static reset() { FakeEventSource.opened = []; }

  static get last() {
    return FakeEventSource.opened[FakeEventSource.opened.length - 1];
  }
}
