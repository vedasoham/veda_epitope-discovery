/**
 * Step 14: all ten figures at once, in a grid that fills the viewport.
 *
 * WHAT THIS REPLACES
 * ------------------
 * A single-column Streamlit page, three screens tall, with each figure's
 * sixteen controls in an expander underneath it. Two consequences, both
 * about the work rather than the looks: two figures could not be compared
 * without scrolling past thirty-two widgets, and every control was a full
 * script rerun -- re-reading both NetMHC result JSONs and rebuilding all
 * ten figures in Python to move a legend.
 *
 * Here the records arrive once, in one request. `plotspec.buildSpec` turns
 * them into a Plotly spec, the customizer edits the options that go into
 * it, and `Plotly.react` diffs the result. Nothing in a restyle touches the
 * network.
 *
 * WHY "HIDE UNRUN" AND NOT "HIDE EMPTY"
 * -------------------------------------
 * A figure whose tool has not run and a figure whose tool ran and found
 * nothing are both empty, and they mean opposite things. The server sends
 * `has_data` for exactly this reason. The toolbar hides the first kind; the
 * second is drawn, with its zero, because that zero is a result.
 *
 * WHY THE BROWSER UPLOADS THE PICTURE
 * -----------------------------------
 * Rendering is where the figure already is. Streamlit needed Kaleido on the
 * server -- an optional dependency whose absence silently dropped PNG and
 * SVD exports to a caption telling you to use the camera icon. The browser
 * has a renderer, so it rasterises and POSTs the bytes, and the server
 * decides the filename. That last part matters: a figure cited in a paper
 * has one name whatever drew it.
 */

import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { ApiError, api, fileUrl } from "../lib/api";
import { buildSpec } from "../lib/plotspec";
import { toBlob, toHtml } from "../lib/plotly";
import type {
  FigureBundle, FigureFormat, FigureOptions, FigurePanel, SavedFigure,
  SavedFigures,
} from "../lib/types";
import { FigureCustomizer } from "./FigureCustomizer";
import { FigurePlot } from "./FigurePlot";
import { Icons } from "./Icon";

import { HELP } from "../lib/help";
import { Tooltip } from "./Tooltip";
const FORMATS: FigureFormat[] = ["png", "svg", "html"];

function ToolbarButton({ active, onClick, help, children }: {
  active?: boolean; onClick: () => void; help?: string;
  children: React.ReactNode;
}) {
  return (
    // The tooltip replaces what was a native title on every one of these.
    // A title waits for a browser-decided delay, cannot be reached from the
    // keyboard, and holds one line -- and these buttons overwrite files.
    <Tooltip content={help}>
    <button
      type="button" className="veda-focus" onClick={onClick}
      aria-pressed={active}
      style={{
        font: "inherit", fontSize: "0.76rem", cursor: "pointer",
        padding: "0.28rem 0.6rem", display: "inline-flex",
        alignItems: "center", gap: 5,
        background: active ? "var(--veda-tint)" : "var(--veda-surface)",
        color: active ? "var(--veda-ink)" : "var(--veda-text)",
        border: `1px solid ${active ? "var(--veda-soft)"
                                   : "var(--veda-line)"}`,
        borderRadius: "var(--veda-radius-button)",
      }}
    >
      {children}
    </button>
    </Tooltip>
  );
}

function Tile({
  panel, options, bundle, projectId, saved, busy, onElement, onCustomize,
  onSave,
}: {
  panel: FigurePanel;
  options: FigureOptions;
  bundle: FigureBundle;
  projectId: string;
  saved: Set<string>;
  busy: boolean;
  onElement: (el: HTMLDivElement | null) => void;
  onCustomize: () => void;
  onSave: (format: FigureFormat) => void;
}) {
  // The one memo that makes the gate true: a render of the page that did
  // not change this figure's options hands `FigurePlot` the same object,
  // so it does not redraw.
  const spec = useMemo(() => buildSpec(panel, options, bundle.export),
                       [panel, options, bundle.export]);

  return (
    <section className="veda-card" style={{
      padding: "0.7rem 0.8rem", display: "grid", gap: "0.5rem",
      alignContent: "start", minWidth: 0,
    }}>
      <header style={{ display: "flex", alignItems: "baseline", gap: 8 }}>
        <span className="veda-eyebrow">Figure {panel.number}</span>
        <h3 style={{
          margin: 0, fontSize: "0.86rem", fontWeight: 600,
          color: "var(--veda-ink)", flex: 1, minWidth: 0,
          overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap",
        }}>{options.title}</h3>
        {!panel.has_data && (
          <Tooltip content={HELP.figures.notRun}>
            {/* The size override is gone: `.veda-pill` is the size this
                asked for, and the two were a hair apart. */}
            <span className="veda-pill" tabIndex={0} style={{
              background: "var(--veda-idle-bg)",
              color: "var(--veda-idle-fg)", cursor: "help",
              border: "1px solid var(--veda-idle-line)",
            }}>not run</span>
          </Tooltip>
        )}
      </header>

      {panel.has_data ? (
        <div style={{ overflowX: "auto" }}>
          <FigurePlot spec={spec} name={panel.name} onElement={onElement} />
        </div>
      ) : (
        <p style={{
          margin: 0, fontSize: "0.78rem", color: "var(--veda-muted)",
          padding: "1.4rem 0", textAlign: "center",
        }}>
          Nothing to draw yet — the step behind this figure has not run.
        </p>
      )}

      <footer style={{
        display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap",
      }}>
        <ToolbarButton onClick={onCustomize}
                       help={HELP.figures.customize}>
          <Icons.palette size={13} /> Customize
        </ToolbarButton>
        {panel.has_data && FORMATS.map((format) => {
          const name = panel.filenames[format];
          const on_disk = saved.has(name);
          return (
            <span key={format} style={{ display: "inline-flex", gap: 2 }}>
              <ToolbarButton
                onClick={() => onSave(format)}
                active={on_disk}
                help={on_disk
                  ? `${name} — ${HELP.figures.saved}`
                  : `Write ${name}. ${HELP.figures.save}`}
              >
                {busy ? "…" : format.toUpperCase()}
                {on_disk && <Icons.check size={12} />}
              </ToolbarButton>
              {on_disk && (
                <Tooltip content={`${name} — ${HELP.figures.download}`}>
                <a
                  className="veda-focus"
                  href={fileUrl(
                    `/projects/${projectId}/figures/files/${name}`)}
                  download={name}
                  // An icon-only link needs a name of its own. This was a
                  // native title, which is not one: a title is a tooltip,
                  // and a link whose only content is an svg has no
                  // accessible name without this.
                  aria-label={`Download ${name}`}
                  style={{
                    display: "inline-flex", alignItems: "center",
                    padding: "0 0.25rem", color: "var(--veda-teal)",
                  }}
                >
                  <Icons.download size={13} />
                </a>
                </Tooltip>
              )}
            </span>
          );
        })}
      </footer>
    </section>
  );
}

export function FiguresPanel({ projectId }: { projectId: string }) {
  const [bundle, setBundle] = useState<FigureBundle | null>(null);
  const [options, setOptions] = useState<Record<string, FigureOptions>>({});
  const [saved, setSaved] = useState<Set<string>>(new Set());
  const [columns, setColumns] = useState<1 | 2>(2);
  const [hideUnrun, setHideUnrun] = useState(false);
  const [customizing, setCustomizing] = useState<string | null>(null);
  const [saving, setSaving] = useState<string | null>(null);
  const [progress, setProgress] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const elements = useRef(new Map<string, HTMLDivElement>());
  const base = `/projects/${projectId}/figures`;

  const load = useCallback(async (refresh = false) => {
    try {
      const next = await api.get<FigureBundle>(
        `${base}${refresh ? "?refresh=true" : ""}`);
      setBundle(next);
      // Seeded once, and not re-seeded on a refresh: somebody who has
      // restyled six figures and then reloads the records should not lose
      // the six. New figures pick up their defaults; known ones keep what
      // they have.
      setOptions((prev) => {
        const merged: Record<string, FigureOptions> = {};
        for (const panel of next.figures) {
          merged[panel.slug] = prev[panel.slug] ?? { ...panel.defaults };
        }
        return merged;
      });
      setError(null);
    } catch (exc) {
      setError(exc instanceof ApiError ? exc.message : String(exc));
    }
  }, [base]);

  const loadSaved = useCallback(async () => {
    try {
      const list = await api.get<SavedFigures>(`${base}/saved`);
      setSaved(new Set(list.files.map((f) => f.name)));
    } catch {
      // No figures/ folder yet is the normal case, not a fault.
      setSaved(new Set());
    }
  }, [base]);

  // oxlint-disable-next-line react/set-state-in-effect
  useEffect(() => { void load(); void loadSaved(); }, [load, loadSaved]);

  const save = useCallback(async (panel: FigurePanel,
                                  format: FigureFormat) => {
    const element = elements.current.get(panel.slug);
    const spec = buildSpec(panel, options[panel.slug] ?? panel.defaults,
                           bundle!.export);
    const size = {
      width: options[panel.slug]?.width ?? panel.defaults.width,
      height: options[panel.slug]?.height ?? panel.defaults.height,
      scale: bundle!.export.scale,
    };

    let payload: Blob;
    if (format === "html") {
      payload = new Blob([await toHtml(spec, panel.name)],
                         { type: "text/html" });
    } else {
      if (!element) throw new Error("the figure is not on screen");
      payload = await toBlob(element, format, size);
    }

    const form = new FormData();
    // The name here is a courtesy for the multipart part; the server names
    // the file it writes, from `figurespec`.
    form.append("file", payload, panel.filenames[format]);
    const written = await api.upload<SavedFigure>(
      `${base}/${panel.slug}?format=${format}`, form);
    setSaved((prev) => new Set(prev).add(written.name));
  }, [base, bundle, options]);

  const saveOne = async (panel: FigurePanel, format: FigureFormat) => {
    setProgress(`Writing ${panel.filenames[format]}…`);
    setSaving(panel.slug);
    setError(null);
    try {
      await save(panel, format);
      setProgress(`Wrote ${panel.filenames[format]}`);
    } catch (exc) {
      setProgress(null);
      setError(exc instanceof ApiError ? exc.message : String(exc));
    } finally {
      setSaving(null);
    }
  };

  const saveAll = async (format: FigureFormat) => {
    if (!bundle) return;
    const drawable = bundle.figures.filter((p) => p.has_data);
    setError(null);
    // Sequentially. Ten rasterisations at 4800x3600 started at once is ten
    // canvases of that size alive together, and the browser tab is the one
    // that pays for it.
    for (const [i, panel] of drawable.entries()) {
      setProgress(`Saving ${i + 1} of ${drawable.length}: ${panel.name}`);
      setSaving(panel.slug);
      try {
        await save(panel, format);
      } catch (exc) {
        setError(`${panel.name}: `
                 + (exc instanceof ApiError ? exc.message : String(exc)));
        setProgress(null);
        setSaving(null);
        return;
      }
    }
    setSaving(null);
    setProgress(`Saved ${drawable.length} figures as ${format.toUpperCase()} `
                + "into figures/");
  };

  if (!bundle) {
    return error ? (
      <p role="alert" style={{ margin: 0, fontSize: "0.8rem",
                               color: "var(--veda-bad-fg)" }}>{error}</p>
    ) : (
      <p style={{ margin: 0, fontSize: "0.82rem",
                  color: "var(--veda-muted)" }}>Reading the pipeline…</p>
    );
  }

  const shown = hideUnrun
    ? bundle.figures.filter((p) => p.has_data) : bundle.figures;
  const withData = bundle.figures.filter((p) => p.has_data).length;
  const open = customizing
    ? bundle.figures.find((p) => p.slug === customizing) : undefined;

  return (
    <div style={{ display: "grid", gap: "0.8rem" }}>
      <div style={{
        display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap",
      }}>
        <ToolbarButton active={columns === 2} onClick={() => setColumns(2)}
                       help={`Two figures side by side. ${HELP.figures.layout}`}>
          <Icons.columns size={13} /> 2-Col
        </ToolbarButton>
        <ToolbarButton active={columns === 1} onClick={() => setColumns(1)}
                       help={`One figure at full width. ${HELP.figures.layout}`}>
          <Icons.single size={13} /> 1-Col
        </ToolbarButton>
        <ToolbarButton active={hideUnrun}
                       onClick={() => setHideUnrun((v) => !v)}
                       help={HELP.figures.hideUnrun}>
          Hide unrun
        </ToolbarButton>

        <span style={{ width: 1, height: 20,
                       background: "var(--veda-line)" }} />

        {FORMATS.map((format) => (
          <ToolbarButton key={format} onClick={() => void saveAll(format)}
                         help={`Write all ${withData} drawn figures. `
                                + HELP.figures.saveAll}>
            <Icons.save size={13} /> Save all {format.toUpperCase()}
          </ToolbarButton>
        ))}

        <ToolbarButton onClick={() => { void load(true); void loadSaved(); }}
                       help={HELP.figures.refresh}>
          Refresh
        </ToolbarButton>

        <Tooltip content={HELP.figures.coverage}>
        <span tabIndex={0} style={{
          marginLeft: "auto", fontSize: "0.74rem",
          color: "var(--veda-muted)", cursor: "help",
        }}>
          {withData} of {bundle.figures.length} have data
        </span>
        </Tooltip>
      </div>

      {progress && (
        <p role="status" style={{
          margin: 0, fontSize: "0.76rem", color: "var(--veda-ok-fg)",
        }}>{progress}</p>
      )}
      {error && (
        <p role="alert" style={{
          margin: 0, fontSize: "0.78rem",
          background: "var(--veda-bad-bg)",
          border: "1px solid var(--veda-bad-line)",
          color: "var(--veda-bad-fg)",
          borderRadius: "var(--veda-radius-row)",
          padding: "0.45rem 0.6rem",
        }}>{error}</p>
      )}

      <div style={{
        display: "grid", gap: "0.8rem",
        // `minmax(0, 1fr)` rather than `1fr`: a Plotly div reports a wide
        // intrinsic size and `1fr` lets it push the column past the
        // viewport, which is how a two-column grid ends up with a
        // horizontal scrollbar across the whole page.
        //
        // 50rem, not the 26rem this started at, because 26rem (416px) gave
        // two columns from about 850px of main width and a figure is 800
        // CSS pixels wide. Every tile was then narrower than the figure in
        // it, and the right-hand edge -- axis title, last category label --
        // was cut off in all ten, at every window size anybody uses. A
        // screenshot is what found it; the page looks fine until you read
        // the axis. So: two columns when there is room for two whole
        // figures, one otherwise, and FigurePlot scrolls for the rest
        // (figure 4 is 1000px wide and still will on a narrow screen).
        gridTemplateColumns: columns === 2
          ? "repeat(auto-fit, minmax(min(50rem, 100%), 1fr))"
          : "minmax(0, 1fr)",
      }}>
        {shown.map((panel) => (
          <Tile
            key={panel.slug}
            panel={panel}
            options={options[panel.slug] ?? panel.defaults}
            bundle={bundle}
            projectId={projectId}
            saved={saved}
            busy={saving === panel.slug}
            onElement={(el) => {
              if (el) elements.current.set(panel.slug, el);
              else elements.current.delete(panel.slug);
            }}
            onCustomize={() => setCustomizing(panel.slug)}
            onSave={(format) => void saveOne(panel, format)}
          />
        ))}
      </div>

      {bundle.alleles.length > 0 && (
        <p style={{ margin: 0, fontSize: "0.72rem",
                    color: "var(--veda-muted)" }}>
          Class II figures cover {bundle.alleles.join(", ")}.
        </p>
      )}

      {open && (
        <FigureCustomizer
          panel={open}
          options={options[open.slug] ?? open.defaults}
          bundle={bundle.export}
          open
          onOpenChange={(next) => { if (!next) setCustomizing(null); }}
          onChange={(next) =>
            setOptions((prev) => ({ ...prev, [open.slug]: next }))}
        />
      )}
    </div>
  );
}
