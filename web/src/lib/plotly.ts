/**
 * The only module that touches plotly.js.
 *
 * Everything that decides what a figure *says* lives in `plotspec.ts`,
 * which is pure and unit-tested. Everything that needs a real DOM element,
 * a canvas or a 1.2 MB library lives here. The split is what lets the grid
 * be tested at all: a test mocks this one module and asserts on the specs
 * that would have been drawn.
 *
 * WHY THE BASIC BUNDLE
 * --------------------
 * All ten figures are bar charts. `plotly.js-basic-dist-min` is 1.2 MB
 * against 4.7 MB for the full build, and carries bar, scatter, pie and
 * their axes -- everything this pipeline draws, and nothing it does not.
 *
 * WHY THE IMPORTS ARE DYNAMIC
 * ---------------------------
 * Nine of the fourteen pages never draw a figure. A static import would put
 * the library in the first chunk the browser fetches, so opening the upload
 * page would pay for a page nobody has navigated to. Both imports here are
 * dynamic and memoised: the library arrives when a figure is first drawn,
 * and the copy that goes into an exported HTML file arrives only if
 * somebody exports one.
 */

import type { PlotSpec } from "./plotspec";

interface PlotlyLike {
  react(el: HTMLElement, data: unknown[], layout: object,
        config: object): Promise<unknown>;
  purge(el: HTMLElement): void;
  toImage(el: HTMLElement, opts: {
    format: string; width: number; height: number; scale: number;
  }): Promise<string>;
}

let library: Promise<PlotlyLike> | null = null;

/** The library, fetched once per session. */
export function plotly(): Promise<PlotlyLike> {
  library ??= import("plotly.js-basic-dist-min")
    .then((mod) => (mod as unknown as { default?: PlotlyLike }).default
                   ?? (mod as unknown as PlotlyLike));
  return library;
}

/** Draw, or redraw in place. `react` diffs; `newPlot` would rebuild. */
export async function draw(el: HTMLElement, spec: PlotSpec) {
  const Plotly = await plotly();
  await Plotly.react(el, spec.data, spec.layout, spec.config);
}

/** Release a figure's listeners and canvases. Ten of these add up. */
export async function purge(el: HTMLElement) {
  const Plotly = await plotly();
  Plotly.purge(el);
}

/**
 * One figure as a file, at the export size.
 *
 * `scale` is what makes 600 DPI real: the layout is in CSS pixels at 100
 * DPI, so a 6x raster of an 800x600 figure is 4800x3600 -- an 8x6 inch
 * figure at 600 DPI. The Streamlit app named its PNGs `_600dpi` while
 * rasterising at scale 3, so every file it wrote was 300 DPI under a name
 * claiming twice that. The scale comes from the server's export block, in
 * the same payload as the DPI in the filename, so the two cannot disagree.
 */
export async function toBlob(el: HTMLElement, format: "png" | "svg",
                             size: { width: number; height: number;
                                     scale: number }) {
  const Plotly = await plotly();
  const url = await Plotly.toImage(el, { format, ...size });
  // Plotly hands back a data URL. `fetch` is the shortest correct decoder
  // for both of these: base64 for PNG, percent-encoded text for SVG.
  return await (await fetch(url)).blob();
}

/** Keep `</script>` inside a JSON string from closing the real one. */
function safeJson(value: unknown) {
  return JSON.stringify(value)
    .replace(/</g, "\\u003c").replace(/>/g, "\\u003e")
    .replace(/\u2028/g, "\\u2028").replace(/\u2029/g, "\\u2029");
}

/**
 * One figure as a standalone, interactive HTML file.
 *
 * SELF-CONTAINED, AND WHY THAT IS A CHANGE
 * ----------------------------------------
 * The Streamlit app wrote these with `include_plotlyjs="cdn"`, which kept
 * each file at ~4 KB because `download_button` pushed the bytes over the
 * websocket on every rerun and inlining would have cost 35 MB per page
 * view. That constraint does not exist here -- the browser already has the
 * library and writes the file itself -- and the file it produced needed a
 * network connection the first time it was opened. For a figure that goes
 * into supplementary data and gets opened in five years, that is the wrong
 * trade. So the library is inlined: ~1.2 MB a figure, opens offline,
 * forever, and stays interactive.
 *
 * The `moduleName` line is not a typo. The v4 minified UMD bundle assigns
 * `root.moduleName` rather than `root.Plotly` in the browser branch, so a
 * plain script tag leaves the global under that name. Both are checked, so
 * the file keeps working if that is ever fixed.
 */
export async function toHtml(spec: PlotSpec, title: string) {
  const source = (await import(
    "plotly.js-basic-dist-min/plotly-basic.min.js?raw")).default;
  return `<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>${title.replace(/[<>&]/g, "")}</title>
<style>body{margin:0;font-family:Arial,Helvetica,sans-serif}
#figure{width:100%;height:100vh}</style>
</head>
<body>
<div id="figure"></div>
<script>${source}</script>
<script>
var P = window.Plotly || window.moduleName;
P.newPlot("figure", ${safeJson(spec.data)}, ${safeJson(spec.layout)},
          ${safeJson({ ...spec.config, responsive: true })});
</script>
</body>
</html>
`;
}
