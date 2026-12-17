/**
 * Step 1's options, as a hook.
 *
 * In its own file rather than beside the components that use it: a
 * component file that also exports a function loses fast refresh, and
 * oxlint says so.
 */

import { useEffect, useState } from "react";

import { api } from "./api";
import type { Step1Options } from "./types";

/**
 * What step 1 offers, asked when step 1 is the step being drawn.
 *
 * `enabled` rather than an unconditional fetch: this hook is called from
 * the panel every step shares, and the other thirteen have no use for the
 * answer. `reloadKey` is bumped after an upload, because the candidate
 * list the server can see has just changed.
 */
export function useStep1Options(
  projectId: string, enabled: boolean, reloadKey: number,
) {
  const [options, setOptions] = useState<Step1Options | null>(null);
  useEffect(() => {
    if (!enabled) return;
    let live = true;
    void api.get<Step1Options>(`/projects/${projectId}/steps/upload/options`)
      .then((next) => { if (live) setOptions(next); })
      // The panel still works without this: the dropdown comes from the
      // step detail, and Browse falls back to accepting anything.
      .catch(() => { if (live) setOptions(null); });
    return () => { live = false; };
  }, [projectId, enabled, reloadKey]);
  return options;
}
