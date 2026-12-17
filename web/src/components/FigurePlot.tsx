/**
 * One drawn figure.
 *
 * All this does is put a spec into a div and keep them in step. The spec
 * arrives already built -- see `plotspec.ts` -- so restyling is a new object
 * and a `Plotly.react` diff, with no request and no reload. That is the
 * whole of Phase 4's "restyle client-side with no server round trip": the
 * records came down once with the bundle, and every control in the
 * customizer changes only what this redraws.
 *
 * The caller is handed the element, because exporting a figure needs the
 * same DOM node Plotly drew into: `toImage` rasterises what is there rather
 * than re-rendering from the spec. The alternative -- each tile owning its
 * own export button -- would have put ten copies of the save-and-upload
 * logic in the grid.
 *
 * A failure is rendered rather than thrown. One figure whose records are
 * malformed should not take the other nine down with it, and an error
 * boundary around each tile would say less: this knows the figure's name.
 */

import { useEffect, useRef, useState } from "react";

import { draw, purge } from "../lib/plotly";
import type { PlotSpec } from "../lib/plotspec";

export function FigurePlot({ spec, name, onElement }: {
  spec: PlotSpec;
  name: string;
  /** The node Plotly drew into, for export. Null on unmount. */
  onElement?: (el: HTMLDivElement | null) => void;
}) {
  const ref = useRef<HTMLDivElement | null>(null);
  const [failed, setFailed] = useState<string | null>(null);

  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    // The spec is memoised by the grid, so this fires when the figure
    // actually changes rather than on every render of the page.
    // oxlint-disable-next-line react/set-state-in-effect
    void draw(el, spec).then(() => setFailed(null))
      .catch((exc: unknown) => setFailed(String(exc)));
  }, [spec]);

  // Ten figures hold ten sets of listeners and canvases. Plotly does not
  // clean up when React drops the node, so this does.
  useEffect(() => {
    const el = ref.current;
    return () => { if (el) void purge(el); };
  }, []);

  return (
    // overflowX, which was missing: the figure below is 800 CSS pixels wide
    // and a tile in the two-column grid is about 640 at a 1600px window, so
    // without this the right-hand edge of every figure is cut off -- axis
    // titles, the last category label, the legend -- with no way to reach
    // it. "The wrapper scrolls instead" was always the intent; this is the
    // line that makes it true. Found by looking at a screenshot, which is
    // the only way it could have been found: the figures are correct, the
    // exports are correct, and the page is simply narrower than the figure.
    <div style={{ display: "grid", gap: 4, overflowX: "auto" }}>
      <div
        ref={(el) => {
          ref.current = el;
          onElement?.(el);
        }}
        // A fixed width is deliberate: the figure is sized in pixels
        // because that size is what the export is computed from, and a
        // figure that silently reflowed to its container would export at a
        // size nobody chose. The wrapper scrolls instead.
        //
        // Capped at the figure's own width and centred, which is the other
        // half of that. In one-column layout -- which is what a 1600px
        // window gets, since two columns need room for two whole 800px
        // figures -- the box was the full width of the card and Plotly
        // drew its 800px into the left of it, leaving four hundred pixels
        // of white down the right of all ten tiles. `maxWidth` and not a
        // fixed width, and `auto` margins that therefore do nothing below
        // 800px, so the narrow case is exactly as it was: the figure
        // overflows to the right and the wrapper above scrolls to it,
        // rather than being centred and losing its left edge off-screen.
        style={{
          width: "100%", minHeight: 240,
          maxWidth: typeof spec.layout.width === "number"
            ? spec.layout.width : undefined,
          marginInline: "auto",
        }}
        data-figure={name}
      />
      {failed && (
        <p role="alert" style={{
          margin: 0, fontSize: "0.74rem", color: "var(--veda-bad-fg)",
        }}>
          {name} could not be drawn: {failed}
        </p>
      )}
    </div>
  );
}
