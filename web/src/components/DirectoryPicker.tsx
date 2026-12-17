import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError } from "../lib/api";
import { bytes, percent } from "../lib/format";
import { fillFor, levelFor, LEVEL_BAR } from "../lib/thresholds";
import type {
  BrowseResponse, ContainerCheck, QuickLocation, ValidateResponse,
} from "../lib/types";
import { Icons } from "./Icon";
import { Tooltip } from "./Tooltip";
import { HELP } from "../lib/help";

/**
 * Choosing a folder on the machine running the server.
 *
 * This exists because the operating system's own dialog cannot be used: a
 * browser cannot choose where its file dialog opens, and VEDA is routinely
 * pointed at a mounted share nowhere near the home directory. So the server
 * lists folders and this draws them.
 *
 * THE CONTAINER CHECK
 * -------------------
 * Every chosen folder is checked against what Docker will do with it, and
 * the answer is shown before anything is committed to. Two failures make
 * this necessary and neither of them announces itself:
 *
 *   - Docker parses `-v src:dst` on colons. A GVFS SFTP mount has colons in
 *     its name, so the container never starts (exit 125).
 *   - A FUSE mount without allow_other is unreadable by root, and dockerd
 *     is root. The container starts, sees an empty folder, and the run
 *     produces nothing without erroring.
 *
 * The second is why this is a warning on the picker and not just an error
 * at run time: the symptom arrives minutes later, three layers from the
 * cause, as "No of seq in the filtered file : 0".
 *
 * Keyboard search is live: typing filters the list, Enter opens the first
 * match. Part II §25 asks for it, and on a share with four hundred folders
 * it is the difference between usable and not.
 */

interface Props {
  initialPath?: string;
  onChoose: (path: string) => void;
  onCancel?: () => void;
  confirmLabel?: string;
  /** Show the Docker warning. Off for folders no container will ever see. */
  checkContainer?: boolean;
}

export function DirectoryPicker({
  initialPath,
  onChoose,
  onCancel,
  confirmLabel = "Use this folder",
  checkContainer = true,
}: Props) {
  const [path, setPath] = useState(initialPath ?? "");
  const [listing, setListing] = useState<BrowseResponse | null>(null);
  const [quick, setQuick] = useState<QuickLocation[]>([]);
  const [check, setCheck] = useState<ContainerCheck | null>(null);
  const [validation, setValidation] = useState<ValidateResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [filter, setFilter] = useState("");
  const filterRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    api.get<QuickLocation[]>("/fs/quick-locations")
      .then((locations) => {
        setQuick(locations);
        if (!initialPath && locations.length) setPath(locations[0].path);
      })
      .catch(() => setQuick([]));
  }, [initialPath]);

  const open = useCallback(async (target: string) => {
    setBusy(true);
    setError(null);
    setFilter("");
    try {
      const body = await api.get<BrowseResponse>(
        `/fs/browse?path=${encodeURIComponent(target)}`);
      setListing(body);
      setPath(body.path);
    } catch (exc) {
      // The server's sentence, not ours. It knows why.
      setError(exc instanceof ApiError ? exc.message : String(exc));
      setListing(null);
    } finally {
      setBusy(false);
    }
  }, []);

  useEffect(() => { if (path) void open(path); }, [open]); // eslint-disable-line

  // Validate and container-check whatever is currently selected. Both are
  // advisory until Use is pressed, so a user can look around freely.
  useEffect(() => {
    if (!path) return;
    let cancelled = false;
    api.post<ValidateResponse>("/fs/validate", { path })
      .then((v) => !cancelled && setValidation(v))
      .catch(() => !cancelled && setValidation(null));
    if (checkContainer) {
      api.get<ContainerCheck>(
        `/fs/container-check?path=${encodeURIComponent(path)}`)
        .then((c) => !cancelled && setCheck(c))
        .catch(() => !cancelled && setCheck(null));
    }
    return () => { cancelled = true; };
  }, [path, checkContainer]);

  const entries = (listing?.entries ?? []).filter((entry) =>
    entry.name.toLowerCase().includes(filter.toLowerCase()));

  const disk = listing?.space;
  const diskLevel = disk ? levelFor("disk", disk.percent) : "ok";

  return (
    <div className="veda-card" style={{ padding: "0.9rem", display: "grid", gap: "0.7rem" }}>
      <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
        {quick.map((location) => (
          <Tooltip key={location.path}
                   content={`${location.path} — ${HELP.picker.quick}`}>
          <button
            type="button"
            className="veda-focus"
            onClick={() => void open(location.path)}
            style={{
              display: "inline-flex", alignItems: "center", gap: 5,
              border: "1px solid var(--veda-line)",
              borderRadius: "var(--veda-radius-pill)",
              padding: "0.2rem 0.65rem", background: "var(--veda-surface)",
              color: "var(--veda-text)", font: "inherit", fontSize: "0.72rem",
              cursor: "pointer",
            }}
          >
            <Icons.folder size={13} />
            {location.label}
            {location.kind === "remote" && (
              <Tooltip content={HELP.picker.remote}>
                <span aria-label="network mount" style={{ color: "var(--veda-status-view)", display: "flex" }}>
                  <Icons.info size={12} />
                </span>
              </Tooltip>
            )}
          </button>
          </Tooltip>
        ))}
      </div>

      <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
        <Tooltip content={HELP.picker.parent}>
        <button
          type="button"
          className="veda-focus"
          disabled={!listing?.parent}
          onClick={() => listing?.parent && void open(listing.parent)}
          aria-label="Go to parent folder"
          style={{
            border: "1px solid var(--veda-line)",
            borderRadius: "var(--veda-radius-button)",
            background: "var(--veda-surface)", padding: "0.25rem 0.4rem",
            cursor: listing?.parent ? "pointer" : "not-allowed",
            opacity: listing?.parent ? 1 : 0.4,
            display: "flex", color: "var(--veda-text)",
          }}
        >
          <Icons.chevron size={15} style={{ transform: "rotate(180deg)" }} />
        </button>
        </Tooltip>
        <Tooltip content={`${path || "No folder open"} — ${HELP.picker.path}`}>
        <code
          className="veda-mono"
          tabIndex={0}
          style={{
            cursor: "help",
            flex: 1, minWidth: 0, overflow: "hidden", textOverflow: "ellipsis",
            whiteSpace: "nowrap", background: "var(--veda-tint)",
            border: "1px solid var(--veda-line)",
            borderRadius: "var(--veda-radius-chip)", padding: "0.25rem 0.5rem",
            color: "var(--veda-ink)",
          }}
        >
          {path || "—"}
        </code>
        </Tooltip>
      </div>

      <label style={{ display: "flex", alignItems: "center", gap: 6 }}>
        <Icons.search size={14} />
        <span style={{
          position: "absolute", width: 1, height: 1, overflow: "hidden",
          clip: "rect(0 0 0 0)",
        }}>Filter folders</span>
        <Tooltip content={HELP.picker.filter}>
        <input
          ref={filterRef}
          value={filter}
          onChange={(e) => setFilter(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && entries.length) void open(entries[0].path);
            if (e.key === "Escape") setFilter("");
          }}
          placeholder="Type to filter, Enter to open the first match"
          className="veda-focus"
          style={{
            flex: 1, font: "inherit", fontSize: "0.76rem",
            border: "1px solid var(--veda-line)",
            borderRadius: "var(--veda-radius-button)",
            padding: "0.3rem 0.5rem", color: "var(--veda-text)",
          }}
        />
        </Tooltip>
      </label>

      <Tooltip content={HELP.picker.list}>
      <div
        role="listbox"
        aria-label="Folders"
        tabIndex={0}
        style={{
          border: "1px solid var(--veda-line)",
          borderRadius: "var(--veda-radius-row)",
          maxHeight: "16rem", overflowY: "auto", background: "var(--veda-surface)",
        }}
      >
        {/* Sentences, so set as sentences. The eyebrow is for labels --
            uppercase, 700, letterspaced -- and "NO FOLDERS IN HERE."
            rendered in it reads as a fault being announced rather than as
            an empty folder, which is a thing a folder is allowed to be.
            It also matched the error line below it in weight, and the
            error is the one of the two worth noticing. */}
        {busy && <div style={quietRow}>Reading…</div>}
        {!busy && error && (
          <div style={{ padding: "0.6rem", color: "var(--veda-bad-fg)", fontSize: "0.78rem" }}>
            {error}
          </div>
        )}
        {!busy && !error && entries.length === 0 && (
          <div style={quietRow}>
            {filter ? "Nothing matches that." : "No folders in here."}
          </div>
        )}
        {entries.map((entry) => (
          <button
            key={entry.path}
            type="button"
            className="veda-focus"
            onDoubleClick={() => void open(entry.path)}
            onClick={() => void open(entry.path)}
            style={{
              width: "100%", display: "flex", alignItems: "center", gap: 8,
              padding: "0.35rem 0.6rem", border: "none", borderBottom: "1px solid var(--veda-line)",
              background: "transparent", font: "inherit", fontSize: "0.78rem",
              textAlign: "left", cursor: "pointer", color: "var(--veda-text)",
            }}
          >
            <Icons.folder size={15} style={{ color: "var(--veda-mid)", flexShrink: 0 }} />
            <span style={{ flex: 1, minWidth: 0, overflow: "hidden", textOverflow: "ellipsis" }}>
              {entry.name}
            </span>
            {entry.is_project && (
              <Tooltip content="Already holds pipeline output. Opening it adopts those results.">
                <span className="veda-pill" style={{
                  background: "var(--veda-ok-bg)", color: "var(--veda-ok-fg)",
                  borderColor: "var(--veda-ok-line)",
                }}>
                  has results
                </span>
              </Tooltip>
            )}
          </button>
        ))}
      </div>
      </Tooltip>

      {disk && (
        <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
          <Icons.disk size={14} style={{ color: "var(--veda-muted)", flexShrink: 0 }} />
          <Tooltip content={HELP.picker.space}>
            <span className="veda-nums" tabIndex={0} style={{
              fontSize: "0.72rem", color: "var(--veda-muted)", cursor: "help",
            }}>
              {/* Used first, then free, as on the machine tiles. "293.8 GB
                  free of 983.1 GB" put the free figure where every other
                  reading puts the consumed one. */}
              {bytes(disk.used_bytes)} used{" · "}
              {bytes(disk.free_bytes)} free{" · "}
              {percent(disk.percent)}
            </span>
          </Tooltip>
          <span style={{
            width: 74, height: 6, borderRadius: 999, marginLeft: "auto",
            background: "var(--veda-bar-track)", overflow: "hidden", flexShrink: 0,
          }}>
            <span style={{
              display: "block", height: "100%", borderRadius: 999,
              width: `${fillFor("disk", disk.percent)}%`,
              background: LEVEL_BAR[diskLevel],
              transition: "width var(--veda-motion-gauge)",
            }} />
          </span>
        </div>
      )}

      {listing?.space_warning && (
        <Notice tone="attn">{listing.space_warning}</Notice>
      )}

      {validation && !validation.ok && validation.problem && (
        <Notice tone="bad">{validation.problem}</Notice>
      )}

      {checkContainer && check && !check.usable && check.problem && (
        <Notice tone="attn" title="Containerised steps cannot use this folder">
          {check.problem}
        </Notice>
      )}

      <div style={{ display: "flex", gap: 8, justifyContent: "flex-end" }}>
        {onCancel && (
          <Tooltip content={HELP.picker.cancel}>
            <button type="button" onClick={onCancel} className="veda-focus"
                    style={ghost}>
              Cancel
            </button>
          </Tooltip>
        )}
        <Tooltip content={validation?.problem ?? HELP.picker.choose}>
        <button
          type="button"
          className="veda-focus"
          disabled={!path || (validation != null && !validation.ok)}
          onClick={() => onChoose(path)}
          style={{
            ...primary,
            opacity: !path || (validation != null && !validation.ok) ? 0.5 : 1,
            cursor: !path || (validation != null && !validation.ok)
              ? "not-allowed" : "pointer",
          }}
        >
          {confirmLabel}
        </button>
        </Tooltip>
      </div>
    </div>
  );
}

function Notice({
  children, tone, title,
}: { children: React.ReactNode; tone: "attn" | "bad"; title?: string }) {
  const palette = tone === "bad"
    ? { fg: "var(--veda-bad-fg)", bg: "var(--veda-bad-bg)", line: "var(--veda-bad-line)" }
    : { fg: "var(--veda-attn-fg)", bg: "var(--veda-attn-bg)", line: "var(--veda-attn-line)" };
  return (
    <div
      role="status"
      style={{
        display: "flex", gap: 8, alignItems: "flex-start",
        background: palette.bg, border: `1px solid ${palette.line}`,
        borderRadius: "var(--veda-radius-row)", padding: "0.5rem 0.65rem",
        color: palette.fg, fontSize: "0.78rem", lineHeight: 1.45,
      }}
    >
      <span style={{ flexShrink: 0, display: "flex", marginTop: 2 }}>
        {tone === "bad" ? <Icons.error size={15} /> : <Icons.warn size={15} />}
      </span>
      <span>
        {title && <strong style={{ display: "block" }}>{title}</strong>}
        {children}
      </span>
    </div>
  );
}

const primary: React.CSSProperties = {
  background: "var(--veda-grad-primary)",
  color: "#fff",
  border: "none",
  borderRadius: "var(--veda-radius-button)",
  padding: "0.4rem 0.95rem",
  font: "inherit",
  fontWeight: 650,
  fontSize: "0.8rem",
  boxShadow: "var(--veda-shadow-primary)",
  cursor: "pointer",
};

/** "Reading…", "No folders in here." -- a row of the list that is not a
 *  folder. Set like the folder rows it stands in for, one tone quieter. */
const quietRow: React.CSSProperties = {
  padding: "0.6rem", fontSize: "0.78rem", color: "var(--veda-muted)",
};

const ghost: React.CSSProperties = {
  background: "var(--veda-surface)",
  color: "var(--veda-text)",
  border: "1px solid var(--veda-line)",
  borderRadius: "var(--veda-radius-button)",
  padding: "0.4rem 0.95rem",
  font: "inherit",
  fontSize: "0.8rem",
  cursor: "pointer",
};
