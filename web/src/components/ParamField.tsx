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

import type { ParamSpec } from "../lib/types";
import { Tooltip } from "./Tooltip";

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
  const help = spec.help
    ? <Tooltip content={spec.help}><span style={{
        cursor: "help", color: "var(--veda-muted)", fontSize: "0.72rem",
        border: "1px solid var(--veda-line)", borderRadius: "999px",
        width: 14, height: 14, display: "inline-flex",
        alignItems: "center", justifyContent: "center",
      }} aria-label={spec.help}>?</span></Tooltip>
    : null;

  if (spec.kind === "bool") {
    return (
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
    return (
      <label style={{ display: "grid", gap: 4 }}>
        <span style={labelStyle}>{spec.label} {help}</span>
        <select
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
        </select>
      </label>
    );
  }

  if (spec.kind === "slider") {
    const min = spec.minimum ?? 0;
    const max = spec.maximum ?? 100;
    return (
      <label style={{ display: "grid", gap: 4 }}>
        <span style={labelStyle}>
          {spec.label} {help}
          <strong className="veda-mono" style={{
            marginLeft: "auto", color: "var(--veda-text)", fontSize: "0.82rem",
          }}>{String(value ?? "")}</strong>
        </span>
        <input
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
      </label>
    );
  }

  if (spec.kind === "int") {
    return (
      <label style={{ display: "grid", gap: 4 }}>
        <span style={labelStyle}>{spec.label} {help}</span>
        <input
          type="number"
          min={spec.minimum ?? undefined}
          max={spec.maximum ?? undefined}
          step={spec.step ?? 1}
          value={Number(value ?? spec.minimum ?? 0)}
          disabled={disabled}
          onChange={(e) => onChange(Number(e.target.value))}
          style={inputStyle}
        />
      </label>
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
      <label style={{ display: "grid", gap: 4 }}>
        <span style={labelStyle}>{spec.label} {help}</span>
        <input
          type={spec.secret ? "password" : "text"}
          value={String(value ?? "")}
          disabled={disabled}
          autoComplete={spec.secret ? "new-password" : "off"}
          onChange={(e) => onChange(e.target.value)}
          style={inputStyle}
        />
      </label>
      {spec.secret && (
        <span style={{ fontSize: "0.7rem", color: "var(--veda-muted)" }}>
          Sent with the run and never stored. The server does not send it
          back, so this box is empty every time you open the step.
        </span>
      )}
    </div>
  );
}
