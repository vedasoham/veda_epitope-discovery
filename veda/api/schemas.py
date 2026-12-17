"""Request and response shapes.

These are the contract. The React client is generated against them and the
tests assert on them, so a field renamed here is a breaking change even when
nothing fails locally.

Two conventions worth stating because they are easy to undo by accident:

`None` and `0` are kept apart everywhere they mean different things. A step
that has not run has `total: null`; a step that ran over nothing has
`total: 0`. A figure whose tool never ran has `has_data: false`; one whose
tool ran and found nothing has `has_data: true` and zeroes. Collapsing those
draws a confident empty chart where there should be a muted panel.

Byte counts travel as integers and are formatted by the client. The server
has no business deciding whether 290300000000 reads better as "290.3 GB" or
"270.4 GiB"; the one place that genuinely must agree with the server is the
free-space warning, which ships its own already-formatted sentence.
"""

from typing import Any, Literal, Optional

from pydantic import BaseModel, Field

StepStatus = Literal["idle", "running", "finalizing", "completed",
                     "failed", "stopped", "stale"]


# --- system -----------------------------------------------------------------

class DiskInfo(BaseModel):
    path: str
    total_bytes: int
    used_bytes: int
    free_bytes: int
    percent: float


class ResourceSample(BaseModel):
    """One telemetry tick. Thresholds are deliberately absent.

    The client owns them (§21.2). They are presentation: which number counts
    as "hot" is a design decision that differs per metric and belongs with
    the component that colours the bar, not with the sensor that reads it.
    """
    cpu_percent: Optional[float] = None
    memory_percent: Optional[float] = None
    memory_used_bytes: Optional[int] = None
    memory_total_bytes: Optional[int] = None
    process_memory_bytes: Optional[int] = None
    process_percent: Optional[float] = None
    cpu_temp_c: Optional[float] = None
    gpu_percent: Optional[float] = None
    vram_percent: Optional[float] = None
    gpu_name: Optional[str] = None
    disk: Optional[DiskInfo] = None
    sampled_at: float


class DockerStatus(BaseModel):
    daemon_reachable: bool
    needs_sudo: bool
    deeptmhmm_image: bool
    detail: Optional[str] = None


class HealthResponse(BaseModel):
    status: Literal["ok"]
    version: str
    pid: int
    project_root: str


# --- filesystem --------------------------------------------------------------

class DirEntry(BaseModel):
    name: str
    path: str
    is_project: bool = False


class BrowseResponse(BaseModel):
    path: str
    parent: Optional[str] = None
    entries: list[DirEntry]
    truncated: bool = False
    space: Optional[DiskInfo] = None
    space_warning: Optional[str] = None


class QuickLocation(BaseModel):
    label: str
    path: str
    kind: str = "folder"


class ContainerCheck(BaseModel):
    """Whether Docker can be given this folder, and why not if it cannot.

    `problem` is written for the person who chose the folder, not for a log.
    It says what is wrong and what to do about it, and it must stay that way
    -- the failure it prevents otherwise surfaces minutes into a run as
    "No of seq in the filtered file : 0".
    """
    path: str
    usable: bool
    problem: Optional[str] = None
    mount: Optional[str] = None
    fstype: Optional[str] = None


class ValidateRequest(BaseModel):
    path: str
    expect_existing: bool = False


class ValidateResponse(BaseModel):
    path: str
    ok: bool
    problem: Optional[str] = None


# --- projects ----------------------------------------------------------------

class StepState(BaseModel):
    """One step as the sidebar draws it.

    "running" is the only one of the five that does not come from the
    folder: it is laid over the others from the job manager, because a run
    that takes an hour leaves the folder looking exactly like a step that
    has not started.
    """
    label: str
    status: Literal["done", "running", "active", "pending", "view"]


ProjectStatus = Literal["ongoing", "finished", "archived"]


class ProjectSummary(BaseModel):
    """One project, as a card draws it.

    `status` is the registry's own single field and is the source of truth;
    `finished` and `archived` are derived from it for a client that only
    wants a boolean. Timestamps are ISO 8601 strings because that is what is
    stored -- converting to epoch floats here would mean the API and the
    file on disk disagreed about what a time is.
    """
    id: str
    name: str
    directory: str
    status: ProjectStatus = "ongoing"
    created: Optional[str] = None
    modified: Optional[str] = None
    last_opened: Optional[str] = None
    finished_at: Optional[str] = None
    finished: bool = False
    archived: bool = False
    note: Optional[str] = None
    missing: bool = Field(
        False, description="The directory is gone or no longer readable. "
                           "A normal state with its own action (relocate), "
                           "not an error.")
    steps_done: int = 0
    steps_total: int = 0
    has_results: bool = False
    next_step: Optional[str] = None
    adopted: bool = Field(
        False, description="Only on create: the folder already held pipeline "
                           "output and was taken over rather than refused.")


class ProjectDetail(ProjectSummary):
    statuses: dict[str, str] = {}
    space: Optional[DiskInfo] = None
    space_warning: Optional[str] = None
    lock: Optional[dict[str, Any]] = None
    held_elsewhere: bool = False


class CreateProjectRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    directory: Optional[str] = Field(
        None,
        description="Where the project's data goes. Leave it out and VEDA "
                    "makes the folder itself, under its own projects "
                    "directory. Give one to put the project somewhere "
                    "specific -- an external drive, a share -- or to adopt a "
                    "folder that already holds pipeline output.")


class DefaultDirectory(BaseModel):
    """The folder VEDA would make for a project of this name, if asked now.

    A preview, for the page that says where the project is about to go. It
    is not a reservation: nothing is created, and two tabs asking at the
    same moment are told the same path. The one that creates first gets it
    and the other is given the next free name.
    """
    directory: str
    root: str
    name: str
    exists: bool = Field(
        False, description="The folder is already there and empty, so VEDA "
                           "would reuse it rather than make it.")


class RenameProjectRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)


class RelocateProjectRequest(BaseModel):
    directory: str


class DuplicateProjectRequest(BaseModel):
    new_name: str = Field(min_length=1, max_length=120)
    directory: Optional[str] = Field(
        None, description="As on create: leave it out and VEDA makes the "
                          "folder.")
    copy_data: bool = False


class NoteRequest(BaseModel):
    note: str = ""


class ArchiveRequest(BaseModel):
    archived: bool = True


class FinishedRequest(BaseModel):
    finished: bool = True


class ExportRequest(BaseModel):
    dest_dir: str
    mode: Literal["results", "full"] = "results"


class ExportResponse(BaseModel):
    path: str
    size_bytes: int
    mode: str


class DeleteProjectRequest(BaseModel):
    delete_files: bool = Field(
        False,
        description="Remove the folder from disk as well as the registry. "
                    "The registry entry is always removed.")


# --- jobs ---------------------------------------------------------------------

class JobProgress(BaseModel):
    phase: Optional[str] = None
    completed: Optional[int] = None
    total: Optional[int] = None
    parts: Optional[int] = None
    pct: Optional[float] = None
    detail: Optional[dict[str, Any]] = Field(
        None,
        description="Live-only extras that do not fit status.txt's fixed "
                    "format, so they are not on disk and are absent for a "
                    "run this server did not start. Step 1 sends "
                    "current_id and speed_kbs here, and while UniProt is "
                    "throttling, waiting_s, waiting_attempt and "
                    "waiting_reason instead of speed_kbs.")


class JobState(BaseModel):
    job_id: Optional[str] = None
    project_id: str
    step_key: str
    status: StepStatus
    stopping: bool = False
    started_at: Optional[float] = None
    elapsed: Optional[float] = None
    error: Optional[str] = None
    progress: JobProgress = JobProgress()
    source: Literal["live", "file", "healed"] = "file"
    gate_reason: Optional[str] = Field(
        None,
        description="Why Run is disabled, in the sentence the UI shows. "
                    "Null when the step can be started.")


class StartJobRequest(BaseModel):
    params: dict[str, Any] = {}
    input: Optional[str] = Field(
        None,
        description="Which of the step's own inputs to use, as the relative "
                    "name /steps/{key} offers. Null means the best one "
                    "present. An arbitrary path is refused: this value "
                    "arrives over HTTP.")
    force: bool = Field(
        False,
        description="Delete this step's previous output before starting. "
                    "The two MHC steps resume from completed batches by "
                    "default, so this is their Start Fresh.")


# --- steps --------------------------------------------------------------------

class ParamCondition(BaseModel):
    """The other parameter a `shown_when` depends on, and its values."""
    name: str
    values: list[Any]


class ParamSpec(BaseModel):
    """One parameter of one step: enough to draw it and to check it.

    Defaults are the Streamlit widgets' and are not arbitrary -- several
    were chosen against measured tool behaviour -- so a client should offer
    them rather than invent its own.
    """
    name: str
    kind: Literal["slider", "int", "select", "bool", "text", "alleles"]
    label: str
    default: Any = None
    minimum: Optional[float] = None
    maximum: Optional[float] = None
    step: Optional[float] = None
    options: list[dict[str, Any]] = []
    help: str = ""
    secret: bool = Field(
        False,
        description="Never echoed back and never logged. The default of a "
                    "secret parameter is always null.")
    required_reason: Optional[str] = Field(
        None,
        description="The sentence to disable Run with while this parameter "
                    "is empty, or null for one that may be left alone. The "
                    "step state is asked for without parameters -- a client "
                    "holds them until the run -- so this is how the same "
                    "sentence the server would refuse with can be shown "
                    "before the request is made.")
    shown_when: Optional[ParamCondition] = Field(
        None,
        description="This parameter only applies when another one holds one "
                    "of these values; null means it always applies. A client "
                    "should neither draw it nor send it otherwise, and the "
                    "server pins it back to its default if it arrives "
                    "anyway. Not decoration: IFNEpitope's scan window is "
                    "also this step's minimum peptide length, so a value "
                    "carried over from a mode that does not use it changes "
                    "which peptides are scored at all.")


class StepInfo(BaseModel):
    """A step, independent of any project."""
    key: str
    label: str
    tool: str
    blurb: str
    kind: Literal["upload", "mhc", "tool", "view"]
    input_label: str
    result_label: str
    next_step: Optional[str] = None
    min_len: Optional[int] = None
    max_len: Optional[int] = None
    min_len_param: Optional[str] = Field(
        None,
        description="The parameter that *is* this step's minimum length, "
                    "when one does. IFNEpitope's scan window is also the "
                    "shortest peptide it will score, so a client that wants "
                    "to show what the filter keeps has to watch that "
                    "parameter rather than min_len.")
    length_note: Optional[str] = None
    filters_input: bool = True
    needs_container: bool = False
    may_leave_machine: bool = Field(
        False,
        description="True for the one step that can send sequence data off "
                    "this machine. The client must ask before it does.")
    params: list[ParamSpec] = []


class StepFile(BaseModel):
    """One row of the File Status panel.

    `exists` false is shown rather than hidden: a result row that appears
    only on success cannot tell you that a run produced nothing.
    """
    label: str
    path: str
    name: str
    exists: bool
    size_bytes: Optional[int] = None
    modified: Optional[str] = None


class StepTally(BaseModel):
    """The headline count from a step's result table.

    The sentence is composed on the server because the template lives
    there, beside the column and value it counts -- `steps.py` owns what
    "a hit" means for each tool, and a client that rebuilt the wording
    would be a second copy of that judgement.
    """

    matching: int = Field(
        description="Rows whose verdict column holds the value this step "
                    "counts as a hit.")
    total: int = Field(description="Rows in the result table.")
    sentence: str = Field(
        description="The step's own wording for the two numbers above, "
                    "ready to show.")


class StepDetail(StepInfo):
    """A step as it stands in one project."""
    project_id: str
    inputs: list[str] = Field(
        [],
        description="The step's own inputs that exist, best first.")
    chosen_input: Optional[str] = Field(
        None,
        description="The input this step would be given, or null when there "
                    "is none: step 1 before anything is uploaded, and the "
                    "two view steps, which read what the others wrote. Null "
                    "rather than an empty string, because an empty string "
                    "reads as a path and a client would render it as one.")
    chosen_input_exists: bool
    last_input: Optional[str] = Field(
        None,
        description="The input the last recorded run of this step was "
                    "actually given, as a relative name matching `inputs`. "
                    "Null until the step has run. This is provenance and "
                    "not a suggestion: `chosen_input` is what a run started "
                    "now would be handed, which is a different question and "
                    "a different file the moment anything but the first "
                    "choice was picked.")
    last_parameters: dict[str, Any] = Field(
        {},
        description="The parameters the last recorded run was given, keyed "
                    "by this step's parameter names. Empty until it has "
                    "run. Provenance, like `last_input`: a finished step "
                    "drawn with the registry defaults describes a run that "
                    "did not happen.")
    files: list[StepFile] = []
    length_report: Optional[dict[str, int]] = Field(
        None,
        description="What this step's length filter would drop. Null for a "
                    "step that does not filter.")
    tally: Optional[StepTally] = Field(
        None,
        description="What the finished result says, in one line. Null for a "
                    "step with no per-row verdict, or before it has run.")
    state: JobState
    defaults: dict[str, Any] = {}


class LengthFilter(BaseModel):
    """What a step's length filter would keep, at a given setting.

    Asked live, because two steps' badges move: IL4Pred's range is fixed but
    worth seeing before a run that would otherwise be discarded whole, and
    IFNEpitope's minimum *is* its window slider.
    """
    input_file: str
    min_len: Optional[int] = None
    max_len: Optional[int] = None
    total: int
    kept: int
    too_short: int
    too_long: int


class UploadResponse(BaseModel):
    """Where an uploaded file landed."""
    name: str
    path: str
    size_bytes: int
    mode: Optional[str] = Field(
        None,
        description="Which step 1 route this file is for: fragpipe, fasta, "
                    "or null if it is neither.")


class SpeciesTag(BaseModel):
    code: str
    label: str


class ProbeResponse(BaseModel):
    """What step 1 can tell about a file without running anything.

    `messages` are the validator's own sentences with their emoji markers
    stripped. They are returned rather than reduced to `ok` because
    "no Protein ID column" and "no peptides above the cutoff" are both
    invalid and need different things done about them.
    """
    path: str
    name: str
    mode: Optional[str] = None
    ok: bool = False
    messages: list[str] = []
    species: list[SpeciesTag] = []
    counts: dict[str, int] = {}


class ColumnRule(BaseModel):
    """One column a FragPipe export is expected to carry."""
    name: str = Field(description="The column's name, spelled as it should "
                                  "appear in the file.")
    match: str = Field(description="'exact' -- the words must match, though "
                                   "capitalisation is ignored. 'contains' -- "
                                   "any column whose name contains this word "
                                   "will do.")
    note: str = Field("", description="What goes in it, for the panel.")


class ColumnRules(BaseModel):
    """The schema a FragPipe export has to meet, as data.

    Sent so a client can show it beside the file picker rather than let the
    user find out at Run. Derived from the constants the validator itself
    reads, so the panel cannot describe a rule that is not enforced.
    """
    required: list[ColumnRule] = []
    optional: list[ColumnRule] = []
    notes: list[str] = []


class Step1Options(BaseModel):
    """What step 1 offers: the files it can see and the species it knows.

    `species` is every tag found in the file, not the five VEDA has friendly
    names for. A user whose export is entirely TRYPA needs to be told that,
    not shown an empty list.
    """
    candidates: list[str] = []
    suffixes: list[str] = []
    species: list[SpeciesTag] = []
    column_rules: ColumnRules = Field(
        default_factory=ColumnRules,
        description="What a FragPipe export must contain. Fixed for the "
                    "build rather than per project, but sent here because "
                    "this is the request a client makes to draw step 1.")


class ResultFacet(BaseModel):
    name: str
    count: int


class ResultFacets(BaseModel):
    """What the table's filter controls should offer.

    `NB` is this API's name for what the result file writes as an empty
    level. The file is left alone -- it is the tool's output as Streamlit
    wrote it -- but counting and filtering work the obvious way here.
    """
    levels: list[ResultFacet] = []
    alleles: list[ResultFacet] = []
    n_proteins: int = 0
    n_peptides: int = 0


class ResultPage(BaseModel):
    """One page of a binding-prediction table.

    `total` and `matched` are both given because a table reading
    "1-100 of 3,670" beside a search box has to say what the 3,670 is of.
    """
    total: int
    matched: int
    offset: int
    limit: int
    columns: list[str] = []
    rows: list[dict[str, Any]] = []
    indexing: bool = Field(
        False,
        description="True when the index is still being built. The rows are "
                    "empty and the client should ask again.")


class MhcSummary(BaseModel):
    """The four numbers at the top of an MHC step, and where they came from.

    `source` matters: a precomputed stats file is exact, a scan of the
    result JSON is exact but slow, and neither is available for a run that
    produced nothing. Saying which one answered keeps a zero that means
    "nothing bound" distinct from a zero that means "nothing read".
    """
    n_peptides: int = 0
    n_alleles: int = 0
    n_sb: int = 0
    n_wb: int = 0
    n_nb: int = 0
    n_sb_events: Optional[int] = None
    n_wb_events: Optional[int] = None
    pct_sb: float = 0.0
    pct_wb: float = 0.0
    pct_nb: float = 0.0
    n_batches: Optional[int] = None
    n_parts: Optional[int] = None
    elapsed_seconds: Optional[float] = None
    source: Literal["stats-file", "scan", "none"] = "none"
    cutoffs: dict[str, float] = Field(
        {},
        description="The %rank thresholds this tool's levels were assigned "
                    "with. Class I is SB 0.5 / WB 2.0 and class II is "
                    "SB 1.0 / WB 5.0; using one for the other silently "
                    "demotes binders.")


class Solution(BaseModel):
    """One of GibbsCluster's clustering solutions.

    `groups` is parsed out of the filename (`gibbs.3g.ds.out`) and is None
    for a file that does not follow that pattern, which is reported rather
    than hidden.
    """
    name: str
    groups: Optional[int] = None
    kld: Optional[float] = Field(
        None,
        description="The sum of this solution's clusters' Kullback-Leibler "
                    "distances, from the table the run wrote. Null when the "
                    "run left no table. Higher is a sharper motif.")
    best: bool = Field(
        False,
        description="True for the solution with the highest `kld` -- the "
                    "one GibbsCluster itself would nominate. A label, not a "
                    "filter: every solution is still listed, because "
                    "comparing them is the work.")


class SolutionList(BaseModel):
    """Every solution a run produced, fewest groups first.

    All of them, not just the one the tool nominates as optimal: comparing
    the solutions is the point of running it.
    """
    solutions: list[Solution] = []


class SolutionTable(BaseModel):
    """One solution's peptide table, a page at a time.

    The columns are GibbsCluster 2.0's documented fourteen. A real `.ds.out`
    row has twenty-four whitespace-separated fields, ten of which are
    literal labels printed in front of the value they name; those are
    dropped. A file with no header line is named by column count instead,
    and if that does not match either, the columns come back as `col1`,
    `col2`... -- a wrong header on a numeric column is worse than none.
    """
    name: str
    groups: Optional[int] = None
    total: int
    offset: int
    limit: int
    columns: list[str] = []
    rows: list[dict[str, Any]] = []


class LogoImage(BaseModel):
    """One sequence logo.

    `cluster` alone does not identify it: every solution of a run numbers
    its clusters from one, so a three-solution run has three "cluster 1"
    logos. `solution` is what separates them.
    """
    name: str
    solution: Optional[str] = None
    groups: Optional[int] = None
    cluster: Optional[int] = None
    url: str
    size_bytes: int


class LogoGallery(BaseModel):
    """GibbsCluster's sequence logos, which are already on disk.

    Part II §24.4: the PNGs exist for every past run, so this endpoint is
    pure gain with no pipeline change.
    """
    solution: Optional[str] = None
    solutions: list[str] = []
    images: list[LogoImage] = []


class FilterSource(BaseModel):
    source: str
    path: str
    present: bool


class FilterRequest(BaseModel):
    """A filter to preview or to build.

    `binding_types` accepts either this API's level codes (`SB`) or the
    labels the Streamlit page used ("Strong Binders"), because
    `filtering.normalise_binding_types` already understood both and the
    files on disk were written by a page that spoke the second.
    """
    sources: list[str] = Field(
        ..., min_length=1,
        description="Which MHC results to read: NetMHCpan, NetMHCIIpan, or "
                    "both. Reading both is what makes a peptide "
                    "'promiscuous across class I and class II' mean "
                    "anything.")
    binding_types: list[str] = Field(..., min_length=1)
    use_promiscuity: bool = False
    promiscuity_threshold: int = Field(1, ge=1, le=512)


class FilterRung(BaseModel):
    threshold: int
    peptides: dict[str, int] = {}


class FilterPreview(BaseModel):
    """What a filter would select, without writing anything.

    The ladder is the point: counts at every promiscuity threshold off a
    single scan, so the threshold control can be labelled rather than
    guessed at. Pressing Build overwrites six FASTA files that nine later
    steps read, which is not a way to find out what a number does.
    """
    sources_read: list[str] = []
    warnings: list[str] = []
    n_peptides_scanned: int = 0
    n_selected: int = 0
    peptides: dict[str, int] = {}
    ladder: list[FilterRung] = []


class FilterResult(BaseModel):
    """What a build wrote."""
    sources_read: list[str] = []
    warnings: list[str] = []
    peptides: dict[str, int] = {}
    proteins: dict[str, int] = {}
    summary_csv: Optional[str] = None
    written: dict[str, str] = {}


class FilterSet(BaseModel):
    path: str
    present: bool
    n_records: int = 0


class FilterState(BaseModel):
    """The sets on disk now, and the parameters that produced them.

    `recorded` matters: six FASTA files whose filter nobody remembers are
    six files nobody can defend in a methods section.
    """
    sources: list[FilterSource] = []
    sets: dict[str, FilterSet] = {}
    summary_csv: Optional[str] = None
    recorded: Optional[dict[str, Any]] = None


class FilterSummaryPage(BaseModel):
    """A page of `inputs/mhc_filtered_summary.csv`, most promiscuous first.

    Read in the order the CSV was written rather than re-sorted, so row 1 of
    the page is row 1 of the file somebody downloaded.
    """
    total: int
    offset: int
    limit: int
    columns: list[str] = []
    rows: list[dict[str, Any]] = []


class AntigenSummary(BaseModel):
    """Vaxign-ML's verdict on the candidate proteins.

    `source` is "results" or "none", so a zero that means "none were
    protective" stays distinct from a zero that means "nothing was read".
    """
    n_candidates: int = 0
    n_protective: int = 0
    protective: list[str] = []
    source: Literal["results", "none"] = "none"
    note: Optional[str] = None


class FigureExport(BaseModel):
    """How a figure is exported, and the palettes it can be drawn with.

    `scale` is `dpi / base_dpi`. The two are sent together because the
    Streamlit app named its PNGs `_600dpi` and rasterised at scale 3, which
    is 300 -- a filename and a file that disagreed for every figure this
    pipeline has ever exported.
    """
    dpi: int
    scale: int
    base_dpi: int
    theme: str
    font_family: str
    formats: list[str] = []
    palettes: dict[str, list[str]] = {}


class FigurePanel(BaseModel):
    """One figure: its identity, its numbers, and its opening settings.

    `has_data` is the difference between a tool that ran and found nothing
    and a tool that has not run. The grid must not draw those alike.
    """
    slug: str
    number: int
    name: str
    category_field: str
    value_field: str
    orientation: Literal["v", "h"]
    sort_by: Optional[str] = None
    filenames: dict[str, str] = {}
    defaults: dict[str, Any] = {}
    records: list[dict[str, Any]] = []
    has_data: bool = False
    saved: list[str] = []


class FigureBundle(BaseModel):
    counts: dict[str, Optional[int]] = Field(
        {},
        description="Sequences reaching each stage. Null where that stage "
                    "has not run, which is not the same as zero.")
    alleles: list[str] = []
    export: FigureExport
    figures: list[FigurePanel] = []


class SavedFigure(BaseModel):
    name: str
    size_bytes: int
    modified: float


class SavedFigures(BaseModel):
    directory: str
    files: list[SavedFigure] = []


class ToolResultRow(BaseModel):
    """One tool's main result file: where it is, how much of it there is.

    Listed whether or not the tool has run. `rows` is null for a tool with
    no result at all and 0 for one whose result file is empty, which are
    different outcomes.
    """
    step: int
    key: str
    tool: str
    found: bool = False
    rows: Optional[int] = None
    source: Optional[str] = None
    size_kb: Optional[float] = None
    note: Optional[str] = None
    error: Optional[str] = None
    canonical: str
    collected: bool = False


class CollectedState(BaseModel):
    """What is in the project's `results/` folder now.

    Read off the disk rather than remembered from the last collect, so a
    refresh -- or a project collected a month ago -- still offers its
    downloads.
    """
    n_files: int = 0
    workbook: Optional[str] = None
    archive: Optional[str] = None
    modified: float


class ResultsSummary(BaseModel):
    n_tools: int
    n_found: int
    total_rows: int
    total_kb: float
    rows: list[ToolResultRow] = []
    on_disk: Optional[CollectedState] = None


class CollectedFile(BaseModel):
    tool: str
    name: str
    rows: int


class WorkbookSheet(BaseModel):
    name: str
    rows: int
    truncated: bool = Field(
        False,
        description="True when the sheet hit Excel's 1,048,576-row cap and "
                    "was cut. The CSV beside it is whole.")


class SkippedResult(BaseModel):
    tool: str
    reason: str


class CollectResult(BaseModel):
    files: list[CollectedFile] = []
    sheets: list[WorkbookSheet] = []
    skipped: list[SkippedResult] = []
    workbook: str
    archive: Optional[str] = None


class SafetyTool(BaseModel):
    """One safety predictor's result, as the intersection card reads it."""
    present: bool = False
    total: int = 0
    safe: int = 0
    path: str
    error: Optional[str] = None


class SafetyFile(BaseModel):
    path: str
    n_peptides: int
    modified: float


class SafetySummary(BaseModel):
    """AlgPred and ToxinPred, and how far they agree.

    `present` on each tool is separate from its counts on purpose: a tool
    that ran and cleared nothing reports `present: true, safe: 0`, and one
    that has not run reports `present: false`. The same zero means two
    different things and only one of them is worth acting on.
    """
    algpred: SafetyTool
    toxinpred: SafetyTool
    both: int = 0
    ready: bool = False
    peptide_source: Optional[str] = None
    protein_source: Optional[str] = None
    existing: Optional[SafetyFile] = None


class SafetyWritten(BaseModel):
    path: str
    n: int
    source: str


class SafetyResult(BaseModel):
    peptides: SafetyWritten
    proteins: Optional[SafetyWritten] = None
    unresolved: list[str] = Field(
        [],
        description="Ids both tools cleared that no peptide FASTA has, which "
                    "means the results and the FASTA are from different runs.")


class ExtractRequest(BaseModel):
    protective: Optional[list[str]] = Field(
        None,
        description="The protective protein accessions. Omitted, they are "
                    "read from the result file, so a client need not fetch "
                    "the summary first.")


class ExtractResult(BaseModel):
    """What the SB shortlist extraction did.

    `written: false` with a `note` is the normal answer when nothing
    qualified. An empty shortlist file would be worse than none, because the
    next step would run on it without complaint.
    """
    n_protective: int = 0
    n_extracted: int = 0
    path: str
    written: bool = False
    note: Optional[str] = None


class AlleleSpecies(BaseModel):
    name: str
    count: int


class AlleleCatalogue(BaseModel):
    """What a binding predictor can be asked for.

    `total` and `offered` are separate on purpose. The class II table is
    DR-only -- no DQ, no DP -- and an endpoint that reported only what it
    offers would make that invisible. See Part II §24.2.
    """
    mhc_class: Literal["mhc1", "mhc2"]
    species: list[AlleleSpecies] = []
    alleles: list[str] = []
    total: int
    offered: int
    #: How many the filter matched, before `limit` cut the list down, and
    #: whether it did. Both were computed and then dropped on the way out
    #: for want of a field here, which left a picker that could show 300 of
    #: 2,915 alleles with nothing on screen saying so.
    matched: int = 0
    truncated: bool = False
    gap_note: Optional[str] = None


class ErrorResponse(BaseModel):
    detail: str
