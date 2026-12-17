/**
 * One step's panel: the run controls, then whatever this step produced.
 *
 * WHAT IS GENERIC AND WHAT IS NOT
 * -------------------------------
 * The run controls are entirely generic -- input, parameters, gate, Run,
 * Stop, progress, files, log -- because the server describes every step in
 * the same shape and `StepRunner` renders that shape. Adding a parameter to
 * a tool needs no change here.
 *
 * The *results* are not generic and should not be. A binding table, a
 * clustering solution with its logos, and a list of protective proteins are
 * different things to look at, and flattening them into one "results" view
 * is how the Streamlit pages ended up unreadable. So this switches once, by
 * step, and each view is its own file.
 *
 * `kind === "mhc"` rather than a list of keys: the registry records what a
 * step is, and a third binding predictor should need nothing here.
 *
 * TWO OF THE FOURTEEN RUN NOTHING
 * -------------------------------
 * Steps 13 and 14 are `kind === "view"`: they read what the other twelve
 * wrote. They get no run controls, and not as a cosmetic choice -- the
 * server refuses a run on them with "It has no Run button", so a panel that
 * offered one would be offering a refusal.
 */

import { useCallback, useEffect, useState } from "react";

import { AntigenPanel } from "../components/AntigenPanel";
import { FiguresPanel } from "../components/FiguresPanel";
import { FilterBuilder } from "../components/FilterBuilder";
import { GibbsResults } from "../components/GibbsResults";
import { LogDrawer } from "../components/LogDrawer";
import { MhcResults } from "../components/MhcResults";
import { ResultsPanel } from "../components/ResultsPanel";
import { SafetyCard } from "../components/SafetyCard";
import { StepRunner } from "../components/StepRunner";
import { HelpDot } from "../components/Tooltip";
import { useJobState } from "../hooks/useJobState";
import { ApiError, api } from "../lib/api";
import { HELP } from "../lib/help";
import type { StepDetail } from "../lib/types";

const RUNNING = new Set(["running", "finalizing"]);

function Card({ title, note, help, children }: {
  title: string; note?: string; help?: string; children: React.ReactNode;
}) {
  return (
    <section className="veda-card" style={{
      padding: "0.9rem 1rem", display: "grid", gap: "0.6rem",
    }}>
      <div style={{ display: "grid", gap: 2 }}>
        <h2 className="veda-section-header" style={{
          margin: 0, display: "flex", alignItems: "center", gap: 6,
        }}>
          {title}
          {help && <HelpDot content={help} />}
        </h2>
        {note && (
          <p style={{
            margin: 0, fontSize: "0.78rem", color: "var(--veda-muted)",
            maxWidth: "var(--veda-measure)",
          }}>{note}</p>
        )}
      </div>
      {children}
    </section>
  );
}

export function Step({ projectId, stepKey, onProgressed, onGoToStep }: {
  projectId: string;
  stepKey: string;
  /** The sidebar reads the project's folder, so it needs telling when a
   *  run finishes and the folder has changed. */
  onProgressed: () => void;
  /** Passed through to the finished banner, which offers the next step as
   *  somewhere to go. Only the shell can switch steps. */
  onGoToStep?: (label: string) => void;
}) {
  const [detail, setDetail] = useState<StepDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const { state, refresh } = useJobState(projectId, stepKey);

  const load = useCallback(async () => {
    try {
      setDetail(await api.get<StepDetail>(
        `/projects/${projectId}/steps/${stepKey}`));
      setError(null);
    } catch (exc) {
      setDetail(null);
      setError(exc instanceof ApiError ? exc.message : String(exc));
    }
  }, [projectId, stepKey]);

  // Fetching on mount is what an effect is for: the project folder is the
  // external system. The lint rule cannot see that the state updates all
  // happen after an await, so it is silenced here rather than worked around.
  // oxlint-disable-next-line react/set-state-in-effect
  useEffect(() => { void load(); }, [load]);

  // When a run ends, the step's files and its gate have both changed, and so
  // has the sidebar's view of the project. One reload rather than three
  // separate subscriptions to the same fact.
  const status = state?.status;
  useEffect(() => {
    if (!status) return;
    // The sidebar is told a run has STARTED as well as finished. It used
    // to hear only about the end, so the step whose tool was running for
    // the next three quarters of an hour sat there labelled "next to
    // run" -- the server reports it as running, and nothing asked.
    onProgressed();
    if (RUNNING.has(status)) return;
    // This settles past an await, which the rule cannot trace.
    // oxlint-disable-next-line react/set-state-in-effect
    void load();
    // `load` and `onProgressed` are stable; listing them would re-fire this
    // on every render of the parent.
    // oxlint-disable-next-line react-hooks/exhaustive-deps
  }, [status]);

  if (error) {
    return (
      <section className="veda-card" style={{ padding: "1rem" }}>
        <p role="alert" style={{
          margin: 0, fontSize: "0.82rem", color: "var(--veda-bad-fg)",
        }}>{error}</p>
      </section>
    );
  }

  if (!detail) {
    return (
      <section className="veda-card" style={{ padding: "1rem" }}>
        <p style={{ margin: 0, fontSize: "0.82rem",
                    color: "var(--veda-muted)" }}>Loading the step…</p>
      </section>
    );
  }

  // See the module docstring: a view page reads, it does not run.
  if (detail.kind === "view") {
    return (
      <div style={{ display: "grid", gap: "1rem" }}>
        <Card title={detail.label} note={detail.blurb}
              help={detail.key === "results"
                ? HELP.panel.results : HELP.panel.figures}>
          {detail.key === "results" && <ResultsPanel projectId={projectId} />}
          {detail.key === "figures" && <FiguresPanel projectId={projectId} />}
        </Card>
      </div>
    );
  }

  const live = RUNNING.has(state?.status ?? "");

  return (
    <div style={{ display: "grid", gap: "1rem" }}>
      <Card title={detail.label} note={detail.blurb}>
        <StepRunner
          detail={detail}
          state={state}
          onChanged={() => { void refresh(); void load(); }}
          onGoToStep={onGoToStep}
        />
        <LogDrawer projectId={projectId} stepKey={stepKey} live={live} />
      </Card>

      {detail.kind === "mhc" && (
        <Card title="Predictions" help={HELP.panel.predictions}
              note="Paged from an index built once per run, so the table
                    opens at the same speed whatever the run's size.">
          <MhcResults projectId={projectId} stepKey={stepKey} />
        </Card>
      )}

      {detail.key === "gibbscluster" && (
        <Card title="Clusters" help={HELP.panel.clusters}>
          <GibbsResults projectId={projectId} stepKey={stepKey} />
        </Card>
      )}

      {/* The filter belongs to the step that first needs its output.
          DeepLoc2 runs on `inputs/*_proteins.fasta`, so this is where
          somebody discovers they have to build them. */}
      {detail.key === "deeploc2" && (
        <Card title="Build the MHC filtered sets" help={HELP.panel.mhcFilter}
              note="Shared by every step from here on. Preview writes
                    nothing.">
          <FilterBuilder projectId={projectId} />
        </Card>
      )}

      {detail.key === "vaxign_ml" && (
        <Card title="Protective antigens" help={HELP.panel.antigens}>
          <AntigenPanel projectId={projectId} />
        </Card>
      )}

      {/* Like the MHC filter, this belongs to the step that first needs its
          output: steps 10, 11 and 12 all read `inputs/safe_peptides.fasta`,
          and step 10 is where somebody discovers they have to build it. */}
      {detail.key === "il2pred" && (
        <Card title="Safe peptides: AlgPred ∩ ToxinPred"
              help={HELP.panel.safePeptides}
              note="The peptides both tools cleared. Shared by steps 10, 11
                    and 12.">
          <SafetyCard projectId={projectId}
                      onBuilt={() => { void load(); onProgressed(); }} />
        </Card>
      )}
    </div>
  );
}
