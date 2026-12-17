/**
 * Step 1's two ways in: Browse, and the schema panel beside it.
 *
 * Both exist because of the same gap. A new project's folder is empty, so
 * the dropdown is empty, so the panel said "Nothing to work from yet" and
 * offered nothing that could change it -- and the file a user then found
 * for themselves was refused at Run, minutes later, for a column spelled
 * differently.
 */

import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { StepRunner } from "../src/components/StepRunner";
import { TooltipProvider } from "../src/components/Tooltip";
import { jobState, param, stepDetail } from "./fixtures";
import { FakeEventSource, Refusal, routes } from "./setup";

function show(ui: React.ReactElement) {
  return render(<TooltipProvider>{ui}</TooltipProvider>);
}

beforeEach(() => {
  FakeEventSource.reset();
  vi.stubGlobal("EventSource", FakeEventSource);
});

afterEach(() => {
  vi.unstubAllGlobals();
});

const RULES = {
  required: [
    { name: "Peptide Sequence", match: "exact",
      note: "The peptide, in one-letter codes." },
    { name: "Protein", match: "contains",
      note: "Any column whose name contains “protein”." },
  ],
  optional: [
    { name: "Prev AA", match: "exact", note: "One amino acid, or “-”." },
    { name: "Charges", match: "exact", note: "A number, or several." },
  ],
  notes: ["Capitalisation is ignored; the words are not. A column named "
          + "something else has to be renamed to the name here."],
};

const OPTIONS = {
  candidates: [],
  suffixes: [".tsv", ".xlsx", ".csv", ".fasta", ".fa", ".faa"],
  species: [{ code: "HUMAN", label: "Human (HUMAN)" }],
  column_rules: RULES,
};

/** Step 1, as the server describes it. */
function uploadStep(over = {}) {
  return stepDetail({
    key: "upload",
    label: "1. Upload & Filter",
    tool: "Upload & Filter",
    kind: "upload",
    blurb: "Bring in proteins, pick keywords, and write the peptide file.",
    input_label: "Select input file",
    inputs: [],
    chosen_input: null,
    chosen_input_exists: false,
    filters_input: false,
    length_note: null,
    params: [
      param({
        name: "mode", kind: "select", label: "What kind of file",
        default: "fragpipe",
        options: [
          { value: "fragpipe", label: "FragPipe export (TSV, XLSX, CSV)" },
          { value: "fasta", label: "Protein FASTA" },
        ],
      }),
    ],
    defaults: { mode: "fragpipe" },
    ...over,
  });
}

function stubOptions(over = {}) {
  return routes({
    "GET /api/projects/p1/steps/upload/options": () => ({
      ...OPTIONS, ...over,
    }),
  });
}

describe("getting a file into an empty project", () => {
  it("offers a browse button, not only a dropdown of nothing", async () => {
    stubOptions();
    const detail = uploadStep();
    show(<StepRunner detail={detail} state={detail.state}
                     onChanged={() => {}} />);
    expect(await screen.findByLabelText("Browse\u2026")).toBeTruthy();
  });

  it("does not tell the first step to wait for an earlier one", () => {
    // "once an earlier step has produced one", printed on step 1, where
    // there is no earlier step: a wait that was never going to end. The
    // server's gate says what step 1 is actually waiting for, and the
    // Browse button that ends it sits between the two.
    stubOptions();
    const detail = uploadStep({
      state: jobState({
        step_key: "upload",
        gate_reason: "Nothing to work from yet. Upload a FragPipe export "
                     + "or a protein FASTA, or point this step at one "
                     + "already in the project folder.",
      }),
    });
    show(<StepRunner detail={detail} state={detail.state}
                     onChanged={() => {}} />);
    expect(screen.queryByText(/earlier step has produced one/)).toBeNull();
    expect(screen.getByText(/Upload a FragPipe export/)).toBeTruthy();
  });

  it("still says it on a step that really is waiting for an earlier one",
     () => {
    const detail = stepDetail({ inputs: [], chosen_input: null });
    show(<StepRunner detail={detail} state={detail.state}
                     onChanged={() => {}} />);
    expect(screen.getByText(/earlier step has produced one/)).toBeTruthy();
  });

  it("still offers browse once the folder has something in it", async () => {
    // A second export, or the right one after the wrong one.
    stubOptions({ candidates: ["export.tsv"] });
    const detail = uploadStep({ inputs: ["export.tsv"] });
    show(<StepRunner detail={detail} state={detail.state}
                     onChanged={() => {}} />);
    expect(await screen.findByLabelText("Browse\u2026")).toBeTruthy();
    expect(screen.getByLabelText("Select input file")).toBeTruthy();
  });

  it("accepts the suffixes the server named, not a list of its own",
     async () => {
    stubOptions();
    const detail = uploadStep();
    const { container } = show(
      <StepRunner detail={detail} state={detail.state} onChanged={() => {}} />);
    await waitFor(() => {
      const picker = container.querySelector("input[type=file]");
      expect(picker?.getAttribute("accept")).toBe(
        ".tsv,.xlsx,.csv,.fasta,.fa,.faa");
    });
  });

  it("sends the chosen file to the project, and selects what it sent",
     async () => {
    const seen: { body: FormData }[] = [];
    routes({
      "GET /api/projects/p1/steps/upload/options": () => OPTIONS,
      "POST /api/projects/p1/steps/upload/file": ({ body }) => {
        seen.push({ body: body as unknown as FormData });
        return {
          name: "export.tsv", path: "/p/export.tsv",
          size_bytes: 2048, mode: "fragpipe",
        };
      },
    });
    let reloaded = 0;
    const detail = uploadStep({ inputs: ["export.tsv"] });
    show(<StepRunner detail={detail} state={detail.state}
                     onChanged={() => { reloaded += 1; }} />);
    await userEvent.upload(
      await screen.findByText("Browse\u2026"),
      new File(["Peptide Sequence\tProtein\n"], "export.tsv",
               { type: "text/tab-separated-values" }));

    await waitFor(() => expect(seen.length).toBe(1));
    // The shell is told, because the dropdown is built from the step
    // detail and the folder has just changed.
    await waitFor(() => expect(reloaded).toBeGreaterThan(0));
    const select = screen.getByLabelText(
      "Select input file") as HTMLSelectElement;
    await waitFor(() => expect(select.value).toBe("export.tsv"));
  });

  it("says why a refused file was refused, in the server's words",
     async () => {
    // The refusal that cannot be caught by the file dialog's own filter:
    // the project's folder moved or was unmounted since it was opened.
    routes({
      "GET /api/projects/p1/steps/upload/options": () => OPTIONS,
      "POST /api/projects/p1/steps/upload/file": () => new Refusal(
        409, "This project's folder is missing. Use Locate to point it at "
             + "where the data is now."),
    });
    const detail = uploadStep();
    show(<StepRunner detail={detail} state={detail.state}
                     onChanged={() => {}} />);
    await userEvent.upload(
      await screen.findByText("Browse\u2026"),
      new File(["x"], "export.tsv",
               { type: "text/tab-separated-values" }));
    expect(await screen.findByText(/folder is missing/)).toBeTruthy();
  });

  it("does not even offer a file the step cannot read", async () => {
    // The accept list is the first refusal, and the cheapest: a file the
    // dialog will not return is one the server never has to reject and
    // the user never has to wait on.
    const { calls } = routes({
      "GET /api/projects/p1/steps/upload/options": () => OPTIONS,
      "POST /api/projects/p1/steps/upload/file": () => ({
        name: "notes.md", path: "/p/notes.md", size_bytes: 1, mode: null,
      }),
    });
    const detail = uploadStep();
    show(<StepRunner detail={detail} state={detail.state}
                     onChanged={() => {}} />);
    await userEvent.upload(
      await screen.findByText("Browse\u2026"),
      new File(["x"], "notes.md", { type: "text/markdown" }));
    expect(calls.filter((c) => c.method === "POST")).toEqual([]);
  });

  it("leaves the other thirteen steps alone", async () => {
    // The options endpoint is step 1's. A panel that asked for it on
    // every step would be a request per step change for an answer twelve
    // of them cannot use.
    const { fetchMock } = routes({
      "GET /api/projects/p1/steps/upload/options": () => OPTIONS,
    });
    const detail = stepDetail();
    show(<StepRunner detail={detail} state={detail.state}
                     onChanged={() => {}} />);
    expect(screen.queryByText(/Browse/)).toBeNull();
    const asked = fetchMock.mock.calls.filter(
      (c) => String(c[0]).includes("upload/options"));
    expect(asked.length).toBe(0);
  });
});

describe("what a FragPipe export has to contain", () => {
  it("names the required columns beside the file kind", async () => {
    stubOptions();
    const detail = uploadStep();
    show(<StepRunner detail={detail} state={detail.state}
                     onChanged={() => {}} />);
    const guide = await screen.findByLabelText("Required columns");
    expect(guide.textContent).toContain("Peptide Sequence");
    expect(guide.textContent).toContain("Protein");
  });

  it("says a loosely matched column is loosely matched", async () => {
    // Told "Protein" exactly, somebody renames a perfectly good
    // "Protein ID" column.
    stubOptions();
    const detail = uploadStep();
    show(<StepRunner detail={detail} state={detail.state}
                     onChanged={() => {}} />);
    const guide = await screen.findByLabelText("Required columns");
    expect(guide.textContent).toMatch(/any name containing it/);
  });

  it("says to rename a column rather than leaving that to be guessed",
     async () => {
    stubOptions();
    const detail = uploadStep();
    show(<StepRunner detail={detail} state={detail.state}
                     onChanged={() => {}} />);
    const guide = await screen.findByLabelText("Required columns");
    expect(guide.textContent).toMatch(/renamed/);
  });

  it("lists the optional columns separately from the required ones",
     async () => {
    stubOptions();
    const detail = uploadStep();
    show(<StepRunner detail={detail} state={detail.state}
                     onChanged={() => {}} />);
    const guide = await screen.findByLabelText("Required columns");
    expect(guide.textContent).toMatch(/Read when present/);
    expect(guide.textContent).toContain("Charges");
  });

  it("is not shown for a FASTA, which has no columns at all", async () => {
    stubOptions();
    const detail = uploadStep();
    show(<StepRunner detail={detail} state={detail.state}
                     onChanged={() => {}} />);
    await screen.findByLabelText("Required columns");
    await userEvent.selectOptions(
      screen.getByLabelText("What kind of file"), "fasta");
    expect(screen.queryByLabelText("Required columns")).toBeNull();
  });

  it("is not shown on a step that takes no uploaded file", () => {
    stubOptions();
    const detail = stepDetail();
    show(<StepRunner detail={detail} state={detail.state}
                     onChanged={() => {}} />);
    expect(screen.queryByLabelText("Required columns")).toBeNull();
  });

  it("draws nothing rather than a guess when the server cannot say",
     async () => {
    routes({
      "GET /api/projects/p1/steps/upload/options": () => new Refusal(
        500, "No."),
    });
    const detail = uploadStep();
    show(<StepRunner detail={detail} state={detail.state}
                     onChanged={() => {}} />);
    expect(await screen.findByLabelText("Browse\u2026")).toBeTruthy();
    expect(screen.queryByLabelText("Required columns")).toBeNull();
  });
});

describe("while a run is going", () => {
  it("does not let a file be swapped under a running step", async () => {
    stubOptions();
    const detail = uploadStep({
      state: jobState({ step_key: "upload", status: "running" }),
    });
    const { container } = show(
      <StepRunner detail={detail}
                  state={jobState({ step_key: "upload", status: "running" })}
                  onChanged={() => {}} />);
    await waitFor(() => {
      const picker = container.querySelector(
        "input[type=file]") as HTMLInputElement;
      expect(picker.disabled).toBe(true);
    });
  });
});
