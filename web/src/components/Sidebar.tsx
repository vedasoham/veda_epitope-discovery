import { iconForStep, Icons } from "./Icon";
import { HELP } from "../lib/help";
import { Tooltip } from "./Tooltip";
import type { StepState } from "../lib/types";

/**
 * The step list.
 *
 * Four states, each with a colour and a marker, and the marker matters as
 * much as the colour: "done" and "active" must be distinguishable without
 * colour vision. A tick for done, a dot for active, nothing for pending.
 *
 * Grouping the fourteen steps into phases is still an open decision
 * (Part II §28.1), so this is the flat list the Streamlit app had. Changing
 * it later is a change to this component and nothing else, which is the
 * reason the status language lives in data rather than in markup.
 */

const STATUS_COLOUR: Record<string, string> = {
  done: "var(--veda-status-done)",
  running: "var(--veda-status-running)",
  active: "var(--veda-status-active)",
  pending: "var(--veda-status-pending)",
  view: "var(--veda-status-view)",
};

const STATUS_WORD: Record<string, string> = {
  done: "finished",
  running: "running now",
  active: "next to run",
  pending: "not started",
  view: "a view of results, not a step that runs",
};

interface Props {
  steps: StepState[];
  current?: string;
  onSelect?: (label: string) => void;
  projectName?: string;
  footer?: React.ReactNode;
}

export function Sidebar({ steps, current, onSelect, projectName, footer }: Props) {
  return (
    <nav
      aria-label="Pipeline steps"
      style={{
        width: "var(--veda-sidebar-w)",
        flexShrink: 0,
        background: "var(--veda-grad-sidebar)",
        borderRight: "1px solid var(--veda-line)",
        display: "flex",
        flexDirection: "column",
        gap: "0.75rem",
        padding: "0.9rem 0.6rem",
        overflowY: "auto",
      }}
    >
      <Tooltip content={HELP.shell.brand} side="right">
      <div tabIndex={0} style={{
        display: "flex", alignItems: "center", gap: 10, padding: "0 0.3rem",
        cursor: "help", borderRadius: "var(--veda-radius-row)",
      }}>
        <span
          aria-hidden
          style={{
            width: 30, height: 30, borderRadius: "var(--veda-radius-brand)",
            background: "var(--veda-grad-primary)",
            boxShadow: "var(--veda-shadow-brand)",
            display: "grid", placeItems: "center", color: "#fff",
            flexShrink: 0,
          }}
        >
          <Icons.antigen size={17} />
        </span>
        <span
          style={{
            fontFamily: "Orbitron, 'Segoe UI', sans-serif",
            fontWeight: 800, fontSize: "1.04rem", letterSpacing: "2.2px",
            color: "var(--veda-ink)",
          }}
        >
          VEDA
        </span>
      </div>
      </Tooltip>

      {projectName && (
        <div style={{ padding: "0 0.3rem", minWidth: 0 }}>
          <div className="veda-eyebrow">Project</div>
          <Tooltip content={`${projectName} — ${HELP.shell.project}`}
                   side="right">
          <div
            tabIndex={0}
            style={{
              cursor: "help",
              fontWeight: 650, color: "var(--veda-ink)", fontSize: "0.82rem",
              overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap",
            }}
          >
            {projectName}
          </div>
          </Tooltip>
        </div>
      )}

      <Tooltip content={HELP.shell.steps} side="right">
        <div className="veda-eyebrow" tabIndex={0} style={{
          padding: "0 0.3rem", cursor: "help",
        }}>Steps</div>
      </Tooltip>

      <ul style={{ listStyle: "none", margin: 0, padding: 0, display: "grid", gap: 1 }}>
        {steps.map((step) => {
          const Icon = Icons[iconForStep(step.label)];
          const selected = step.label === current;
          const colour = STATUS_COLOUR[step.status] ?? STATUS_COLOUR.pending;
          return (
            <li key={step.label}>
              <Tooltip
                side="right"
                content={`${step.label} — ${STATUS_WORD[step.status] ?? step.status}`}
              >
                <button
                  type="button"
                  onClick={() => onSelect?.(step.label)}
                  aria-current={selected ? "step" : undefined}
                  className="veda-focus"
                  style={{
                    width: "100%",
                    minHeight: 34,
                    display: "flex",
                    alignItems: "center",
                    gap: 8,
                    padding: "6px 26px 6px 10px",
                    border: "1px solid transparent",
                    borderRadius: "var(--veda-radius-row)",
                    background: selected ? "var(--veda-grad-row-selected)" : "transparent",
                    boxShadow: selected ? "inset 2px 0 0 var(--veda-cyan)" : "none",
                    color: "var(--veda-text)",
                    font: "inherit",
                    fontSize: "0.775rem",
                    fontWeight: selected ? 650 : 400,
                    textAlign: "left",
                    cursor: "pointer",
                    transition:
                      "background var(--veda-motion-row), border-color var(--veda-motion-row), transform var(--veda-motion-row)",
                  }}
                >
                  <span style={{ color: colour, display: "flex", flexShrink: 0 }}>
                    <Icon size={17} />
                  </span>
                  <span
                    style={{
                      flex: 1, minWidth: 0, overflow: "hidden",
                      textOverflow: "ellipsis", whiteSpace: "nowrap",
                    }}
                  >
                    {step.label}
                  </span>
                  {/* A shape as well as a colour, so the state survives
                      being printed in greyscale or read without colour
                      vision. */}
                  <span aria-hidden style={{ color: colour, display: "flex", flexShrink: 0 }}>
                    {step.status === "done" && <Icons.check size={14} />}
                    {/* A ring, not the solid dot of "next to run": the two
                        states are a shape apart as well as a colour and a
                        pulse apart. */}
                    {step.status === "running" && (
                      <span className="veda-running-dot" style={{
                        width: 9, height: 9, borderRadius: 999,
                        border: `2px solid ${colour}`, display: "block",
                      }} />
                    )}
                    {step.status === "active" && (
                      <span style={{
                        width: 7, height: 7, borderRadius: 999,
                        background: colour, display: "block",
                      }} />
                    )}
                  </span>
                  <span style={{
                    position: "absolute", width: 1, height: 1, overflow: "hidden",
                    clip: "rect(0 0 0 0)", whiteSpace: "nowrap",
                  }}>
                    {STATUS_WORD[step.status]}
                  </span>
                </button>
              </Tooltip>
            </li>
          );
        })}
      </ul>

      {footer && <div style={{ marginTop: "auto", padding: "0 0.3rem" }}>{footer}</div>}
    </nav>
  );
}
