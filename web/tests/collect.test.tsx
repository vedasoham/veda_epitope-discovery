/**
 * Step 13, the safety intersection, and the two pages that run nothing.
 *
 * What each of these pins is a distinction the Streamlit pages lost:
 *
 *   * a tool that has not run and a tool whose output could not be parsed
 *     are both "no rows", and only one of them is a problem to fix;
 *   * a workbook sheet cut short by Excel's row limit is silent data loss
 *     in a file somebody will cite, so it has to be said out loud;
 *   * the downloads must be anchors against a streaming FileResponse, not
 *     bytes pushed through the page;
 *   * what has been collected is read off the disk, so a refresh does not
 *     lose the download links for files that are sitting right there;
 *   * the safety set is an intersection, and the server distinguishes three
 *     reasons it cannot be built, each with a different next action.
 */

import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ResultsPanel } from "../src/components/ResultsPanel";
import { SafetyCard } from "../src/components/SafetyCard";
import { Step } from "../src/pages/Step";
import { TooltipProvider } from "../src/components/Tooltip";
import { digits, jobState, resultsSummary, safetySummary, stepDetail,
         toolRow } from "./fixtures";
import { FakeEventSource, Refusal, routes } from "./setup";

function show(ui: React.ReactElement) {
  return render(<TooltipProvider>{ui}</TooltipProvider>);
}

beforeEach(() => {
  FakeEventSource.reset();
  vi.stubGlobal("EventSource", FakeEventSource);
});
afterEach(() => vi.unstubAllGlobals());

const RESULTS = "/api/projects/p1/results";
const SAFETY = "/api/projects/p1/filters/safety";

// --- step 13 ----------------------------------------------------------------

describe("the results page", () => {
  it("leads with the three numbers worth knowing", async () => {
    routes({ [`GET ${RESULTS}`]: () => resultsSummary() });
    show(<ResultsPanel projectId="p1" />);

    expect(await screen.findByText("2 / 11")).toBeTruthy();
    expect(screen.getByText(digits(2227))).toBeTruthy();
    expect(screen.getByText("2.1")).toBeTruthy();
    expect(screen.getByText("MB")).toBeTruthy();
  });

  it("lists the tools that have not run rather than omitting them",
     async () => {
    // A table of only the tools that worked cannot tell you that step 9
    // never happened, which is the question being asked.
    routes({ [`GET ${RESULTS}`]: () => resultsSummary() });
    show(<ResultsPanel projectId="p1" />);

    expect(await screen.findByText("ToxinPred")).toBeTruthy();
    expect(screen.getByText("not run")).toBeTruthy();
  });

  it("separates a file it could not parse from one that is not there",
     async () => {
    routes({
      [`GET ${RESULTS}`]: () => resultsSummary({
        rows: [toolRow({
          tool: "DeepTMHMM", found: true, rows: null,
          source: "deeptmhmm/result.json",
          error: "JSONDecodeError: Expecting value: line 1 column 1",
        })],
      }),
    });
    show(<ResultsPanel projectId="p1" />);
    expect(await screen.findByText(/JSONDecodeError/)).toBeTruthy();
  });

  it("collects, and then offers both bundles as streaming downloads",
     async () => {
    let collected = false;
    const { calls } = routes({
      [`GET ${RESULTS}`]: () => resultsSummary({
        on_disk: collected
          ? { n_files: 2, workbook: "veda_all_results.xlsx",
              archive: "veda_results.zip", modified: 1_700_000_000 }
          : null,
      }),
      [`POST ${RESULTS}/collect`]: () => {
        collected = true;
        return {
          files: [{ tool: "DeepLoc 2.0", name: "05_deeploc2.csv", rows: 412 }],
          sheets: [{ name: "05_deeploc2", rows: 412, truncated: false }],
          skipped: [], workbook: "veda_all_results.xlsx",
          archive: "veda_results.zip",
        };
      },
    });
    show(<ResultsPanel projectId="p1" />);
    await screen.findByText("2 / 11");

    await userEvent.click(
      screen.getByRole("button", { name: /Collect results/ }));

    const workbook = await screen.findByText(/Workbook/);
    const anchor = workbook.closest("a")!;
    expect(anchor.getAttribute("href")).toBe(
      "/api/projects/p1/results/files/veda_all_results.xlsx");
    expect(anchor.getAttribute("download")).toBe("veda_all_results.xlsx");

    const zip = screen.getByText(/Zip of CSVs/).closest("a")!;
    expect(zip.getAttribute("href")).toBe(
      "/api/projects/p1/results/files/veda_results.zip");

    // And the summary was re-read, because the folder is the state.
    expect(calls.filter((c) => c.path === RESULTS).length).toBe(2);
  });

  it("says when Excel cut a sheet short", async () => {
    routes({
      [`GET ${RESULTS}`]: () => resultsSummary(),
      [`POST ${RESULTS}/collect`]: () => ({
        files: [], sheets: [{ name: "02_netmhcpan", rows: 1_048_575,
                              truncated: true }],
        skipped: [{ tool: "GibbsCluster", reason: "writes no table" }],
        workbook: "veda_all_results.xlsx", archive: null,
      }),
    });
    show(<ResultsPanel projectId="p1" />);
    await screen.findByText("2 / 11");
    await userEvent.click(
      screen.getByRole("button", { name: /Collect results/ }));

    const status = await screen.findByRole("status");
    expect(status.textContent).toMatch(/was cut to/);
    expect(status.textContent).toMatch(digits(1_048_575));
    expect(status.textContent).toMatch(/skipped GibbsCluster: writes no table/);
  });

  it("offers a per-tool CSV only once it has been collected", async () => {
    routes({
      [`GET ${RESULTS}`]: () => resultsSummary({
        rows: [toolRow({ collected: true })],
        on_disk: { n_files: 1, workbook: null, archive: null,
                   modified: 1_700_000_000 },
      }),
    });
    show(<ResultsPanel projectId="p1" />);

    const link = (await screen.findByText("CSV")).closest("a")!;
    expect(link.getAttribute("href")).toBe(
      "/api/projects/p1/results/files/05_deeploc2.csv");
  });

  it("keeps the explanation out of the way", async () => {
    // It was a permanent paragraph that pushed the table below the fold.
    routes({ [`GET ${RESULTS}`]: () => resultsSummary() });
    show(<ResultsPanel projectId="p1" />);
    await screen.findByText("2 / 11");
    expect(screen.queryByText(/DeepTMHMM result\.json/)).toBeNull();
    // Still reachable, but as a tooltip of a dozen words rather than the
    // eight-line paragraph it used to be.
    const why = screen.getByLabelText(/renamed consistently into results/);
    expect(why).toBeTruthy();
    expect(why.getAttribute("aria-label")!.split(/\s+/).length)
      .toBeLessThanOrEqual(12);
  });

  it("says plainly when there is nothing collected yet", async () => {
    routes({
      [`GET ${RESULTS}`]: () => resultsSummary({ n_found: 0, rows: [] }),
    });
    show(<ResultsPanel projectId="p1" />);
    expect(await screen.findByText(/No tool results in this project yet/))
      .toBeTruthy();
  });
});

// --- the safety intersection -------------------------------------------------

describe("the safety intersection", () => {
  it("draws the two sets and the number in the middle", async () => {
    routes({ [`GET ${SAFETY}`]: () => safetySummary() });
    show(<SafetyCard projectId="p1" />);

    expect(await screen.findByText(
      new RegExp(`${digits(1142).source} passed both`))).toBeTruthy();
    // The picture carries the same three numbers for a screen reader.
    expect(screen.getByRole("img", {
      name: "AlgPred cleared 1204, ToxinPred cleared 1702, 1142 passed both",
    })).toBeTruthy();
    expect(screen.getByText(
      new RegExp(`of ${digits(1815).source} cleared by AlgPred`)))
      .toBeTruthy();
  });

  // The caption sat at `cy + rl + 28` in a box a fixed 148 tall, so it fell
  // outside the viewBox and was clipped whenever the left circle reached
  // full size -- that is, whenever AlgPred cleared at least as many as
  // ToxinPred. The fixture above happens to be the other way round (1204
  // against 1702), which is why every test passed while the number went
  // missing on screen.
  it.each([
    ["AlgPred clears more", 900, 300, 0],
    ["ToxinPred clears more", 300, 900, 0],
    ["both clear the same", 500, 500, 250],
    ["nothing is cleared at all", 0, 0, 0],
  ])("keeps the count inside the picture when %s", async (_name, a, t, both) => {
    routes({ [`GET ${SAFETY}`]: () => safetySummary({
      algpred: { present: true, total: 1000, safe: a,
                 path: "algpred/algpred/algpred_results.csv", error: null },
      toxinpred: { present: true, total: 1000, safe: t,
                   path: "toxinpred/toxinpred/toxinpred_results.csv",
                   error: null },
      both,
    }) });
    show(<SafetyCard projectId="p1" />);

    const svg = await screen.findByRole("img");
    const height = Number(svg.getAttribute("height"));
    const caption = Array.from(svg.querySelectorAll("text"))
      .find((t2) => (t2.textContent ?? "").includes("passed both"));
    expect(caption).toBeTruthy();
    // The baseline, plus room for a descender. Anything past the height is
    // drawn outside the viewBox and simply does not appear.
    const baseline = Number(caption?.getAttribute("y"));
    expect(baseline).toBeLessThanOrEqual(height - 4);

    // And clear of the circles, rather than struck through one of them.
    const lowestEdge = Math.max(...Array.from(svg.querySelectorAll("circle"))
      .map((c) => Number(c.getAttribute("cy")) + Number(c.getAttribute("r"))));
    expect(baseline).toBeGreaterThan(lowestEdge);
  });

  it("will not offer to build what cannot be built", async () => {
    routes({
      [`GET ${SAFETY}`]: () => safetySummary({
        toxinpred: { present: false, total: 0, safe: 0, path: "", error: null },
        both: 0, ready: false,
      }),
    });
    show(<SafetyCard projectId="p1" />);

    const button = await screen.findByRole("button",
                                           { name: /Build the safe peptide/ });
    expect((button as HTMLButtonElement).disabled).toBe(true);
    expect(screen.getByText(/step 9 has not run yet/)).toBeTruthy();
  });

  it("writes the peptides and the proteins they came from", async () => {
    const { calls } = routes({
      [`GET ${SAFETY}`]: () => safetySummary(),
      [`POST ${SAFETY}`]: () => ({
        peptides: { path: "inputs/safe_peptides.fasta", n: 1142,
                    source: "inputs/vaxign_sb_peptides.fasta" },
        proteins: { path: "inputs/safe_proteins.fasta", n: 38,
                    source: "master_proteins.fasta" },
        unresolved: ["PEPTIDE_X"],
      }),
    });
    show(<SafetyCard projectId="p1" />);
    await screen.findByText(
      new RegExp(`${digits(1142).source} passed both`));

    await userEvent.click(
      screen.getByRole("button", { name: /Build the safe peptide/ }));

    const written = await screen.findByRole("status");
    expect(written.textContent).toMatch(
      new RegExp(`Wrote ${digits(1142).source} peptides to`));
    expect(written.textContent).toMatch(/38 proteins they came from/);
    // A cleared peptide missing from the source FASTA is left out, and
    // leaving something out silently is how a count stops adding up.
    expect(written.textContent).toMatch(/1 cleared peptides were not in/);
    expect(calls.filter((c) => c.method === "POST").length).toBe(1);
  });

  it("shows the server's reason when the intersection is empty", async () => {
    routes({
      [`GET ${SAFETY}`]: () => safetySummary(),
      [`POST ${SAFETY}`]: () => new Refusal(
        422, "No peptide was called both non-allergenic and non-toxic. "
             + "AlgPred cleared 4 of 1815, ToxinPred 1702, and the two do "
             + "not overlap."),
    });
    show(<SafetyCard projectId="p1" />);
    await screen.findByText(
      new RegExp(`${digits(1142).source} passed both`));
    await userEvent.click(
      screen.getByRole("button", { name: /Build the safe peptide/ }));

    expect((await screen.findByRole("alert")).textContent)
      .toContain("the two do not overlap");
  });

  it("warns that building again overwrites what is there", async () => {
    routes({
      [`GET ${SAFETY}`]: () => safetySummary({
        existing: { path: "inputs/safe_peptides.fasta", n_peptides: 900,
                    modified: 1_700_000_000 },
      }),
    });
    show(<SafetyCard projectId="p1" />);
    expect(await screen.findByText(/already holds 900 peptides/)).toBeTruthy();
  });
});

// --- the two pages that run nothing ------------------------------------------

describe("a view page", () => {
  it("offers no Run button, because the server would refuse one",
     async () => {
    routes({
      "GET /api/projects/p1/steps/results": () => stepDetail({
        key: "results", label: "13. Results", tool: "Results", kind: "view",
        blurb: "Every tool's main results file.", inputs: [],
        chosen_input: "", chosen_input_exists: false, min_len: null,
        length_note: null, next_step: "14. Publication Figures",
      }),
      "GET /api/projects/p1/steps/results/state": () => jobState(),
      [`GET ${RESULTS}`]: () => resultsSummary(),
    });
    show(<Step projectId="p1" stepKey="results" onProgressed={() => {}} />);

    await waitFor(() => expect(screen.getByText("13. Results")).toBeTruthy());
    expect(screen.queryByRole("button", { name: /Run/ })).toBeNull();
    expect(await screen.findByText("2 / 11")).toBeTruthy();
  });

  it("puts the safety card on the step that first needs the file",
     async () => {
    routes({
      "GET /api/projects/p1/steps/il2pred": () => stepDetail({
        key: "il2pred", label: "10. IL2Pred", tool: "IL2Pred", kind: "tool",
        min_len: null, length_note: null, filters_input: true,
      }),
      "GET /api/projects/p1/steps/il2pred/state": () => jobState(),
      "GET /api/projects/p1/steps/il2pred/length": () => new Refusal(
        404, "10. IL2Pred has no input to measure yet."),
      [`GET ${SAFETY}`]: () => safetySummary(),
    });
    show(<Step projectId="p1" stepKey="il2pred" onProgressed={() => {}} />);

    expect(await screen.findByText("Safe peptides: AlgPred ∩ ToxinPred"))
      .toBeTruthy();
    expect(screen.getByRole("button", { name: /Run IL2Pred/ })).toBeTruthy();
  });
});
