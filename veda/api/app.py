"""The VEDA HTTP server.

Everything above this file is pure: `veda.services` and `veda.projects` do
not know a web framework exists. This is the only module that does, and that
is on purpose -- it is what lets the same code be driven by a test, a
script, or whatever replaces this server in ten years.

WHAT THE LIFESPAN HOOK IS FOR
-----------------------------
Two things, and both of them are about runs that outlive a request.

On the way up it heals orphaned status files. A server that died mid-run
leaves `running:<pid>` behind for a PID that is gone, and without healing,
that step renders forever as in-progress: no Run button, no way out but
deleting the file by hand.

On the way down it stops every tracked job. A NetMHCpan run is a detached
process group that will happily keep going after the server that started it
has exited, writing into a project folder nobody is watching. Stopping it
writes the marker, signals the group through `cancel.py`, and leaves the
status file saying `stopped` rather than `running`.

BINDING
-------
Default to 127.0.0.1. VEDA is pointed at research data and runs with the
permissions of the person who started it; the server is not hardened for
anything else, and binding it to 0.0.0.0 on a lab network means anyone on
that network can browse the filesystem through `/api/fs/browse`. The
launcher keeps the stderr warning when that is overridden.
"""

import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from veda import __version__, config, projects
from veda.api.deps import Registry
from veda.api.routers import (catalogue, collect as collect_router,
                              figures as figures_router,
                              filters as filters_router, fs,
                              jobs as jobs_router,
                              projects as projects_router,
                              results as results_router, system)
from veda.services.jobs import JobConflict, JobManager

log = logging.getLogger("veda.api")

API_PREFIX = "/api"

#: Where the Vite dev server runs. Allowed only in development; in a packaged
#: build the frontend is served from the same origin and this is unused.
DEV_ORIGINS = ("http://localhost:5173", "http://127.0.0.1:5173")


def _status_files(state):
    """Every status file under every registered project.

    Only glob directories that are actually there. A project on an unmounted
    share would otherwise cost a failed walk per startup, and there is
    nothing to heal in a folder that cannot be read anyway.
    """
    out = []
    for rec in state.get("projects", []):
        directory = Path(rec.get("directory", ""))
        if not directory.is_dir():
            continue
        try:
            out.extend(directory.glob("*/status.txt"))
        except OSError:
            continue
    return out


@asynccontextmanager
async def lifespan(app: FastAPI):
    import asyncio
    app.state.jobs.bind_loop(asyncio.get_running_loop())

    try:
        healed = app.state.jobs.recover(_status_files(app.state.registry.load()))
        if healed:
            log.warning("healed %d orphaned status file(s) from a previous "
                        "server: %s", len(healed), [str(p) for p in healed])
    except Exception:
        # A registry that cannot be read is not a reason to refuse to start:
        # the home page is how a user fixes that.
        log.exception("startup recovery scan failed")

    yield

    stopped = app.state.jobs.stop_all()
    if stopped:
        log.warning("stopped %d running job(s) on shutdown: %s",
                    len(stopped), [j.step_key for j in stopped])


def create_app(app_dir=None, dev_origins=DEV_ORIGINS,
               web_dist=None) -> FastAPI:
    """Build the application. `app_dir` is for tests, which need their own.

    Defaulting `app_dir` to None resolves to the real `~/.veda` state file.
    A test that forgets to pass one does not fail -- it overwrites the
    user's actual project list. That has happened once already, which is why
    every test fixture passes it explicitly.

    `web_dist` is the built client, defaulting to `config.WEB_DIST`. See
    `_serve_client`.
    """
    app = FastAPI(
        title="VEDA",
        version=__version__,
        summary="Vaccine Epitope Discovery & Analysis",
        description=(
            "The HTTP interface to the VEDA pipeline. Everything it exposes "
            "is implemented in `veda.services`, which has no web framework "
            "in it and can be called directly."),
        lifespan=lifespan,
        docs_url=f"{API_PREFIX}/docs",
        redoc_url=f"{API_PREFIX}/redoc",
        openapi_url=f"{API_PREFIX}/openapi.json",
    )

    app.state.registry = Registry(app_dir=app_dir)
    app.state.jobs = JobManager()

    if dev_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=list(dev_origins),
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
        )

    @app.exception_handler(JobConflict)
    async def _conflict(request: Request, exc: JobConflict):
        """A second launch of a running step is 409, not 500.

        Two runs of the same step writing into one output folder corrupt
        each other's batch files, so this is a refusal with a reason rather
        than a queue.
        """
        return JSONResponse(status_code=409, content={"detail": str(exc)})

    # `results` before `jobs` so that /{step_key}/results is matched by
    # its own route and not by jobs' /{step_key}/... patterns.
    for router in (system.router, fs.router, catalogue.router,
                   projects_router.router, results_router.router,
                   collect_router.router, figures_router.router,
                   filters_router.router, jobs_router.router):
        app.include_router(router, prefix=API_PREFIX)

    # Last, because it answers for everything the API did not.
    _serve_client(app, web_dist)

    return app


def _serve_client(app, folder=None):
    """Serve the built React client from this same origin.

    WHY THE API SERVES THE PAGE AT ALL
    ----------------------------------
    The session id travels as a header and the project lock depends on it.
    Two origins would mean CORS preflights on every request and a second set
    of rules to keep in step, for no gain -- so Vite proxies `/api` in
    development and this serves `dist/` in production. The client's API base
    is the string "/api" in both, and there is no environment switch to get
    wrong.

    This is mounted after every router, so `/api/...` is matched by its own
    route and a missing endpoint is still a JSON 404 rather than a page.

    WHEN THERE IS NO BUNDLE
    -----------------------
    A source checkout has no `web/dist/` until somebody runs `npm run build`,
    and in development the page comes from Vite instead. Either way the API
    works; only the page is missing. So the root says which of the two to do,
    rather than answering 404 -- a bare 404 at `/` on a server that is
    running perfectly is the kind of thing that costs an afternoon.
    """
    folder = Path(folder or config.WEB_DIST)
    index = folder / "index.html"

    if not index.is_file():
        log.info("No built client at %s; serving the API only.", folder)

        @app.get("/", include_in_schema=False)
        async def _no_client():
            return JSONResponse(
                status_code=503,
                content={"detail":
                         f"The API is running, but there is no built client "
                         f"at {folder}. Run `npm run build` in web/, or "
                         f"`npm run dev` and open the Vite URL, which "
                         f"proxies this server."})
        return

    # html=True serves index.html for `/`. The client has no router -- see
    # the note in App.tsx -- so there are no deep links to fall back for,
    # and an unknown path is a genuine 404 rather than a page.
    app.mount("/", StaticFiles(directory=folder, html=True), name="client")
    log.info("Serving the client from %s", folder)


app = create_app()
