/**
 * One parameter control, rendered from the server's description of it.
 *
 * The server sends `{kind, label, default, minimum, maximum, step, options,
 * help}` and this switches on `kind`. That is what makes a second client
 * possible at all: in the Streamlit app each step's controls were written out
 * by hand in its own page, so a parameter existed in two places and drifted.
 *
 * A note on the numeric kinds. `slider` and `int` carry the same value and
 * differ only in affordance, and which one a parameter gets is a real
 * decision: a slider invites exploration, a number box invites a specific
 * value. GibbsCluster's cluster count is a slider because trying 4 and 6 is
 * the work; NetMHC's batch size is not a parameter at all, because it is a
 * command-line length limit rather than a tuning knob.
 *
 * A note on `select`. The server sends `[{value, label}]`, and the value an
 * HTML select hands back is always a string -- while most of these values
 * are integers: every Raghava tool's model, job and host. The server's
 * `coerce` checks the value against the list it offered, so "1" where it
 * offered 1 is a refused run rather than a quietly coerced one. The option
 * is therefore looked up by its stringified value and its own value passed
 * on. Both halves of this were wrong until Phase 4: the options were
 * destructured as `[value, label]` pairs, which rendered every dropdown in
 * the app as blank entries, and no test caught it because every fixture
 * passed `options: []`.
 */

import { useId } from "react";

import type { ParamSpec } from "../lib/types";
import { HelpDot } from "./Tooltip";

/**
 * What this parameter will and will not accept, built from the server's own
 * description of it rather than written out again in lib/help.ts.
 *
 * The range IS the rule, and it already exists as data: steps.py gives every
 * numeric parameter a minimum and a maximum and every select its list of
 * options, and `Param.coerce` enforces both. A sentence typed next to the
 * control would be a second copy that nothing keeps in step -- and these
 * numbers are the ones somebody actually needs. A threshold with a stated
 * range is a control; one without is a guess.
 *
 * The two halves of `coerce` behave differently and the text says so,
 * because the difference matters: a number outside its range is clamped (it
 * came from a slider, where the value was unreachable, so a client sending
 * 11 clusters has a bug that should not become a failed run three minutes
 * later), while a select value outside its list is refused outright.
 */
function ruleFor(spec: ParamSpec): string | null {
  if (spec.kind === "select") {
    const names = spec.options.map((o) => o.label).join(", ");
    return names
      ? `One of: ${names}. Anything else is refused by the server.`
      : null;
  }
  if (spec.kind === "slider" || spec.kind === "int") {
    const { minimum: min, maximum: max, step } = spec;
    let range: string | null = null;
    if (min !== null && max !== null) range = `Accepts ${min} to ${max}`;
    else if (min !== null) range = `At least ${min}`;
    else if (max !== null) range = `At most ${max}`;
    if (range === null) return null;
    const grain = step !== null && step !== 1 ? `, in steps of ${step}` : "";
    return `${range}${grain}. A value outside that is pulled back to the `
      + "nearest end rather than refused.";
  }
  if (spec.kind === "text" && spec.secret) {
    return "Sent with the run and never written down. The server does not "
      + "send it back, so this box is empty every time the step is opened.";
  }
  return null;
}

const labelStyle: React.CSSProperties = {
  display: "flex", alignItems: "center", gap: 6,
  fontSize: "0.78rem", color: "var(--veda-muted)",
};

const inputStyle: React.CSSProperties = {
  font: "inherit", fontSize: "0.82rem", padding: "0.34rem 0.5rem",
  background: "var(--veda-surface)", color: "var(--veda-text)",
  border: "1px solid var(--veda-line)",
  borderRadius: "var(--veda-radius-row)", width: "100%",
};

export function ParamField({
  spec, value, onChange, disabled,
}: {
  spec: ParamSpec;
  value: unknown;
  onChange: (next: unknown) => void;
  disabled?: boolean;
}) {
  const id = useId();
  const rule = ruleFor(spec);
  const sentence = [spec.help, rule].filter(Boolean).join(" ");
  const help = sentence ? <HelpDot content={sentence} /> : null;

  /**
   * The label, the dot, and the control, with an explicit htmlFor.
   *
   * Not a <label> wrapping all three: the dot carries its sentence as an
   * aria-label, and everything inside a <label> becomes part of the
   * control's accessible name -- so wrapping would make every parameter's
   * name be the label followed by its entire paragraph of help.
   */
  const field = (control: React.ReactNode, trailing?: React.ReactNode) => (
    <div style={{ display: "grid", gap: 4 }}>
      <span style={labelStyle}>
        <label htmlFor={id}>{spec.label}</label>
        {help}
        {trailing}
      </span>
      {control}
    </div>
  );

  if (spec.kind === "bool") {
    return (
      // The one kind that keeps its help as text under the label rather
      // than behind a dot: a checkbox's label is one line and there is room,
      // and a tick box with no stated consequence is the control people
      // most often leave alone out of caution.
      <label style={{
        display: "flex", alignItems: "flex-start", gap: 8,
        fontSize: "0.82rem", maxWidth: "var(--veda-measure)",
      }}>
        <input
          type="checkbox"
          checked={Boolean(value)}
          disabled={disabled}
          onChange={(e) => onChange(e.target.checked)}
          style={{ marginTop: 2 }}
        />
        <span>
          {spec.label}
          {spec.help && (
            <span style={{
              display: "block", color: "var(--veda-muted)",
              fontSize: "0.74rem", marginTop: 2,
            }}>{spec.help}</span>
          )}
        </span>
      </label>
    );
  }

  if (spec.kind === "select") {
    return field(
        <select
          id={id}
          value={String(value ?? "")}
          disabled={disabled}
          onChange={(e) => onChange(
            spec.options.find((o) => String(o.value) === e.target.value)
              ?.value ?? e.target.value)}
          style={inputStyle}
        >
          {spec.options.map((option) => (
            <option key={String(option.value)} value={String(option.value)}>
              {option.label}
            </option>
          ))}
        </select>,
    );
  }

  if (spec.kind === "slider") {
    const min = spec.minimum ?? 0;
    const max = spec.maximum ?? 100;
    return field(
      <>
        <input
          id={id}
          type="range"
          min={min} max={max} step={spec.step ?? 1}
          value={Number(value ?? min)}
          disabled={disabled}
          onChange={(e) => onChange(Number(e.target.value))}
          style={{ width: "100%" }}
          aria-label={spec.label}
        />
        <span style={{
          display: "flex", justifyContent: "space-between",
          fontSize: "0.68rem", color: "var(--veda-muted)",
        }}>
          <span>{min}</span><span>{max}</span>
        </span>
      </>,
      <strong className="veda-mono" style={{
        marginLeft: "auto", color: "var(--veda-text)", fontSize: "0.82rem",
      }}>{String(value ?? "")}</strong>,
    );
  }

  if (spec.kind === "int") {
    return field(
        <input
          id={id}
          type="number"
          min={spec.minimum ?? undefined}
          max={spec.maximum ?? undefined}
          step={spec.step ?? 1}
          value={Number(value ?? spec.minimum ?? 0)}
          disabled={disabled}
          onChange={(e) => onChange(Number(e.target.value))}
          style={inputStyle}
        />,
    );
  }

  // "text", and anything a later server version adds. A control that falls
  // through to a text box is usable; one that renders nothing silently drops
  // a parameter the server is expecting.
  //
  // The note sits *outside* the label on purpose. Inside it, a screen reader
  // reads the whole paragraph as the field's name -- which is also how a
  // test looking the field up by its label found nothing.
  return (
    <div style={{ display: "grid", gap: 4 }}>
      {field(
        <input
          id={id}
          type={spec.secret ? "password" : "text"}
          value={String(value ?? "")}
          disabled={disabled}
          autoComplete={spec.secret ? "new-password" : "off"}
          onChange={(e) => onChange(e.target.value)}
          style={inputStyle}
        />,
      )}
      {spec.secret && (
        <span style={{ fontSize: "0.7rem", color: "var(--veda-muted)" }}>
          Sent with the run and never stored. The server does not send it
          back, so this box is empty every time you open the step.
        </span>
      )}
    </div>
  );
}
