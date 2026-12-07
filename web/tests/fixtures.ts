import type {
  BrowseResponse, JobState, MhcSummary, ParamSpec, ProjectSummary,
  ResourceSample, StepDetail,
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
    shown_when: null,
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
    files: [],
    length_report: null,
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
