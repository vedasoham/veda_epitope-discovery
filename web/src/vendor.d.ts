/**
 * Types for the two plotly imports that ship without any.
 *
 * `plotly.js-basic-dist-min` is a prebuilt UMD file with no .d.ts, and
 * there is no @types package for the basic bundle. Its API is a subset of
 * the full library's, which *is* typed, so it borrows those: everything
 * `plotly.ts` calls -- react, purge, toImage -- is in the subset.
 *
 * The `?raw` import is Vite's: the same file as a string, for inlining into
 * an exported HTML figure. `vite/client` declares `*?raw` only for paths it
 * recognises as assets, which a .js inside node_modules is not.
 */

declare module "plotly.js-basic-dist-min" {
  import type * as Plotly from "plotly.js";
  const instance: typeof Plotly;
  export default instance;
}

declare module "plotly.js-basic-dist-min/plotly-basic.min.js?raw" {
  const source: string;
  export default source;
}
