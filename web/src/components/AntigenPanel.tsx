/**
 * Vaxign-ML's verdict, and the shortlist it narrows the peptides to.
 *
 * Vaxign-ML scores whole *proteins* for protective antigenicity. Everything
 * after it runs on *peptides*. `inputs/vaxign_sb_peptides.fasta` is the
 * bridge -- the strong binders belonging to the proteins it called
 * protective -- and extracting it is a separate action because it is a
 * judgement: the list of protective proteins is worth reading before it is
 * used to narrow anything.
 *
 * `written: false` with a note is a normal outcome, not an error. Nothing
 * qualifying is an answer. An empty shortlist file would be worse than none,
 * because the next step would run on it without complaint.
 */

import { useCallback, useEffect, useState } from "react";

import { ApiError, api } from "../lib/api";
import type { AntigenSummary, ExtractResult } from "../lib/types";

import { HELP } from "../lib/help";
import { HelpDot, Tooltip } from "./Tooltip";
export function AntigenPanel({ projectId }: { projectId: string }) {
  const [summary, setSummary] = useState<AntigenSummary | null>(null);
  const [result, setResult] = useState<ExtractResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const base = `/projects/${projectId}/steps/vaxign_ml/antigens`;

  const load = useCallback(async () => {
    try {
      setSummary(await api.get<AntigenSummary>(base));
      setError(null);
    } catch (exc) {
      setError(exc instanceof ApiError ? exc.message : String(exc));
    }
  }, [base]);

  // Fetching on mount is what an effect is for: the project folder is the
  // external system. The lint rule cannot see that the state updates all
  // happen after an await, so it is silenced here rather than worked around.
  // oxlint-disable-next-line react/set-state-in-effect
  useEffect(() => { void load(); }, [load]);

  const extract = async () => {
    setBusy(true); setError(null);
    try {
      setResult(await api.post<ExtractResult>(`${base}/extract`, {}));
    } catch (exc) {
      setError(exc instanceof ApiError ? exc.message : String(exc));
    } finally { setBusy(false); }
  };

  if (!summary) {
    return error ? (
      <p role="alert" style={{ margin: 0, fontSize: "0.78rem",
                               color: "var(--veda-bad-fg)" }}>{error}</p>
    ) : null;
  }

  if (summary.source === "none") {
    return (
      <p style={{ margin: 0, fontSize: "0.8rem",
                  color: "var(--veda-muted)" }}>
        {summary.note ?? "No Vaxign-ML results on disk yet."}
      </p>
    );
  }

  return (
    <div style={{ display: "grid", gap: "0.7rem" }}>
      <Tooltip content={HELP.safety.antigens}>
        <p tabIndex={0} style={{
          margin: 0, fontSize: "0.86rem", cursor: "help",
          justifySelf: "start",
        }}>
          <strong className="veda-mono">{summary.n_protective}</strong> of{" "}
          <strong className="veda-mono">{summary.n_candidates}</strong>{" "}
          candidates scored as protective antigens.
        </p>
      </Tooltip>

      {summary.note && (
        <p style={{ margin: 0, fontSize: "0.76rem",
                    color: "var(--veda-attn-fg)" }}>{summary.note}</p>
      )}

      {summary.protective.length > 0 && (
        <div style={{ display: "flex", flexWrap: "wrap", gap: 4 }}>
          {summary.protective.map((name) => (
            <code key={name} className="veda-mono" style={{
              fontSize: "0.72rem", padding: "0.1rem 0.4rem",
              background: "var(--veda-ok-bg)",
              border: "1px solid var(--veda-ok-line)",
              color: "var(--veda-ok-fg)", borderRadius: "999px",
            }}>{name}</code>
          ))}
        </div>
      )}

      <div style={{ display: "grid", gap: 6 }}>
        <h3 className="veda-section-header" style={{
          margin: 0, display: "flex", alignItems: "center", gap: 6,
        }}>
          Narrow the strong binders to these proteins
          <HelpDot content={HELP.safety.writeAntigens} />
        </h3>
        <p style={{
          margin: 0, fontSize: "0.78rem", color: "var(--veda-muted)",
          maxWidth: "var(--veda-measure)",
        }}>
          Writes <code className="veda-mono">inputs/vaxign_sb_peptides.fasta</code>:
          the peptides NetMHCpan called strong binders that belong to the
          proteins above. The safety and cytokine steps offer it first.
        </p>
        <Tooltip content={summary.n_protective === 0
          ? "No protein scored as protective, so there is nothing to narrow."
          : HELP.safety.writeAntigens}>
        <button
          type="button" className="veda-focus"
          onClick={() => void extract()}
          disabled={busy || summary.n_protective === 0}
          style={{
            font: "inherit", fontSize: "0.82rem", justifySelf: "start",
            cursor: summary.n_protective === 0 ? "not-allowed" : "pointer",
            padding: "0.4rem 0.9rem",
            // Ink on the grey disabled fill, white on the teal gradient.
            // It was ink on both, and ink on the gradient is 2.2:1.
            color: summary.n_protective === 0 ? "var(--veda-ink)" : "#fff",
            background: summary.n_protective === 0
              ? "var(--veda-idle-bg)" : "var(--veda-grad-primary)",
            border: summary.n_protective === 0
              ? "1px solid var(--veda-idle-line)" : "none",
            borderRadius: "var(--veda-radius-button)",
            opacity: summary.n_protective === 0 ? 0.6 : 1,
          }}
        >
          {busy ? "Extracting…" : "Extract SB peptides"}
        </button>
        </Tooltip>
      </div>

      {error && (
        <p role="alert" style={{ margin: 0, fontSize: "0.78rem",
                                 color: "var(--veda-bad-fg)" }}>{error}</p>
      )}

      {result && (
        <p role="status" style={{
          margin: 0, fontSize: "0.78rem",
          background: result.written
            ? "var(--veda-ok-bg)" : "var(--veda-attn-bg)",
          border: `1px solid ${result.written
            ? "var(--veda-ok-line)" : "var(--veda-attn-line)"}`,
          color: result.written
            ? "var(--veda-ok-fg)" : "var(--veda-attn-fg)",
          borderRadius: "var(--veda-radius-row)",
          padding: "0.45rem 0.6rem", maxWidth: "var(--veda-measure)",
        }}>
          {result.written
            ? `Extracted ${result.n_extracted} peptides from `
              + `${result.n_protective} protective proteins.`
            : result.note}
        </p>
      )}
    </div>
  );
}
