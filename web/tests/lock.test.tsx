import { describe, expect, it, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { routes } from "./setup";
import { project } from "./fixtures";
import App from "../src/App";
import { TooltipProvider } from "../src/components/Tooltip";

/**
 * The project lock, from the browser's side.
 *
 * The server has always had the whole mechanism: `acquire_lock` refreshes a
 * claim as well as making one, and a lock whose heartbeat is older than
 * LOCK_STALE_SECONDS (180) is treated as abandoned. Nothing drove it. A
 * lock taken when a project opened went stale after three minutes, so a
 * second tab -- or a second machine on the same share -- could take a
 * project somebody was actively running a tool in, which is the one thing
 * the lock exists to prevent. Closing a tab left the lock behind until it
 * expired on its own.
 *
 * The interval is inspected rather than driven by a fake clock. Installing
 * one before the render makes Testing Library's own waiting hang, and
 * installing it afterwards leaves the real interval already made -- so a
 * faked clock would test nothing either way. What matters is checkable
 * directly: the period, that the callback refreshes the lock, and that it
 * is cleared on the way out.
 */

const base = {
  "GET /api/projects": () => [project()],
  "POST /api/projects/p1/touch": () => ({}),
  "POST /api/projects/p1/lock": () => ({}),
  "DELETE /api/projects/p1/lock": () => ({}),
  "GET /api/steps": () => [],
  "GET /api/projects/p1/steps": () => [],
  "GET /api/fs/quick-locations": () => [],
  "GET /api/fs/browse": () => ({ path: "/data", parent: null, entries: [] }),
};

/** Every interval the app sets, and every one it clears. */
function watchIntervals() {
  const made: { fn: () => void; ms: number; id: number }[] = [];
  const cleared: number[] = [];
  const realSet = globalThis.setInterval;
  const realClear = globalThis.clearInterval;
  let next = 1;

  vi.stubGlobal("setInterval", (fn: () => void, ms: number) => {
    // A real id is never handed out: nothing here should actually fire on
    // a timer, or the tests would race their own assertions.
    const id = next++;
    made.push({ fn, ms, id });
    return id;
  });
  vi.stubGlobal("clearInterval", (id: number) => { cleared.push(id); });
  void realSet; void realClear;
  return { made, cleared };
}

async function openTheProject() {
  const harness = routes(base);
  const view = render(<TooltipProvider><App /></TooltipProvider>);
  await userEvent.click(await screen.findByRole("button", { name: "Open" }));
  await waitFor(() =>
    expect(harness.calls.some((c) =>
      c.method === "POST" && c.path === "/api/projects/p1/lock")).toBe(true));
  return { ...harness, view };
}

function heartbeats(calls: { method: string; path: string }[]) {
  return calls.filter((c) =>
    c.method === "POST" && c.path === "/api/projects/p1/lock").length;
}

describe("the project lock", () => {
  it("refreshes well inside the server's stale window", async () => {
    /**
     * 180 s is when the server gives the lock away. 45 s gives four tries
     * inside that window, so a couple of failed requests on a slow share
     * still do not drop the claim -- which is the reason for 45 and not,
     * say, 170.
     */
    const timers = watchIntervals();
    await openTheProject();

    const beat = timers.made.find((t) => t.ms === 45_000);
    expect(beat).toBeTruthy();
    expect(180_000 / beat!.ms).toBeGreaterThanOrEqual(4);
  });

  it("each beat refreshes the lock", async () => {
    const timers = watchIntervals();
    const { calls } = await openTheProject();
    const onOpen = heartbeats(calls);

    const beat = timers.made.find((t) => t.ms === 45_000)!;
    beat.fn();
    beat.fn();

    await waitFor(() => expect(heartbeats(calls)).toBe(onOpen + 2));
  });

  it("stops beating once the workspace is gone", async () => {
    /**
     * The interval has to be tied to the mount. One that outlives it would
     * keep a lock alive on a project nobody has on screen, which is the
     * stale-lock problem again with the sign flipped.
     */
    const timers = watchIntervals();
    const { view } = await openTheProject();
    const beat = timers.made.find((t) => t.ms === 45_000)!;

    view.unmount();

    expect(timers.cleared).toContain(beat.id);
  });

  it("gives the lock back when the tab goes away", async () => {
    const { calls } = await openTheProject();

    window.dispatchEvent(new Event("pagehide"));

    await waitFor(() => expect(calls.some((c) =>
      c.method === "DELETE" && c.path === "/api/projects/p1/lock")).toBe(true));
  });

  it("sends the session header on the closing release", async () => {
    /**
     * The release is authorised by X-VEDA-Session-Id. This is why it cannot
     * be a navigator.sendBeacon, which the plan asked for: a beacon cannot
     * set a header, so the server would see a release from nobody and
     * rightly ignore it. It would look like it worked and do nothing.
     *
     * `keepalive` is the other half: a plain fetch started while the page
     * is going away is cancelled with it.
     */
    const { fetchMock } = await openTheProject();

    window.dispatchEvent(new Event("pagehide"));

    await waitFor(() => {
      const call = fetchMock.mock.calls.find(([, init]: any) =>
        init?.method === "DELETE");
      expect(call).toBeTruthy();
      const init = (call as any)[1];
      expect(init.headers["X-VEDA-Session-Id"]).toBeTruthy();
      expect(init.keepalive).toBe(true);
    });
  });

  it("does not release a project it never opened", async () => {
    /** A pagehide on the project list must not DELETE anybody's lock. */
    const { calls } = routes(base);
    render(<TooltipProvider><App /></TooltipProvider>);
    await screen.findByRole("button", { name: "Open" });

    window.dispatchEvent(new Event("pagehide"));

    expect(calls.some((c) => c.method === "DELETE")).toBe(false);
  });
});
