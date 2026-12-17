/** Mirrors veda/api/schemas.py. A field renamed there is a break here. */

export interface DiskInfo {
  path: string;
  total_bytes: number;
  used_bytes: number;
  free_bytes: number;
  percent: number;
}

export interface ResourceSample {
  cpu_percent: number | null;
  memory_percent: number | null;
  memory_used_bytes: number | null;
  memory_total_bytes: number | null;
  process_memory_bytes: number | null;
  process_percent: number | null;
  cpu_temp_c: number | null;
  gpu_percent: number | null;
  vram_percent: number | null;
  gpu_name: string | null;
  disk: DiskInfo | null;
  sampled_at: number;
}

export type ProjectStatus = "ongoing" | "finished" | "archived";

export interface ProjectSummary {
  id: string;
  name: string;
  directory: string;
  status: ProjectStatus;
  created: string | null;
  modified: string | null;
  last_opened: string | null;
  finished_at: string | null;
  finished: boolean;
  archived: boolean;
  note: string | null;
  /** The folder is gone. A state with an action (relocate), not an error. */
  missing: boolean;
  steps_done: number;
  steps_total: number;
  has_results: boolean;
  next_step: string | null;
  adopted: boolean;
}

export interface ProjectDetail extends ProjectSummary {
  statuses: Record<string, string>;
  space: DiskInfo | null;
  space_warning: string | null;
  lock: Record<string, unknown> | null;
  held_elsewhere: boolean;
}

/**
 * Where VEDA would put a project of this name, from
 * `GET /projects/default-directory`. A preview, not a reservation: the
 * server creates nothing to answer it.
 */
export interface DefaultDirectory {
  directory: string;
  root: string;
  name: string;
  exists: boolean;
}

export interface DirEntry {
  name: string;
  path: string;
  is_project: boolean;
}

export interface BrowseResponse {
  path: string;
  parent: string | null;
  entries: DirEntry[];
  truncated: boolean;
  space: DiskInfo | null;
  space_warning: string | null;
}

export interface QuickLocation {
  label: string;
  path: string;
  kind: string;
}

export interface ContainerCheck {
  path: string;
  usable: boolean;
  problem: string | null;
  mount: string | null;
  fstype: string | null;
}

export interface ValidateResponse {
  path: string;
  ok: boolean;
  problem: string | null;
}

export type StepStatus =
  | "idle" | "running" | "finalizing" | "completed"
  | "failed" | "stopped" | "stale";

export interface StepState {
  label: string;
  /** "running" is laid over the rest from the job manager; every other
   *  value comes from what is on disk. */
  status: "done" | "running" | "active" | "pending" | "view";
}

export interface JobState {
  job_id: string | null;
  project_id: string;
  step_key: string;
  status: StepStatus;
  stopping: boolean;
  started_at: number | null;
  elapsed: number | null;
  error: string | null;
  progress: {
    phase: string | null;
    completed: number | null;
    total: number | null;
    parts: number | null;
    pct: number | null;
  };
  source: "live" | "file" | "healed";
  gate_reason: string | null;
}

// --- the step catalogue, and one step's panel -------------------------------
//
// `ParamKind` is the whole reason a generic panel is possible. Streamlit held
// a step's identity in three places -- a dataclass, a hand-written page, and
// per-page path rebuilding -- so a second client could not exist. Here the
// server describes each control and this renders it, which means adding a
// parameter to a tool is a server-side change only.

export type ParamKind =
  | "slider" | "int" | "select" | "bool" | "text" | "alleles";

export interface ParamSpec {
  name: string;
  kind: ParamKind;
  label: string;
  /** null for a secret: the server never sends one back. */
  default: unknown;
  minimum: number | null;
  maximum: number | null;
  step: number | null;
  /** Choices for kind "select", in the order to offer them. The value may
   *  be a number -- every Raghava model/job/host is an integer, and the
   *  server's `coerce` checks membership, so sending "1" for 1 is refused. */
  options: ParamOption[];
  help: string;
  secret: boolean;
  /** This parameter only applies when another one holds one of these
   *  values. IFNEpitope's window is the only one: it is a scan-mode
   *  setting, and in predict mode the tool ignores it. */
  shown_when: { name: string; values: unknown[] } | null;
  /** The sentence that disables Run while this parameter is empty.
   *  The server cannot judge it -- the parameters live in this
   *  component until Run is pressed -- so it sends the words and the
   *  panel applies them. */
  required_reason: string | null;
}

export interface ParamOption {
  value: string | number | boolean;
  label: string;
}

export interface StepInfo {
  key: string;
  label: string;
  tool: string;
  blurb: string;
  kind: string;
  next_step: string | null;
  needs_container: boolean;
  may_leave_machine: boolean;
}

export interface StepFile {
  label: string;
  path: string;
  name: string;
  exists: boolean;
  size_bytes: number | null;
  modified: string | null;
}

export interface LengthReport {
  usable: number;
  too_short: number;
  too_long: number;
  total: number;
}

export interface StepDetail extends StepInfo {
  input_label: string;
  result_label: string;
  min_len: number | null;
  max_len: number | null;
  /** The parameter that *is* the minimum, when one is: IFNEpitope's scan
   *  window is also the shortest peptide it will score. A badge has to
   *  watch this parameter, not `min_len`. */
  min_len_param: string | null;
  length_note: string | null;
  filters_input: boolean;
  params: ParamSpec[];
  project_id: string;
  inputs: string[];
  /** Null when the step has no input: step 1 before an upload, and the two
   *  view steps. Not "", which would render as a path. */
  chosen_input: string | null;
  chosen_input_exists: boolean;
  /** The input the last recorded run was actually given, relative, matching
   *  an entry of `inputs`. Null until the step has run. Provenance, not a
   *  suggestion: `chosen_input` is the server's fallback for a run started
   *  now, and the two differ as soon as anything but the first choice was
   *  picked. */
  last_input: string | null;
  /** The parameters the last recorded run was given, keyed by this step's
   *  parameter names. Empty until it has run. Provenance, like
   *  `last_input`. */
  last_parameters: Record<string, unknown>;
  files: StepFile[];
  length_report: LengthReport | null;
  tally: StepTally | null;
  state: JobState;
  defaults: Record<string, unknown>;
}

/** What a finished result says, counted and worded by the server.
 *
 * The sentence is not assembled here. Which column holds the verdict and
 * which value counts as a hit is the step's own business -- `steps.py`
 * declares both beside the wording -- and a client that rebuilt the
 * phrasing from `matching` and `total` would be a second opinion on it.
 */
export interface StepTally {
  matching: number;
  total: number;
  sentence: string;
}

// --- the MHC results table --------------------------------------------------

export type BindingLevel = "SB" | "WB" | "NB";

export interface ResultRow {
  protein_id: string | null;
  peptide: string;
  allele: string | null;
  affinity: number | null;
  rank: number | null;
  level: BindingLevel;
}

export interface ResultPage {
  total: number;
  matched: number;
  offset: number;
  limit: number;
  columns: string[];
  rows: ResultRow[];
  /** The index is still building. The rows are empty; ask again. */
  indexing: boolean;
}

export interface ResultFacet {
  name: string;
  count: number;
}

export interface ResultFacets {
  levels: ResultFacet[];
  alleles: ResultFacet[];
  n_proteins: number;
  n_peptides: number;
}

export interface MhcSummary {
  n_peptides: number;
  n_alleles: number;
  n_sb: number;
  n_wb: number;
  n_nb: number;
  n_sb_events: number | null;
  n_wb_events: number | null;
  pct_sb: number;
  pct_wb: number;
  pct_nb: number;
  n_batches: number | null;
  n_parts: number | null;
  elapsed_seconds: number | null;
  /** Which of the three sources answered. A zero from "none" means
   *  nothing was read, not that nothing bound. */
  source: "stats-file" | "scan" | "none";
  cutoffs: Record<string, number>;
}

// --- GibbsCluster -----------------------------------------------------------

export interface Solution {
  name: string;
  groups: number | null;
  /** The sum of this solution's clusters' Kullback-Leibler distances, from
   *  the table the run wrote. Null when the run left no table. Higher is a
   *  sharper motif. */
  kld: number | null;
  /** True for the solution with the highest `kld` -- the one GibbsCluster
   *  itself would nominate. A label, not a filter. */
  best: boolean;
}

export interface SolutionList {
  solutions: Solution[];
}

export interface SolutionTable {
  name: string;
  groups: number | null;
  total: number;
  offset: number;
  limit: number;
  columns: string[];
  rows: Record<string, unknown>[];
}

export interface LogoImage {
  name: string;
  /** The solution it belongs to; `cluster` alone is ambiguous without it. */
  solution: string | null;
  groups: number | null;
  cluster: number | null;
  url: string;
  size_bytes: number;
}

export interface LogoGallery {
  solution: string | null;
  solutions: string[];
  images: LogoImage[];
}

// --- the MHC filter ---------------------------------------------------------

export interface FilterSource {
  source: string;
  path: string;
  present: boolean;
}

export interface FilterSet {
  path: string;
  present: boolean;
  n_records: number;
}

export interface FilterState {
  sources: FilterSource[];
  sets: Record<string, FilterSet>;
  summary_csv: string | null;
  recorded: Record<string, unknown> | null;
}

export interface FilterRung {
  threshold: number;
  peptides: Record<string, number>;
}

export interface FilterPreview {
  sources_read: string[];
  warnings: string[];
  n_peptides_scanned: number;
  n_selected: number;
  peptides: Record<string, number>;
  ladder: FilterRung[];
}

export interface FilterResult {
  sources_read: string[];
  warnings: string[];
  peptides: Record<string, number>;
  proteins: Record<string, number>;
  summary_csv: string | null;
  written: Record<string, string>;
}

export interface FilterSummaryPage {
  total: number;
  offset: number;
  limit: number;
  columns: string[];
  rows: Record<string, unknown>[];
}

// --- Vaxign-ML --------------------------------------------------------------

export interface AntigenSummary {
  n_candidates: number;
  n_protective: number;
  protective: string[];
  source: "results" | "none";
  note: string | null;
}

export interface ExtractResult {
  n_protective: number;
  n_extracted: number;
  path: string;
  written: boolean;
  note: string | null;
}

// --- alleles ----------------------------------------------------------------

export interface AlleleSpecies {
  name: string;
  count: number;
}

export interface AlleleCatalogue {
  mhc_class: "mhc1" | "mhc2";
  species: AlleleSpecies[];
  alleles: string[];
  /** What the installed tool has. */
  total: number;
  /** What this build offers. The two differ, and visibly: the class II
   *  table is DR-only -- no DQ, no DP -- and an endpoint that reported only
   *  what it offers would hide that. */
  offered: number;
  /** How many the current filter matched, and whether the list was cut to
   *  `limit`. 2,915 human alleles do not fit in a 300-row list and the
   *  shortfall has to be sayable. */
  matched: number;
  truncated: boolean;
  gap_note: string | null;
}

// --- the length filter ------------------------------------------------------

export interface LengthFilter {
  input_file: string;
  min_len: number | null;
  max_len: number | null;
  total: number;
  kept: number;
  too_short: number;
  too_long: number;
}

// --- the safety intersection ------------------------------------------------

export interface SafetyTool {
  present: boolean;
  total: number;
  safe: number;
  path: string;
  error: string | null;
}

export interface SafetySummary {
  algpred: SafetyTool;
  toxinpred: SafetyTool;
  both: number;
  ready: boolean;
  peptide_source: string | null;
  protein_source: string | null;
  existing: { path: string; n_peptides: number; modified: number } | null;
}

export interface SafetyWritten {
  path: string;
  n: number;
  source: string;
}

export interface SafetyResult {
  peptides: SafetyWritten;
  proteins: SafetyWritten | null;
  unresolved: string[];
}

// --- step 13: collected results ---------------------------------------------

export interface ToolResultRow {
  step: number;
  key: string;
  tool: string;
  found: boolean;
  /** Null for a tool with no result; 0 for one whose file is empty. */
  rows: number | null;
  source: string | null;
  size_kb: number | null;
  note: string | null;
  error: string | null;
  canonical: string;
  collected: boolean;
}

export interface CollectedState {
  n_files: number;
  workbook: string | null;
  archive: string | null;
  modified: number;
}

export interface ResultsSummary {
  n_tools: number;
  n_found: number;
  total_rows: number;
  total_kb: number;
  rows: ToolResultRow[];
  on_disk: CollectedState | null;
}

export interface CollectResult {
  files: { tool: string; name: string; rows: number }[];
  sheets: { name: string; rows: number; truncated: boolean }[];
  skipped: { tool: string; reason: string }[];
  workbook: string;
  archive: string | null;
}

// --- step 14: the ten figures -----------------------------------------------

export type FigureFormat = "png" | "svg" | "html";

export interface FigureExport {
  dpi: number;
  /** dpi / base_dpi. Sent together so a filename and a file cannot claim
   *  different numbers, which is what Streamlit's `_600dpi` at scale 3 did. */
  scale: number;
  base_dpi: number;
  theme: string;
  font_family: string;
  formats: FigureFormat[];
  palettes: Record<string, string[]>;
}

/** The customizer's state for one figure. Everything here is applied in the
 *  browser: changing any of it redraws from records already in memory. */
export interface FigureOptions {
  title: string;
  x_title: string;
  y_title: string;
  font_size: number;
  bar_width: number;
  width: number;
  height: number;
  x_grid: boolean;
  y_grid: boolean;
  label_position: "inside" | "outside" | "none";
  legend: boolean;
  broken_y: boolean;
  palette: string;
  colors: string[];
  max_bars: number | null;
}

export interface FigurePanel {
  slug: string;
  number: number;
  name: string;
  category_field: string;
  value_field: string;
  orientation: "v" | "h";
  sort_by: string | null;
  filenames: Record<FigureFormat, string>;
  defaults: FigureOptions;
  records: Record<string, unknown>[];
  /** False when the tool behind this figure has not run. A zero from a tool
   *  that ran means something; a zero from one that did not must not be
   *  drawn as though it did. */
  has_data: boolean;
  saved: string[];
}

export interface FigureBundle {
  counts: Record<string, number | null>;
  alleles: string[];
  export: FigureExport;
  figures: FigurePanel[];
}

export interface SavedFigure {
  name: string;
  size_bytes: number;
  modified: number;
}

export interface SavedFigures {
  directory: string;
  files: SavedFigure[];
}

/** One column a FragPipe export is expected to carry. */
export interface ColumnRule {
  name: string;
  /** "exact" -- the words must match, capitalisation ignored.
   *  "contains" -- any column whose name contains this word will do. */
  match: string;
  note: string;
}

export interface ColumnRules {
  required: ColumnRule[];
  optional: ColumnRule[];
  notes: string[];
}

/** What step 1 can take, asked when the step is drawn. */
export interface Step1Options {
  candidates: string[];
  suffixes: string[];
  species: { code: string; label: string }[];
  column_rules: ColumnRules;
}

/** What came back from handing the server a file. */
export interface UploadResponse {
  name: string;
  path: string;
  size_bytes: number;
  mode: string | null;
}
