/**
 * AlgPred ∩ ToxinPred, drawn as the intersection it is.
 *
 * WHY A PICTURE
 * -------------
 * `inputs/safe_peptides.fasta` is the file steps 10, 11 and 12 all read,
 * and it is not either tool's output: it is the peptides *both* cleared.
 * In the Streamlit app this lived in a collapsed expander on step 10's
 * page, which had two consequences. The only way to build the file was to
 * find that one expander, and the only way to learn whether it was worth
 * building -- whether anything survived both filters -- was to build it and
 * read the number afterwards.
 *
 * Two overlapping circles says in one glance what two numbers in a table
 * do not: that the useful set is smaller than either tool's own, and by how
 * much. The three counts are exact, labelled, and come from the server
 * reading both CSVs; the circles are sized from them, so the picture cannot
 * disagree with the numbers.
 *
 * WHY BUILDING IS A SEPARATE PRESS
 * --------------------------------
 * It writes a file nine steps downstream read. Same reasoning as the MHC
 * filter builder: an action with that reach is not something to do on page
 * load, and the summary above it is enough to decide with.
 */

import { useCallback, useEffect, useState } from "react";

import { ApiError, api } from "../lib/api";
import { count } from "../lib/format";
import type { SafetyResult, SafetySummary, SafetyTool } from "../lib/types";

import { HELP } from "../lib/help";
import { Tooltip } from "./Tooltip";
/** Circle radii, in px, for the diagram's own geometry. */
const R_MAX = 52;
const R_MIN = 18;

function radius(n: number, largest: number) {
  if (largest <= 0) return R_MIN;
  // By area, not by radius: a circle twice the radius looks four times the
  // set, which would overstate every difference.
  return R_MIN + (R_MAX - R_MIN) * Math.sqrt(n / largest);
}

function Venn({ left, right, both }: {
  left: SafetyTool; right: SafetyTool; both: number;
}) {
  const largest = Math.max(left.safe, right.safe, 1);
  const rl = radius(left.safe, largest);
  const rr = radius(right.safe, largest);
  // Overlap proportional to the share of the smaller set that survives
  // both, so an empty intersection draws two circles that barely touch.
  const smaller = Math.max(Math.min(left.safe, right.safe), 1);
  const share = Math.min(both / smaller, 1);
  const gap = (rl + rr) * (1 - 0.55 * share);
  const width = 260;

  // The box is laid out from R_MAX rather than from this draw's radii, so
  // it is the same height whichever way the counts fall and the card does
  // not resize under the pointer. The caption still follows the circles.
  //
  // It used to be a fixed 148 tall with the caption at `cy + rl + 28`,
  // which is 152 whenever the left circle is at full size -- that is,
  // whenever AlgPred clears at least as many as ToxinPred, the common
  // case. "0 passed both" was then drawn below the viewBox and clipped,
  // and the one number somebody actually needs was the one missing.
  // Reading `rl` alone was the second half of it: a larger right circle
  // put the text through its own edge.
  const HEAD = 20;          // baseline of the "non-allergenic ∩ ..." label
  const CAP_GAP = 26;       // circle edge to caption baseline
  const cy = HEAD + 6 + R_MAX;
  const cxl = width / 2 - gap / 2;
  const cxr = width / 2 + gap / 2;
  const captionY = cy + Math.max(rl, rr) + CAP_GAP;
  const height = cy + R_MAX + CAP_GAP + 8;

  return (
    <Tooltip content={HELP.safety.venn}>
    <svg width={width} height={height} viewBox={`0 0 ${width} ${height}`}
         tabIndex={0}
         style={{ cursor: "help" }}
         role="img"
         aria-label={`AlgPred cleared ${left.safe}, ToxinPred cleared `
                     + `${right.safe}, ${both} passed both`}>
      <circle cx={cxl} cy={cy} r={rl}
              fill="var(--veda-cyan)" fillOpacity={0.28}
              stroke="var(--veda-cyan)" strokeWidth={1.5} />
      <circle cx={cxr} cy={cy} r={rr}
              fill="var(--veda-teal)" fillOpacity={0.24}
              stroke="var(--veda-teal)" strokeWidth={1.5} />
      <text x={cxl - rl * 0.35} y={cy + 4} textAnchor="middle"
            fontSize={12} fill="var(--veda-ink)" className="veda-nums">
        {count(left.safe)}
      </text>
      <text x={cxr + rr * 0.35} y={cy + 4} textAnchor="middle"
            fontSize={12} fill="var(--veda-ink)" className="veda-nums">
        {count(right.safe)}
      </text>
      <text x={width / 2} y={HEAD} textAnchor="middle" fontSize={11}
            fill="var(--veda-muted)">
        non-allergenic ∩ non-toxic
      </text>
      <text x={width / 2} y={captionY} textAnchor="middle"
            fontSize={13} fontWeight={600} fill="var(--veda-ink)"
            className="veda-nums">
        {count(both)} passed both
      </text>
    </svg>
    </Tooltip>
  );
}

function ToolRow({ name, step, tool }: {
  name: string; step: number; tool: SafetyTool;
}) {
  if (!tool.present) {
    return (
      <li style={{ fontSize: "0.78rem", color: "var(--veda-status-pending)" }}>
        {name} — {tool.error ?? `step ${step} has not run yet`}
      </li>
    );
  }
  return (
    <li style={{ fontSize: "0.78rem", color: "var(--veda-muted)" }}>
      <strong className="veda-nums" style={{ color: "var(--veda-text)" }}>
        {count(tool.safe)}
      </strong>{" "}
      of {count(tool.total)} cleared by {name}
      {tool.error && (
        <span style={{ color: "var(--veda-attn-fg)" }}> — {tool.error}</span>
      )}
    </li>
  );
}

export function SafetyCard({ projectId, onBuilt }: {
  projectId: string;
  /** The file this writes is the next three steps' input. */
  onBuilt?: () => void;
}) {
  const [summary, setSummary] = useState<SafetySummary | null>(null);
  const [result, setResult] = useState<SafetyResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const path = `/projects/${projectId}/filters/safety`;

  const load = useCallback(async () => {
    try {
      setSummary(await api.get<SafetySummary>(path));
    } catch (exc) {
      setError(exc instanceof ApiError ? exc.message : String(exc));
    }
  }, [path]);

  // oxlint-disable-next-line react/set-state-in-effect
  useEffect(() => { void load(); }, [load]);

  const build = async () => {
    setBusy(true); setError(null);
    try {
      setResult(await api.post<SafetyResult>(path, {}));
      await load();
      onBuilt?.();
    } catch (exc) {
      // The server distinguishes three refusals -- no results yet, an empty
      // intersection, no FASTA to take sequences from -- and each is a
      // different next action. Its sentence, not ours.
      setError(exc instanceof ApiError ? exc.message : String(exc));
    } finally { setBusy(false); }
  };

  if (!summary) {
    return error ? (
      <p role="alert" style={{ margin: 0, fontSize: "0.78rem",
                               color: "var(--veda-bad-fg)" }}>{error}</p>
    ) : null;
  }

  return (
    <div style={{ display: "grid", gap: "0.8rem" }}>
      <div style={{
        display: "flex", gap: "1.2rem", alignItems: "center",
        flexWrap: "wrap",
      }}>
        {summary.algpred.present && summary.toxinpred.present && (
          <Venn left={summary.algpred} right={summary.toxinpred}
                both={summary.both} />
        )}
        <ul style={{
          margin: 0, padding: 0, listStyle: "none", display: "grid",
          gap: 4, minWidth: "16rem",
        }}>
          <ToolRow name="AlgPred 2.0" step={8} tool={summary.algpred} />
          <ToolRow name="ToxinPred" step={9} tool={summary.toxinpred} />
          {summary.peptide_source && (
            <li style={{ fontSize: "0.76rem", color: "var(--veda-muted)" }}>
              sequences from{" "}
              <code className="veda-mono" style={{ fontSize: "0.72rem" }}>
                {summary.peptide_source}
              </code>
            </li>
          )}
        </ul>
      </div>

      {summary.existing && (
        <p style={{ margin: 0, fontSize: "0.76rem",
                    color: "var(--veda-muted)" }}>
          <code className="veda-mono" style={{ fontSize: "0.72rem" }}>
            {summary.existing.path}
          </code>{" "}
          already holds {count(summary.existing.n_peptides)} peptides.
          Building again overwrites it.
        </p>
      )}

      <Tooltip content={summary.ready
        ? HELP.safety.buildSafe : HELP.safety.notReady}>
      <button
        type="button" className="veda-focus"
        onClick={() => void build()}
        disabled={busy || !summary.ready}
        // Kept: a disabled button gets no pointer events in some browsers,
        // and this is the refusal people most need to read.
        title={summary.ready ? undefined : HELP.safety.notReady}
        style={{
          font: "inherit", fontSize: "0.82rem", justifySelf: "start",
          cursor: summary.ready ? "pointer" : "not-allowed",
          padding: "0.4rem 0.9rem",
          // Ink on the grey disabled fill, white on the teal gradient.
          // It was ink on both, and #0f3d3a on a fill darkening to
          // #00796b is 2.2:1 -- under AA for any size. Same pairing as
          // AntigenPanel's button and the primary buttons elsewhere.
          color: summary.ready ? "#fff" : "var(--veda-ink)",
          background: summary.ready
            ? "var(--veda-grad-primary)" : "var(--veda-idle-bg)",
          border: summary.ready
            ? "none" : "1px solid var(--veda-idle-line)",
          borderRadius: "var(--veda-radius-button)",
          opacity: summary.ready ? 1 : 0.6,
        }}
      >
        {busy ? "Writing…" : "Build the safe peptide set"}
      </button>
      </Tooltip>

      {error && (
        <p role="alert" style={{
          margin: 0, fontSize: "0.78rem",
          background: "var(--veda-bad-bg)",
          border: "1px solid var(--veda-bad-line)",
          color: "var(--veda-bad-fg)",
          borderRadius: "var(--veda-radius-row)",
          padding: "0.45rem 0.6rem", maxWidth: "var(--veda-measure)",
        }}>{error}</p>
      )}

      {result && (
        <div role="status" style={{
          fontSize: "0.78rem", display: "grid", gap: 2,
          background: "var(--veda-ok-bg)",
          border: "1px solid var(--veda-ok-line)",
          color: "var(--veda-ok-fg)",
          borderRadius: "var(--veda-radius-row)",
          padding: "0.45rem 0.6rem", maxWidth: "var(--veda-measure)",
        }}>
          <span>
            Wrote {count(result.peptides.n)} peptides to{" "}
            <code className="veda-mono" style={{ fontSize: "0.72rem" }}>
              {result.peptides.path}
            </code>
          </span>
          {result.proteins && (
            <span>
              and the {count(result.proteins.n)} proteins they came from to{" "}
              <code className="veda-mono" style={{ fontSize: "0.72rem" }}>
                {result.proteins.path}
              </code>
            </span>
          )}
          {result.unresolved.length > 0 && (
            <span style={{ color: "var(--veda-attn-fg)" }}>
              {count(result.unresolved.length)} cleared peptides were not in
              the source FASTA and were left out.
            </span>
          )}
        </div>
      )}
    </div>
  );
}
