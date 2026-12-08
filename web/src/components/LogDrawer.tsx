/**
 * The log, which is available whenever it exists -- not only while running.
 *
 * That rule was learned the hard way in the Streamlit app. The moment
 * somebody needs a log is the moment after they are told "the run failed,
 * check the logs", and a drawer that empties when the job ends is useless to
 * them. So this tails a *file*, not a job: it works for a finished run, a
 * failed run, a run started by a server that has since restarted, and a run
 * still going. Only the last gets live updates.
 */

import { useEffect, useRef, useState } from "react";

import { API_BASE, sessionId } from "../lib/api";
import { HELP } from "../lib/help";
import { Icons } from "./Icon";
import { Tooltip } from "./Tooltip";

export function LogDrawer({
  projectId, stepKey, live, label = "Log",
}: {
  projectId: string;
  stepKey: string;
  live: boolean;
  label?: string;
}) {
  const [open, setOpen] = useState(false);
  const [text, setText] = useState("");
  const box = useRef<HTMLPreElement | null>(null);

  useEffect(() => {
    if (!open) return;
    const url = `${API_BASE}/projects/${projectId}/steps/${stepKey}/log`
      + `?session=${encodeURIComponent(sessionId())}`;
    const es = new EventSource(url);
    es.addEventListener("log", (event) => {
      setText((prev) => prev + (event as MessageEvent).data + "\n");
    });
    // A closed stream means the file ended and nothing is writing to it,
    // which for a finished run is the correct and final state.
    es.onerror = () => es.close();
    return () => es.close();
  }, [open, projectId, stepKey, live]);

  // Pinned to the bottom, because a log that scrolls away from the newest
  // line while a run is going is a log nobody can read.
  useEffect(() => {
    if (box.current) box.current.scrollTop = box.current.scrollHeight;
  }, [text]);

  return (
    <div style={{ display: "grid", gap: 6 }}>
      <Tooltip content={HELP.step.log}>
      <button
        type="button"
        className="veda-focus"
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
        style={{
          font: "inherit", fontSize: "0.76rem", cursor: "pointer",
          display: "inline-flex", alignItems: "center", gap: 6,
          background: "none", border: "1px solid var(--veda-line)",
          color: "var(--veda-muted)", justifySelf: "start",
          borderRadius: "var(--veda-radius-button)", padding: "0.3rem 0.6rem",
        }}
      >
        <Icons.chevron
          size={12}
          style={{ transform: open ? "rotate(90deg)" : "none" }}
        />
        {label}
      </button>
      </Tooltip>
      {open && (
        <pre
          ref={box}
          className="veda-mono"
          style={{
            margin: 0, maxHeight: 260, overflow: "auto",
            background: "var(--veda-grad-log)",
            border: "1px solid var(--veda-line)",
            borderRadius: "var(--veda-radius-row)",
            padding: "0.6rem", fontSize: "0.72rem", lineHeight: 1.5,
            whiteSpace: "pre-wrap", wordBreak: "break-word",
          }}
        >
          {text || "Nothing in the log yet."}
        </pre>
      )}
    </div>
  );
}
