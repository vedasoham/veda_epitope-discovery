/**
 * One figure's sixteen controls, in a panel that slides in from the right.
 *
 * WHY A SLIDE-OVER AND NOT CONTROLS UNDER THE FIGURE
 * --------------------------------------------------
 * Sixteen controls times ten figures is about a hundred and sixty widgets.
 * The Streamlit page put them all on the page, inside expanders, under each
 * figure -- so the figures themselves were three screens apart and
 * comparing two of them meant scrolling past thirty-two widgets. The grid
 * now shows the figures; the controls arrive over the top of them, for one
 * figure at a time, and leave again.
 *
 * WHY NOTHING HERE TOUCHES THE SERVER
 * -----------------------------------
 * Every control writes into one `FigureOptions` object. The grid rebuilds
 * that figure's spec from it and `Plotly.react` diffs the result. No fetch,
 * no rerun, no reload: in Streamlit each of these was a full script rerun
 * that re-read both NetMHC result JSONs and rebuilt all ten figures in
 * Python to move a legend.
 *
 * THE COLOUR PICKERS ARE THE POINT
 * --------------------------------
 * Section 28.2 is explicit that the per-category pickers must stay, because
 * matching a figure to a journal's house style is what they are for. The
 * palette select sets all of them at once; a picker overrides one. Taking
 * either away would make the other useless.
 */

import { useId } from "react";

import * as Dialog from "@radix-ui/react-dialog";

import { colorsFor, exportPixels, rowsFor } from "../lib/plotspec";
import type { FigureExport, FigureOptions, FigurePanel } from "../lib/types";
import { Icons } from "./Icon";

import { HELP } from "../lib/help";
import { HelpDot, Tooltip } from "./Tooltip";
const LABEL_POSITIONS: FigureOptions["label_position"][] =
  ["inside", "outside", "none"];

/** Human names for the palettes the server offers. */
const PALETTE_NAMES: Record<string, string> = {
  pastel1: "Pastel 1 (9)",
  "pastel1+set3": "Pastel 1 + Set 3 (21)",
  "pastel1+set3+set2": "Pastel 1 + Set 3 + Set 2 (29)",
  veda: "VEDA (8)",
};

const row: React.CSSProperties = {
  display: "grid", gap: 4, fontSize: "0.76rem", color: "var(--veda-muted)",
};

const input: React.CSSProperties = {
  font: "inherit", fontSize: "0.8rem", padding: "0.3rem 0.45rem",
  background: "var(--veda-surface)", color: "var(--veda-text)",
  border: "1px solid var(--veda-line)",
  borderRadius: "var(--veda-radius-row)", width: "100%",
};

/**
 * A labelled field.
 *
 * The help dot sits beside a <label htmlFor>, never inside one: it carries
 * its sentence as an aria-label, and anything inside a <label> joins the
 * control's accessible name. Wrapping would make this field's name be
 * "Title" followed by the whole explanation.
 */
function Text({ label, help, value, onChange }: {
  label: string; help?: string; value: string;
  onChange: (v: string) => void;
}) {
  const id = useId();
  return (
    <div style={row}>
      <span style={{ display: "inline-flex", alignItems: "center", gap: 5 }}>
        <label htmlFor={id}>{label}</label>
        {help && <HelpDot content={help} />}
      </span>
      <input id={id} style={input} value={value}
             onChange={(e) => onChange(e.target.value)} />
    </div>
  );
}

function Num({ label, help, value, min, max, step = 1, onChange }: {
  label: string; help?: string; value: number; min: number; max: number;
  step?: number; onChange: (v: number) => void;
}) {
  const id = useId();
  return (
    <div style={row}>
      <span style={{ display: "inline-flex", alignItems: "center", gap: 5 }}>
        <label htmlFor={id}>{label}</label>
        <span className="veda-nums" style={{ color: "var(--veda-text)" }}>
          {value}
        </span>
        {help && <HelpDot content={help} />}
      </span>
      <input
        id={id}
        type="range" min={min} max={max} step={step} value={value}
        onChange={(e) => onChange(Number(e.target.value))}
        style={{ width: "100%" }}
        aria-label={label}
      />
    </div>
  );
}

function Check({ label, help, value, onChange }: {
  label: string; help?: string; value: boolean;
  onChange: (v: boolean) => void;
}) {
  return (
    <span style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
      <label style={{
        display: "flex", alignItems: "center", gap: 6,
        fontSize: "0.78rem", color: "var(--veda-text)",
      }}>
        <input type="checkbox" checked={value}
               onChange={(e) => onChange(e.target.checked)} />
        {label}
      </label>
      {help && <HelpDot content={help} />}
    </span>
  );
}

function Group({ title, help, children }: {
  title: string; help?: string; children: React.ReactNode;
}) {
  return (
    <fieldset style={{
      border: "none", borderTop: "1px solid var(--veda-line)",
      margin: 0, padding: "0.7rem 0 0", display: "grid", gap: "0.55rem",
    }}>
      <legend className="veda-eyebrow" style={{
        padding: 0, display: "inline-flex", alignItems: "center", gap: 5,
      }}>
        {title}
        {help && <HelpDot content={help} />}
      </legend>
      {children}
    </fieldset>
  );
}

export function FigureCustomizer({
  panel, options, bundle, open, onOpenChange, onChange,
}: {
  panel: FigurePanel;
  options: FigureOptions;
  bundle: FigureExport;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onChange: (next: FigureOptions) => void;
}) {
  const set = <K extends keyof FigureOptions>(key: K,
                                              value: FigureOptions[K]) =>
    onChange({ ...options, [key]: value });

  const rows = rowsFor(panel, options);
  const labelPosId = useId();
  const paletteId = useId();
  const categories = rows.map((r) => String(r[panel.category_field] ?? ""));
  // The colours as drawn, whether they came from the palette or an
  // override: a picker has to open on the colour the bar actually is.
  const drawn = colorsFor(options, bundle, rows.length) ?? [];

  const recolour = (index: number, colour: string) => {
    // Materialise the whole row first. `colors` is all-or-nothing in the
    // spec builder -- an explicit list replaces the palette -- so setting
    // one bar means writing the ones the palette had chosen as well,
    // otherwise the other bars would jump to the palette's first colours.
    const next = Array.from({ length: rows.length },
                            (_, i) => drawn[i] ?? "#888888");
    next[index] = colour;
    set("colors", next);
  };

  const px = exportPixels(options, bundle);

  return (
    <Dialog.Root open={open} onOpenChange={onOpenChange}>
      <Dialog.Portal>
        <Dialog.Overlay style={{
          position: "fixed", inset: 0, background: "rgb(15 61 58 / 0.25)",
        }} />
        <Dialog.Content
          aria-describedby={undefined}
          style={{
            position: "fixed", top: 0, right: 0, bottom: 0,
            width: "min(23rem, 92vw)", overflowY: "auto",
            background: "var(--veda-surface)",
            borderLeft: "1px solid var(--veda-line)",
            boxShadow: "var(--veda-shadow-lift)",
            padding: "1rem", display: "grid", gap: "0.8rem",
            alignContent: "start",
          }}
        >
          <div style={{ display: "flex", alignItems: "start", gap: 8 }}>
            <div style={{ display: "grid", gap: 2, flex: 1 }}>
              <span className="veda-eyebrow">Figure {panel.number}</span>
              <Dialog.Title className="veda-section-header"
                            style={{ margin: 0 }}>
                {options.title || panel.name}
              </Dialog.Title>
            </div>
            <Tooltip content={HELP.customize.close}>
            <Dialog.Close asChild>
              <button type="button" className="veda-focus" aria-label="Close"
                      style={{
                        font: "inherit", cursor: "pointer", background: "none",
                        border: "1px solid var(--veda-line)",
                        borderRadius: "var(--veda-radius-row)",
                        color: "var(--veda-muted)", padding: "0.2rem 0.3rem",
                        display: "inline-flex",
                      }}>
                <Icons.close size={14} />
              </button>
            </Dialog.Close>
            </Tooltip>
          </div>

          <Group title="Labels" help={HELP.customize.labels}>
            <Text label="Title" help={HELP.customize.title}
                  value={options.title}
                  onChange={(v) => set("title", v)} />
            <Text label="X axis" help={HELP.customize.xTitle}
                  value={options.x_title}
                  onChange={(v) => set("x_title", v)} />
            <Text label="Y axis" help={HELP.customize.yTitle}
                  value={options.y_title}
                  onChange={(v) => set("y_title", v)} />
            <div style={row}>
              <span style={{
                display: "inline-flex", alignItems: "center", gap: 5,
              }}>
                <label htmlFor={labelPosId}>Value labels</label>
                <HelpDot content={HELP.customize.labelPosition} />
              </span>
              <select
                id={labelPosId}
                style={input} value={options.label_position}
                onChange={(e) => set("label_position",
                  e.target.value as FigureOptions["label_position"])}
              >
                {LABEL_POSITIONS.map((p) => (
                  <option key={p} value={p}>{p}</option>
                ))}
              </select>
            </div>
          </Group>

          <Group title="Colour" help={HELP.customize.colour}>
            <div style={row}>
              <span style={{
                display: "inline-flex", alignItems: "center", gap: 5,
              }}>
                <label htmlFor={paletteId}>Palette</label>
                <HelpDot content={HELP.customize.palette} />
              </span>
              <select
                id={paletteId}
                style={input} value={options.palette}
                onChange={(e) => {
                  // Switching palette clears the overrides, or the figure
                  // would not change and the select would look broken.
                  onChange({ ...options, palette: e.target.value,
                             colors: [] });
                }}
              >
                {Object.keys(bundle.palettes).map((name) => (
                  <option key={name} value={name}>
                    {PALETTE_NAMES[name] ?? name}
                  </option>
                ))}
              </select>
            </div>

            <div style={{ display: "grid", gap: 4 }}>
              {categories.map((category, i) => (
                <label key={`${category}-${i}`} style={{
                  display: "flex", alignItems: "center", gap: 8,
                  fontSize: "0.74rem", color: "var(--veda-text)",
                }}>
                  <Tooltip content={`${category} — ${HELP.customize.swatch}`}>
                  <input
                    type="color"
                    aria-label={`Colour for ${category}`}
                    value={drawn[i] ?? "#888888"}
                    onChange={(e) => recolour(i, e.target.value)}
                    style={{
                      width: 28, height: 20, padding: 0, border: "none",
                      background: "none", cursor: "pointer",
                    }}
                  />
                  </Tooltip>
                  <span style={{
                    overflow: "hidden", textOverflow: "ellipsis",
                    whiteSpace: "nowrap",
                  }}>{category}</span>
                </label>
              ))}
              {options.colors.length > 0 && (
                <Tooltip content={HELP.customize.resetColours}>
                <button
                  type="button" className="veda-focus"
                  onClick={() => set("colors", [])}
                  style={{
                    font: "inherit", fontSize: "0.72rem", cursor: "pointer",
                    justifySelf: "start", background: "none",
                    border: "1px solid var(--veda-line)",
                    borderRadius: "var(--veda-radius-row)",
                    color: "var(--veda-muted)", padding: "0.15rem 0.45rem",
                  }}
                >
                  Back to the palette
                </button>
                </Tooltip>
              )}
            </div>
          </Group>

          <Group title="Type and bars" help={HELP.customize.type}>
            <Num label="Font size" help={HELP.customize.fontSize}
                 value={options.font_size}
                 min={8} max={28} onChange={(v) => set("font_size", v)} />
            <Num label="Bar width" help={HELP.customize.barWidth}
                 value={options.bar_width}
                 min={0.1} max={1} step={0.05}
                 onChange={(v) => set("bar_width", v)} />
            {panel.records.length > 12 && (
              <Num label="Bars shown" help={HELP.customize.maxBars}
                   value={options.max_bars ?? panel.records.length}
                   min={5} max={panel.records.length}
                   onChange={(v) => set("max_bars",
                     v >= panel.records.length ? null : v)} />
            )}
          </Group>

          <Group title="Axes" help={HELP.customize.axes}>
            <Check label="Vertical grid" value={options.x_grid}
                   onChange={(v) => set("x_grid", v)} />
            <Check label="Horizontal grid" value={options.y_grid}
                   onChange={(v) => set("y_grid", v)} />
            <Check label="Legend" value={options.legend}
                   onChange={(v) => set("legend", v)} />
            {panel.orientation === "v" && (
              <>
                <Check label="Broken Y axis" help={HELP.customize.brokenY}
                       value={options.broken_y}
                       onChange={(v) => set("broken_y", v)} />
                <p style={{
                  margin: 0, fontSize: "0.72rem",
                  color: "var(--veda-muted)",
                }}>
                  Splits the axis when one bar dwarfs another. Ignored unless
                  the spread is over 500.
                </p>
              </>
            )}
          </Group>

          <Group title="Size" help={HELP.customize.size}>
            <Num label="Width" help={HELP.customize.width}
                 value={options.width} min={400} max={1600}
                 step={20} onChange={(v) => set("width", v)} />
            <Num label="Height" help={HELP.customize.height}
                 value={options.height} min={300} max={1200}
                 step={20} onChange={(v) => set("height", v)} />
            <p style={{ margin: 0, fontSize: "0.72rem",
                        color: "var(--veda-muted)" }}>
              Exports at{" "}
              <span className="veda-nums">{px.width}×{px.height}</span> px —{" "}
              {px.inches} inches at {bundle.dpi} DPI.
            </p>
          </Group>

          <Tooltip content={HELP.customize.reset}>
          <button
            type="button" className="veda-focus"
            onClick={() => onChange({ ...panel.defaults })}
            style={{
              font: "inherit", fontSize: "0.78rem", cursor: "pointer",
              justifySelf: "start", background: "none",
              border: "1px solid var(--veda-line)",
              borderRadius: "var(--veda-radius-button)",
              color: "var(--veda-text)", padding: "0.3rem 0.7rem",
            }}
          >
            Reset this figure
          </button>
          </Tooltip>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
