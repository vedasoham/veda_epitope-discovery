/**
 * One figure's Plotly spec, built from records and options. No I/O.
 *
 * WHY THIS IS A PURE FUNCTION
 * ---------------------------
 * Phase 4's exit gate: the ten figures "restyle client-side with no server
 * round trip". In the Streamlit app each of the ~160 controls was a full
 * script rerun -- the page re-read both NetMHC result JSONs, rebuilt all ten
 * figures in Python and re-sent them over the websocket to move a legend.
 *
 * So the records arrive once and this turns (records, options) into
 * `{data, layout, config}`. Changing a colour calls it again. There is
 * nothing to await, which is also why the gate is testable: a test can
 * build two specs and assert that no request was made between them.
 *
 * It is also why the drawing is separated from the component. `Plotly.react`
 * needs a real DOM element with a size, which jsdom does not have; the spec
 * does not, so the arithmetic that decides what a figure *says* is covered
 * by ordinary unit tests rather than by a screenshot.
 *
 * THE BROKEN AXIS
 * ---------------
 * Carried over, including when it applies. The option exists because
 * Figure 1 plots an uploaded count against a validated one and the two can
 * differ by three orders of magnitude, which leaves the smaller bar
 * invisible. It is built as two stacked subplots sharing an x-axis, the
 * same bars drawn in both, the top one ranged around the maximum and the
 * bottom around the minimum. Streamlit applied it only when the spread was
 * over 500; that threshold is kept and named.
 */

import type { FigureExport, FigureOptions, FigurePanel } from "./types";

/** Below this spread a broken axis is decoration, not clarification. */
export const BROKEN_Y_MIN_SPREAD = 500;

export const GRID_COLOR = "lightgray";

export interface PlotSpec {
  data: Record<string, unknown>[];
  layout: Record<string, unknown>;
  config: Record<string, unknown>;
}

/** The rows a figure draws: sorted and capped as its spec asks. */
export function rowsFor(panel: FigurePanel, options: FigureOptions) {
  let rows = [...panel.records];
  if (panel.sort_by) {
    // Figure 6 sorts ascending so the lowest score sits at the top of a
    // horizontal chart, which is what "lowest at top" means once Plotly
    // has drawn the first category nearest the origin.
    rows.sort((a, b) =>
      Number(a[panel.sort_by!] ?? 0) - Number(b[panel.sort_by!] ?? 0));
  }
  if (options.max_bars && rows.length > options.max_bars) {
    // The *last* N, not the first: figure 4's records arrive in ascending
    // allele count, so the tail is the most promiscuous peptides, which are
    // the ones worth looking at.
    rows = rows.slice(rows.length - options.max_bars);
  }
  return rows;
}

/** The colour of each bar, honouring every per-category override. */
export function colorsFor(options: FigureOptions, bundle: FigureExport,
                          n: number) {
  const explicit = options.colors ?? [];
  const palette = bundle.palettes[options.palette] ?? [];
  const source = explicit.length > 0 ? explicit : palette;
  if (source.length === 0) return undefined;
  return Array.from({ length: n }, (_, i) => source[i % source.length]);
}

function labels(values: number[], position: FigureOptions["label_position"]) {
  if (position === "none") return {};
  return {
    text: values.map((v) => String(Math.round(v))),
    textposition: position,
  };
}

function axis(title: string, grid: boolean, extra: object = {}) {
  return {
    title: { text: title }, showgrid: grid, gridcolor: GRID_COLOR,
    // Plotly's default left margin is 80px and its axes do not grow to fit
    // their tick labels unless told to. Three of the ten figures put long
    // strings on the category axis -- peptide sequences, UniProt
    // accessions, "Input Peptides" / "IFN-γ Inducers" -- and every one of
    // them was being cut mid-word, in the EXPORT as much as on screen:
    // figure 10 read "put Peptides" and "N-γ Inducers". automargin makes
    // the plotting area give the labels the room they need; the figure's
    // overall size, which is what the 600 DPI export is computed from, does
    // not change.
    automargin: true,
    ...extra,
  };
}

/**
 * The whole figure. `panel.has_data` is not consulted here: a panel with no
 * data still gets a correct empty chart, and whether to draw it at all is
 * the grid's decision, not this function's.
 */
export function buildSpec(panel: FigurePanel, options: FigureOptions,
                          bundle: FigureExport): PlotSpec {
  const rows = rowsFor(panel, options);
  const categories = rows.map((r) => String(r[panel.category_field] ?? ""));
  const values = rows.map((r) => Number(r[panel.value_field] ?? 0));
  const horizontal = panel.orientation === "h";
  const colors = colorsFor(options, bundle, rows.length);

  const trace: Record<string, unknown> = {
    type: "bar",
    orientation: panel.orientation,
    ...(horizontal ? { y: categories, x: values }
                   : { x: categories, y: values }),
    marker: colors ? { color: colors } : {},
    ...labels(values, options.label_position),
    showlegend: false,
  };

  const font = { family: bundle.font_family, size: options.font_size,
                 color: "black" };
  const base = {
    title: { text: options.title },
    template: bundle.theme,
    font,
    width: options.width,
    height: options.height,
    showlegend: options.legend,
  };

  const spread = values.length
    ? Math.max(...values) - Math.min(...values) : 0;
  if (options.broken_y && !horizontal && spread > BROKEN_Y_MIN_SPREAD) {
    return { ...brokenSpec(trace, values, options, base), config: configFor(panel, options, bundle) };
  }

  return {
    data: [trace],
    layout: {
      ...base,
      xaxis: axis(options.x_title, options.x_grid),
      yaxis: axis(options.y_title, options.y_grid),
      // The bar-width slider was wired to `bargroupgap` in the Streamlit
      // code, and is kept there rather than "fixed" to the trace's own
      // width: it is the control people have been using, and changing what
      // it does would change every figure already in a draft.
      bargroupgap: Math.max(0, options.bar_width - 0.5),
    },
    config: configFor(panel, options, bundle),
  };
}

/** Two stacked subplots, the same bars in both. See the module docstring. */
function brokenSpec(trace: Record<string, unknown>, values: number[],
                    options: FigureOptions, base: object) {
  const top = Math.max(...values);
  const bottom = Math.min(...values);
  const upper = { ...trace, xaxis: "x", yaxis: "y" };
  const lower = { ...trace, xaxis: "x2", yaxis: "y2" };
  return {
    data: [upper, lower],
    layout: {
      ...base,
      bargap: 0.4,
      // 70/30, with the break between them, as the Streamlit construction
      // had it via make_subplots(row_heights=[0.7, 0.3]).
      yaxis: { ...axis(options.y_title, options.y_grid),
               domain: [0.38, 1], range: [top * 0.95, top * 1.05] },
      yaxis2: { ...axis(options.y_title, options.y_grid),
                domain: [0, 0.3],
                range: [0, bottom > 0 ? bottom * 2.5 : 50] },
      xaxis: { ...axis("", options.x_grid), anchor: "y", showticklabels: false },
      xaxis2: { ...axis(options.x_title, options.x_grid), anchor: "y2" },
      annotations: [{
        x: 0, y: 1.15, xref: "paper", yref: "paper",
        text: "///", showarrow: false,
        font: { size: 24, color: "black" },
      }],
    },
  };
}

/**
 * The modebar, and what its camera icon exports.
 *
 * This is the dict the Streamlit code got wrong in a way worth remembering:
 * one shared config hardcoded 800x600 and the filename
 * "publication_figure", so a figure resized to 1200x900 still downloaded at
 * 800x600 and all ten overwrote each other. Both are per-figure here, and
 * the scale comes from the server's export block so the file matches the
 * DPI its name claims.
 */
export function configFor(panel: FigurePanel, options: FigureOptions,
                          bundle: FigureExport) {
  return {
    displayModeBar: true,
    displaylogo: false,
    modeBarButtonsToRemove: ["zoom", "pan", "select", "lasso2d"],
    toImageButtonOptions: {
      format: "png",
      filename: panel.name,
      width: options.width,
      height: options.height,
      scale: bundle.scale,
    },
  };
}

/** The pixel size a 600-DPI export lands at, for telling the user. */
export function exportPixels(options: FigureOptions, bundle: FigureExport) {
  return {
    width: options.width * bundle.scale,
    height: options.height * bundle.scale,
    inches: `${options.width / bundle.base_dpi}×${
      options.height / bundle.base_dpi}`,
  };
}
