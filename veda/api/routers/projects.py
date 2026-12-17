"""Projects: the registry, and what a page needs to show about one.

Every handler here is a thin wrapper over `veda.projects`, which already
does the work and already raises messages meant to be shown as they are.
That is why the wrappers are thin: a second opinion about what "the folder
is gone" means to a user would be a second message to keep in step.

THE ONE THING THAT IS NOT A WRAPPER
-----------------------------------
`missing`. A project whose directory has gone -- an unmounted share, a
renamed folder, a drive that is not plugged in -- is not an error and must
not 404. It is a normal state with its own affordance: the card shows a
"Locate" action and `POST …/relocate` fixes it. Losing that distinction
means a user whose USB drive is unplugged is told their project does not
exist.

LOCKS
-----
`held_elsewhere` is answered against the session id in the request header,
not against anything the server remembers. Two tabs are two sessions; the
second is told the first has it open. See `deps.get_session_id`.
"""

import time
from pathlib import Path

from fastapi import APIRouter, HTTPException, Query, status

from veda import config
from veda import projects as registry_mod
from veda import steps as step_registry
from veda.api import schemas
from veda.api.deps import JobsDep, ProjectDep, RegistryDep, SessionDep

router = APIRouter(prefix="/projects", tags=["projects"])


def _summary(rec, adopted=False):
    """A registry record -> the summary a card draws itself from.

    `status` is passed through as the registry writes it; `finished` and
    `archived` are derived so a client can use either. The derivation lives
    here rather than in the record because the record has one field and two
    booleans would be two things to keep in step.
    """
    directory = Path(rec.get("directory", ""))
    stage = rec.get("stage") or {}
    status = rec.get("status") or "ongoing"
    return {
        "id": rec.get("id"),
        "name": rec.get("name") or "",
        "directory": str(directory),
        "status": status if status in ("ongoing", "finished", "archived") else "ongoing",
        "created": rec.get("created"),
        "modified": rec.get("modified"),
        "last_opened": rec.get("last_opened"),
        "finished_at": rec.get("finished_at"),
        "finished": status == "finished",
        "archived": status == "archived",
        "note": rec.get("note") or None,
        "missing": registry_mod.moved_away(rec),
        "steps_done": int(stage.get("done") or 0),
        "steps_total": int(stage.get("total") or len(registry_mod.PIPELINE_STEPS)),
        "has_results": bool(stage.get("has_results")),
        "next_step": stage.get("next"),
        "adopted": bool(adopted),
    }


def _detail(rec, session_id, adopted=False):
    out = _summary(rec, adopted=adopted)
    directory = Path(rec.get("directory", ""))
    # A missing directory is not scanned: every call would be a failed stat
    # against a share that is not there, and each one can take seconds.
    if out["missing"]:
        out.update({"statuses": {}, "space": None, "space_warning": None,
                    "lock": None, "held_elsewhere": False})
        return out
    info = registry_mod.space_info(directory)
    space = None
    if info:
        total = info.get("total") or 0
        space = {"path": str(directory), "total_bytes": total,
                 "free_bytes": info.get("free") or 0,
                 "used_bytes": info.get("used") or 0,
                 "percent": info.get("used_pct") or 0.0}
    out.update({
        "statuses": registry_mod.statuses_for(directory),
        "space": space,
        "space_warning": registry_mod.space_warning(directory),
        # The whole lock record, not just a flag: the clash is drawn as a
        # pill with a hover card saying who has it and since when, which
        # needs the contents.
        "lock": registry_mod.read_lock(directory),
        "held_elsewhere": bool(
            registry_mod.held_elsewhere(directory, session_id)),
    })
    return out


def _guard(fn, *args, **kwargs):
    """Run a registry call, turning its message into a 400 as written."""
    try:
        return fn(*args, **kwargs)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=str(exc))


# --- the list ----------------------------------------------------------------

@router.get("", response_model=list[schemas.ProjectSummary])
def list_projects(registry: RegistryDep,
                  q: str | None = Query(None, description="Search text"),
                  include_archived: bool = Query(False)):
    """Every project, most recently opened first.

    Progress is re-scanned here rather than trusted from the registry file,
    because a step can finish while nobody is looking -- a run left going
    overnight, or output copied in from elsewhere. The scan is cached for
    ten seconds, which is what makes asking on every list affordable.
    """
    state = registry.refreshed()
    records = state.get("projects", [])
    if q:
        records = registry_mod.search(records, q)
    if not include_archived:
        records = [r for r in records if r.get("status") != "archived"]
    # Most recently opened first; a project never opened sorts by when it was
    # made, so a brand-new project appears at the top rather than the bottom.
    records = sorted(
        records,
        key=lambda r: (r.get("last_opened") or r.get("created") or ""),
        reverse=True)
    return [_summary(r) for r in records]


@router.post("", response_model=schemas.ProjectDetail,
             status_code=status.HTTP_201_CREATED)
def create_project(req: schemas.CreateProjectRequest, registry: RegistryDep,
                   session_id: SessionDep):
    """Register a project and make its folder.

    `directory` is optional, and leaving it out is the ordinary case: VEDA
    makes the folder itself under `config.projects_root()`, so creating a
    project is a name and nothing else. Choosing one is still there, for an
    external drive, a share, or a folder that already holds pipeline output.

    A folder that already holds pipeline output is adopted rather than
    refused. That is how an analysis run before this version, or copied from
    a colleague, gets a project -- and refusing it would mean the only way
    to open existing results is to recreate them.

    The default is resolved inside `registry.mutate`, under its lock,
    rather than out here: two tabs creating at once would otherwise be
    handed the same path, and the second would be told its own new project
    is already using the folder.
    """
    rec, adopted = _guard(registry.mutate, registry_mod.create,
                          req.name, req.directory,
                          root=config.projects_root())
    return _detail(rec, session_id, adopted=adopted)


# Declared above `/{project_id}`: route matching is in declaration order, and
# below it this would be read as a project whose id is "default-directory".
@router.get("/default-directory", response_model=schemas.DefaultDirectory)
def default_directory(registry: RegistryDep,
                      name: str = Query("", max_length=120)):
    """Where a project called `name` would go, for the page to show.

    Creates nothing -- see `projects.default_project_dir`. An empty name
    still answers, with the fallback slug, so the field can show the
    destination before anything has been typed rather than appearing when
    the first letter lands.
    """
    root = config.projects_root()
    directory = _guard(registry_mod.default_project_dir,
                       registry.load(), name, root)
    return {"directory": str(directory), "root": str(root),
            "name": directory.name, "exists": directory.is_dir()}


# --- one project --------------------------------------------------------------

@router.get("/{project_id}", response_model=schemas.ProjectDetail)
def get_project(project: ProjectDep, session_id: SessionDep):
    return _detail(project, session_id)


@router.patch("/{project_id}/name", response_model=schemas.ProjectDetail)
def rename_project(project_id: str, req: schemas.RenameProjectRequest,
                   registry: RegistryDep, session_id: SessionDep):
    registry.record(project_id)
    _guard(registry.mutate, registry_mod.rename, project_id, req.name)
    return _detail(registry.record(project_id), session_id)


@router.patch("/{project_id}/note", response_model=schemas.ProjectDetail)
def set_note(project_id: str, req: schemas.NoteRequest,
             registry: RegistryDep, session_id: SessionDep):
    registry.record(project_id)
    _guard(registry.mutate, registry_mod.set_note, project_id, req.note)
    return _detail(registry.record(project_id), session_id)


@router.patch("/{project_id}/archived", response_model=schemas.ProjectDetail)
def archive_project(project_id: str, req: schemas.ArchiveRequest,
                    registry: RegistryDep, session_id: SessionDep):
    registry.record(project_id)
    _guard(registry.mutate, registry_mod.archive, project_id,
           archived=req.archived)
    return _detail(registry.record(project_id), session_id)


@router.patch("/{project_id}/finished", response_model=schemas.ProjectDetail)
def mark_finished(project_id: str, req: schemas.FinishedRequest,
                  registry: RegistryDep, session_id: SessionDep):
    registry.record(project_id)
    _guard(registry.mutate, registry_mod.mark_finished, project_id,
           finished=req.finished)
    return _detail(registry.record(project_id), session_id)


@router.post("/{project_id}/relocate", response_model=schemas.ProjectDetail)
def relocate_project(project_id: str, req: schemas.RelocateProjectRequest,
                     registry: RegistryDep, session_id: SessionDep):
    """Point a project at where its data actually is now.

    The fix for `missing`. A share that was mounted somewhere else today, a
    folder that was renamed, a drive that came back on a different letter --
    none of those are the project being gone.
    """
    registry.record(project_id)
    _guard(registry.mutate, registry_mod.relocate, project_id, req.directory)
    return _detail(registry.record(project_id), session_id)


@router.post("/{project_id}/duplicate", response_model=schemas.ProjectDetail,
             status_code=status.HTTP_201_CREATED)
def duplicate_project(project_id: str, req: schemas.DuplicateProjectRequest,
                      registry: RegistryDep, session_id: SessionDep):
    """Copy a project. `copy_data` decides whether the results come too.

    Without it this is a new project pointed at a new empty folder with the
    same settings, which is the common case: re-running an analysis with one
    parameter changed.
    """
    registry.record(project_id)
    rec = _guard(registry.mutate, registry_mod.duplicate, project_id,
                 req.new_name, req.directory, copy_data=req.copy_data,
                 root=config.projects_root())
    if isinstance(rec, tuple):
        rec = rec[0]
    return _detail(rec, session_id)




@router.post("/{project_id}/export", response_model=schemas.ExportResponse)
def export_project(project_id: str, req: schemas.ExportRequest,
                   registry: RegistryDep):
    """Zip a project up. `results` leaves the intermediates behind.

    The difference is large and worth the flag: a full export of a real run
    carries every batch file NetMHC wrote, which is most of the gigabytes
    and none of the answers.
    """
    registry.record(project_id)
    path = _guard(registry.mutate, registry_mod.export_zip, project_id,
                  req.dest_dir, mode=req.mode)
    if isinstance(path, tuple):
        path = path[0]
    path = Path(path)
    return {"path": str(path), "mode": req.mode,
            "size_bytes": path.stat().st_size if path.exists() else 0}


@router.delete("/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_project(project_id: str, registry: RegistryDep, jobs: JobsDep,
                   delete_files: bool = Query(False)):
    """Forget a project. Optionally delete its folder too.

    Refuses while anything is running in it. Deleting the folder under a
    NetMHC run leaves the tool writing into a directory that no longer has
    a name, and the run neither stops nor produces anything.
    """
    registry.record(project_id)
    active = jobs.active_jobs(project_id)
    if active:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail=f"{active[0].step_key} is still running in this project. "
                   f"Stop it first.")
    _guard(registry.mutate, registry_mod.remove, project_id,
           delete_files=delete_files)
    return None


# --- steps and locks ----------------------------------------------------------

@router.get("/{project_id}/steps", response_model=list[schemas.StepState])
def project_steps(project: ProjectDep, jobs: JobsDep):
    """Every step and where it stands, in sidebar order.

    `statuses_for` reads the folder and nothing else, which is right: it
    answers "what output is on disk". It cannot answer "what is happening
    now", and the sidebar needs both -- a DeepTMHMM run takes the better
    part of an hour, during which the folder holds no output and the
    sidebar said "next to run" about the step that was running. So the
    live jobs are laid over the disk reading here, where both are to hand,
    rather than inside a function whose whole contract is the filesystem.
    """
    directory = Path(project.get("directory", ""))
    if registry_mod.moved_away(project):
        return [{"label": label, "status": "pending"}
                for label in registry_mod.STEP_LABELS]
    statuses = registry_mod.statuses_for(directory)
    running = {job.step_key for job in jobs.active_jobs(project["id"])}
    live = {step.label for step in step_registry.ALL if step.key in running}
    return [{"label": label,
             "status": "running" if label in live
                       else statuses.get(label, "pending")}
            for label in registry_mod.STEP_LABELS]


@router.post("/{project_id}/lock", response_model=schemas.ProjectDetail)
def acquire(project: ProjectDep, session_id: SessionDep,
            registry: RegistryDep):
    """Claim this project for this browser tab."""
    directory = Path(project.get("directory", ""))
    registry_mod.acquire_lock(directory, session_id)
    return _detail(registry.record(project["id"]), session_id)


@router.delete("/{project_id}/lock", status_code=status.HTTP_204_NO_CONTENT)
def release(project: ProjectDep, session_id: SessionDep):
    """Give it back. Called when a tab closes the project or navigates home.

    Not doing this is why stale locks were a problem: a project on a share
    left locked by a tab somebody closed is a project nobody else can open
    until the lock goes stale on its own.
    """
    registry_mod.release_lock(Path(project.get("directory", "")), session_id)
    return None


@router.post("/{project_id}/touch", response_model=schemas.ProjectDetail)
def touch(project_id: str, registry: RegistryDep, session_id: SessionDep):
    """Record that this project was just opened, for the home page order."""
    registry.record(project_id)
    _guard(registry.mutate, registry_mod.touch, project_id)
    return _detail(registry.record(project_id), session_id)
