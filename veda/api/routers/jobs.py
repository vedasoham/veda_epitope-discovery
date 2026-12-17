"""Starting, stopping and watching a step.

The log stream is the part worth reading carefully. It keeps a rule the
Streamlit app learned the hard way: **the log is available whenever it
exists, not only while a run is going.** That is exactly when somebody who
has just been told "the run failed, check the logs" needs it, and a drawer
that empties the moment a job ends is useless to them.

So `/log` tails a file, not a job. It works for a finished run, a failed
run, a run started by a server that has since been restarted, and a run
that is still going -- and only the last of those gets live updates.
"""

import asyncio
import shutil
from datetime import datetime
from pathlib import Path

from fastapi import (APIRouter, File, HTTPException, Query, Request, status,
                     UploadFile)
from sse_starlette.sse import EventSourceResponse

from veda import projects as registry_mod
from veda import steps as step_registry
from veda import veda_log
from veda.api import schemas
from veda.api.deps import JobsDep, ProjectDep, RegistryDep
from veda.api.steppaths import paths as _paths
from veda.api.steppaths import project_dir as _project_dir
from veda.api.steppaths import step_or_404 as _step_or_404
from veda.services import (docker_probe, fasta, fsinfo, runstatus,
                           tabular, uploads)
from veda.services import step1 as step1_svc
from veda.services.jobs import JobConflict

router = APIRouter(prefix="/projects/{project_id}/steps", tags=["jobs"])

#: How often the log tail looks for new bytes. Fast enough to feel live,
#: slow enough that tailing a log on a mounted share is not a flood of
#: network round trips.
LOG_POLL = 0.5

# --- step 1's two input routes ------------------------------------------------

@router.get("/upload/options", response_model=schemas.Step1Options)
def step1_options(project: ProjectDep):
    """What step 1 can take, and what is already in the folder.

    The second route -- a file already in the project folder -- is not
    redundant with uploading. The file is often already where the project
    lives, because it was put there deliberately or because the project
    folder is a mount on another machine. A browser cannot choose where its
    own file dialog opens; that is the browser's rule, not something an app
    can change.
    """
    directory = _project_dir(project)
    return {
        "candidates": step1_svc.candidates(directory),
        "suffixes": list(step1_svc.accepted_suffixes()),
        "species": [{"code": c, "label": l}
                    for c, l in step1_svc.species_choices()],
        # The same rule the validator enforces, so the panel can say what
        # a FragPipe export needs before the user picks one. Sent from
        # here rather than hard-coded in the client: a second copy of a
        # schema is a copy that drifts.
        "column_rules": step1_svc.column_rules(),
    }


@router.get("/upload/probe", response_model=schemas.ProbeResponse)
def step1_probe(project: ProjectDep, file: str = Query(...),
                keywords: list[str] = Query([])):
    """Look at a file and say what is in it. Writes nothing.

    This is what fills the panel before anything runs, so it has to be safe
    to call on every keystroke of the species picker.
    """
    directory = _project_dir(project)
    # Stricter than `uploads.safe_path`, on purpose, and the two differ for
    # a reason. An upload's name comes from a human's filesystem and is
    # *reduced* to its basename, which is what Streamlit did and what keeps
    # a project folder readable by both. This name comes from a list this
    # server just handed out, so anything containing a separator is a client
    # bug -- and answering "passwd is not in this project folder" would
    # imply the request had been a reasonable one.
    if file != Path(file).name or file in ("", ".", ".."):
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            detail=f"{file!r} is not a plain file name.")
    target = uploads.safe_path(directory, file)
    if target is None:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            detail=f"{file!r} is not a plain file name.")
    if not target.exists():
        # A plain name that is not there. Distinct from `ok: false`, which
        # means the file was read and found unusable.
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            detail=f"{target.name} is not in this project folder.")
    return step1_svc.probe(target, keywords)


@router.post("/upload/file", response_model=schemas.UploadResponse,
             status_code=status.HTTP_201_CREATED)
async def step1_upload(project: ProjectDep,
                       upload: UploadFile = File(...)):
    """Take a file into the project folder.

    Two things this does that the framework does not. The name is reduced to
    a basename and checked to be inside the project folder first --
    `UploadFile.filename` is a string from the request body and FastAPI does
    not sanitise it at all, so "../../../../tmp/x.fasta" and
    "/etc/cron.d/x.fasta" both arrive intact. And the bytes are streamed to
    disk in 1 MiB pieces rather than read into memory, because a FragPipe
    export is routinely hundreds of megabytes and occasionally more.
    """
    directory = _project_dir(project)
    if not directory.is_dir():
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail="This project's folder is missing. Use Locate to point it "
                   "at where the data is now.")

    target = uploads.safe_path(directory, upload.filename)
    if target is None:
        veda_log.warn("data", "upload_rejected", reason="unsafe filename",
                      name=str(upload.filename))
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            detail=f"Rejected: {upload.filename!r} is not a plain file name.")

    if step1_svc.detect_mode(target) is None:
        # Refused here rather than at Run. A file saved and then found
        # unusable leaves the user with something in their project folder
        # that nothing will ever read.
        raise HTTPException(
            status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail=f"{target.name} is neither a FragPipe export nor a "
                   "protein FASTA. Step 1 takes: "
                   + ", ".join(step1_svc.accepted_suffixes()))

    written = await asyncio.to_thread(
        uploads.write_stream, upload.file, target)
    veda_log.data_event("upload", dest=str(target),
                        original_name=str(upload.filename), bytes=written)
    fsinfo.invalidate()
    return {"name": target.name, "path": str(target),
            "size_bytes": written, "mode": step1_svc.detect_mode(target)}


@router.get("/{step_key}", response_model=schemas.StepDetail)
def step_detail(project: ProjectDep, step_key: str, jobs: JobsDep,
                input: str | None = Query(None)):
    """Everything a client needs to draw this step in this project.

    One request rather than five. A step panel needs the step's shape, which
    inputs are present, which one it will use, what is on disk, what the
    length filter would drop, and what the step is doing -- and a panel
    assembled from five round trips shows a different mix of stale and fresh
    on every load.
    """
    step = _step_or_404(step_key)
    directory = _project_dir(project)
    paths = _paths(project, step_key)

    try:
        chosen = step_registry.resolve_input(step, directory, input)
    except ValueError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=str(exc))

    # What the last run was actually given, which is not what `resolve_input`
    # would hand a run started now. The File Status rows describe a finished
    # run whenever there is one, so they follow this rather than the
    # fallback -- a step run on `WB_peptides.fasta` reported `SB` for ever,
    # because `SB` sorts first in the list and the row was built from the
    # guess. A caller that named a file is asking about that file, so its
    # choice still wins.
    ran_on = step_registry.last_input(step, directory)
    shown = chosen
    if input is None and ran_on is not None:
        shown = directory / ran_on

    state = jobs.state_of(project["id"], step_key, paths["status"])
    # No parameters, deliberately. This used to pass `defaults(step)` on the
    # grounds that the panel opens on them -- true for one render, and
    # wrong from the first click after it. The parameters live in the
    # client until Run, and this answer is never recomputed when one
    # changes, so judging them here reported "Choose at least one allele."
    # however many were chosen and left Run dead on both MHC steps and on
    # DeepTMHMM. The client shows the parameter's own `required_reason`;
    # the run itself is still refused with the same sentence.
    state["gate_reason"] = _gate_reason(project, step_key,
                                        input_path=chosen)

    report = None
    if (step_registry.filters_length(step)
            and chosen is not None and chosen.exists()):
        # At the defaults, which is what the panel opens on. IFNEpitope's
        # minimum follows its window slider, so the client asks again
        # through /length when that moves.
        report = fasta.length_report(
            chosen,
            min_len=step_registry.effective_min_len(
                step, step_registry.defaults(step)),
            max_len=step.max_len)

    detail = step.describe()
    detail.update({
        "project_id": project["id"],
        "inputs": step_registry.available_inputs(step, directory),
        # Null, not "", when step 1 has nothing yet. An empty string reads
        # as a path and a client would render it as one.
        "chosen_input": str(chosen) if chosen else None,
        "chosen_input_exists": bool(chosen and chosen.exists()),
        "last_input": ran_on,
        "last_parameters": step_registry.last_parameters(step, directory),
        "files": _files(step, directory, shown, paths),
        "length_report": report,
        "tally": _tally(step, directory, shown),
        "state": state,
        "defaults": step_registry.defaults(step),
    })
    return detail


def _tally(step, directory, shown):
    """The one-line count of what this step's result says, or None.

    Every step whose output is a verdict per row declares a `tally` --
    which column, which value counts, and the sentence to say about it.
    The count was already being read here for the provenance record; the
    sentence beside it had no reader at all, so five steps finished with a
    file size and nothing about what they found, while Vaxign-ML next door
    showed "19 of 25 candidates scored as protective antigens".

    None when there is nothing honest to say: no tally, no result yet, or
    a result that would not parse as a table. A step that found nothing is
    not that case -- "0 of 29" is the answer, and a silent panel would
    leave somebody wondering whether the run had worked.
    """
    if not step.tally:
        return None
    try:
        result = step_registry.result_path(step, directory, shown)
    except ValueError:
        return None
    if not result.exists():
        return None
    column, value, sentence, _pkey = step.tally
    matching, total = tabular.count_rows_where(result, column, value)
    if matching is None:
        return None
    return {
        "matching": matching,
        "total": total,
        "sentence": sentence.format(n=matching, total=total),
    }


def _files(step, directory, chosen, paths):
    """The File Status rows, present or not.

    A row is listed whether or not the file is there. A result row that
    appears only on success cannot tell you that a run produced nothing,
    which is a different thing from a run that did not happen.
    """
    rows = []
    if chosen is not None:
        rows.append(
            (step.input_label.replace("Select input", "Input").strip(), chosen))
    for label, rel in step.extra_files:
        rows.append((label, directory / rel))
    rows.append(("Output folder", paths["folder"]))
    try:
        rows.append((step.result_label,
                     step_registry.result_path(step, directory, chosen)))
    except ValueError:
        # Vaxign-ML's result is named after its input, so there is no path
        # to show until one is chosen.
        pass
    rows.append(("Log", paths["log"]))

    out = []
    for label, path in rows:
        try:
            stat = path.stat()
        except OSError:
            stat = None
        out.append({
            "label": label,
            "path": str(path),
            "name": path.name,
            "exists": stat is not None,
            "size_bytes": stat.st_size if stat else None,
            "modified": (datetime.fromtimestamp(stat.st_mtime).isoformat()
                         if stat else None),
        })
    return out


@router.post("/{step_key}/run", response_model=schemas.JobState,
             status_code=status.HTTP_202_ACCEPTED)
def run_step(project: ProjectDep, step_key: str, jobs: JobsDep,
             body: schemas.StartJobRequest = schemas.StartJobRequest()):
    """Start the step.

    THE GATE IS CHECKED HERE TOO, not only in the client. The client
    disables Run with `gate_reason`, but a disabled button is a courtesy and
    not a control: this endpoint is reachable with curl, from a tab left
    open since before the share was unmounted, and from a second client that
    never asked. So the same `steps.gate_reason` runs again against the
    state on disk now, and a refusal comes back as 422 with the sentence
    rather than as a run that fails four minutes later.

    409 means this step is already running in this project. That is a
    conflict and not an error: the right response is to watch the run that
    is going, which is why the message names it.
    """
    step = _step_or_404(step_key)
    directory = _project_dir(project)

    if step.runner is None:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            detail=f"{step.label} does not run a tool. It has no Run button.")

    try:
        chosen = step_registry.resolve_input(step, directory, body.input)
        params = step_registry.coerce(step, body.params)
    except ValueError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=str(exc))

    # Gated before run_kwargs, which needs an input to exist. The gate's
    # sentence is the better answer to "there is nothing to run on".
    blocked = _gate_reason(project, step_key, params, input_path=chosen)
    if blocked:
        # 422, by number: Starlette has deprecated one spelling of
        # the constant and not settled on the next.
        raise HTTPException(422, detail=blocked)

    work = step_registry.folder(step, directory)
    if body.force:
        # Start Fresh. Only the step's own folder, and only on an explicit
        # ask: the two MHC steps resume from completed batches by default,
        # and a run that silently discarded an hour of finished batches
        # would be the worst kind of helpful.
        #
        # THE GUARD BELOW IS NOT DEFENSIVE PROGRAMMING. Step 1's working
        # directory *is* the project directory -- peptide.fasta and
        # master_proteins.fasta sit at the top where every later step looks
        # for them. So `force` on step 1 reaches this line with `work`
        # pointing at the whole project, and an rmtree would take the
        # project folder, every finished run in it, and whatever else the
        # user keeps there.
        if work.resolve() == directory.resolve():
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                detail=f"{step.label} writes into the project folder itself, "
                       "so there is no output of its own to clear. Delete "
                       "peptide.fasta by hand if you mean to start over.")
        if work.exists():
            shutil.rmtree(work)
    work.mkdir(parents=True, exist_ok=True)

    # The filtered copy of the input is written *after* Start Fresh has
    # emptied the folder and before the runner is handed a path, because it
    # is written into that folder. Doing it earlier would delete it again.
    # See steps.prepare_input for why a file has to be written at all.
    try:
        prepared, kept, total = step_registry.prepare_input(
            step, directory, chosen, params)
    except OSError as exc:
        raise HTTPException(
            status.HTTP_507_INSUFFICIENT_STORAGE,
            detail=f"Could not write the filtered input into {work.name}: "
                   f"{exc.strerror or exc}")

    try:
        kwargs = step_registry.run_kwargs(step, directory, body.params,
                                          input_path=prepared)
    except ValueError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=str(exc))

    # `run_kwargs` puts stop_file in with the runner's arguments, because
    # that is where the runner wants it. `jobs.start` takes it as its own
    # keyword and re-injects it, so passing both is two values for one name.
    # The job manager's copy wins either way; they are the same path.
    kwargs.pop("stop_file", None)

    try:
        jobs.start(
            project["id"], step_key, step.runner,
            log_path=step_registry.log_path(step, directory),
            status_path=step_registry.status_path(step, directory),
            stop_file=step_registry.stop_path(step, directory),
            project_dir=directory,
            record_as=step.key,
            # Both files, when they differ. `input_file` is what the tool
            # was actually given, which is what the Streamlit app recorded;
            # `source_file` is what the user picked, and without it a
            # provenance entry naming `input_filtered.fasta` says nothing
            # about which peptide set the run came from.
            record_inputs=_recorded_inputs(chosen, prepared, kept, total),
            record_outcome=_recorded_outcome(step, directory, chosen),
            **kwargs)
    except JobConflict as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=str(exc))

    state = jobs.state_of(project["id"], step_key,
                          step_registry.status_path(step, directory))
    state["gate_reason"] = None
    return state


@router.get("/{step_key}/length", response_model=schemas.LengthFilter)
def step_length(project: ProjectDep, step_key: str,
                input: str | None = Query(None),
                min_len: int | None = Query(None, ge=1, le=10_000),
                max_len: int | None = Query(None, ge=1, le=10_000)):
    """How many sequences this step's filter would keep, at this setting.

    The badge the panel shows before a run. `min_len` and `max_len` override
    the step's own, which is how IFNEpitope's window drives it: the client
    moves the slider and asks again, rather than the server guessing which
    mode the panel is in.

    It counts a file the step already offers -- `resolve_input` refuses any
    other path -- so this reads nothing the step would not read anyway.
    """
    step = _step_or_404(step_key)
    directory = _project_dir(project)
    try:
        chosen = step_registry.resolve_input(step, directory, input)
    except ValueError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=str(exc))
    if chosen is None or not chosen.exists():
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            detail=f"{step.label} has no input to measure yet.")
    if not step_registry.filters_length(step):
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            detail=f"{step.label} does not filter its input by length.")

    low = min_len if min_len is not None else step_registry.effective_min_len(
        step, step_registry.defaults(step))
    high = max_len if max_len is not None else step.max_len
    if low is not None and high is not None and low > high:
        raise HTTPException(
            422, detail=f"A minimum of {low} and a maximum of {high} would "
                        "keep nothing at all.")
    report = fasta.length_report(chosen, min_len=low, max_len=high)
    return schemas.LengthFilter(input_file=chosen.name, min_len=low,
                                max_len=high, **report)


def _recorded_outcome(step, directory, chosen):
    """A thunk the job calls once it has finished, for the provenance entry.

    Two things are only knowable after the run: where the result actually
    landed, and what it says. The second is the step's `tally` -- the same
    count the results panel shows, keyed by the tally's fourth element,
    which is there for exactly this and had no reader until now.

    Returns `(outputs, parameters)`. Both can be empty: a step with no
    `result_rel`, or a result that will not parse as a table, records what
    it does know rather than inventing the rest. Nothing here may raise
    into the job -- see the caller, which also guards.
    """
    def outcome():
        outputs, extra = {}, {}
        try:
            result = step_registry.result_path(step, directory, chosen)
        except ValueError:
            return outputs, extra
        if result.exists():
            outputs["result_file"] = str(result)
            if step.tally:
                column, value, _sentence, pkey = step.tally
                hits, _total = tabular.count_rows_where(result, column, value)
                if hits is not None:
                    extra[pkey] = hits
        return outputs, extra
    return outcome


def _recorded_inputs(chosen, prepared, kept, total):
    """What the provenance entry says this run was given."""
    record = {"input_file": str(prepared)}
    if Path(prepared) != Path(chosen):
        record["source_file"] = str(chosen)
    if total is not None:
        record.update({"sequences_kept": kept, "sequences_total": total})
    return record


@router.get("/{step_key}/state", response_model=schemas.JobState)
def step_state(project: ProjectDep, step_key: str, jobs: JobsDep):
    """What this step is doing, live or from the file it left behind.

    `gate_reason` carries the sentence that disables the Run button, so the
    client shows the same words as the server's refusal rather than its own
    paraphrase of them. Null means the step can be started.
    """
    paths = _paths(project, step_key)
    state = jobs.state_of(project["id"], step_key, paths["status"])
    state["gate_reason"] = _gate_reason(project, step_key)
    return state


def _gate_reason(project, step_key, params=None, input_path=None):
    """Why Run is disabled, in the sentence the user is shown.

    Two layers. The project-wide reasons are here, because they apply to
    every step and a missing folder is not any one step's problem. The
    per-tool reasons -- no consent, no Docker, an unmountable folder,
    nothing in the length range, no input -- are `steps.gate_reason`, so
    the sentence that disables the button is the same object the server
    would refuse the run with.

    Order: the project-wide ones first. A user whose share is unmounted does
    not need to be told which allele to pick.
    """
    if registry_mod.moved_away(project):
        return ("This project's folder is missing. Use Locate to point it "
                "at where the data is now.")
    directory = _project_dir(project)
    warning = registry_mod.space_warning(directory)
    if warning:
        return warning

    step = step_registry.by_key(step_key)
    if step is None:
        return None
    try:
        return step_registry.gate_reason(
            step, directory, params,
            docker_ok=_docker_ok() if step.needs_container else None,
            input_path=input_path)
    except ValueError as exc:
        return str(exc)


def _docker_ok():
    """Whether the daemon answers. Cached for 30 s by docker_probe."""
    probe = docker_probe.daemon_reachable()
    return bool(getattr(probe, "ok", probe))


@router.post("/{step_key}/stop", response_model=schemas.JobState)
def stop_step(project: ProjectDep, step_key: str, jobs: JobsDep):
    """Ask a run to stop.

    Returns the state rather than 204 so the client can disable Run and show
    "stopping" in the same round trip. A Run button that re-enables while
    the tool is still dying invites a second run into the same folder.
    """
    paths = _paths(project, step_key)
    jobs.stop(project["id"], step_key)
    state = jobs.state_of(project["id"], step_key, paths["status"])
    state["gate_reason"] = _gate_reason(project, step_key)
    return state


@router.get("/{step_key}/events")
async def step_events(request: Request, project: ProjectDep, step_key: str,
                      jobs: JobsDep):
    """Server-sent progress for a running step.

    Emits the current state immediately on connect, so a client that
    subscribes mid-run does not sit blank until the next tick. If nothing is
    running, it sends that one state and closes -- there is nothing to
    stream, and holding the connection open would look like a stall.
    """
    paths = _paths(project, step_key)
    queue, unsubscribe = jobs.subscribe(project["id"], step_key)
    first = jobs.state_of(project["id"], step_key, paths["status"])
    first["gate_reason"] = _gate_reason(project, step_key)

    async def stream():
        try:
            yield {"event": "state", "data": _json(first)}
            if queue is None:
                return
            while True:
                if await request.is_disconnected():
                    return
                try:
                    payload = await asyncio.wait_for(queue.get(), timeout=15)
                except asyncio.TimeoutError:
                    # A comment frame. Proxies and browsers both drop an
                    # idle event stream, and a step can legitimately be
                    # quiet for minutes between batches.
                    yield {"event": "ping", "data": "{}"}
                    continue
                if payload.get("event") == "close":
                    yield {"event": "close", "data": "{}"}
                    return
                yield {"event": "progress", "data": _json(payload)}
        finally:
            unsubscribe()

    return EventSourceResponse(stream())


@router.get("/{step_key}/log")
async def step_log(request: Request, project: ProjectDep, step_key: str,
                   follow: bool = Query(True),
                   tail_bytes: int = Query(64_000, ge=0, le=5_000_000)):
    """The step's log, tailed.

    Starts from the last `tail_bytes` rather than the beginning: a NetMHC
    log over a long run reaches tens of megabytes, and nobody reads the
    first line of it. `follow=false` returns what exists and closes, which
    is what the download button uses.
    """
    log_path = _paths(project, step_key)["log"]

    async def stream():
        offset = 0
        if log_path.exists():
            size = log_path.stat().st_size
            offset = max(0, size - tail_bytes)
        while True:
            chunk, offset = await asyncio.to_thread(_read_from, log_path, offset)
            if chunk:
                for line in chunk.splitlines():
                    yield {"event": "line", "data": line}
            if not follow:
                yield {"event": "close", "data": ""}
                return
            if await request.is_disconnected():
                return
            running = jobs_running(request, project["id"], step_key)
            if not running and not chunk:
                # The run is over and the file has stopped growing. Say so
                # and close, rather than polling a static file forever.
                yield {"event": "close", "data": ""}
                return
            await asyncio.sleep(LOG_POLL)

    return EventSourceResponse(stream())


def jobs_running(request, project_id, step_key):
    return request.app.state.jobs.get_active(project_id, step_key) is not None


def _read_from(path, offset):
    """Bytes added since `offset`, and the new offset. Never raises.

    A log that has been truncated -- a step restarted, rewriting it from
    the top -- shows up as a file shorter than the offset. Resetting to 0
    is right: the alternative is an empty tail forever.
    """
    try:
        size = path.stat().st_size
    except OSError:
        return "", offset
    if size < offset:
        offset = 0
    try:
        with open(path, "r", errors="replace") as handle:
            handle.seek(offset)
            data = handle.read()
            return data, handle.tell()
    except OSError:
        return "", offset


def _json(obj):
    import json
    return json.dumps(obj, default=str)
