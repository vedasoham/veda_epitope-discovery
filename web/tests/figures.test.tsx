/**
 * Step 14, and the claim Phase 4's exit gate makes about it.
 *
 * The gate says the ten figures "restyle client-side with no server round
 * trip". That is a testable statement and these tests are what make it one:
 * `plotly.ts` is mocked, so every spec that would have been drawn is
 * recorded, and a test can change a colour, watch the figure get redrawn
 * with the new colour, and assert that `fetch` was not called in between.
 *
 * Mocking that module and not plotly itself is deliberate. jsdom has no
 * canvas and no layout, so a real `Plotly.react` would either fail or
 * silently draw nothing -- and a test that cannot tell the difference
 * between "drew the right figure" and "drew nothing" is worse than no test.
 * `plotspec.test.ts` covers what the spec says; these cover what the page
 * does with it.
 */

import { fireEvent, render, screen, waitFor, within }
  from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { PlotSpec } from "../src/lib/plotspec";
import { figureBundle, figurePanel } from "./fixtures";
import { Refusal, routes } from "./setup";

/** Every spec handed to Plotly, in order. */
const drawn: { name: string; spec: PlotSpec }[] = [];
const exported: { format: string; size: unknown }[] = [];

vi.mock("../src/lib/plotly", () => ({
  draw: vi.fn(async (el: HTMLElement, spec: PlotSpec) => {
    drawn.push({ name: el.dataset.figure ?? "?", spec });
  }),
  purge: vi.fn(async () => {}),
  toBlob: vi.fn(async (_el: HTMLElement, format: string, size: unknown) => {
    exported.push({ format, size });
    return new Blob([`fake-${format}`], { type: `image/${format}` });
  }),
  toHtml: vi.fn(async () => "<!DOCTYPE html><html></html>"),
  plotly: vi.fn(),
}));

// Imported after the mock, so the component gets the stub.
const { FiguresPanel } = await import("../src/components/FiguresPanel");

const BASE = "/api/projects/p1/figures";

function table(over: Record<string, unknown> = {}) {
  return routes({
    [`GET ${BASE}`]: () => figureBundle(),
    [`GET ${BASE}/saved`]: () => ({ directory: "figures", files: [] }),
    ...over,
  });
}

/** The last spec drawn for one figure. */
function latest(name: string) {
  return drawn.filter((d) => d.name === name).at(-1)!.spec;
}

beforeEach(() => { drawn.length = 0; exported.length = 0; });
afterEach(() => vi.unstubAllGlobals());

// --- the grid ---------------------------------------------------------------

describe("the figure grid", () => {
  it("draws every figure that has data, and says so about the rest",
     async () => {
    table();
    render(<FiguresPanel projectId="p1" />);

    expect(await screen.findByText("Figure 1")).toBeTruthy();
    expect(screen.getByText("Figure 4")).toBeTruthy();
    expect(screen.getByText("Figure 9")).toBeTruthy();

    // A tool that has not run is a tile with a sentence, not an empty
    // chart: an empty chart would read as "ran and found nothing".
    expect(screen.getByText(/the step behind this figure has not run/))
      .toBeTruthy();
    expect(screen.getByText("2 of 3 have data")).toBeTruthy();

    await waitFor(() => expect(drawn.length).toBe(2));
    expect(drawn.map((d) => d.name).sort())
      .toEqual(["fig1_peptide_statistics", "fig4_promiscuous_peptides"]);
  });

  it("hides the unrun figures when asked, and keeps the drawn ones",
     async () => {
    table();
    render(<FiguresPanel projectId="p1" />);
    await screen.findByText("Figure 9");

    await userEvent.click(screen.getByRole("button", { name: /Hide unrun/ }));
    expect(screen.queryByText("Figure 9")).toBeNull();
    expect(screen.getByText("Figure 1")).toBeTruthy();
  });

  it("switches between one and two columns", async () => {
    table();
    render(<FiguresPanel projectId="p1" />);
    const two = await screen.findByRole("button", { name: /2-Col/ });
    const one = screen.getByRole("button", { name: /1-Col/ });

    expect(two.getAttribute("aria-pressed")).toBe("true");
    await userEvent.click(one);
    expect(one.getAttribute("aria-pressed")).toBe("true");
    expect(two.getAttribute("aria-pressed")).toBe("false");
  });
});

// --- the gate ---------------------------------------------------------------

describe("restyling", () => {
  it("changes the figure without asking the server anything", async () => {
    // This is Phase 4's exit gate, as an assertion.
    const { calls } = table();
    render(<FiguresPanel projectId="p1" />);
    await waitFor(() => expect(drawn.length).toBe(2));

    const before = calls.length;
    const pastel = latest("fig1_peptide_statistics");
    expect((pastel.data[0].marker as { color: string[] }).color[0])
      .toBe("#fbb4ae");

    await userEvent.click(
      within(screen.getByText("Figure 1").closest("section")!)
        .getByRole("button", { name: /Customize/ }));
    await userEvent.selectOptions(screen.getByLabelText("Palette"), "veda");

    await waitFor(() => {
      const after = latest("fig1_peptide_statistics");
      expect((after.data[0].marker as { color: string[] }).color[0])
        .toBe("#00796b");
    });

    // The whole point: redrawn, and not one request.
    expect(calls.length).toBe(before);
  });

  it("keeps a per-category override and the numbers it decorates",
     async () => {
    const { calls } = table();
    render(<FiguresPanel projectId="p1" />);
    await waitFor(() => expect(drawn.length).toBe(2));
    const before = calls.length;

    await userEvent.click(
      within(screen.getByText("Figure 1").closest("section")!)
        .getByRole("button", { name: /Customize/ }));

    // A `type="color"` input is not typeable; the browser's own picker
    // fires a change, which is what this stands in for.
    fireEvent.change(screen.getByLabelText("Colour for Validated"),
                     { target: { value: "#123456" } });

    await waitFor(() => {
      const spec = latest("fig1_peptide_statistics");
      const colors = (spec.data[0].marker as { color: string[] }).color;
      // One bar changed; the other kept the colour the palette gave it.
      expect(colors).toEqual(["#fbb4ae", "#123456"]);
      // And the data is untouched -- a restyle must not move a number.
      expect(spec.data[0].y).toEqual([1857, 1815]);
    });
    expect(calls.length).toBe(before);
  });

  it("retitles the figure from the customizer", async () => {
    table();
    render(<FiguresPanel projectId="p1" />);
    await waitFor(() => expect(drawn.length).toBe(2));

    await userEvent.click(
      within(screen.getByText("Figure 1").closest("section")!)
        .getByRole("button", { name: /Customize/ }));
    const title = screen.getByLabelText("Title", { selector: "input" });
    await userEvent.clear(title);
    await userEvent.type(title, "Figure 1");

    await waitFor(() => {
      const spec = latest("fig1_peptide_statistics");
      expect((spec.layout.title as { text: string }).text).toBe("Figure 1");
    });
  });
});

// --- saving into the project -------------------------------------------------

describe("saving a figure", () => {
  it("uploads what the browser rendered, at the export scale", async () => {
    const { calls } = table({
      [`POST ${BASE}/fig1`]: () => ({
        name: "fig1_peptide_statistics_600dpi.png",
        size_bytes: 91234, modified: 1_700_000_000,
      }),
    });
    render(<FiguresPanel projectId="p1" />);
    await waitFor(() => expect(drawn.length).toBe(2));

    const tile = within(screen.getByText("Figure 1").closest("section")!);
    await userEvent.click(tile.getByRole("button", { name: /^PNG/ }));

    await waitFor(() => expect(
      screen.getByText(/Wrote fig1_peptide_statistics_600dpi\.png/))
      .toBeTruthy());

    // 800x600 at scale 6 is 4800x3600: an 8x6 inch figure at 600 DPI. The
    // Streamlit app named its files 600 and rasterised at scale 3.
    expect(exported).toEqual([
      { format: "png", size: { width: 800, height: 600, scale: 6 } }]);

    const post = calls.find((c) => c.method === "POST")!;
    expect(post.path).toBe("/api/projects/p1/figures/fig1");
    expect(post.body).toBeInstanceOf(FormData);
    expect((post.body as FormData).get("file")).toBeInstanceOf(Blob);
  });

  it("names the format in the query, so the server picks the filename",
     async () => {
    const { fetchMock } = table({
      [`POST ${BASE}/fig1`]: () => ({
        name: "fig1_peptide_statistics_600dpi.svg",
        size_bytes: 4096, modified: 1_700_000_000,
      }),
    });
    render(<FiguresPanel projectId="p1" />);
    await waitFor(() => expect(drawn.length).toBe(2));

    await userEvent.click(
      within(screen.getByText("Figure 1").closest("section")!)
        .getByRole("button", { name: /^SVG/ }));

    await waitFor(() => expect(
      fetchMock.mock.calls.map((c) => String(c[0]))
        .some((u) => u.includes("/figures/fig1?format=svg"))).toBe(true));
  });

  it("offers a download once a figure is on disk", async () => {
    table({
      [`GET ${BASE}/saved`]: () => ({
        directory: "figures",
        files: [{ name: "fig1_peptide_statistics_600dpi.png",
                  size_bytes: 91234, modified: 1_700_000_000 }],
      }),
    });
    render(<FiguresPanel projectId="p1" />);

    // By its accessible name, not its title. The title was a tooltip and
    // nothing else, so an icon-only link had no name at all.
    const link = await screen.findByRole("link", {
      name: /Download fig1_peptide_statistics_600dpi\.png/ });
    // An anchor, not a fetch: the browser streams a FileResponse to disk
    // rather than buffering a 600-DPI PNG in the tab.
    expect(link.getAttribute("href")).toBe(
      "/api/projects/p1/figures/files/fig1_peptide_statistics_600dpi.png");
    expect(link.getAttribute("download"))
      .toBe("fig1_peptide_statistics_600dpi.png");
  });

  it("walks every drawn figure for Save all, and skips the unrun one",
     async () => {
    const { calls } = table({
      [`POST ${BASE}/fig1`]: () => ({ name: "a.png", size_bytes: 1,
                                      modified: 1 }),
      [`POST ${BASE}/fig4`]: () => ({ name: "b.png", size_bytes: 1,
                                      modified: 1 }),
    });
    render(<FiguresPanel projectId="p1" />);
    await waitFor(() => expect(drawn.length).toBe(2));

    await userEvent.click(
      screen.getByRole("button", { name: /Save all PNG/ }));

    await waitFor(() => expect(
      screen.getByText(/Saved 2 figures as PNG/)).toBeTruthy());
    const posts = calls.filter((c) => c.method === "POST").map((c) => c.path);
    expect(posts).toEqual(["/api/projects/p1/figures/fig1",
                           "/api/projects/p1/figures/fig4"]);
  });

  it("stops at the first failure and names the figure", async () => {
    table({
      [`POST ${BASE}/fig1`]: () => new Refusal(
        507, "Could not write into figures/: No space left on device"),
    });
    render(<FiguresPanel projectId="p1" />);
    await waitFor(() => expect(drawn.length).toBe(2));

    await userEvent.click(
      screen.getByRole("button", { name: /Save all PNG/ }));

    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain("fig1_peptide_statistics");
    expect(alert.textContent).toContain("No space left on device");
  });
});

// --- what the bundle carries -------------------------------------------------

describe("the bundle", () => {
  it("keeps a restyle across a refresh of the records", async () => {
    // Re-reading the pipeline must not throw away a user's work. Six
    // restyled figures and a refresh used to be six restyled figures gone.
    table();
    render(<FiguresPanel projectId="p1" />);
    await waitFor(() => expect(drawn.length).toBe(2));

    await userEvent.click(
      within(screen.getByText("Figure 1").closest("section")!)
        .getByRole("button", { name: /Customize/ }));
    const title = screen.getByLabelText("Title", { selector: "input" });
    await userEvent.clear(title);
    await userEvent.type(title, "Kept");
    await userEvent.click(screen.getByRole("button", { name: "Close" }));

    await userEvent.click(screen.getByRole("button", { name: /Refresh/ }));

    await waitFor(() => {
      const spec = latest("fig1_peptide_statistics");
      expect((spec.layout.title as { text: string }).text).toBe("Kept");
    });
  });

  it("reports a server refusal rather than an empty page", async () => {
    routes({
      [`GET ${BASE}`]: () => new Refusal(
        404, "No project 'p1'. Open one from the project list."),
      [`GET ${BASE}/saved`]: () => ({ directory: "figures", files: [] }),
    });
    render(<FiguresPanel projectId="p1" />);
    expect((await screen.findByRole("alert")).textContent)
      .toContain("Open one from the project list");
  });

  it("draws a horizontal figure on its own axes", async () => {
    table({
      [`GET ${BASE}`]: () => figureBundle({
        figures: [figurePanel({
          slug: "fig6", number: 6, name: "fig6_antigenic_scores",
          orientation: "h", category_field: "Protein",
          value_field: "Score", sort_by: "Score",
          records: [{ Protein: "B", Score: 0.9 }, { Protein: "A", Score: 0.2 }],
        })],
      }),
    });
    render(<FiguresPanel projectId="p1" />);
    await waitFor(() => expect(drawn.length).toBe(1));

    const spec = latest("fig6_antigenic_scores");
    // Sorted ascending, and the categories on y.
    expect(spec.data[0].y).toEqual(["A", "B"]);
    expect(spec.data[0].x).toEqual([0.2, 0.9]);
  });

  it("lets a figure wider than its tile be scrolled to, not cut off", async () => {
    // A figure is 800 CSS pixels wide because that is the size the export
    // is computed from; a tile in the two-column grid is about 640 at a
    // 1600px window. Without an overflow on the wrapper the right-hand
    // edge -- axis title, last category, legend -- is simply gone, and
    // jsdom has no layout, so this is the only place the rule can be held.
    table({ [`GET ${BASE}`]: () => figureBundle() });
    render(<FiguresPanel projectId="p1" />);
    await waitFor(() => expect(drawn.length).toBeGreaterThan(0));

    const plot = document.querySelector("[data-figure]");
    expect(plot).not.toBeNull();
    const wrapper = plot!.parentElement!;
    expect(wrapper.style.overflowX).toBe("auto");
  });
});
