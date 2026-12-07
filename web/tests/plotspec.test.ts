/**
 * The ten figures' construction, as arithmetic rather than as a picture.
 *
 * These figures go into papers, so the things most worth pinning are the
 * ones a screenshot would not show: which rows a capped figure keeps, which
 * way a sorted one points, and that the export size and the DPI in the
 * filename agree.
 */

import { describe, expect, it } from "vitest";

import {
  BROKEN_Y_MIN_SPREAD, buildSpec, colorsFor, configFor, exportPixels, rowsFor,
} from "../src/lib/plotspec";
import type { FigureExport, FigureOptions, FigurePanel } from "../src/lib/types";

const bundle: FigureExport = {
  dpi: 600, scale: 6, base_dpi: 100, theme: "simple_white",
  font_family: "Arial", formats: ["html", "png", "svg"],
  palettes: {
    pastel1: ["#fbb4ae", "#b3cde3", "#ccebc5"],
    "pastel1+set3": ["#fbb4ae", "#b3cde3", "#ccebc5", "#8dd3c7"],
  },
};

const defaults: FigureOptions = {
  title: "Peptide Statistics", x_title: "Category", y_title: "Peptide Count",
  font_size: 14, bar_width: 0.6, width: 800, height: 600,
  x_grid: true, y_grid: true, label_position: "inside", legend: false,
  broken_y: false, palette: "pastel1", colors: [], max_bars: null,
};

function panel(over: Partial<FigurePanel> = {}): FigurePanel {
  return {
    slug: "fig1", number: 1, name: "fig1_peptide_statistics",
    category_field: "Category", value_field: "Count",
    orientation: "v", sort_by: null,
    filenames: {
      png: "fig1_peptide_statistics_600dpi.png",
      svg: "fig1_peptide_statistics_600dpi.svg",
      html: "fig1_peptide_statistics.html",
    },
    defaults,
    records: [{ Category: "Uploaded", Count: 1369 },
              { Category: "Validated", Count: 45 }],
    has_data: true,
    saved: [],
    ...over,
  };
}

const options = (over: Partial<FigureOptions> = {}) =>
  ({ ...defaults, ...over });

// --- the bars themselves ----------------------------------------------------

describe("a vertical bar figure", () => {
  it("puts the categories on x and the counts on y", () => {
    const spec = buildSpec(panel(), options(), bundle);
    expect(spec.data).toHaveLength(1);
    expect(spec.data[0].x).toEqual(["Uploaded", "Validated"]);
    expect(spec.data[0].y).toEqual([1369, 45]);
    expect(spec.data[0].orientation).toBe("v");
  });

  it("carries the publication theme and font, not a chart default", () => {
    const spec = buildSpec(panel(), options(), bundle);
    expect(spec.layout.template).toBe("simple_white");
    expect(spec.layout.font).toEqual({
      family: "Arial", size: 14, color: "black" });
  });

  it("labels each bar with its own value", () => {
    const spec = buildSpec(panel(), options(), bundle);
    expect(spec.data[0].text).toEqual(["1369", "45"]);
    expect(spec.data[0].textposition).toBe("inside");
  });

  it("drops the labels entirely rather than drawing empty ones", () => {
    const spec = buildSpec(panel(), options({ label_position: "none" }),
                           bundle);
    expect(spec.data[0].text).toBeUndefined();
    expect(spec.data[0].textposition).toBeUndefined();
  });
});

describe("a horizontal bar figure", () => {
  it("swaps the axes, so the peptide names are readable", () => {
    const spec = buildSpec(
      panel({
        slug: "fig4", orientation: "h",
        category_field: "Peptide", value_field: "Allele_Count",
        records: [{ Peptide: "ACDEFGHIK", Allele_Count: 3 },
                  { Peptide: "MNPQRSTVWY", Allele_Count: 7 }],
      }),
      options(), bundle);
    expect(spec.data[0].y).toEqual(["ACDEFGHIK", "MNPQRSTVWY"]);
    expect(spec.data[0].x).toEqual([3, 7]);
    expect(spec.data[0].orientation).toBe("h");
  });
});

// --- which rows, and in what order ------------------------------------------

describe("choosing the rows", () => {
  it("keeps the last N, because those are the promiscuous ones", () => {
    // Figure 4's records arrive in ascending allele count. Taking the first
    // 50 of 3,000 would show the fifty least interesting peptides.
    const records = Array.from({ length: 10 }, (_, i) =>
      ({ Peptide: `p${i}`, Allele_Count: i }));
    const rows = rowsFor(
      panel({ category_field: "Peptide", value_field: "Allele_Count",
              records }),
      options({ max_bars: 3 }));
    expect(rows.map((r) => r.Allele_Count)).toEqual([7, 8, 9]);
  });

  it("leaves the rows alone when there are fewer than the cap", () => {
    const rows = rowsFor(panel(), options({ max_bars: 50 }));
    expect(rows).toHaveLength(2);
  });

  it("sorts ascending when the figure says to, lowest first", () => {
    const rows = rowsFor(
      panel({
        slug: "fig6", sort_by: "Antigenic_Score",
        category_field: "Peptide", value_field: "Antigenic_Score",
        records: [{ Peptide: "a", Antigenic_Score: 0.9 },
                  { Peptide: "b", Antigenic_Score: 0.1 },
                  { Peptide: "c", Antigenic_Score: 0.5 }],
      }),
      options());
    expect(rows.map((r) => r.Peptide)).toEqual(["b", "c", "a"]);
  });

  it("does not mutate the records it was given", () => {
    const base = panel({ sort_by: "Count" });
    const before = [...base.records];
    rowsFor(base, options({ max_bars: 1 }));
    expect(base.records).toEqual(before);
  });
});

// --- colour -----------------------------------------------------------------

describe("colour", () => {
  it("cycles the named palette when a figure has no fixed colours", () => {
    const colors = colorsFor(options({ palette: "pastel1" }), bundle, 5);
    expect(colors).toEqual(["#fbb4ae", "#b3cde3", "#ccebc5",
                            "#fbb4ae", "#b3cde3"]);
  });

  it("prefers the figure's own colours over the palette", () => {
    // Figure 3's four binding classes each mean something, so they are
    // fixed rather than taking the next four pastels.
    const colors = colorsFor(
      options({ colors: ["#AED6F1", "#F5B7B1"] }), bundle, 4);
    expect(colors).toEqual(["#AED6F1", "#F5B7B1", "#AED6F1", "#F5B7B1"]);
  });

  it("switching palette recolours the bars and moves no numbers", () => {
    // Four bars, because the two palettes share their first three colours
    // and only diverge once the shorter one has to wrap.
    const four = panel({
      records: [1, 2, 3, 4].map((n) => ({ Category: `c${n}`, Count: n })),
    });
    const before = buildSpec(four, options(), bundle);
    const after = buildSpec(four, options({ palette: "pastel1+set3" }),
                            bundle);
    expect(before.data[0].marker).toEqual({
      color: ["#fbb4ae", "#b3cde3", "#ccebc5", "#fbb4ae"] });
    expect(after.data[0].marker).toEqual({
      color: ["#fbb4ae", "#b3cde3", "#ccebc5", "#8dd3c7"] });
    expect(after.data[0].y).toEqual(before.data[0].y);
  });

  it("an unknown palette leaves the bars uncoloured rather than crashing",
     () => {
    expect(colorsFor(options({ palette: "nope" }), bundle, 3)).toBeUndefined();
  });
});

// --- the broken axis --------------------------------------------------------

describe("the broken y axis", () => {
  it("draws the same bars twice, in two stacked subplots", () => {
    const spec = buildSpec(panel(), options({ broken_y: true }), bundle);
    expect(spec.data).toHaveLength(2);
    expect(spec.data[0].y).toEqual(spec.data[1].y);
    expect(spec.data[0].yaxis).toBe("y");
    expect(spec.data[1].yaxis).toBe("y2");
  });

  it("ranges the top around the maximum and the bottom around the minimum",
     () => {
    const spec = buildSpec(panel(), options({ broken_y: true }), bundle);
    const upper = spec.layout.yaxis as { range: number[] };
    const lower = spec.layout.yaxis2 as { range: number[] };
    expect(upper.range[0]).toBeCloseTo(1369 * 0.95);
    expect(upper.range[1]).toBeCloseTo(1369 * 1.05);
    expect(lower.range).toEqual([0, 45 * 2.5]);
  });

  it("marks the break, so nobody reads it as a continuous axis", () => {
    const spec = buildSpec(panel(), options({ broken_y: true }), bundle);
    const notes = spec.layout.annotations as { text: string }[];
    expect(notes[0].text).toBe("///");
  });

  it("is ignored when the spread is too small to need it", () => {
    const spec = buildSpec(
      panel({ records: [{ Category: "a", Count: 100 },
                        { Category: "b", Count: 120 }] }),
      options({ broken_y: true }), bundle);
    expect(120 - 100).toBeLessThan(BROKEN_Y_MIN_SPREAD);
    expect(spec.data).toHaveLength(1);
  });

  it("is ignored for a horizontal figure, where it would mean nothing", () => {
    const spec = buildSpec(panel({ orientation: "h" }),
                           options({ broken_y: true }), bundle);
    expect(spec.data).toHaveLength(1);
  });
});

// --- export -----------------------------------------------------------------

describe("export", () => {
  it("names the file after this figure, not after all of them", () => {
    // One shared config in the Streamlit app hardcoded the filename
    // "publication_figure", so all ten downloads overwrote each other.
    const config = configFor(panel(), options(), bundle) as
      { toImageButtonOptions: { filename: string } };
    expect(config.toImageButtonOptions.filename)
      .toBe("fig1_peptide_statistics");
  });

  it("exports at the size the figure is set to", () => {
    // The same shared config hardcoded 800x600, so a figure resized to
    // 1200x900 still downloaded at 800x600.
    const config = configFor(panel(), options({ width: 1200, height: 900 }),
                             bundle) as
      { toImageButtonOptions: { width: number; height: number;
                                scale: number } };
    expect(config.toImageButtonOptions.width).toBe(1200);
    expect(config.toImageButtonOptions.height).toBe(900);
    expect(config.toImageButtonOptions.scale).toBe(6);
  });

  it("reports the pixels a 600 DPI export actually lands at", () => {
    const px = exportPixels(options(), bundle);
    expect(px).toEqual({ width: 4800, height: 3600, inches: "8×6" });
  });

  it("hides the pan and lasso tools, which do nothing for a bar chart",
     () => {
    const config = configFor(panel(), options(), bundle) as
      { modeBarButtonsToRemove: string[]; displaylogo: boolean };
    expect(config.modeBarButtonsToRemove).toContain("lasso2d");
    expect(config.displaylogo).toBe(false);
  });
});

// --- the gate's own claim ---------------------------------------------------

describe("restyling", () => {
  it("is a pure function of records and options", () => {
    // The exit gate: "restyle client-side with no server round trip". If
    // this needed anything but its arguments it could not be called here.
    const first = buildSpec(panel(), options(), bundle);
    const restyled = buildSpec(panel(), options({
      title: "A new title", font_size: 20, bar_width: 0.9,
      colors: ["#112233"], label_position: "outside",
      x_grid: false, width: 1600,
    }), bundle);

    expect(restyled.layout.title).toEqual({ text: "A new title" });
    expect((restyled.layout.font as { size: number }).size).toBe(20);
    expect(restyled.data[0].marker).toEqual({ color: ["#112233", "#112233"] });
    expect(restyled.data[0].textposition).toBe("outside");
    expect((restyled.layout.xaxis as { showgrid: boolean }).showgrid)
      .toBe(false);
    expect(restyled.layout.width).toBe(1600);
    // The numbers never moved.
    expect(restyled.data[0].y).toEqual(first.data[0].y);
  });

  it("is stable: the same inputs give the same spec", () => {
    expect(buildSpec(panel(), options(), bundle))
      .toEqual(buildSpec(panel(), options(), bundle));
  });
});
