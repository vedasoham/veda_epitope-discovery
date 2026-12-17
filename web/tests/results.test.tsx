/**
 * The three result views, and the distinctions they exist to preserve.
 *
 * Each of these tests corresponds to something the Streamlit pages got
 * wrong or could not say:
 *
 *   * an empty table and a still-building index look identical and mean
 *     opposite things, so `indexing` is shown as itself;
 *   * four zeros from "nothing bound" and four zeros from "nothing could be
 *     read" need different sentences, so `source` is on screen;
 *   * a filter that overwrites six files that nine steps read must be
 *     previewable without being pressed;
 *   * `written: false` from the SB extraction is an answer, not an error.
 */

import { fireEvent, render, screen, waitFor, within }
  from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { AntigenPanel } from "../src/components/AntigenPanel";
import { FilterBuilder } from "../src/components/FilterBuilder";
import { GibbsResults } from "../src/components/GibbsResults";
import { MhcResults } from "../src/components/MhcResults";
import { mhcSummary } from "./fixtures";
import { FakeEventSource, Refusal, routes } from "./setup";

beforeEach(() => {
  FakeEventSource.reset();
  vi.stubGlobal("EventSource", FakeEventSource);
});
afterEach(() => vi.unstubAllGlobals());

const RESULTS = "/api/projects/p1/steps/netmhciipan/results";

function page(over: Record<string, unknown> = {}) {
  return {
    total: 143782, matched: 1324, offset: 0, limit: 100,
    columns: ["protein_id", "peptide", "allele", "affinity", "rank", "level"],
    rows: [{
      protein_id: "P0DQD2", peptide: "AQVSRAWNVL", allele: "DRB1_0101",
      affinity: 12.5, rank: 0.1, level: "SB",
    }],
    indexing: false,
    ...over,
  };
}

const NO_FACETS = { levels: [], alleles: [], n_proteins: 0, n_peptides: 0 };

// --- the MHC table ----------------------------------------------------------

describe("the binding table", () => {
  it("says the index is building rather than showing an empty table", async () => {
    // These two states look identical and mean opposite things.
    routes({
      [`GET ${RESULTS}/summary`]: () => mhcSummary(),
      [`GET ${RESULTS}`]: () => page({ indexing: true, rows: [], matched: 0 }),
      [`GET ${RESULTS}/facets`]: () => NO_FACETS,
    });
    render(<MhcResults projectId="p1" stepKey="netmhciipan" />);
    await waitFor(() => expect(screen.getByText(/Indexing the results/))
      .toBeTruthy());
  });

  it("asks again until the index is ready, then shows the rows", async () => {
    let built = false;
    routes({
      [`GET ${RESULTS}/summary`]: () => mhcSummary(),
      [`GET ${RESULTS}`]: () => {
        const out = built ? page() : page({ indexing: true, rows: [] });
        built = true;
        return out;
      },
      [`GET ${RESULTS}/facets`]: () => NO_FACETS,
    });
    render(<MhcResults projectId="p1" stepKey="netmhciipan" />);
    await waitFor(() => expect(screen.getByText("AQVSRAWNVL")).toBeTruthy(),
                  { timeout: 3000 });
  });

  it("says what its numbers are of when a filter is narrowing them", async () => {
    routes({
      [`GET ${RESULTS}/summary`]: () => mhcSummary(),
      [`GET ${RESULTS}`]: () => page(),
      [`GET ${RESULTS}/facets`]: () => NO_FACETS,
    });
    const { container } = render(
      <MhcResults projectId="p1" stepKey="netmhciipan" />);
    // Two things make a literal wrong here. The range is assembled from
    // several spans, so a single-element matcher cannot see it; and the
    // counts are grouped by the reader's own locale, which on this
    // project's machines renders 143782 as "1,43,782". See format.count.
    await waitFor(() => expect(container.textContent).toMatch(
      /1.100 of [\d,]+ matched, [\d,]+ in all/));
  });

  it("reports the cutoffs the levels came from", async () => {
    // Class I's thresholds applied to class II silently demote binders, so
    // the numbers on screen say which thresholds produced them.
    routes({
      [`GET ${RESULTS}/summary`]: () => mhcSummary({
        cutoffs: { strong: 1.0, weak: 5.0 },
      }),
      [`GET ${RESULTS}`]: () => page(),
      [`GET ${RESULTS}/facets`]: () => NO_FACETS,
    });
    render(<MhcResults projectId="p1" stepKey="netmhciipan" />);
    await waitFor(() => expect(screen.getByText(/%rank ≤ 1/)).toBeTruthy());
  });

  it("distinguishes a zero that means nothing was read", async () => {
    routes({
      [`GET ${RESULTS}/summary`]: () => mhcSummary({
        source: "none", n_peptides: 0, n_sb: 0, n_wb: 0, n_nb: 0,
        n_sb_events: null, n_wb_events: null,
        pct_sb: 0, pct_wb: 0, pct_nb: 0,
      }),
      [`GET ${RESULTS}`]: () => page({ total: 0, matched: 0, rows: [] }),
      [`GET ${RESULTS}/facets`]: () => NO_FACETS,
    });
    render(<MhcResults projectId="p1" stepKey="netmhciipan" />);
    await waitFor(() => expect(
      screen.getByText(/not .nothing bound./)).toBeTruthy());
  });

  it("separates peptides from prediction events", async () => {
    // 45 peptides are strong binders; there are 1,324 strong-binding
    // peptide-allele pairs. Reporting one number as the other is the
    // easiest way to overstate a result by thirty times.
    routes({
      [`GET ${RESULTS}/summary`]: () => mhcSummary(),
      [`GET ${RESULTS}`]: () => page(),
      [`GET ${RESULTS}/facets`]: () => NO_FACETS,
    });
    render(<MhcResults projectId="p1" stepKey="netmhciipan" />);
    await waitFor(() => expect(screen.getByText("45")).toBeTruthy());
    expect(screen.getByText(/1,324 events/)).toBeTruthy();
  });

  it("asks the server to filter rather than filtering the page it has", async () => {
    const { calls } = routes({
      [`GET ${RESULTS}/summary`]: () => mhcSummary(),
      [`GET ${RESULTS}`]: () => page(),
      [`GET ${RESULTS}/facets`]: () => ({
        levels: [{ name: "SB", count: 1324 }], alleles: [],
        n_proteins: 2, n_peptides: 1815,
      }),
    });
    render(<MhcResults projectId="p1" stepKey="netmhciipan" />);
    await waitFor(() => expect(screen.getByText("AQVSRAWNVL")).toBeTruthy());
    await userEvent.selectOptions(screen.getByLabelText("Binding level"), "SB");
    await waitFor(() => {
      const asked = calls.filter((c) => c.path === RESULTS);
      expect(asked.length).toBeGreaterThan(1);
    });
  });
});

// --- GibbsCluster -----------------------------------------------------------

const GIBBS = "/api/projects/p1/steps/gibbscluster";

describe("the clustering view", () => {
  it("offers every solution, not only the one the tool liked", async () => {
    routes({
      [`GET ${GIBBS}/solutions`]: () => ({
        solutions: [1, 2, 3, 4, 5].map((g) => ({
          name: `gibbs.${g}g.ds.out`, groups: g,
        })),
      }),
      [`GET ${GIBBS}/logos`]: () => ({
        solution: null, solutions: [], images: [],
      }),
      [`GET ${GIBBS}/solutions/gibbs.1g.ds.out`]: () => ({
        name: "gibbs.1g.ds.out", groups: 1, total: 1, offset: 0, limit: 200,
        columns: ["Gn", "Sequence"], rows: [{ Gn: 0, Sequence: "AQVSRAWNVL" }],
      }),
    });
    render(<GibbsResults projectId="p1" stepKey="gibbscluster" />);
    const select = await waitFor(() =>
      screen.getByLabelText("Clustering solution"));
    expect([...(select as HTMLSelectElement).options].map((o) => o.text))
      .toEqual(["1 cluster", "2 clusters", "3 clusters", "4 clusters",
                "5 clusters"]);
  });

  it("shows the documented columns, not pandas' integers", async () => {
    routes({
      [`GET ${GIBBS}/solutions`]: () => ({
        solutions: [{ name: "gibbs.3g.ds.out", groups: 3 }],
      }),
      [`GET ${GIBBS}/logos`]: () => ({
        solution: null, solutions: [], images: [],
      }),
      [`GET ${GIBBS}/solutions/gibbs.3g.ds.out`]: () => ({
        name: "gibbs.3g.ds.out", groups: 3, total: 1322, offset: 0,
        limit: 200,
        columns: ["Gn", "Num", "Sequence", "Core", "cScore"],
        rows: [{ Gn: 0, Num: 0, Sequence: "AQVSRAWNVL",
                 Core: "AQVSRAWNV", cScore: 2.431 }],
      }),
    });
    render(<GibbsResults projectId="p1" stepKey="gibbscluster" />);
    await waitFor(() => expect(screen.getByText("cScore")).toBeTruthy());
    expect(screen.queryByText("23")).toBeNull();
  });

  it("explains an empty logo folder instead of showing a broken image", async () => {
    // Every run before the Seq2Logo path was fixed left one empty. A
    // missing picture must not read as a failed run.
    routes({
      [`GET ${GIBBS}/solutions`]: () => ({
        solutions: [{ name: "gibbs.1g.ds.out", groups: 1 }],
      }),
      [`GET ${GIBBS}/logos`]: () => ({
        solution: null, solutions: ["gibbs.1g.ds.out"], images: [],
      }),
      [`GET ${GIBBS}/solutions/gibbs.1g.ds.out`]: () => ({
        name: "gibbs.1g.ds.out", groups: 1, total: 0, offset: 0, limit: 200,
        columns: [], rows: [],
      }),
    });
    render(<GibbsResults projectId="p1" stepKey="gibbscluster" />);
    await waitFor(() => expect(
      screen.getByText(/left no logos on disk/)).toBeTruthy());
    expect(screen.queryByRole("img")).toBeNull();
  });

  it("labels each logo with its cluster and its solution's size", async () => {
    // "Cluster 1" alone names three different motifs in a run that tried
    // one, two and three clusters.
    routes({
      [`GET ${GIBBS}/solutions`]: () => ({
        solutions: [{ name: "gibbs.2g.ds.out", groups: 2 }],
      }),
      [`GET ${GIBBS}/logos`]: () => ({
        solution: "gibbs.2g.ds.out", solutions: ["gibbs.2g.ds.out"],
        images: [1, 2].map((c) => ({
          name: `gibbs.2g_group${c}-001.png`,
          solution: "gibbs.2g.ds.out", groups: 2, cluster: c,
          url: `${GIBBS}/logos/gibbs.2g_group${c}-001.png`,
          size_bytes: 4096,
        })),
      }),
      [`GET ${GIBBS}/solutions/gibbs.2g.ds.out`]: () => ({
        name: "gibbs.2g.ds.out", groups: 2, total: 0, offset: 0, limit: 200,
        columns: [], rows: [],
      }),
    });
    render(<GibbsResults projectId="p1" stepKey="gibbscluster" />);
    await waitFor(() => expect(
      screen.getByAltText("Sequence logo for cluster 1 of 2")).toBeTruthy());
    expect(screen.getByText("Cluster 1 of 2")).toBeTruthy();
    expect(screen.getByText("Cluster 2 of 2")).toBeTruthy();
  });

  it("draws the indel columns as none, not as minus ninety-nine", async () => {
    // GibbsCluster writes -99 in IP, IL, DP and DL when the alignment has
    // no insertion and no deletion, which is every run this app makes --
    // it passes no indel flags. Four numeric columns, all large and
    // negative, sat beside Self and cScore, which are real scores.
    routes({
      [`GET ${GIBBS}/solutions`]: () => ({
        solutions: [{ name: "gibbs.1g.ds.out", groups: 1 }],
      }),
      [`GET ${GIBBS}/logos`]: () => ({ solution: null, solutions: [], images: [] }),
      [`GET ${GIBBS}/solutions/gibbs.1g.ds.out`]: () => ({
        name: "gibbs.1g.ds.out", groups: 1, total: 1, offset: 0, limit: 200,
        columns: ["Sequence", "IP", "IL", "DP", "DL", "cScore"],
        rows: [{ Sequence: "ACDEFGHIK", IP: -99, IL: -99, DP: -99, DL: -99,
                 cScore: -99 }],
      }),
    });
    render(<GibbsResults projectId="p1" stepKey="gibbscluster" />);
    await waitFor(() => expect(screen.getByText("ACDEFGHIK")).toBeTruthy());

    const cells = [...document.querySelectorAll("tbody td")]
      .map((td) => td.textContent);
    // Four of the five -99s are the indel columns and read as none.
    expect(cells.filter((c) => c === "\u2014")).toHaveLength(4);
    // cScore is a real score. A -99 there is a number and stays one.
    expect(cells[cells.length - 1]).toBe("-99");
  });

  it("says what the tool wrote, rather than quietly hiding it", async () => {
    // Drawing "—" without a word of explanation replaces one puzzle with
    // another: the reader cannot tell a column the tool left empty from
    // one this page decided not to show.
    routes({
      [`GET ${GIBBS}/solutions`]: () => ({
        solutions: [{ name: "gibbs.1g.ds.out", groups: 1 }],
      }),
      [`GET ${GIBBS}/logos`]: () => ({ solution: null, solutions: [], images: [] }),
      [`GET ${GIBBS}/solutions/gibbs.1g.ds.out`]: () => ({
        name: "gibbs.1g.ds.out", groups: 1, total: 1, offset: 0, limit: 200,
        columns: ["Sequence", "IP", "IL", "DP", "DL"],
        rows: [{ Sequence: "ACDEFGHIK", IP: -99, IL: -99, DP: -99, DL: -99 }],
      }),
    });
    render(<GibbsResults projectId="p1" stepKey="gibbscluster" />);
    await waitFor(() => expect(screen.getByText("ACDEFGHIK")).toBeTruthy());
    expect(screen.getByText(/insertion's and a deletion's position/)).toBeTruthy();
    expect(screen.getByText(/−99/)).toBeTruthy();
  });

  it("asks for the chosen solution's logos, not the whole folder", async () => {
    const asked: string[] = [];
    routes({
      [`GET ${GIBBS}/solutions`]: () => ({
        solutions: [{ name: "gibbs.1g.ds.out", groups: 1 },
                    { name: "gibbs.3g.ds.out", groups: 3 }],
      }),
      [`GET ${GIBBS}/logos`]: ({ url }) => {
        asked.push(url.searchParams.get("solution") ?? "");
        return { solution: null, solutions: [], images: [] };
      },
      [`GET ${GIBBS}/solutions/gibbs.1g.ds.out`]: () => ({
        name: "gibbs.1g.ds.out", groups: 1, total: 0, offset: 0, limit: 200,
        columns: [], rows: [],
      }),
      [`GET ${GIBBS}/solutions/gibbs.3g.ds.out`]: () => ({
        name: "gibbs.3g.ds.out", groups: 3, total: 0, offset: 0, limit: 200,
        columns: [], rows: [],
      }),
    });
    render(<GibbsResults projectId="p1" stepKey="gibbscluster" />);
    await waitFor(() => expect(asked).toEqual(["gibbs.1g.ds.out"]));
    const select = screen.getByLabelText("Clustering solution");
    fireEvent.change(select, { target: { value: "gibbs.3g.ds.out" } });
    await waitFor(() => expect(asked).toEqual(["gibbs.1g.ds.out",
                                               "gibbs.3g.ds.out"]));
  });
});

// --- the filter builder -----------------------------------------------------

const FILTER = "/api/projects/p1/filters/mhc";

const FILTER_STATE = {
  sources: [
    { source: "NetMHCpan", path: "/p/netmhcpan/netmhc_results.json",
      present: true },
    { source: "NetMHCIIpan", path: "/p/netmhciipan/netmhc_results.json",
      present: true },
  ],
  sets: {}, summary_csv: null, recorded: null,
};

type Queries = { getByRole: (role: string, opts?: object) => HTMLElement };

const button = (q: Queries, name: string | RegExp) =>
  q.getByRole("button", { name }) as HTMLButtonElement;

const box = (q: Queries, name: string | RegExp) =>
  q.getByRole("checkbox", { name }) as HTMLInputElement;

describe("the filter builder", () => {
  it("previews without writing anything", async () => {
    const { calls } = routes({
      [`GET ${FILTER}`]: () => FILTER_STATE,
      [`GET ${FILTER}/summary`]: () => new Refusal(404, "No summary yet."),
      [`POST ${FILTER}/preview`]: () => ({
        sources_read: ["netmhcpan/netmhc_results.json"], warnings: [],
        n_peptides_scanned: 1815, n_selected: 213,
        peptides: { SB: 45, WB: 155, NB: 1802 },
        ladder: [1, 2, 3].map((t) => ({
          threshold: t, peptides: { SB: 46 - t * 10, WB: 100, NB: 0 },
        })),
      }),
    });
    render(<FilterBuilder projectId="p1" />);
    await waitFor(() => expect(screen.getByText("NetMHCpan")).toBeTruthy());
    await userEvent.click(screen.getByRole("button", { name: "Preview" }));
    await waitFor(() => expect(
      screen.getByText(/Would select 213 of 1,815 peptides/)).toBeTruthy());
    // The only write would be a POST to the bare filter path.
    expect(calls.filter((c) => c.method === "POST" && c.path === FILTER))
      .toEqual([]);
  });

  it("warns that Build overwrites the sets that are already there", async () => {
    routes({
      [`GET ${FILTER}`]: () => ({
        ...FILTER_STATE,
        sets: {
          SB_peptides: { path: "/p/inputs/SB_peptides.fasta", present: true,
                         n_records: 45 },
          SB_proteins: { path: "/p/inputs/SB_proteins.fasta", present: true,
                         n_records: 9 },
        },
      }),
      [`GET ${FILTER}/summary`]: () => new Refusal(404, "No summary yet."),
    });
    render(<FilterBuilder projectId="p1" />);
    await waitFor(() => expect(
      screen.getByText(/overwrites 2 existing files/)).toBeTruthy());
  });

  it("shows the server's refusal when nothing matched", async () => {
    routes({
      [`GET ${FILTER}`]: () => FILTER_STATE,
      [`GET ${FILTER}/summary`]: () => new Refusal(404, "No summary yet."),
      [`POST ${FILTER}/preview`]: () =>
        new Refusal(422, "No peptides matched the selected criteria."),
    });
    render(<FilterBuilder projectId="p1" />);
    await waitFor(() => expect(screen.getByText("NetMHCpan")).toBeTruthy());
    await userEvent.click(screen.getByRole("button", { name: "Preview" }));
    await waitFor(() => expect(
      screen.getByText("No peptides matched the selected criteria."))
      .toBeTruthy());
  });

  it("names a source that has no results rather than ignoring it", async () => {
    routes({
      [`GET ${FILTER}`]: () => ({
        ...FILTER_STATE,
        sources: [
          { source: "NetMHCpan", path: "/p/a.json", present: false },
          { source: "NetMHCIIpan", path: "/p/b.json", present: true },
        ],
      }),
      [`GET ${FILTER}/summary`]: () => new Refusal(404, "No summary yet."),
    });
    render(<FilterBuilder projectId="p1" />);
    await waitFor(() => expect(
      screen.getByText("no results on disk")).toBeTruthy());
  });

  it("fills and empties a list in one click", async () => {
    // The same pair as the allele picker, on the lists that decide which
    // predictions the sets are built from. Everything after step 5 reads
    // those files, so a list quietly left empty is nine steps running on
    // nothing.
    routes({
      [`GET ${FILTER}`]: () => FILTER_STATE,
      [`GET ${FILTER}/summary`]: () => new Refusal(404, "No summary yet."),
    });
    render(<FilterBuilder projectId="p1" />);
    await waitFor(() => expect(screen.getByText("NetMHCpan")).toBeTruthy());
    const levels = within(
      screen.getByRole("group", { name: /Write sets for/ }));

    // All three start ticked, so there is nothing to select all of.
    expect(button(levels, "Select all 3").disabled).toBe(true);

    await userEvent.click(
      levels.getByRole("button", { name: "Clear selection" }));
    await waitFor(() => expect(
      box(levels, "Strong binders").checked).toBe(false));
    // Nothing left to clear, so the button that would do nothing is gone.
    expect(levels.queryByRole("button", { name: "Clear selection" }))
      .toBeNull();

    await userEvent.click(levels.getByRole("button", { name: "Select all 3" }));
    await waitFor(() => expect(
      box(levels, "Non-binders").checked).toBe(true));
  });

  it("keeps Preview and Build refused while a list is empty", async () => {
    // Clearing is now one click, so the state where the panel can do
    // nothing is one click away and has to stay visibly refused.
    routes({
      [`GET ${FILTER}`]: () => FILTER_STATE,
      [`GET ${FILTER}/summary`]: () => new Refusal(404, "No summary yet."),
    });
    render(<FilterBuilder projectId="p1" />);
    await waitFor(() => expect(screen.getByText("NetMHCpan")).toBeTruthy());
    const sources = within(
      screen.getByRole("group", { name: /Read predictions from/ }));
    await userEvent.click(
      sources.getByRole("button", { name: "Clear selection" }));
    await waitFor(() => expect(
      button(screen, "Preview").disabled).toBe(true));
    expect(button(screen, "Build the sets").disabled).toBe(true);
  });

  it("selects a source with no results rather than skipping it", async () => {
    // The default ticks only what is on disk. "Select all" means all, and
    // the warning beside the absent one is what says so -- silently
    // leaving it out would make the button's count a lie.
    routes({
      [`GET ${FILTER}`]: () => ({
        ...FILTER_STATE,
        sources: [
          { source: "NetMHCpan", path: "/p/a.json", present: false },
          { source: "NetMHCIIpan", path: "/p/b.json", present: true },
        ],
      }),
      [`GET ${FILTER}/summary`]: () => new Refusal(404, "No summary yet."),
    });
    render(<FilterBuilder projectId="p1" />);
    const sources = within(await screen.findByRole(
      "group", { name: /Read predictions from/ }));
    await userEvent.click(
      sources.getByRole("button", { name: "Select all 2" }));
    await waitFor(() => expect(
      box(sources, /NetMHCpan/).checked).toBe(true));
    expect(screen.getByText("no results on disk")).toBeTruthy();
  });

  it("reports what the build wrote", async () => {
    routes({
      [`GET ${FILTER}`]: () => FILTER_STATE,
      [`GET ${FILTER}/summary`]: () => new Refusal(404, "No summary yet."),
      [`POST ${FILTER}`]: () => ({
        sources_read: ["netmhcpan/netmhc_results.json"], warnings: [],
        peptides: { SB: 45, WB: 155, NB: 1802 },
        proteins: { SB: 9, WB: 21, NB: 180 },
        summary_csv: "/p/inputs/mhc_filtered_summary.csv",
        written: {},
      }),
    });
    render(<FilterBuilder projectId="p1" />);
    await waitFor(() => expect(screen.getByText("NetMHCpan")).toBeTruthy());
    await userEvent.click(
      screen.getByRole("button", { name: "Build the sets" }));
    await waitFor(() => expect(screen.getByText("Written.")).toBeTruthy());
    expect(screen.getByText(/inputs\/SB_peptides.fasta \(45\)/)).toBeTruthy();
  });
});

// --- Vaxign-ML --------------------------------------------------------------

const ANTIGENS = "/api/projects/p1/steps/vaxign_ml/antigens";

describe("the antigen panel", () => {
  it("names the protective proteins", async () => {
    routes({
      [`GET ${ANTIGENS}`]: () => ({
        n_candidates: 21, n_protective: 2,
        protective: ["P0DQD2", "Q9HTH1"], source: "results", note: null,
      }),
    });
    render(<AntigenPanel projectId="p1" />);
    await waitFor(() => expect(screen.getByText("P0DQD2")).toBeTruthy());
    expect(screen.getByText("Q9HTH1")).toBeTruthy();
  });

  it("says nothing has run rather than showing zeros", async () => {
    routes({
      [`GET ${ANTIGENS}`]: () => ({
        n_candidates: 0, n_protective: 0, protective: [], source: "none",
        note: null,
      }),
    });
    render(<AntigenPanel projectId="p1" />);
    await waitFor(() => expect(
      screen.getByText(/No Vaxign-ML results on disk yet/)).toBeTruthy());
  });

  it("treats an extraction that wrote nothing as an answer, not an error", async () => {
    routes({
      [`GET ${ANTIGENS}`]: () => ({
        n_candidates: 21, n_protective: 2, protective: ["P0DQD2", "Q9HTH1"],
        source: "results", note: null,
      }),
      [`POST ${ANTIGENS}/extract`]: () => ({
        n_protective: 2, n_extracted: 0,
        path: "/p/inputs/vaxign_sb_peptides.fasta", written: false,
        note: "None of the strong-binding peptides come from those proteins, "
            + "so no file was written.",
      }),
    });
    render(<AntigenPanel projectId="p1" />);
    await waitFor(() => expect(screen.getByText("P0DQD2")).toBeTruthy());
    await userEvent.click(
      screen.getByRole("button", { name: "Extract SB peptides" }));
    await waitFor(() => expect(
      screen.getByText(/None of the strong-binding peptides/)).toBeTruthy());
    // Reported, but not as a failure.
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("will not offer to extract when nothing was protective", async () => {
    routes({
      [`GET ${ANTIGENS}`]: () => ({
        n_candidates: 21, n_protective: 0, protective: [],
        source: "results", note: null,
      }),
    });
    render(<AntigenPanel projectId="p1" />);
    const button = await waitFor(() =>
      screen.getByRole("button", { name: "Extract SB peptides" }));
    expect((button as HTMLButtonElement).disabled).toBe(true);
  });
});

describe("the promiscuity table", () => {
  const SUMMARY = {
    total: 2353, offset: 0, limit: 25,
    columns: ["S.No.", "Peptide", "UniProt_ID", "Header_Accession",
              "Entry_Name", "Gene", "Protein_Description", "FASTA_Header",
              "N_Source_Proteins", "Binding_Levels", "SB_Allele_Count",
              "SB_Allele_List", "WB_Allele_Count", "WB_Allele_List",
              "NB_Allele_Count", "NB_Allele_List"],
    rows: [{
      "S.No.": 1, Peptide: "FPIPFSTRL", UniProt_ID: "SYN0005",
      Header_Accession: null, Entry_Name: "LPPX_SYNTH", Gene: null,
      Protein_Description: "Lipoprotein X", FASTA_Header: "sp|SYN0005|LPPX",
      N_Source_Proteins: 1, Binding_Levels: "SB, WB",
      SB_Allele_Count: 1, SB_Allele_List: "H-2-Ld",
      WB_Allele_Count: 5, WB_Allele_List: "H-2-Db, H-2-Dd",
      NB_Allele_Count: 0, NB_Allele_List: null,
    }],
  };

  it("shows the counts the table is named after", async () => {
    // It used to show the CSV's first eight columns, which stop one short
    // of every number that makes a peptide promiscuous.
    routes({
      [`GET ${FILTER}`]: () => FILTER_STATE,
      [`GET ${FILTER}/summary`]: () => SUMMARY,
    });
    render(<FilterBuilder projectId="p1" />);
    await waitFor(() => expect(
      screen.getByText("Most promiscuous peptides")).toBeTruthy());
    expect(screen.getByRole("columnheader",
                            { name: "SB_Allele_Count" })).toBeTruthy();
    expect(screen.getByRole("columnheader",
                            { name: "Binding_Levels" })).toBeTruthy();
    expect(screen.getByText("SB, WB")).toBeTruthy();
  });

  it("leaves the allele lists to the CSV it points at", async () => {
    // Hundreds of characters wide, and the caption names the file.
    routes({
      [`GET ${FILTER}`]: () => FILTER_STATE,
      [`GET ${FILTER}/summary`]: () => SUMMARY,
    });
    render(<FilterBuilder projectId="p1" />);
    await waitFor(() => expect(
      screen.getByText("Most promiscuous peptides")).toBeTruthy());
    expect(screen.queryByRole("columnheader",
                              { name: "SB_Allele_List" })).toBeNull();
  });

  it("falls back to what a summary it does not recognise has", async () => {
    routes({
      [`GET ${FILTER}`]: () => FILTER_STATE,
      [`GET ${FILTER}/summary`]: () => ({
        total: 1, offset: 0, limit: 25,
        columns: ["seq", "n"], rows: [{ seq: "AAA", n: 3 }],
      }),
    });
    render(<FilterBuilder projectId="p1" />);
    await waitFor(() => expect(
      screen.getByText("Most promiscuous peptides")).toBeTruthy());
    expect(screen.getByRole("columnheader", { name: "seq" })).toBeTruthy();
    expect(screen.getByText("AAA")).toBeTruthy();
  });
});

describe("which clustering solution the tool preferred", () => {
  const stub = (solutions: unknown[]) => routes({
    [`GET ${GIBBS}/solutions`]: () => ({ solutions }),
    [`GET ${GIBBS}/logos`]: () => ({
      solution: null, solutions: [], images: [],
    }),
    [`GET ${GIBBS}/solutions/gibbs.1g.ds.out`]: () => ({
      name: "gibbs.1g.ds.out", groups: 1, total: 1, offset: 0, limit: 200,
      columns: ["Gn", "Sequence"], rows: [{ Gn: 0, Sequence: "AQVSRAWNVL" }],
    }),
    [`GET ${GIBBS}/solutions/gibbs.2g.ds.out`]: () => ({
      name: "gibbs.2g.ds.out", groups: 2, total: 1, offset: 0, limit: 200,
      columns: ["Gn", "Sequence"], rows: [{ Gn: 1, Sequence: "AQVSRAWNVL" }],
    }),
  });

  it("says which one it scored highest, and what it scored", async () => {
    // The picker opened on "1 cluster" because 1 sorts first, with the
    // run's own ranking sitting unread in images/.
    stub([
      { name: "gibbs.1g.ds.out", groups: 1, kld: 5.077758, best: false },
      { name: "gibbs.2g.ds.out", groups: 2, kld: 5.129349, best: true },
      { name: "gibbs.3g.ds.out", groups: 3, kld: 4.617097, best: false },
    ]);
    render(<GibbsResults projectId="p1" stepKey="gibbscluster" />);
    const select = await waitFor(() =>
      screen.getByLabelText("Clustering solution")) as HTMLSelectElement;
    expect([...select.options].map((o) => o.text)).toEqual([
      "1 cluster — KLD 5.08",
      "2 clusters — KLD 5.13, the tool's best",
      "3 clusters — KLD 4.62",
    ]);
  });

  it("opens on the one it scored highest, not on the first", async () => {
    // The run is spread over a range of group counts so that the KLD can
    // choose between them; opening on 1 cluster threw that choice away.
    stub([
      { name: "gibbs.1g.ds.out", groups: 1, kld: 5.077758, best: false },
      { name: "gibbs.2g.ds.out", groups: 2, kld: 5.129349, best: true },
    ]);
    render(<GibbsResults projectId="p1" stepKey="gibbscluster" />);
    const select = await waitFor(() =>
      screen.getByLabelText("Clustering solution")) as HTMLSelectElement;
    expect(select.value).toBe("gibbs.2g.ds.out");
  });

  it("falls back to the first when the run ranked nothing", async () => {
    stub([
      { name: "gibbs.1g.ds.out", groups: 1, kld: null, best: false },
      { name: "gibbs.2g.ds.out", groups: 2, kld: null, best: false },
    ]);
    render(<GibbsResults projectId="p1" stepKey="gibbscluster" />);
    const select = await waitFor(() =>
      screen.getByLabelText("Clustering solution")) as HTMLSelectElement;
    expect(select.value).toBe("gibbs.1g.ds.out");
  });

  it("names the solutions plainly when the run left no ranking", async () => {
    stub([
      { name: "gibbs.1g.ds.out", groups: 1, kld: null, best: false },
      { name: "gibbs.2g.ds.out", groups: 2, kld: null, best: false },
    ]);
    render(<GibbsResults projectId="p1" stepKey="gibbscluster" />);
    const select = await waitFor(() =>
      screen.getByLabelText("Clustering solution")) as HTMLSelectElement;
    expect([...select.options].map((o) => o.text))
      .toEqual(["1 cluster", "2 clusters"]);
  });
});

describe("what the three binding levels mean", () => {
  it("says on the panel that the sets overlap", async () => {
    // "Non-binders: 13,128 of 13,150" reads as a result until you know it
    // counts peptides that failed against at least one allele.
    routes({
      [`GET ${FILTER}`]: () => FILTER_STATE,
      [`GET ${FILTER}/summary`]: () => new Refusal(404, "No summary yet."),
    });
    render(<FilterBuilder projectId="p1" />);
    await waitFor(() => expect(screen.getByText("NetMHCpan")).toBeTruthy());
    expect(screen.getByText(/the three sets overlap/)).toBeTruthy();
    expect(screen.getByText(/failed against/)).toBeTruthy();
  });
});
