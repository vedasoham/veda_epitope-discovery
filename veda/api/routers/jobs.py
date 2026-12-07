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
from pathlib import Path

from fastapi import APIRouter, HTTPException, Query, Request, status
from sse_starlette.sse import EventSourceResponse

from veda import projects as registry_mod
from veda.api import schemas
from veda.api.deps import JobsDep, ProjectDep, RegistryDep
from veda.services import runstatus
from veda.services.jobs import JobConflict

router = APIRouter(prefix="/projects/{project_id}/steps", tags=["jobs"])

#: How often the log tail looks for new bytes. Fast enough to feel live,
#: slow enough that tailing a log on a mounted share is not a flood of
#: network round trips.
LOG_POLL = 0.5

#: A step that has produced nothing yet still gets a folder, because the
#: status file has to live somewhere the next request can find it.
def _step_dir(project, step_key):
    directory = Path(project.get("directory", ""))
    return directory / step_key


def _paths(project, step_key):
    folder = _step_dir(project, step_key)
    return {
        "folder": folder,
        "status": folder / "status.txt",
        "stop": folder / "STOP",
        "log": folder / f"{step_key}.log",
    }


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


def _gate_reason(project, step_key):
    """Why Run is disabled, in the sentence the user is shown.

    Only the reasons that are knowable without running anything live here.
    The per-tool gates -- no consent, no Docker image, nothing in the
    length range -- arrive with their steps in Phases 3 and 4; this is the
    hook they attach to, and it already handles the two that apply to every
    step.
    """
    if registry_mod.moved_away(project):
        return ("This project's folder is missing. Use Locate to point it "
                "at where the data is now.")
    directory = Path(project.get("directory", ""))
    warning = registry_mod.space_warning(directory)
    if warning:
        return warning
    return None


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
