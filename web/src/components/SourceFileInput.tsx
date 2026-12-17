/**
 * Step 1's two ways in: a file already in the project folder, or one the
 * user picks from their own machine.
 *
 * WHY A BROWSE BUTTON AND NOT JUST THE DROPDOWN
 * ---------------------------------------------
 * The dropdown lists what is in the project folder, and a new project's
 * folder is empty. That left the panel saying "Nothing to work from yet"
 * with no control on it that could change the fact -- the only way to
 * start a project was to copy a file into the folder from outside the
 * app, which is not something the panel ever said. The server has taken
 * uploads since the beginning (`POST /steps/upload/file`, which streams
 * to disk in 1 MiB pieces so a 400 MB export never lands in memory);
 * nothing in the client called it.
 *
 * The file goes into the project folder rather than being read where it
 * sits. That is the whole point: every later step resolves its input
 * relative to the project, a project is meant to be openable on another
 * machine, and a run pointed at a path under someone's home directory
 * would be reproducible nowhere.
 *
 * WHY THE COLUMN GUIDE IS HERE AND NOT IN THE HELP TEXT
 * -----------------------------------------------------
 * A FragPipe export is refused for a missing column at Run, minutes after
 * the file was chosen, and the message names the column but not what to
 * do about it. The answer is nearly always "rename the one you have":
 * the data is right, the header is spelled differently. That is worth
 * saying next to the picker, before the choice, rather than in a tooltip
 * somebody would have to suspect was there.
 *
 * The rules come from the server (`column_rules` on /steps/upload/options)
 * and the server derives them from the constants its validator reads. A
 * list written out here would be a second copy of the schema, and the two
 * would part company the first time either changed.
 */

import { useRef, useState } from "react";

import { ApiError, api } from "../lib/api";
import { bytes } from "../lib/format";
import { HELP } from "../lib/help";
import type { ColumnRule, Step1Options, UploadResponse } from "../lib/types";
import { Icons } from "./Icon";
import { Tooltip } from "./Tooltip";

function Rule({ rule }: { rule: ColumnRule }) {
  return (
    <li style={{ marginBottom: "0.4rem" }}>
      <code className="veda-mono" style={{
        background: "var(--veda-tint)", color: "var(--veda-ink)",
        borderRadius: "var(--veda-radius-chip)", padding: "0.08rem 0.3rem",
      }}>
        {rule.name}
      </code>
      {rule.match === "contains" && (
        <span style={{ marginLeft: 5, fontStyle: "italic" }}>
          or any name containing it
        </span>
      )}
      {rule.note && (
        <div style={{ marginTop: 2, color: "var(--veda-muted)" }}>
          {rule.note}
        </div>
      )}
    </li>
  );
}

/** The schema panel. Shown only for the mode it describes. */
export function ColumnGuide({ options }: { options: Step1Options | null }) {
  const rules = options?.column_rules;
  if (!rules || rules.required.length === 0) return null;
  return (
    <aside
      aria-label="Required columns"
      style={{
        fontSize: "0.74rem", lineHeight: 1.45, color: "var(--veda-text)",
        background: "var(--veda-tint)",
        border: "1px solid var(--veda-line)",
        borderRadius: "var(--veda-radius-row)",
        padding: "0.6rem 0.75rem",
        maxWidth: "var(--veda-measure)",
      }}
    >
      <h4 style={{
        margin: "0 0 0.35rem", fontSize: "0.78rem", fontWeight: 700,
        color: "var(--veda-ink)",
      }}>
        What the export must contain
      </h4>
      <p style={{ margin: "0 0 0.45rem", color: "var(--veda-muted)" }}>
        Required:
      </p>
      <ul style={{ margin: 0, paddingLeft: "1.1rem" }}>
        {rules.required.map((rule) => <Rule key={rule.name} rule={rule} />)}
      </ul>
      {rules.optional.length > 0 && (
        <>
          <p style={{ margin: "0.5rem 0 0.3rem", color: "var(--veda-muted)" }}>
            Read when present, ignored when not:
          </p>
          <p style={{ margin: 0 }}>
            {rules.optional.map((rule, i) => (
              <span key={rule.name}>
                {i > 0 && ", "}
                <code className="veda-mono">{rule.name}</code>
              </span>
            ))}
          </p>
        </>
      )}
      {rules.notes.map((note) => (
        <p key={note} style={{
          margin: "0.5rem 0 0", color: "var(--veda-muted)",
        }}>
          {note}
        </p>
      ))}
    </aside>
  );
}

/**
 * The Browse button and what it did.
 *
 * `accept` comes from the server's own list of suffixes rather than a
 * literal here, for the same reason the column rules do.
 */
export function BrowseButton({
  projectId, options, disabled, onUploaded,
}: {
  projectId: string;
  options: Step1Options | null;
  disabled: boolean;
  onUploaded: (name: string) => void;
}) {
  const picker = useRef<HTMLInputElement>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<UploadResponse | null>(null);

  const take = async (file: File) => {
    setBusy(true);
    setError(null);
    try {
      const form = new FormData();
      form.append("upload", file);
      const written = await api.upload<UploadResponse>(
        `/projects/${projectId}/steps/upload/file`, form);
      setDone(written);
      onUploaded(written.name);
    } catch (exc) {
      setError(exc instanceof ApiError ? exc.message : String(exc));
    } finally {
      setBusy(false);
      // So picking the same file twice in a row still fires a change.
      if (picker.current) picker.current.value = "";
    }
  };

  return (
    <div style={{ display: "grid", gap: 5 }}>
      <div style={{ display: "flex", alignItems: "center", gap: 8,
                    flexWrap: "wrap" }}>
        <input
          ref={picker}
          type="file"
          accept={(options?.suffixes ?? []).join(",")}
          disabled={disabled || busy}
          onChange={(e) => {
            const file = e.target.files?.[0];
            if (file) void take(file);
          }}
          style={{
            // Off-screen rather than display:none -- a hidden input is not
            // focusable, and this one is the control the label operates.
            position: "absolute", width: 1, height: 1,
            opacity: 0, pointerEvents: "none",
          }}
          id={`browse-${projectId}`}
        />
        <Tooltip content={HELP.step.browse}>
          <label
            htmlFor={`browse-${projectId}`}
            className="veda-focus"
            style={{
              display: "inline-flex", alignItems: "center", gap: 6,
              font: "inherit", fontSize: "0.8rem", fontWeight: 600,
              padding: "0.34rem 0.7rem",
              background: "var(--veda-surface)", color: "var(--veda-ink)",
              border: "1px solid var(--veda-teal)",
              borderRadius: "var(--veda-radius-row)",
              cursor: disabled || busy ? "not-allowed" : "pointer",
              opacity: disabled || busy ? 0.6 : 1,
            }}
          >
            <Icons.upload size={14} />
            {busy ? "Copying…" : "Browse…"}
          </label>
        </Tooltip>
        <span style={{ fontSize: "0.74rem", color: "var(--veda-muted)" }}>
          {done
            ? `${done.name} · ${bytes(done.size_bytes)} · copied into the `
              + "project folder"
            : "Takes a copy into the project folder, so the project still "
              + "opens on another machine."}
        </span>
      </div>
      {error && (
        <p role="alert" style={{
          margin: 0, fontSize: "0.76rem", color: "var(--veda-bad-fg)",
          background: "var(--veda-bad-bg)",
          border: "1px solid var(--veda-bad-line)",
          borderRadius: "var(--veda-radius-row)",
          padding: "0.4rem 0.55rem", maxWidth: "var(--veda-measure)",
        }}>
          {error}
        </p>
      )}
    </div>
  );
}
