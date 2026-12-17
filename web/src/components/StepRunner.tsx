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
import { useStep1Options } from "../lib/step1";
import type { JobState, ParamSpec, StepDetail } from "../lib/types";
import { AlleleField } from "./AlleleField";
import { Icons } from "./Icon";
import { LengthBadge } from "./LengthBadge";
import { ParamField } from "./ParamField";
import { BrowseButton, ColumnGuide } from "./SourceFileInput";
import { HelpDot, Tooltip } from "./Tooltip";

const RUNNING = new Set(["running", "finalizing"]);

function elapsedText(seconds: number | null) {
  if (seconds === null) return null;
  if (seconds < 60) return `${seconds.toFixed(1)}s`;
  const m = Math.floor(seconds / 60);
  return `${m}m ${Math.round(seconds - m * 60)}s`;
}

/**
 * What a run that is over says about itself.
 *
 * One shape for both outcomes, because they are the same announcement with
 * a different answer: the run ended, here is how, here is where to go. The
 * tone picks the semantic triple -- `ok` and `bad` are the names in
 * theme.css -- so neither banner carries its own colours and they cannot
 * drift apart.
 *
 * The live region differs on purpose. A finished run is `status`, which a
 * screen reader reads at the next pause; a failed one is `alert`, which
 * interrupts. These tools run for hours, nobody is watching the panel, and
 * a failure is the one thing worth breaking into whatever is being read.
 */
function RunBanner({ tone, children }: {
  tone: "ok" | "bad";
  children: React.ReactNode;
}) {
  return (
    <p
      role={tone === "ok" ? "status" : "alert"}
      style={{
        margin: 0, display: "flex", alignItems: "center", gap: 7,
        flexWrap: "wrap", fontSize: "0.84rem", fontWeight: 700,
        background: `var(--veda-${tone}-bg)`,
        border: `1px solid var(--veda-${tone}-line)`,
        color: `var(--veda-${tone}-fg)`,
        borderRadius: "var(--veda-radius-row)",
        padding: "0.5rem 0.65rem", maxWidth: "var(--veda-measure)",
      }}
    >
      {tone === "ok"
        ? <Icons.check size={16} />
        : <Icons.error size={16} style={{ flexShrink: 0 }} />}
      <span>{children}</span>
    </p>
  );
}

/**
 * The next step's name, inside the finished banner.
 *
 * A button when the shell gave us a way to navigate, plain text when it did
 * not. Rendering a button either way would mean a control that looks
 * clickable and does nothing, which is worse than text.
 */
function NextStep({ label, onGo }: {
  label: string;
  onGo?: (label: string) => void;
}) {
  if (!onGo) return <>{label}</>;
  return (
    <Tooltip content={HELP.step.nextStep}>
      <button
        type="button"
        className="veda-focus"
        onClick={() => onGo(label)}
        style={{
          font: "inherit", fontWeight: 700, color: "inherit",
          background: "none", border: "none", padding: 0,
          cursor: "pointer", textDecoration: "underline",
          textUnderlineOffset: 3,
        }}
      >
        {label}
      </button>
    </Tooltip>
  );
}

/** Empty enough to block a run: nothing, no text, an unticked box, or an
 *  empty list. `0` is a value somebody chose, so it is not empty. */
function isEmpty(value: unknown) {
  if (Array.isArray(value)) return value.length === 0;
  return value === undefined || value === null || value === ""
    || value === false;
}

export function StepRunner({
  detail, state, onChanged, onGoToStep,
}: {
  detail: StepDetail;
  state: JobState | null;
  onChanged: () => void;
  /** Go to another step, named by the label the sidebar uses. Optional
   *  because navigating is the shell's job, not the runner's: without it
   *  the finished banner still says what comes next. */
  onGoToStep?: (label: string) => void;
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
  //
  // What it *is* seeded with, on top of the defaults, is what the last run
  // was given. `last_parameters` is provenance read back out of
  // project_data.json, and it is empty until the step has run, so this
  // changes nothing for a step opened for the first time. For a finished
  // one it is the difference between a page that describes its own output
  // and a page that does not: NetMHCpan sat at "Alleles: 0 chosen" beside
  // a results table built from six of them, with the six recorded on disk
  // and shown nowhere.
  const [params, setParams] = useState<Record<string, unknown>>(
    () => ({ ...(detail.defaults ?? {}), ...(detail.last_parameters ?? {}) }));
  // A step that has already run opens on the file it ran on -- not on a
  // guess, which is the distinction the comment below is about. `last_input`
  // is provenance read back from project_data.json, so preselecting it says
  // "this is what produced what you are looking at" and a second Run repeats
  // the run rather than quietly changing it. It is null until a step has run.
  const [chosen, setChosen] = useState(() => detail.last_input ?? "");
  const [busy, setBusy] = useState(false);
  const inputId = useId();
  const [error, setError] = useState<string | null>(null);

  // Step 1 is the only step whose input comes from outside the project.
  // It is also the only one whose file list can be empty with nothing
  // wrong: a new project's folder has nothing in it yet.
  const isUpload = detail.kind === "upload";
  // Bumped after an upload so the options -- the suffix list, and the
  // candidates the server can see -- are asked for again.
  const [uploads, setUploads] = useState(0);
  const options = useStep1Options(detail.project_id, isUpload, uploads);
  // The column guide describes a FragPipe export, so it is shown when one
  // is what the panel is set to read. `mode` is step 1's own parameter.
  const wantsTable = isUpload && params.mode === "fragpipe";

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

  // The gate the server computed from the project and the files on disk.
  // It no longer covers the parameters: they live in this component until
  // Run is pressed, so `/steps/{key}` is asked without them and a server
  // that judged them anyway reported "Choose at least one allele." however
  // many were chosen -- for ever, on both MHC steps, and the same for
  // DeepTMHMM's consent box.
  const gate = state?.gate_reason ?? detail.state.gate_reason;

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

  // A required parameter still empty. The sentence is the server's --
  // `required_reason` on the parameter, the same string `steps.gate_reason`
  // refuses the run with -- so the disabled button and the refusal cannot
  // drift apart, which they did once before.
  const unmet = shown.find(
    (spec) => spec.required_reason && isEmpty(params[spec.name]));

  // Why Run is disabled: the server's reasons, then the parameter's own.
  const reason = gate ?? unmet?.required_reason ?? null;

  // What disables Run. The unchosen input is here and not in the banner --
  // the panel refuses to run rather than quietly letting the server's
  // fallback decide which peptide set this was. One string, so the button
  // has one disabled state and one tooltip explaining it.
  const blocked = reason
    ?? (needsInput ? "Choose an input file first." : null);

  // What the banner says, which is not the same thing once the step has
  // finished. The panel forgets the selection on purpose (see `chosen`
  // above), so every visit to a completed step reopened with an amber
  // "Choose at least one allele." sitting directly over the green
  // "Complete, proceed to..." -- a warning about a run that had already
  // happened, on the one screen that should read as settled.
  //
  // Only the parameter's own sentence goes quiet. The server's reasons
  // stay: "Docker is not running" is still true of a finished step, and
  // it is what a second run would hit. Run is disabled either way and
  // still carries `blocked` in its tooltip, so starting another run is
  // unchanged -- this hides a warning, never a refusal.
  const bannered = status === "completed" ? gate : reason;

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
      ) : isUpload ? null : (
        // Step 1 says nothing here. Two reasons. The sentence was wrong on
        // it -- "once an earlier step has produced one", printed on the
        // first step of the pipeline, described a wait that was never
        // going to end. And the server's own gate below already says what
        // step 1 is waiting for, with the Browse button that ends it
        // sitting between the two; three ways of saying "no file yet" on
        // one short panel is two too many.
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

      {/* The second route in, and on a new project the only one. See the
          note at the top of SourceFileInput.tsx. */}
      {isUpload && (
        <BrowseButton
          projectId={detail.project_id}
          options={options}
          disabled={running}
          onUploaded={(name) => {
            // Choose what was just copied in. The dropdown is rebuilt from
            // the step detail, so ask for that again as well -- otherwise
            // the select holds a value none of its options has.
            setUploads((n) => n + 1);
            setInput(name);
            onChanged();
          }}
        />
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

      {/* --- the parameters, with step 1's schema panel beside them ---

          The guide sits to the right of the controls rather than under
          them because it is read *while* the file kind is being chosen:
          "FragPipe export" is a choice about a file the user has not
          looked at the header row of yet. Below the fold it would be
          found after the run that failed, not before it. The row wraps on
          a narrow window, so on a laptop it becomes the stack it would
          otherwise have been. */}
      {(shown.length > 0 || wantsTable) && (
        <div style={{
          display: "flex", gap: "1rem", alignItems: "flex-start",
          flexWrap: "wrap",
        }}>
        {shown.length > 0 && (
        <div style={{
          // Wider between the columns than down them, which is not
          // symmetry for its own sake: a slider puts its value hard
          // against its own right edge, so at an even 0.7rem the "0.35" of
          // AlgPred's threshold sat eleven pixels from the word "Model"
          // and the two read as one phrase. The row gap stays where it was.
          display: "grid", rowGap: "0.75rem", columnGap: "1.75rem",
          flex: "1 1 22rem", minWidth: 0,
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
        {wantsTable && <ColumnGuide options={options} />}
        </div>
      )}

      {/* --- the gate, the server's own words ---
          The unchosen input is deliberately not here: the select right
          above it already reads "Select a file...", and a banner repeating
          the control it sits under is noise. A required parameter does get
          one, because "0 chosen" beside a list is easy to read past. */}
      {bannered && !running && (
        <Tooltip content={HELP.step.gate}>
        <p role="status" tabIndex={0} style={{
          margin: 0, fontSize: "0.78rem", cursor: "help",
          background: "var(--veda-attn-bg)",
          border: "1px solid var(--veda-attn-line)",
          color: "var(--veda-attn-fg)",
          borderRadius: "var(--veda-radius-row)",
          padding: "0.45rem 0.6rem", maxWidth: "var(--veda-measure)",
        }}>
          {bannered}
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
              alignItems: "center", gap: 6,
              // Ink on the grey "blocked" fill, white on the teal
              // gradient. It was ink on both: #0f3d3a on a gradient that
              // darkens to #00796b is 2.2:1, so Run -- the one control
              // every one of the twelve tool pages is built around -- had
              // the least readable label on its page, and read as muddy
              // beside the white-on-teal Open and New project buttons.
              color: blocked ? "var(--veda-ink)" : "#fff",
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

      {/* --- how the run ended ---
          Loud on purpose. These tools take minutes to hours, so the run
          ends while somebody is in another window, and the only sign of it
          was the status word going from "running" to "completed" in 0.76rem
          grey -- the same 0.76rem grey it goes to when the run failed.
          Green names the step that reads this one's output, because "what
          now?" is the question a finished run raises; red points at the
          log, because that is the only place a failure explains itself.
          The green label is the sidebar's own -- `next_step` is the
          following step's label, which `test_steps.py` holds to -- so
          clicking it goes there.

          `stopped` gets nothing. Somebody pressed Stop: they know. */}
      {status === "completed" && (
        <RunBanner tone="ok">
          {detail.next_step
            ? <>Complete, proceed to{" "}
                <NextStep label={detail.next_step} onGo={onGoToStep} /></>
            : "Complete."}
          {/* What it actually found. The banner answered "what now?" and
              said nothing about the result, so a finished safety step
              showed a file size and a green tick -- and the count was
              only reachable by opening the CSV. The server has been
              computing this all along for the provenance record; the
              sentence beside it had no reader until now.

              Not bold: the line above is the call to action, and two
              bold lines in one banner compete. */}
          {detail.tally && (
            <span style={{
              display: "block", fontWeight: 400, marginTop: 3,
            }}>{detail.tally.sentence}</span>
          )}
        </RunBanner>
      )}

      {status === "failed" && (
        <RunBanner tone="bad">
          Failed, check the log below.
          {/* The run's own error, which until now nothing rendered at all:
              the server has been filling `error` on every failed job and
              no part of the client read it, so a failed run said "failed"
              and nothing else. Not bold -- it is the tool's sentence, it
              can be long, and shouting it does not help read it. */}
          {state?.error && (
            <span style={{
              display: "block", fontWeight: 400, marginTop: 3,
            }}>{state.error}</span>
          )}
        </RunBanner>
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
