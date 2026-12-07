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
    label: str
    status: Literal["done", "active", "pending", "view"]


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
    directory: str


class RenameProjectRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)


class RelocateProjectRequest(BaseModel):
    directory: str


class DuplicateProjectRequest(BaseModel):
    new_name: str = Field(min_length=1, max_length=120)
    directory: str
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


class ErrorResponse(BaseModel):
    detail: str
