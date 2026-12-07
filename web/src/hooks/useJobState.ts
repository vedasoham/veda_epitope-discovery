/**
 * One step's live state, over SSE, with polling as the backstop.
 *
 * WHY BOTH
 * --------
 * The server's `/events` stream closes when there is nothing running --
 * deliberately, because holding a connection open for an idle step reads as
 * a stall and costs a file descriptor per open tab. So SSE cannot be the
 * only source: after it closes, a run started in *another* tab would never
 * appear here.
 *
 * The rule is therefore: SSE while it is open, and a slow poll otherwise.
 * The poll is 4 s, which is slow enough to be free and fast enough that a
 * run started elsewhere shows up before the user wonders.
 *
 * `/state` is also the only one of the two that heals an orphan -- a status
 * file left by a server that died mid-run -- so the poll is not merely a
 * fallback, it is what makes a restarted server honest about what it found.
 */

import { useCallback, useEffect, useRef, useState } from "react";

import { API_BASE, ApiError, api, sessionId } from "../lib/api";
import type { JobState } from "../lib/types";

/** How often to ask when no stream is open. */
export const IDLE_POLL_MS = 4000;

function isLive(status: string) {
  return status === "running" || status === "finalizing";
}

export function useJobState(projectId: string, stepKey: string) {
  const [state, setState] = useState<JobState | null>(null);
  const [error, setError] = useState<string | null>(null);
  const source = useRef<EventSource | null>(null);

  const refresh = useCallback(async () => {
    try {
      const next = await api.get<JobState>(
        `/projects/${projectId}/steps/${stepKey}/state`);
      setState(next);
      setError(null);
      return next;
    } catch (exc) {
      setError(exc instanceof ApiError ? exc.message : String(exc));
      return null;
    }
  }, [projectId, stepKey]);

  useEffect(() => {
    let stopped = false;
    let timer: ReturnType<typeof setTimeout> | undefined;

    const close = () => {
      source.current?.close();
      source.current = null;
    };

    // EventSource cannot carry a header, so the session id goes in the
    // query. It is not an authority -- it decides who is told "this project
    // is open elsewhere" -- so a URL is a fine place for it.
    const subscribe = () => {
      if (stopped || source.current) return;
      const url = `${API_BASE}/projects/${projectId}/steps/${stepKey}/events`
        + `?session=${encodeURIComponent(sessionId())}`;
      const es = new EventSource(url);
      source.current = es;
      es.addEventListener("state", (event) => {
        setState(JSON.parse((event as MessageEvent).data) as JobState);
      });
      es.addEventListener("progress", (event) => {
        setState(JSON.parse((event as MessageEvent).data) as JobState);
      });
      es.addEventListener("done", (event) => {
        setState(JSON.parse((event as MessageEvent).data) as JobState);
        close();
      });
      es.onerror = () => {
        // A closed stream is the normal end of an idle step, not a fault.
        close();
      };
    };

    const tick = async () => {
      if (stopped) return;
      const next = await refresh();
      if (stopped) return;
      if (next && isLive(next.status)) subscribe();
      timer = setTimeout(() => void tick(), IDLE_POLL_MS);
    };

    void tick();
    return () => {
      stopped = true;
      if (timer) clearTimeout(timer);
      close();
    };
  }, [projectId, stepKey, refresh]);

  /** After Run or Stop: the state changed and waiting 4 s for it is rude. */
  const nudge = useCallback(async () => { await refresh(); }, [refresh]);

  return { state, error, refresh: nudge };
}
