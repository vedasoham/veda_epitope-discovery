/**
 * What this step's length filter will keep, asked before the run.
 *
 * WHY THIS IS NOT JUST `detail.length_report`
 * -------------------------------------------
 * The step detail carries a report too, but it is computed once, at the
 * step's default minimum, for the input the server preferred. Two of the
 * five Raghava steps make that stale the moment somebody touches the panel:
 * IFNEpitope's scan window *is* its minimum peptide length, so moving the
 * slider changes which peptides get scored at all, and the input select
 * offers four different peptide sets. So this asks again, keyed on both.
 *
 * WHY IT MATTERS MORE HERE THAN ANYWHERE ELSE
 * -------------------------------------------
 * IL4Pred does not skip an out-of-range peptide -- it discards the whole
 * file and returns nothing. In the Streamlit app that surfaced as an empty
 * results table several minutes later, with no indication that a 23-mer in
 * the middle of the file was the reason. The badge is the fix: the number
 * that will be dropped is on screen before the Run button is pressed.
 *
 * A failed request is shown as nothing. This is a courtesy reading of a
 * file; the run itself reports its own refusals, and a red box here would
 * claim an authority the badge does not have.
 */

import { useEffect, useState } from "react";

import { api } from "../lib/api";
import { count } from "../lib/format";
import { HELP } from "../lib/help";
import { Tooltip } from "./Tooltip";
import type { LengthFilter } from "../lib/types";

/** Long enough that dragging a slider does not fire a read per pixel. */
const SETTLE_MS = 180;

function Chip({ tone, help, children }: {
  tone: "ok" | "attn" | "bad"; help: string; children: React.ReactNode;
}) {
  return (
    <Tooltip content={help}>
    <span className="veda-nums" tabIndex={0} style={{
      cursor: "help",
      fontSize: "0.72rem", padding: "0.12rem 0.45rem",
      background: `var(--veda-${tone}-bg)`,
      border: `1px solid var(--veda-${tone}-line)`,
      color: `var(--veda-${tone}-fg)`,
      borderRadius: "var(--veda-radius-pill)",
    }}>{children}</span>
    </Tooltip>
  );
}

export function LengthBadge({
  projectId, stepKey, input, minLen, maxLen, note,
}: {
  projectId: string;
  stepKey: string;
  /** The input the panel is pointed at, or "" for the server's preference. */
  input: string;
  /** An override from a parameter, when one drives the minimum. */
  minLen?: number | null;
  maxLen?: number | null;
  note?: string | null;
}) {
  const [report, setReport] = useState<LengthFilter | null>(null);

  useEffect(() => {
    let live = true;
    const query = new URLSearchParams();
    if (input) query.set("input", input);
    if (minLen !== null && minLen !== undefined) {
      query.set("min_len", String(minLen));
    }
    if (maxLen !== null && maxLen !== undefined) {
      query.set("max_len", String(maxLen));
    }
    const timer = setTimeout(() => {
      void api.get<LengthFilter>(
        `/projects/${projectId}/steps/${stepKey}/length?${query}`)
        .then((next) => { if (live) setReport(next); })
        // A step with no input yet, or one that does not filter, both 404
        // or 400 here. Neither is worth a sentence: the gate says it.
        .catch(() => { if (live) setReport(null); });
    }, SETTLE_MS);
    return () => { live = false; clearTimeout(timer); };
  }, [projectId, stepKey, input, minLen, maxLen]);

  if (!report) return null;

  const dropped = report.too_short + report.too_long;
  const window = [
    report.min_len === null ? null : `${report.min_len}`,
    report.max_len === null ? null : `${report.max_len}`,
  ];
  const range = report.min_len !== null && report.max_len !== null
    ? `${window[0]}–${window[1]} aa`
    : report.min_len !== null ? `≥ ${window[0]} aa` : `≤ ${window[1]} aa`;

  return (
    <div style={{
      display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap",
      fontSize: "0.76rem", color: "var(--veda-muted)",
    }}>
      <Chip tone="ok" help={HELP.length.range}>{range}</Chip>
      <Tooltip content={HELP.length.kept}>
        <span tabIndex={0} style={{ cursor: "help" }}>
          <strong className="veda-nums" style={{ color: "var(--veda-text)" }}>
            {count(report.kept)}
          </strong>{" "}
          of {count(report.total)} kept
        </span>
      </Tooltip>
      {dropped > 0 && (
        <Chip tone={report.kept === 0 ? "bad" : "attn"}
              help={HELP.length.dropped}>
          {report.too_short > 0 && `${count(report.too_short)} too short`}
          {report.too_short > 0 && report.too_long > 0 && " · "}
          {report.too_long > 0 && `${count(report.too_long)} too long`}
        </Chip>
      )}
      {/* Only when something was actually dropped. The note explains a
          loss -- "so this looks like whole proteins rather than peptides"
          -- and it was printed beside "677 of 677 kept", where it reads
          as a verdict on a file nothing is wrong with. The range chip
          already states the window for the case where nothing is lost. */}
      {note && dropped > 0 && <span>{note}.</span>}
    </div>
  );
}
