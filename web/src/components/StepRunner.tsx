/**
 * The run controls for any step, built from the server's description of it.
 *
 * THE GATE IS THE SERVER'S SENTENCE
 * ---------------------------------
 * `gate_reason` is a sentence, not a boolean, and it is rendered verbatim.
 * The button is disabled when there is one -- but that is a courtesy, not
 * the control: the server refuses the run too, with the same sentence, so a
 * client that got the logic wrong cannot start something it should not. A
 * step that starts when it should not wastes minutes or hours and leaves
 * half-written output behind.
 *
 * WHY THE INPUT IS A CHOICE AND NOT A PATH
 * ----------------------------------------
 * The server offers the inputs that exist, in its own order of preference,
 * and the client sends back a name from that list. It never builds a path.
 * The on-disk layout is a contract with every project folder the Streamlit
 * app ever wrote -- AlgPred's results sit two folders deep with the same
 * name twice -- and exactly one place is allowed to know it.
 */

import { useId, useMemo, useState } from "react";

import { ApiError, api } from "../lib/api";
import { bytes } from "../lib/format";
import { HELP } from "../lib/help";
import type { JobState, ParamSpec, StepDetail } from "../lib/types";
import { AlleleField } from "./AlleleField";
import { Icons } from "./Icon";
import { LengthBadge } from "./LengthBadge";
import { ParamField } from "./ParamField";
import { HelpDot, Tooltip } from "./Tooltip";

const RUNNING = new Set(["running", "finalizing"]);

function elapsedText(seconds: number | null) {
  if (seconds === null) return null;
  if (seconds < 60) return `${seconds.toFixed(1)}s`;
  const m = Math.floor(seconds / 60);
  return `${m}m ${Math.round(seconds - m * 60)}s`;
}

export function StepRunner({
  detail, state, onChanged,
}: {
  detail: StepDetail;
  state: JobState | null;
  onChanged: () => void;
}) {
  // Seeded once from the server's defaults, and never re-seeded. The whole
  // component is remounted when the step changes -- `<Step key={stepKey}>`
  // in App.tsx -- so there is no stale `machine` or `consent` to carry
  // across steps, which is the thing that would upload sequences somebody
  // did not mean to upload.
  //
  // Not re-seeding also matters *within* a step: `detail` is refetched when
  // a run ends, and an effect that copied `detail.defaults` back into state
  // would throw away whatever the user had set while the last run was
  // going.
  const [params, setParams] = useState<Record<string, unknown>>(
    () => ({ ...(detail.defaults ?? {}) }));
  const [chosen, setChosen] = useState("");
  const [busy, setBusy] = useState(false);
  const inputId = useId();
  const [error, setError] = useState<string | null>(null);

  // Nothing is chosen until somebody chooses it. This used to fall back to
  // `detail.chosen_input` and then to the first file in the list, so a step
  // opened with a file already selected and Run ready -- and which file that
  // was depended on what earlier steps happened to have written. Several of
  // these steps accept four different peptide sets, and running the wrong
  // one is not visible in the output: it is a table of plausible numbers
  // about the wrong peptides.
  //
  // The server still has its own fallback, because the API has callers that
  // are not this panel. The panel just never relies on it: see the gate on
  // the Run button below, which is what makes the choice deliberate.
  const input = chosen;
  const setInput = setChosen;

  // A step that takes no input file at all -- step 1 uploads one -- has
  // nothing to choose, so it must not be gated on choosing.
  const needsInput = detail.inputs.length > 0 && !input;

  const status = state?.status ?? detail.state.status;
  const running = RUNNING.has(status);
  const stopping = state?.stopping ?? false;

  // The gate the server last computed. It is recomputed per request, so
  // after a parameter change it is stale until the next poll -- which is
  // why the server refuses as well, rather than trusting this.
  const gate = state?.gate_reason ?? detail.state.gate_reason;

  // The server's reason, or ours. Ours is the unchosen input: the panel
  // refuses to run rather than quietly letting the server's fallback decide
  // which peptide set this was. One string, so the button has one disabled
  // state and one tooltip explaining it.
  const blocked = gate
    ?? (needsInput ? "Choose an input file first." : null);

  const pct = state?.progress.pct ?? null;
  const detailBits = useMemo(() => {
    const d = (state?.progress as { detail?: Record<string, unknown> })
      ?.detail;
    if (!d) return null;
    const parts: string[] = [];
    // current_id, not uniprot_id: the server has always sent the former and
    // this read the latter, so the accession being fetched was never on
    // screen -- the line said "102 of 125 · 1.8 kB/s" and nothing about
    // which protein it had stopped on.
    if (typeof d.current_id === "string") parts.push(d.current_id);
    // A throttled fetch waits inside one request, so the count does not
    // move. Say why rather than leaving a frozen bar to be read as a hang.
    if (typeof d.waiting_s === "number") {
      const reason = typeof d.waiting_reason === "string"
        ? d.waiting_reason : "no response";
      const attempt = typeof d.waiting_attempt === "number"
        ? ` (attempt ${d.waiting_attempt} of 5)` : "";
      parts.push(`UniProt is throttling — ${reason}, `
                 + `waiting ${d.waiting_s.toFixed(0)}s${attempt}`);
    } else if (typeof d.speed_kbs === "number") {
      parts.push(`${d.speed_kbs.toFixed(1)} kB/s`);
    }
    return parts.length ? parts.join(" · ") : null;
  }, [state]);

  const mhcClass = detail.key === "netmhciipan" ? "mhc2" : "mhc1";

  // A parameter can depend on another one: IFNEpitope's window is a
  // scan-mode setting. The ones that do not apply are neither drawn nor
  // sent -- and not sending them matters, because that same window is this
  // step's minimum peptide length, so a value left over from a visit to
  // scan mode would change which peptides got scored at all. The server
  // pins it back to its default for the same reason; this keeps the panel
  // and the run agreeing about what was asked for.
  const applies = (spec: ParamSpec) =>
    !spec.shown_when
    || spec.shown_when.values.some((v) => v === params[spec.shown_when!.name]);
  const shown = detail.params.filter(applies);
  const sent = () => Object.fromEntries(
    shown.map((spec) => [spec.name, params[spec.name]]));

  // Does this step write a filtered copy of its input? The registry says so
  // in three fields rather than one boolean, because they are three
  // different facts: a fixed floor, a fixed ceiling, and a parameter that
  // *is* the floor.
  const filtersLength = detail.filters_input
    && (detail.min_len !== null || detail.max_len !== null
        || detail.min_len_param !== null);

  // Only when that parameter is one the panel is actually showing. IFNEpitope
  // hides its window outside scan mode and the run does not send it, so the
  // server pins it back to its default -- and a badge that went on reporting
  // a window of 20 would be describing a filter nobody was going to apply.
  const minParam = shown.find((spec) => spec.name === detail.min_len_param);
  const minOverride = minParam ? Number(params[minParam.name]) : null;

  const run = async () => {
    setBusy(true);
    setError(null);
    try {
      await api.post(`/projects/${detail.project_id}/steps/${detail.key}/run`,
                     { params: sent(), input: input || null });
      onChanged();
    } catch (exc) {
      setError(exc instanceof ApiError ? exc.message : String(exc));
    } finally {
      setBusy(false);
    }
  };

  const stop = async () => {
    setBusy(true);
    try {
      await api.post(`/projects/${detail.project_id}/steps/${detail.key}/stop`);
      onChanged();
    } catch (exc) {
      setError(exc instanceof ApiError ? exc.message : String(exc));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div style={{ display: "grid", gap: "0.8rem" }}>
      {/* --- the input --- */}
      {detail.inputs.length > 0 ? (
        // A div with an explicit htmlFor, not a <label> wrapping both.
        // The help dot carries its sentence as an aria-label, and anything
        // inside a <label> becomes part of the control's accessible name --
        // so wrapping made the select's name the label plus the whole
        // paragraph. Seven tests looking the field up by its label found
        // nothing, which is exactly what a screen reader would have found.
        <div style={{ display: "grid", gap: 4 }}>
          <span style={{
            fontSize: "0.78rem", color: "var(--veda-muted)",
            display: "inline-flex", alignItems: "center", gap: 5,
          }}>
            <label htmlFor={inputId}>{detail.input_label}</label>
            <HelpDot content={HELP.step.input} />
          </span>
          <Tooltip content={HELP.step.input}>
          <select
            id={inputId}
            value={input}
            disabled={running}
            onChange={(e) => setInput(e.target.value)}
            style={{
              font: "inherit", fontSize: "0.82rem", padding: "0.34rem 0.5rem",
              background: "var(--veda-surface)", color: "var(--veda-text)",
              border: "1px solid var(--veda-line)",
              borderRadius: "var(--veda-radius-row)",
            }}
          >
            <option value="">Select a file…</option>
            {detail.inputs.map((name) => (
              <option key={name} value={name}>{name}</option>
            ))}
          </select>
          </Tooltip>
        </div>
      ) : (
        <Tooltip content={HELP.step.noInput}>
          <p tabIndex={0} style={{
            margin: 0, fontSize: "0.78rem", color: "var(--veda-muted)",
            cursor: "help",
          }}>
            Nothing to work from yet. {detail.input_label.toLowerCase()} once an
            earlier step has produced one.
          </p>
        </Tooltip>
      )}

      {/* The one place a user finds out that their peptides are the wrong
          size for this tool *before* it runs, rather than from an empty
          results table afterwards. Live, because the input select and
          IFNEpitope's window slider both change the answer. */}
      {filtersLength && (
        <LengthBadge
          projectId={detail.project_id}
          stepKey={detail.key}
          input={input}
          minLen={minOverride}
          note={detail.length_note}
        />
      )}

      {/* --- the parameters --- */}
      {shown.length > 0 && (
        <div style={{
          display: "grid", gap: "0.7rem",
          gridTemplateColumns: "repeat(auto-fit, minmax(200px, 1fr))",
          alignItems: "start",
        }}>
          {shown.map((spec) => (
            spec.kind === "alleles" && detail.kind === "mhc" ? (
              <div key={spec.name} style={{ gridColumn: "1 / -1" }}>
                <AlleleField
                  mhcClass={mhcClass}
                  label={spec.label}
                  value={Array.isArray(params[spec.name])
                    ? (params[spec.name] as string[]) : []}
                  disabled={running}
                  onChange={(next) =>
                    setParams((p) => ({ ...p, [spec.name]: next }))}
                />
              </div>
            ) : (
              <ParamField
                key={spec.name}
                spec={spec}
                value={params[spec.name]}
                disabled={running}
                onChange={(next) =>
                  setParams((p) => ({ ...p, [spec.name]: next }))}
              />
            )
          ))}
        </div>
      )}

      {/* --- the gate, the server's own words --- */}
      {gate && !running && (
        <Tooltip content={HELP.step.gate}>
        <p role="status" tabIndex={0} style={{
          margin: 0, fontSize: "0.78rem", cursor: "help",
          background: "var(--veda-attn-bg)",
          border: "1px solid var(--veda-attn-line)",
          color: "var(--veda-attn-fg)",
          borderRadius: "var(--veda-radius-row)",
          padding: "0.45rem 0.6rem", maxWidth: "var(--veda-measure)",
        }}>
          {gate}
        </p>
        </Tooltip>
      )}

      {error && (
        <p role="alert" style={{
          margin: 0, fontSize: "0.78rem",
          background: "var(--veda-bad-bg)",
          border: "1px solid var(--veda-bad-line)",
          color: "var(--veda-bad-fg)",
          borderRadius: "var(--veda-radius-row)",
          padding: "0.45rem 0.6rem", maxWidth: "var(--veda-measure)",
        }}>
          {error}
        </p>
      )}

      {/* --- run, stop, progress --- */}
      <div style={{ display: "flex", alignItems: "center", gap: 10,
                    flexWrap: "wrap" }}>
        {running ? (
          <Tooltip term="stop">
          <button
            type="button"
            className="veda-focus"
            onClick={() => void stop()}
            disabled={busy || stopping}
            style={{
              font: "inherit", fontSize: "0.82rem", cursor: "pointer",
              padding: "0.4rem 0.9rem", display: "inline-flex",
              alignItems: "center", gap: 6,
              background: "none", color: "var(--veda-danger-fg)",
              border: "1px solid var(--veda-danger-line)",
              borderRadius: "var(--veda-radius-button)",
            }}
          >
            <Icons.stop size={14} />
            {stopping ? "Stopping…" : "Stop"}
          </button>
          </Tooltip>
        ) : (
          <Tooltip content={blocked ?? HELP.step.run}>
          <button
            type="button"
            className="veda-focus"
            onClick={() => void run()}
            disabled={busy || Boolean(blocked)}
            // Kept alongside the tooltip. A disabled button receives no
            // pointer events in some browsers, so the hover may never fire
            // on the one control whose refusal most needs reading.
            title={blocked ?? undefined}
            style={{
              font: "inherit", fontSize: "0.82rem",
              cursor: blocked ? "not-allowed" : "pointer",
              padding: "0.4rem 0.9rem", display: "inline-flex",
              alignItems: "center", gap: 6, color: "var(--veda-ink)",
              background: blocked ? "var(--veda-idle-bg)" : "var(--veda-grad-primary)",
              border: blocked ? "1px solid var(--veda-idle-line)" : "none",
              boxShadow: blocked ? "none" : "var(--veda-shadow-primary)",
              borderRadius: "var(--veda-radius-button)",
              opacity: blocked ? 0.6 : 1,
            }}
          >
            <Icons.run size={14} /> Run {detail.tool}
          </button>
          </Tooltip>
        )}

        <Tooltip content={HELP.step.status}>
          <span tabIndex={0} style={{
            fontSize: "0.76rem", color: "var(--veda-muted)", cursor: "help",
          }}>
            {status}
            {state?.elapsed !== null && state?.elapsed !== undefined &&
              ` · ${elapsedText(state.elapsed)}`}
          </span>
        </Tooltip>

        {state?.source === "healed" && (
          <Tooltip content={HELP.step.healed}>
            <span tabIndex={0} style={{
              fontSize: "0.72rem", color: "var(--veda-attn-fg)",
              cursor: "help",
            }}>
              the server that started this run is gone — marked stopped
            </span>
          </Tooltip>
        )}
      </div>

      {running && (
        <Tooltip content={HELP.step.progress}>
        <div tabIndex={0} style={{ display: "grid", gap: 4, cursor: "help" }}>
          <div style={{
            height: 6, borderRadius: 999, overflow: "hidden",
            background: "var(--veda-bar-track)",
          }}>
            <div style={{
              height: "100%", width: pct === null ? "100%" : `${pct}%`,
              background: "var(--veda-grad-fill)",
              transition: "width var(--veda-motion-row)",
              opacity: pct === null ? 0.5 : 1,
            }} />
          </div>
          <span className="veda-mono" style={{
            fontSize: "0.72rem", color: "var(--veda-muted)",
          }}>
            {state?.progress.completed ?? 0} of {state?.progress.total ?? "?"}
            {state?.progress.parts && state.progress.parts > 1 &&
              ` · ${state.progress.parts} passes per batch`}
            {detailBits && ` · ${detailBits}`}
          </span>
        </div>
        </Tooltip>
      )}

      {/* --- what is on disk --- */}
      {detail.files.length > 0 && (
        <Tooltip content={HELP.step.files}>
        <ul tabIndex={0} style={{
          margin: 0, padding: 0, listStyle: "none", display: "grid", gap: 2,
          cursor: "help",
        }}>
          {detail.files.map((file) => (
            <li key={file.path} style={{
              display: "flex", alignItems: "baseline", gap: 8,
              fontSize: "0.74rem",
              color: file.exists ? "var(--veda-muted)" : "var(--veda-status-pending)",
            }}>
              <span>{file.label}</span>
              <code className="veda-mono" style={{ fontSize: "0.72rem" }}>
                {file.name}
              </code>
              <span style={{ marginLeft: "auto" }}>
                {file.exists
                  ? (file.size_bytes === null ? "" : bytes(file.size_bytes))
                  : "not yet"}
              </span>
            </li>
          ))}
        </ul>
        </Tooltip>
      )}
    </div>
  );
}
