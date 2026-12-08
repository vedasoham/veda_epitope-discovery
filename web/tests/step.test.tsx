/**
 * The step panel: the controls every step shares.
 *
 * The thing most worth testing here is the gate. `gate_reason` is a sentence
 * the server wrote, and it has to arrive on screen as the server wrote it --
 * a client that paraphrases ends up with two explanations that drift, and
 * the server's is the one that knows why. The disabled button is a
 * courtesy; the server refuses too, which is what a test for the refusal
 * path checks.
 */

import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { StepRunner } from "../src/components/StepRunner";
import { Step } from "../src/pages/Step";
import { TooltipProvider } from "../src/components/Tooltip";
import { jobState, mhcSummary, param, stepDetail } from "./fixtures";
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

/**
 * Pick the input file, as a user now has to.
 *
 * Nothing is selected when a step panel opens -- see the note on `input` in
 * StepRunner. So every test that reaches the Run button has to choose first,
 * exactly like the person does, which is also what makes these tests fail if
 * the auto-selection ever comes back.
 */
async function chooseInput(name: string) {
  await userEvent.selectOptions(
    screen.getByLabelText("Select input peptides"), name);
}

// --- the gate ---------------------------------------------------------------

describe("the gate", () => {
  it("shows the server's sentence, not a paraphrase of it", () => {
    const detail = stepDetail({
      state: jobState({ gate_reason: "Choose at least one allele." }),
    });
    show(<StepRunner detail={detail} state={detail.state} onChanged={() => {}} />);
    expect(screen.getByText("Choose at least one allele.")).toBeTruthy();
  });

  it("disables Run while there is a reason not to", () => {
    const detail = stepDetail({
      state: jobState({ gate_reason: "Choose at least one allele." }),
    });
    show(<StepRunner detail={detail} state={detail.state} onChanged={() => {}} />);
    const button = screen.getByRole("button", { name: /Run NetMHCpan/ });
    expect((button as HTMLButtonElement).disabled).toBe(true);
  });

  it("enables Run once the reason is gone and an input is chosen",
     async () => {
    const detail = stepDetail();
    show(<StepRunner detail={detail} state={detail.state} onChanged={() => {}} />);
    await chooseInput("peptide.fasta");
    const button = screen.getByRole("button", { name: /Run NetMHCpan/ });
    expect((button as HTMLButtonElement).disabled).toBe(false);
  });

  it("shows the server's refusal when a run is rejected anyway", async () => {
    // The disabled button is a courtesy; this is the control. A client that
    // got the gate logic wrong must still not be able to start a run, and
    // the person must be told why in the server's words.
    routes({
      "POST /api/projects/p1/steps/netmhcpan/run": () =>
        new Refusal(422, "peptide.fasta has no sequences of 8 or more."),
    });
    const detail = stepDetail();
    show(<StepRunner detail={detail} state={detail.state} onChanged={() => {}} />);
    await chooseInput("peptide.fasta");
    await userEvent.click(screen.getByRole("button", { name: /Run NetMHCpan/ }));
    await waitFor(() => {
      expect(screen.getByText(
        "peptide.fasta has no sequences of 8 or more.")).toBeTruthy();
    });
  });
});

// --- the input --------------------------------------------------------------

describe("the input", () => {
  it("offers what the server offered and nothing else", () => {
    const detail = stepDetail({
      inputs: ["inputs/SB_peptides.fasta", "peptide.fasta"],
      chosen_input: "inputs/SB_peptides.fasta",
    });
    show(<StepRunner detail={detail} state={detail.state} onChanged={() => {}} />);
    const select = screen.getByLabelText("Select input peptides") as HTMLSelectElement;
    // The empty first option is the placeholder, not a file.
    expect([...select.options].map((o) => o.value)).toEqual([
      "", "inputs/SB_peptides.fasta", "peptide.fasta"]);
  });

  it("chooses nothing, even when the server names a preference", () => {
    // Several of these steps accept four different peptide sets, and running
    // the wrong one does not look like an error: it is a table of plausible
    // numbers about the wrong peptides. So the panel opens with no file
    // selected and the server's preference is not applied behind the user.
    const detail = stepDetail({
      inputs: ["inputs/SB_peptides.fasta", "peptide.fasta"],
      chosen_input: "inputs/SB_peptides.fasta",
    });
    show(<StepRunner detail={detail} state={detail.state} onChanged={() => {}} />);
    const select = screen.getByLabelText("Select input peptides") as HTMLSelectElement;
    expect(select.value).toBe("");
  });

  it("will not run until a file has been chosen", async () => {
    const detail = stepDetail({
      inputs: ["inputs/SB_peptides.fasta", "peptide.fasta"],
      chosen_input: "inputs/SB_peptides.fasta",
    });
    show(<StepRunner detail={detail} state={detail.state} onChanged={() => {}} />);
    const button = screen.getByRole("button", { name: /Run NetMHCpan/ });
    expect((button as HTMLButtonElement).disabled).toBe(true);
    expect(button.getAttribute("title")).toBe("Choose an input file first.");

    await chooseInput("peptide.fasta");
    expect((button as HTMLButtonElement).disabled).toBe(false);
  });

  it("sends the file that was chosen, not the one the server preferred",
     async () => {
    const { calls } = routes({
      "POST /api/projects/p1/steps/netmhcpan/run": () => jobState(),
    });
    const detail = stepDetail({
      inputs: ["inputs/SB_peptides.fasta", "peptide.fasta"],
      chosen_input: "inputs/SB_peptides.fasta",
    });
    show(<StepRunner detail={detail} state={detail.state} onChanged={() => {}} />);
    await chooseInput("peptide.fasta");
    await userEvent.click(screen.getByRole("button", { name: /Run NetMHCpan/ }));
    await waitFor(() => expect(calls.length).toBe(1));
    expect(calls[0].body.input).toBe("peptide.fasta");
  });

  it("still runs a step that has no input to choose", async () => {
    // Step 1 is handed an upload; gating it on a selection it cannot make
    // would be a button that never enables.
    const { calls } = routes({
      "POST /api/projects/p1/steps/netmhcpan/run": () => jobState(),
    });
    const detail = stepDetail({ inputs: [], chosen_input: "" });
    show(<StepRunner detail={detail} state={detail.state} onChanged={() => {}} />);
    const button = screen.getByRole("button", { name: /Run NetMHCpan/ });
    expect((button as HTMLButtonElement).disabled).toBe(false);
    await userEvent.click(button);
    await waitFor(() => expect(calls.length).toBe(1));
    expect(calls[0].body.input).toBeNull();
  });

  it("sends back a name from that list, never a path it built", async () => {
    const { calls } = routes({
      "POST /api/projects/p1/steps/netmhcpan/run": () => jobState(),
    });
    const detail = stepDetail({ inputs: ["peptide.fasta"] });
    show(<StepRunner detail={detail} state={detail.state} onChanged={() => {}} />);
    await chooseInput("peptide.fasta");
    await userEvent.click(screen.getByRole("button", { name: /Run NetMHCpan/ }));
    await waitFor(() => expect(calls.length).toBe(1));
    expect(calls[0].body.input).toBe("peptide.fasta");
  });

  it("says so plainly when there is nothing to work from", () => {
    const detail = stepDetail({ inputs: [], chosen_input: "" });
    show(<StepRunner detail={detail} state={detail.state} onChanged={() => {}} />);
    expect(screen.getByText(/Nothing to work from yet/)).toBeTruthy();
  });

  it("reports how many sequences are the wrong length before running",
     async () => {
    routes({
      "GET /api/projects/p1/steps/netmhcpan/length": () => ({
        input_file: "peptide.fasta", min_len: 8, max_len: null,
        total: 1857, kept: 1815, too_short: 42, too_long: 0,
      }),
    });
    const detail = stepDetail();
    show(<StepRunner detail={detail} state={detail.state} onChanged={() => {}} />);
    expect(await screen.findByText(/1,815/)).toBeTruthy();
    expect(screen.getByText(/42 too short/)).toBeTruthy();
    expect(screen.getByText("≥ 8 aa")).toBeTruthy();
  });

  it("asks again with the window when that parameter is the minimum",
     async () => {
    // IL4Pred drops a whole file over one 23-mer and IFNEpitope cannot score
    // a peptide shorter than its scan window, so the number on screen has to
    // follow the slider rather than the step's declared floor.
    const { fetchMock } = routes({
      "GET /api/projects/p1/steps/ifnepitope/length": ({ url }) => ({
        input_file: "safe_peptides.fasta",
        min_len: Number(url.searchParams.get("min_len") ?? 8),
        max_len: null, total: 20,
        kept: url.searchParams.get("min_len") === "15" ? 4 : 20,
        too_short: url.searchParams.get("min_len") === "15" ? 16 : 0,
        too_long: 0,
      }),
    });
    const detail = stepDetail({
      key: "ifnepitope", label: "12. IFNEpitope", tool: "IFNEpitope",
      kind: "tool", min_len: null, min_len_param: "window",
      inputs: ["inputs/safe_peptides.fasta"],
      chosen_input: "inputs/safe_peptides.fasta",
      defaults: { window: 8 },
      params: [param({
        name: "window", kind: "slider", label: "Window length",
        default: 8, minimum: 8, maximum: 20, step: 1,
      })],
    });
    show(<StepRunner detail={detail} state={detail.state} onChanged={() => {}} />);
    // The badge follows the chosen input, so there has to be one. Nothing is
    // selected until the user selects it.
    await userEvent.selectOptions(
      screen.getByLabelText("Select input peptides"),
      "inputs/safe_peptides.fasta");
    expect(await screen.findByText("20")).toBeTruthy();

    fireEvent.change(screen.getByRole("slider"), { target: { value: "15" } });
    await waitFor(() => expect(screen.getByText("4")).toBeTruthy());
    expect(screen.getByText(/16 too short/)).toBeTruthy();
    const asked = fetchMock.mock.calls.map((c) => String(c[0]));
    expect(asked.at(-1)).toContain("min_len=15");
    // And the input it is pointed at, so a badge cannot describe one file
    // while the run reads another.
    expect(asked.at(-1)).toContain("input=inputs%2Fsafe_peptides.fasta");
  });
});

// --- the parameters ---------------------------------------------------------

describe("the parameters", () => {
  it("renders each control from the kind the server gave it", () => {
    const detail = stepDetail({
      params: [
        param({ name: "length", kind: "slider", label: "Peptide length",
                default: 9, minimum: 8, maximum: 14 }),
        param({ name: "threads", kind: "int", label: "Threads", default: 4 }),
        // The server's own shape: objects, not pairs. A fixture that used
        // pairs is why every dropdown in the app rendered blank for two
        // phases without a test noticing.
        param({ name: "model", kind: "select", label: "Model",
                default: "Fast",
                options: [{ value: "Fast", label: "High-throughput (fast)" },
                          { value: "Accurate", label: "High-quality (slow)" }] }),
        param({ name: "plot", kind: "bool", label: "Make plots",
                default: false }),
      ],
      defaults: { length: 9, threads: 4, model: "Fast", plot: false },
    });
    show(<StepRunner detail={detail} state={detail.state} onChanged={() => {}} />);
    expect((screen.getByLabelText("Peptide length") as HTMLInputElement).type)
      .toBe("range");
    expect(screen.getByLabelText("Model").tagName).toBe("SELECT");
    expect((screen.getByLabelText("Make plots") as HTMLInputElement).type)
      .toBe("checkbox");
  });

  it("never shows a secret's value, because the server never sends one", () => {
    const detail = stepDetail({
      params: [param({ name: "sudo_password", kind: "text",
                       label: "Sudo password", default: null, secret: true })],
      defaults: { sudo_password: null },
    });
    show(<StepRunner detail={detail} state={detail.state} onChanged={() => {}} />);
    const box = screen.getByLabelText("Sudo password") as HTMLInputElement;
    expect(box.type).toBe("password");
    expect(box.value).toBe("");
  });

  it("sends the changed parameters with the run", async () => {
    const { calls } = routes({
      "POST /api/projects/p1/steps/gibbscluster/run": () => jobState(),
    });
    const detail = stepDetail({
      key: "gibbscluster", tool: "GibbsCluster", kind: "tool",
      params: [param({ name: "clusters", kind: "slider",
                       label: "Number of clusters", default: 5,
                       minimum: 1, maximum: 10 })],
      defaults: { clusters: 5 },
    });
    show(<StepRunner detail={detail} state={detail.state} onChanged={() => {}} />);
    // fireEvent.change, not a hand-dispatched native event: React tracks
    // the value on the DOM node and ignores a change it did not see set.
    fireEvent.change(screen.getByLabelText("Number of clusters"),
                     { target: { value: "3" } });
    await chooseInput("peptide.fasta");
    await userEvent.click(screen.getByRole("button", { name: /Run GibbsCluster/ }));
    await waitFor(() => expect(calls.length).toBe(1));
    expect(calls[0].body.params.clusters).toBe(3);
  });

  it("offers a select's labels and sends back its own typed value",
     async () => {
    // Every Raghava model, job and host is an integer, and the server
    // checks the value against the list it offered -- so "1" where it
    // offered 1 is a refused run. An HTML select only ever hands back a
    // string, which is the trap.
    const { calls } = routes({
      "POST /api/projects/p1/steps/il2pred/run": () => jobState(),
    });
    const detail = stepDetail({
      key: "il2pred", tool: "IL2Pred", kind: "tool",
      params: [param({
        name: "job", kind: "select", label: "Job type", default: 1,
        options: [{ value: 1, label: "IL-2 vs non-IL-2" },
                  { value: 2, label: "IL-2 vs other cytokine" },
                  { value: 3, label: "IL-2 vs random" }],
      })],
      defaults: { job: 1 },
    });
    show(<StepRunner detail={detail} state={detail.state} onChanged={() => {}} />);

    const select = screen.getByLabelText("Job type") as HTMLSelectElement;
    expect([...select.options].map((o) => o.text)).toEqual([
      "IL-2 vs non-IL-2", "IL-2 vs other cytokine", "IL-2 vs random"]);

    fireEvent.change(select, { target: { value: "3" } });
    await chooseInput("peptide.fasta");
    await userEvent.click(screen.getByRole("button", { name: /Run IL2Pred/ }));
    await waitFor(() => expect(calls.length).toBe(1));
    expect(calls[0].body.params.job).toBe(3);
    expect(calls[0].body.params.job).not.toBe("3");
  });

  it("hides a parameter that does not apply, and does not send it",
     async () => {
    // IFNEpitope's window is a scan-mode setting. In predict mode the tool
    // ignores it -- but it is also this step's minimum peptide length, so a
    // value left over from a visit to scan mode would change which
    // peptides got scored.
    const { calls } = routes({
      "POST /api/projects/p1/steps/ifnepitope/run": () => jobState(),
    });
    const detail = stepDetail({
      key: "ifnepitope", tool: "IFNEpitope", kind: "tool",
      params: [
        param({ name: "job", kind: "select", label: "Job type", default: 1,
                options: [{ value: 1, label: "1: Predict" },
                          { value: 3, label: "3: Scan" }] }),
        param({ name: "window", kind: "slider",
                label: "Window length (scan mode)", default: 8,
                minimum: 8, maximum: 20,
                shown_when: { name: "job", values: [3] } }),
      ],
      defaults: { job: 1, window: 8 },
    });
    show(<StepRunner detail={detail} state={detail.state} onChanged={() => {}} />);
    expect(screen.queryByLabelText("Window length (scan mode)")).toBeNull();

    fireEvent.change(screen.getByLabelText("Job type"),
                     { target: { value: "3" } });
    const slider = screen.getByLabelText("Window length (scan mode)");
    fireEvent.change(slider, { target: { value: "15" } });

    await chooseInput("peptide.fasta");
    await userEvent.click(screen.getByRole("button", { name: /Run IFNEpitope/ }));
    await waitFor(() => expect(calls.length).toBe(1));
    expect(calls[0].body.params).toEqual({ job: 3, window: 15 });
  });
});

// --- running ----------------------------------------------------------------

describe("while a step runs", () => {
  it("offers Stop instead of Run", () => {
    const detail = stepDetail();
    const state = jobState({
      status: "running",
      progress: { phase: "running", completed: 3, total: 15, parts: 4, pct: 20 },
    });
    show(<StepRunner detail={detail} state={state} onChanged={() => {}} />);
    expect(screen.getByRole("button", { name: /Stop/ })).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Run NetMHCpan/ })).toBeNull();
  });

  it("shows the accession in flight, which is what a stalled bar hides", () => {
    // "431 of 1,815" during a network stall looks exactly like a bar about
    // to move. The accession and the speed are what tell them apart.
    //
    // The key is current_id. This test used to say uniprot_id -- the same
    // key the component read and neither of them what the server sends --
    // so it passed for as long as the accession never once appeared on
    // screen. tests/test_uniprot_fetch.py now checks the two sides against
    // each other, which is the only place that can.
    const detail = stepDetail({ key: "upload", tool: "Upload & Filter" });
    const state = jobState({
      status: "running",
      progress: {
        phase: "running", completed: 431, total: 1815, parts: 1, pct: 23.7,
        detail: { current_id: "P0DQD2", speed_kbs: 12.5 },
      } as never,
    });
    show(<StepRunner detail={detail} state={state} onChanged={() => {}} />);
    expect(screen.getByText(/P0DQD2/)).toBeTruthy();
    expect(screen.getByText(/12\.5 kB\/s/)).toBeTruthy();
  });

  it("says the bar is waiting on a throttle rather than letting it look hung", () => {
    // The reported case: 125 accessions, a 69-second pause on one of them,
    // and a bar that could not be told apart from a crash. UniProt's 429 is
    // retried inside one request, so the count genuinely cannot move --
    // what was missing was anything saying so.
    const detail = stepDetail({ key: "upload", tool: "Upload & Filter" });
    const state = jobState({
      status: "running",
      progress: {
        phase: "running", completed: 102, total: 125, parts: 1, pct: 81.6,
        detail: {
          current_id: "Q9H3P7", waiting_s: 64, waiting_attempt: 3,
          waiting_reason: "HTTP 429",
        },
      } as never,
    });
    show(<StepRunner detail={detail} state={state} onChanged={() => {}} />);
    expect(screen.getByText(/UniProt is throttling/)).toBeTruthy();
    expect(screen.getByText(/HTTP 429/)).toBeTruthy();
    expect(screen.getByText(/waiting 64s/)).toBeTruthy();
    expect(screen.getByText(/attempt 3 of 5/)).toBeTruthy();
    expect(screen.getByText(/Q9H3P7/)).toBeTruthy();
    // The count is still the truth: 102 have been fetched, not 103.
    expect(screen.getByText(/102 of 125/)).toBeTruthy();
  });

  it("says a run whose server died was marked stopped, not that it is going", () => {
    const detail = stepDetail();
    const state = jobState({ status: "stopped", source: "healed" });
    show(<StepRunner detail={detail} state={state} onChanged={() => {}} />);
    expect(screen.getByText(/the server that started this run is gone/))
      .toBeTruthy();
  });

  it("disables Stop once it has been pressed", () => {
    const detail = stepDetail();
    const state = jobState({ status: "running", stopping: true });
    show(<StepRunner detail={detail} state={state} onChanged={() => {}} />);
    const button = screen.getByRole("button", { name: /Stopping/ });
    expect((button as HTMLButtonElement).disabled).toBe(true);
  });
});

// --- which results view a step gets -----------------------------------------

describe("the panel for a step", () => {
  it("gives a binding predictor its table, by kind and not by key", async () => {
    routes({
      "GET /api/projects/p1/steps/netmhcpan": () => stepDetail(),
      "GET /api/projects/p1/steps/netmhcpan/state": () => jobState(),
      "GET /api/projects/p1/steps/netmhcpan/results/summary": () => mhcSummary(),
      "GET /api/projects/p1/steps/netmhcpan/results": () => ({
        total: 0, matched: 0, offset: 0, limit: 100,
        columns: ["peptide"], rows: [], indexing: false,
      }),
      "GET /api/projects/p1/steps/netmhcpan/results/facets": () => ({
        levels: [], alleles: [], n_proteins: 0, n_peptides: 0,
      }),
    });
    show(<Step projectId="p1" stepKey="netmhcpan" onProgressed={() => {}} />);
    await waitFor(() => expect(screen.getByText("Predictions")).toBeTruthy());
  });

  it("gives GibbsCluster its clusters and not a binding table", async () => {
    routes({
      "GET /api/projects/p1/steps/gibbscluster": () => stepDetail({
        key: "gibbscluster", label: "4. GibbsCluster", tool: "GibbsCluster",
        kind: "tool",
      }),
      "GET /api/projects/p1/steps/gibbscluster/state": () => jobState(),
      "GET /api/projects/p1/steps/gibbscluster/solutions": () => ({
        solutions: [],
      }),
      "GET /api/projects/p1/steps/gibbscluster/logos": () => ({
        solution: null, solutions: [], images: [],
      }),
    });
    show(<Step projectId="p1" stepKey="gibbscluster" onProgressed={() => {}} />);
    await waitFor(() => expect(screen.getByText("Clusters")).toBeTruthy());
    expect(screen.queryByText("Predictions")).toBeNull();
  });

  it("puts the filter builder on the step that first needs its output", async () => {
    routes({
      "GET /api/projects/p1/steps/deeploc2": () => stepDetail({
        key: "deeploc2", label: "5. DeepLoc2", tool: "DeepLoc2", kind: "tool",
      }),
      "GET /api/projects/p1/steps/deeploc2/state": () => jobState(),
      "GET /api/projects/p1/filters/mhc": () => ({
        sources: [], sets: {}, summary_csv: null, recorded: null,
      }),
      "GET /api/projects/p1/filters/mhc/summary": () =>
        new Refusal(404, "No filtered summary yet."),
    });
    show(<Step projectId="p1" stepKey="deeploc2" onProgressed={() => {}} />);
    await waitFor(() => expect(
      screen.getByText("Build the MHC filtered sets")).toBeTruthy());
  });

  it("shows the server's 404 sentence for a step this build has no panel for", async () => {
    routes({
      "GET /api/projects/p1/steps/algpred": () =>
        new Refusal(404, "No step named 'algpred'. This build has: upload, "
                    + "netmhcpan, netmhciipan, gibbscluster, deeploc2, "
                    + "deeptmhmm, vaxign_ml"),
      "GET /api/projects/p1/steps/algpred/state": () => jobState(),
    });
    show(<Step projectId="p1" stepKey="algpred" onProgressed={() => {}} />);
    await waitFor(() => expect(
      screen.getByText(/This build has: upload/)).toBeTruthy());
  });
});
