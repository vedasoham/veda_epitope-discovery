import { ago, shortPath } from "../lib/format";
import type { ProjectSummary } from "../lib/types";
import { Icons } from "./Icon";
import { HELP } from "../lib/help";
import { Tooltip } from "./Tooltip";

/**
 * One project.
 *
 * CHIP PRECEDENCE, which Part II §22 says to keep exactly:
 *
 *     missing → finished → archived → not started → "N of M"
 *
 * It is a precedence rather than a set because only one chip is shown and
 * the order encodes what the user most needs to know. A missing project
 * that is also finished is still, first and above all, missing: its chip
 * has to be the one that says the data is not there, because that is the
 * one with an action attached.
 */

function chipFor(project: ProjectSummary) {
  if (project.missing) {
    return {
      text: "folder missing",
      fg: "var(--veda-bad-fg)", bg: "var(--veda-bad-bg)", line: "var(--veda-bad-line)",
      hint: "Not where VEDA last saw it. Locate it to carry on.",
    };
  }
  if (project.finished) {
    return {
      text: "finished",
      fg: "var(--veda-ok-fg)", bg: "var(--veda-ok-bg)", line: "var(--veda-ok-line)",
      hint: "Marked finished. Skipping tools is normal.",
    };
  }
  if (project.archived) {
    return {
      text: "archived",
      fg: "var(--veda-idle-fg)", bg: "var(--veda-idle-bg)", line: "var(--veda-idle-line)",
      hint: "Hidden from the default list. Nothing has been deleted.",
    };
  }
  if (project.steps_done === 0) {
    return {
      text: "not started",
      fg: "var(--veda-idle-fg)", bg: "var(--veda-idle-bg)", line: "var(--veda-idle-line)",
      hint: "No pipeline output in the folder yet.",
    };
  }
  return {
    text: `${project.steps_done} of ${project.steps_total}`,
    fg: "var(--veda-busy-fg)", bg: "var(--veda-busy-bg)", line: "var(--veda-busy-line)",
    hint: project.next_step ? `Next: ${project.next_step}` : undefined,
  };
}

interface Props {
  project: ProjectSummary;
  onOpen: (project: ProjectSummary) => void;
  onLocate: (project: ProjectSummary) => void;
}

export function ProjectCard({ project, onOpen, onLocate }: Props) {
  const chip = chipFor(project);
  const progress = project.steps_total
    ? (project.steps_done / project.steps_total) * 100
    : 0;

  return (
    <article
      className="veda-card"
      style={{
        minHeight: "var(--veda-card-min-h)",
        padding: "0.9rem",
        display: "flex",
        flexDirection: "column",
        gap: "0.55rem",
      }}
    >
      <div style={{ display: "flex", alignItems: "flex-start", gap: 10 }}>
        <Tooltip content={`${project.steps_done} of ${project.steps_total} `
                          + `steps have output here.`}>
          <span tabIndex={0} className="veda-focus"
                style={{ cursor: "help", display: "inline-flex",
                         borderRadius: "var(--veda-radius-step-icon)" }}>
            <ProgressRing value={progress} missing={project.missing} />
          </span>
        </Tooltip>
        <div style={{ flex: 1, minWidth: 0 }}>
          <Tooltip content={project.name}>
          <h3
            tabIndex={0}
            style={{
              cursor: "help",
              margin: 0, fontSize: "0.98rem", fontWeight: 700,
              color: "var(--veda-ink)", overflow: "hidden",
              textOverflow: "ellipsis", whiteSpace: "nowrap",
            }}
          >
            {project.name}
          </h3>
          </Tooltip>
          <Tooltip content={project.directory}>
            <code
              className="veda-mono"
              style={{
                display: "inline-block", maxWidth: "100%", marginTop: 3,
                background: "var(--veda-tint)",
                borderRadius: "var(--veda-radius-chip)",
                padding: "0.1rem 0.35rem", color: "var(--veda-ink)",
                overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap",
              }}
            >
              {shortPath(project.directory)}
            </code>
          </Tooltip>
        </div>
      </div>

      <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
        <Tooltip content={chip.hint}>
          <span
            className="veda-pill veda-nums"
            tabIndex={chip.hint ? 0 : undefined}
            style={{ background: chip.bg, color: chip.fg, borderColor: chip.line }}
          >
            {chip.text}
          </span>
        </Tooltip>
        <Tooltip content={HELP.project.opened
                          + (project.last_opened
                             ? ` ${new Date(project.last_opened).toLocaleString()}`
                             : " It has not been opened yet.")}>
          <span className="veda-eyebrow" tabIndex={0}
                style={{ letterSpacing: "0.6px", cursor: "help" }}>
            opened {ago(project.last_opened)}
          </span>
        </Tooltip>
      </div>

      {/* Where this project was left off.
        *
        * It was in the Open button's tooltip and nowhere else, so the one
        * fact that tells five near-identical cards apart -- which step
        * comes next -- was reachable only by hovering each in turn. The
        * card had the room: everything above sits at the top and the
        * button is pinned to the bottom, with a card's height of nothing
        * in between. */}
      {!project.missing && project.next_step && (
        <p style={{
          margin: 0, fontSize: "0.78rem", color: "var(--veda-muted)",
          display: "flex", alignItems: "baseline", gap: 6,
        }}>
          <span className="veda-eyebrow" style={{ letterSpacing: "0.6px" }}>
            next
          </span>
          <span style={{ color: "var(--veda-ink)" }}>
            {project.next_step}
          </span>
        </p>
      )}

      {project.note && (
        <Tooltip content={project.note}>
          <p tabIndex={0} style={{
            margin: 0, fontSize: "0.76rem", color: "var(--veda-muted)",
            maxWidth: "var(--veda-measure)", cursor: "help",
            display: "-webkit-box", WebkitLineClamp: 2,
            WebkitBoxOrient: "vertical", overflow: "hidden",
          }}>
            {project.note}
          </p>
        </Tooltip>
      )}

      <div style={{ marginTop: "auto", display: "flex", gap: 8 }}>
        {project.missing ? (
          <Tooltip content={HELP.project.locate}>
            <button
              type="button"
              className="veda-focus"
              onClick={() => onLocate(project)}
              style={locateButton}
            >
              <Icons.search size={14} /> Locate
            </button>
          </Tooltip>
        ) : (
          <Tooltip content={project.next_step
                            ? `${HELP.project.open} Next: ${project.next_step}.`
                            : HELP.project.open}>
            <button
              type="button"
              className="veda-focus"
              onClick={() => onOpen(project)}
              style={openButton}
            >
              Open
            </button>
          </Tooltip>
        )}
      </div>
    </article>
  );
}

/** Progress as a ring, which Part II §25 adds to the card. */
function ProgressRing({ value, missing }: { value: number; missing: boolean }) {
  const r = 15;
  const c = 2 * Math.PI * r;
  const colour = missing ? "var(--veda-status-pending)" : "var(--veda-mid)";
  return (
    <span
      aria-hidden
      style={{
        width: 38, height: 38, flexShrink: 0, borderRadius: "var(--veda-radius-step-icon)",
        background: "var(--veda-grad-icon-well)", display: "grid", placeItems: "center",
        border: "1px solid var(--veda-line)",
      }}
    >
      <svg width={34} height={34} viewBox="0 0 36 36">
        <circle cx="18" cy="18" r={r} fill="none"
                stroke="var(--veda-gauge-track)" strokeWidth="3.2" />
        <circle
          cx="18" cy="18" r={r} fill="none"
          stroke={colour} strokeWidth="3.2" strokeLinecap="round"
          strokeDasharray={`${(value / 100) * c} ${c}`}
          transform="rotate(-90 18 18)"
          style={{ transition: "stroke-dasharray var(--veda-motion-gauge)" }}
        />
      </svg>
    </span>
  );
}

const openButton: React.CSSProperties = {
  background: "var(--veda-grad-primary)", color: "#fff", border: "none",
  borderRadius: "var(--veda-radius-button)", padding: "0.35rem 0.9rem",
  font: "inherit", fontWeight: 650, fontSize: "0.78rem",
  boxShadow: "var(--veda-shadow-primary)", cursor: "pointer",
};

const locateButton: React.CSSProperties = {
  display: "inline-flex", alignItems: "center", gap: 5,
  background: "var(--veda-surface)", color: "var(--veda-attn-fg)",
  border: "1px solid var(--veda-attn-line)",
  borderRadius: "var(--veda-radius-button)", padding: "0.35rem 0.9rem",
  font: "inherit", fontWeight: 650, fontSize: "0.78rem", cursor: "pointer",
};
