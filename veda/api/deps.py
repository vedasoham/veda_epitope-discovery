"""What a request handler is given, and where it comes from.

Three things, and they divide along a line worth keeping visible.

The **registry** is server state. One file on disk, shared by every request,
and the one piece of mutable state this process genuinely owns. It is read
under a lock and written through `projects.save_state`, because two requests
arriving together must not interleave a read-modify-write.

The **job manager** is server state too, and for the same reason: it is the
list of what is actually running on this machine.

The **session id** is emphatically *not* server state. It arrives in an
`X-VEDA-Session-Id` header, generated once by the browser tab, and it exists
for exactly one purpose: project lock files, so a second tab or a second
machine on the same share is told who has a project open rather than
quietly corrupting a run. The server never decides what it is and never
remembers one. That is the whole difference from the Streamlit version,
where "the open project" lived in `st.session_state` and there was therefore
only ever one of them.
"""

import os
import socket
import threading
from pathlib import Path
from typing import Annotated, Optional

from fastapi import Depends, Header, HTTPException, Request, status

from veda import projects
from veda.services.jobs import JobManager

SESSION_HEADER = "X-VEDA-Session-Id"


class Registry:
    """The project registry, read and written under one lock.

    `load()` re-reads from disk rather than caching in memory. The file is
    small, the alternative is a cache that two servers would disagree about,
    and `projects.refresh` already does the expensive part -- the per-project
    directory scan -- behind the filesystem cache.
    """

    def __init__(self, app_dir=None):
        self.app_dir = Path(app_dir) if app_dir else None
        self._lock = threading.RLock()

    def load(self):
        with self._lock:
            return projects.load_state(app_dir=self.app_dir)

    def refreshed(self):
        """The registry with every project's progress re-scanned."""
        with self._lock:
            state = projects.load_state(app_dir=self.app_dir)
            return projects.refresh(state, app_dir=self.app_dir)

    def mutate(self, fn, *args, **kwargs):
        """Read, change, write -- without another request interleaving.

        Every registry write goes through here. The functions in
        `projects.py` already take the state as an argument and save it
        themselves, which is what makes this a wrapper rather than a
        reimplementation.
        """
        with self._lock:
            state = projects.load_state(app_dir=self.app_dir)
            return fn(state, *args, app_dir=self.app_dir, **kwargs)

    def record(self, project_id):
        rec = projects.get(self.load(), project_id)
        if rec is None:
            raise HTTPException(
                status.HTTP_404_NOT_FOUND,
                detail=f"No project with id {project_id!r}.")
        return rec


def get_registry(request: Request) -> Registry:
    return request.app.state.registry


def get_jobs(request: Request) -> JobManager:
    return request.app.state.jobs


def get_session_id(
    x_veda_session_id: Annotated[Optional[str], Header()] = None,
) -> str:
    """The browser tab's own id, or a stand-in derived from this process.

    The fallback exists so that curl, the test client and `veda-doctor` work
    without inventing a header, and it is deliberately shaped like the
    headless id the Streamlit app used. It is not a security boundary: it
    decides who is told "this project is open elsewhere", nothing more.
    """
    if x_veda_session_id:
        return x_veda_session_id.strip()[:120]
    return f"headless-{socket.gethostname()}-{os.getpid()}"


RegistryDep = Annotated[Registry, Depends(get_registry)]
JobsDep = Annotated[JobManager, Depends(get_jobs)]
SessionDep = Annotated[str, Depends(get_session_id)]


def get_cache_dir(request: Request) -> Path:
    """Where a cache goes when it cannot go beside the data it describes.

    Beside the registry file, because `projects.state_path` has already
    answered the only hard question here -- which directory this install can
    actually write to. Nothing in here needs backing up or migrating: every
    file is rebuildable from the result file it is named after, and deleting
    the whole directory costs one rebuild.
    """
    registry = request.app.state.registry
    return projects.state_path(registry.app_dir).parent / ".veda-cache"


CacheDep = Annotated[Path, Depends(get_cache_dir)]


def project_record(project_id: str, registry: RegistryDep):
    """The project, or 404 with its id in the message."""
    return registry.record(project_id)


ProjectDep = Annotated[dict, Depends(project_record)]
