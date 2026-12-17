import type {
  BrowseResponse, FigureBundle, FigureExport, FigurePanel, JobState,
  MhcSummary, ParamSpec, ProjectSummary, ResourceSample, ResultsSummary,
  SafetySummary, StepDetail, ToolResultRow,
} from "../src/lib/types";

export function project(over: Partial<ProjectSummary> = {}): ProjectSummary {
  return {
    id: "p1",
    name: "Listeria surface",
    directory: "/data/listeria",
    status: "ongoing",
    created: "2026-11-01T09:00:00",
    modified: "2026-12-01T09:00:00",
    last_opened: "2026-12-06T09:00:00",
    finished_at: null,
    finished: false,
    archived: false,
    note: null,
    missing: false,
    steps_done: 3,
    steps_total: 12,
    has_results: true,
    next_step: "5. DeepLoc2",
    adopted: false,
    ...over,
  };
}

export function browse(over: Partial<BrowseResponse> = {}): BrowseResponse {
  return {
    path: "/data",
    parent: "/",
    entries: [
      { name: "listeria", path: "/data/listeria", is_project: true },
      { name: "klebsiella", path: "/data/klebsiella", is_project: false },
      { name: "scratch", path: "/data/scratch", is_project: false },
    ],
    truncated: false,
    space: {
      path: "/data",
      total_bytes: 500_000_000_000,
      used_bytes: 460_000_000_000,
      free_bytes: 40_000_000_000,
      percent: 92.0,
    },
    space_warning: null,
    ...over,
  };
}

export function sample(over: Partial<ResourceSample> = {}): ResourceSample {
  return {
    cpu_percent: 21.5,
    memory_percent: 54.0,
    memory_used_bytes: 8_600_000_000,
    memory_total_bytes: 16_000_000_000,
    process_memory_bytes: 420_000_000,
    process_percent: 2.6,
    cpu_temp_c: null,
    gpu_percent: null,
    vram_percent: null,
    gpu_name: null,
    disk: {
      path: "/",
      total_bytes: 500_000_000_000,
      used_bytes: 300_000_000_000,
      free_bytes: 200_000_000_000,
      percent: 60.0,
    },
    sampled_at: 1_765_000_000,
    ...over,
  };
}

export function jobState(over: Partial<JobState> = {}): JobState {
  return {
    job_id: null,
    project_id: "p1",
    step_key: "netmhcpan",
    status: "idle",
    stopping: false,
    started_at: null,
    elapsed: null,
    error: null,
    progress: {
      phase: null, completed: null, total: null, parts: null, pct: null,
    },
    source: "file",
    gate_reason: null,
    ...over,
  };
}

export function param(over: Partial<ParamSpec> = {}): ParamSpec {
  return {
    name: "threads", kind: "int", label: "Threads", default: 4,
    minimum: 1, maximum: 16, step: 1, options: [], help: "", secret: false,
    shown_when: null, required_reason: null,
    ...over,
  };
}

export function stepDetail(over: Partial<StepDetail> = {}): StepDetail {
  return {
    key: "netmhcpan",
    label: "2. NetMHCpan",
    tool: "NetMHCpan",
    blurb: "Predicts MHC class I binding for each peptide and allele.",
    kind: "mhc",
    next_step: "3. NetMHCIIpan",
    needs_container: false,
    may_leave_machine: false,
    input_label: "Select input peptides",
    result_label: "Result JSON",
    min_len: 8,
    max_len: null,
    min_len_param: null,
    length_note: "NetMHCpan needs at least 8 amino acids",
    filters_input: true,
    params: [],
    project_id: "p1",
    inputs: ["peptide.fasta"],
    chosen_input: "peptide.fasta",
    chosen_input_exists: true,
    last_input: null,
    last_parameters: {},
    files: [],
    length_report: null,
    tally: null,
    state: jobState(),
    defaults: {},
    ...over,
  };
}

export function mhcSummary(over: Partial<MhcSummary> = {}): MhcSummary {
  return {
    n_peptides: 1815, n_alleles: 67,
    n_sb: 45, n_wb: 113, n_nb: 1657,
    n_sb_events: 1324, n_wb_events: 3670,
    pct_sb: 2.5, pct_wb: 6.2, pct_nb: 91.3,
    n_batches: 15, n_parts: 4, elapsed_seconds: 182.5,
    source: "scan",
    cutoffs: { strong: 0.5, weak: 2.0 },
    ...over,
  };
}

// --- step 13 and 14 ---------------------------------------------------------

/** The export block, with the real numbers: 600 DPI is scale 6 at 100 base. */
export function figureExport(over: Partial<FigureExport> = {}): FigureExport {
  return {
    dpi: 600, scale: 6, base_dpi: 100,
    theme: "simple_white", font_family: "Arial",
    formats: ["png", "svg", "html"],
    palettes: {
      // The first three of Pastel1 and the VEDA ramp's first three. Short
      // on purpose: a two-bar figure drawn from two palettes that share a
      // prefix produces identical markers, which is a test that passes
      // whatever the code does.
      pastel1: ["#fbb4ae", "#b3cde3", "#ccebc5"],
      veda: ["#00796b", "#00acc1", "#ef8c20"],
    },
    ...over,
  };
}

export function figurePanel(over: Partial<FigurePanel> = {}): FigurePanel {
  const name = over.name ?? "fig1_peptide_statistics";
  return {
    slug: "fig1",
    number: 1,
    name,
    category_field: "Category",
    value_field: "Count",
    orientation: "v",
    sort_by: null,
    filenames: {
      png: `${name}_600dpi.png`,
      svg: `${name}_600dpi.svg`,
      html: `${name}.html`,
    },
    defaults: {
      title: "Peptide Statistics: Uploaded vs Validated",
      x_title: "Category", y_title: "Peptide Count",
      font_size: 14, bar_width: 0.6, width: 800, height: 600,
      x_grid: true, y_grid: true, label_position: "inside",
      legend: false, broken_y: false, palette: "pastel1", colors: [],
      max_bars: null,
    },
    records: [{ Category: "Uploaded", Count: 1857 },
              { Category: "Validated", Count: 1815 }],
    has_data: true,
    saved: [],
    ...over,
  };
}

/** Three figures: two with data, one whose tool never ran. */
export function figureBundle(over: Partial<FigureBundle> = {}): FigureBundle {
  return {
    counts: { Uploaded: 1857, Validated: 1815 },
    alleles: ["DRB1_0101"],
    export: figureExport(),
    figures: [
      figurePanel(),
      figurePanel({
        slug: "fig4", number: 4, name: "fig4_promiscuous_peptides",
        orientation: "h", category_field: "Peptide", value_field: "Alleles",
        records: [{ Peptide: "AQVSRAWNVL", Alleles: 7 },
                  { Peptide: "KLMNPQRSTV", Alleles: 4 }],
      }),
      figurePanel({
        slug: "fig9", number: 9, name: "fig9_il4_induction",
        records: [], has_data: false,
      }),
    ],
    ...over,
  };
}

export function toolRow(over: Partial<ToolResultRow> = {}): ToolResultRow {
  return {
    step: 5, key: "deeploc2", tool: "DeepLoc 2.0", found: true,
    rows: 412, source: "deeploc2/results.csv", size_kb: 88.4,
    note: null, error: null, canonical: "05_deeploc2.csv", collected: false,
    ...over,
  };
}

export function resultsSummary(
    over: Partial<ResultsSummary> = {}): ResultsSummary {
  return {
    n_tools: 11, n_found: 2, total_rows: 2227, total_kb: 2150.5,
    rows: [toolRow(),
           toolRow({ step: 6, key: "deeptmhmm", tool: "DeepTMHMM",
                     rows: 1815, source: "deeptmhmm/result.json",
                     canonical: "06_deeptmhmm.csv" }),
           toolRow({ step: 9, key: "toxinpred", tool: "ToxinPred",
                     found: false, rows: null, source: null, size_kb: null,
                     note: "not run", canonical: "09_toxinpred.csv" })],
    on_disk: null,
    ...over,
  };
}

export function safetySummary(
    over: Partial<SafetySummary> = {}): SafetySummary {
  return {
    algpred: { present: true, total: 1815, safe: 1204,
               path: "algpred/algpred/algpred_results.csv", error: null },
    toxinpred: { present: true, total: 1815, safe: 1702,
                 path: "toxinpred/toxinpred/toxinpred_results.csv",
                 error: null },
    both: 1142,
    ready: true,
    peptide_source: "inputs/vaxign_sb_peptides.fasta",
    protein_source: "master_proteins.fasta",
    existing: null,
    ...over,
  };
}

/**
 * `1048575` as a pattern matching the digits however this machine groups
 * them.
 *
 * `count()` uses `toLocaleString`, deliberately: on an en-IN machine
 * 1048575 is "10,48,575", because Indian grouping is lakhs. A test
 * asserting "1,048,575" passes in one timezone and fails in another, which
 * is how a formatting convention turns into a flaky suite. See the comment
 * at the top of `src/lib/format.ts`.
 */
export function digits(n: number) {
  return new RegExp(String(n).split("").join("[,.\\s\u00a0\u202f]*"));
}
