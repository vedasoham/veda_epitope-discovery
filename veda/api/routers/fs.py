"""Browsing the machine's folders, and the question Docker will ask later.

The folder browser exists because the operating system's own dialog cannot
be used: a browser cannot choose where its file dialog opens, and VEDA is
routinely pointed at a mounted share that is nowhere near the home
directory. So the server lists folders and the client draws them.

THE CONTAINER CHECK IS NOT A NICETY
-----------------------------------
`GET /fs/container-check` is called when a folder is chosen, and again
server-side before any containerised run. Two separate failures make it
necessary, and both of them used to surface minutes into a run as the
mystifying line "No of seq in the filtered file : 0":

1. Docker's `-v src:dst` is parsed on colons. GVFS names an SFTP mount
   `sftp:host=<address>`, so the path contains colons and Docker exits 125
   with "invalid spec ... too many colons" before the tool starts.
2. A `fuse.gvfsd-fuse` mount made with `user_id=1000` and no `allow_other`
   is unreadable by root. dockerd runs as root, so the container mounts
   successfully and sees an empty directory.

The second is the dangerous one: nothing errors. The run proceeds and
produces nothing, and the cause is three layers away from the symptom.
"""

from pathlib import Path

from fastapi import APIRouter, HTTPException, Query, status

from veda import config, projects
from veda.api import schemas
from veda.services import bindmount

router = APIRouter(prefix="/fs", tags=["filesystem"])


def _disk(path):
    info = projects.space_info(path)
    if not info:
        return None
    total = info.get("total") or 0
    free = info.get("free") or 0
    return {"path": str(path), "total_bytes": total, "free_bytes": free,
            "used_bytes": info.get("used") or max(0, total - free),
            "percent": info.get("used_pct") or 0.0}


@router.get("/browse", response_model=schemas.BrowseResponse)
def browse(path: str = Query(..., description="Folder to list"),
           limit: int = Query(400, ge=1, le=5000)):
    """The folders inside `path`, with free space for the disk holding it.

    Files are not listed. Nothing in VEDA asks the user to pick a file
    through this -- a project is a folder -- and listing a results directory
    with four hundred thousand batch files in it would be unusable anyway.

    An unreadable folder is a normal thing to click on (`/root`, a share
    that dropped), so it comes back as a message rather than a 500.
    """
    target = Path(path).expanduser()
    kids, problem = projects.subdirectories(target, limit=limit)
    if problem and not kids:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=problem)

    parent = str(target.parent) if target.parent != target else None
    entries = [{"name": p.name, "path": str(p),
                "is_project": projects.looks_like_project(p)} for p in kids]
    return {"path": str(target), "parent": parent, "entries": entries,
            "truncated": len(kids) >= limit,
            "space": _disk(target),
            "space_warning": projects.space_warning(target)}


@router.get("/quick-locations", response_model=list[schemas.QuickLocation])
def quick_locations():
    """Places a project's data plausibly lives, for the browser's shortcuts.

    VEDA's own projects folder first, then home, Desktop, Documents, and
    every removable or mounted volume. The mounts matter most: they are the
    reason this browser exists.

    The first entry is the one place the user cannot be expected to know:
    it is where VEDA puts a project when it makes the folder itself, so
    somebody who chose their own folder once can still find the rest.
    Listed only when it is there -- a fresh install has made no project yet
    and a shortcut to a folder that does not exist is a dead end.
    """
    out = []
    seen = set()
    mine = config.projects_root()
    if mine.is_dir():
        out.append({"label": "VEDA projects", "path": str(mine),
                    "kind": "folder"})
        seen.add(str(mine))
    # Scanned once and handed to every lookup below. `remote_mount_for`
    # will read the mount table itself if it is not given one, and it was
    # being called once per shortcut -- twelve scans a request here, each
    # of them listing the GVFS directory, which on a live SFTP share is a
    # network round trip.
    mounts = projects.remote_mounts()
    for label, path in projects.quick_locations():
        if str(path) in seen:
            continue
        seen.add(str(path))
        remote = projects.remote_mount_for(path, mounts=mounts)
        out.append({"label": label, "path": str(path),
                    "kind": "remote" if remote else "folder"})
    return out


@router.get("/container-check", response_model=schemas.ContainerCheck)
def container_check(path: str = Query(..., description="Folder to test")):
    """Can Docker be given this folder. See the module docstring.

    `problem` is written for the person who chose the folder. It says what
    is wrong and what to do, and it must stay that way -- it is shown in the
    picker, not written to a log.
    """
    target = Path(path).expanduser()
    problem = bindmount.docker_problem(str(target))
    # (mount_point, fstype, options) for the longest matching line in
    # /proc/mounts, or None when nothing matches.
    mount = bindmount.mount_for(str(target))
    mount_point, fstype = (mount[0], mount[1]) if mount else (None, None)
    return {"path": str(target), "usable": problem is None, "problem": problem,
            "mount": mount_point, "fstype": fstype}


@router.post("/validate", response_model=schemas.ValidateResponse)
def validate(req: schemas.ValidateRequest):
    """Can this path hold a project, said in the user's terms.

    Separate from `POST /projects` so the picker can disable its confirm
    button before anybody commits to anything. The message is the one
    `projects.validate_directory` already writes -- including the one about
    pasting a `sftp://` address out of a file manager's address bar, which
    is a thing people really do and which no tool here can open.
    """
    try:
        resolved = projects.validate_directory(
            req.path, expect_existing=req.expect_existing)
    except Exception as exc:
        return {"path": req.path, "ok": False, "problem": str(exc)}
    return {"path": str(resolved), "ok": True, "problem": None}


@router.get("/space", response_model=schemas.DiskInfo)
def space(path: str = Query(...)):
    """Free space on the disk holding `path`."""
    info = _disk(Path(path).expanduser())
    if info is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            detail=f"Cannot read free space for {path}.")
    return info
