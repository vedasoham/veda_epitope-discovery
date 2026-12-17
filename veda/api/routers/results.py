"""Reading what a step produced.

Three different shapes of result live here, because three steps produce
genuinely different things and pretending otherwise is what made the
Streamlit pages hard to change.

THE MHC TABLE, AND WHY IT IS SQLITE
-----------------------------------
`netmhc_results.json` is one flat list of every peptide-allele pair. On a
real dataset that is 143,782 records in 26 MB -- for one of the two MHC
steps, on a small project. Streamlit read the whole file into a DataFrame on
every rerun, which is why its results page got slower the more useful the
run was.

Here the file is indexed into SQLite once (0.37 s, 17.6 MB) and then paged
from. A page is ~4 ms and does not depend on the file's size. The index sits
beside the result file so copying the project folder brings it along, and
the result JSON is never rewritten -- it is the tool's output exactly as
Streamlit wrote it, and the index is derived state that can be deleted at
any time.

The build does not block the request. The first call to `/results` starts it
and answers `indexing: true`; the client asks again. That costs one extra
round trip on a file that indexes in half a second, and it is the difference
between a slow page and a server that appears to have hung on a file ten
times the size.

THE SUMMARY, AND WHY IT SAYS WHERE IT CAME FROM
-----------------------------------------------
The four counts above the table can come from a precomputed stats file or
from a scan of the results. Both are exact; only one is fast. `source` is
reported so that a zero meaning "nothing bound" stays distinguishable from a
zero meaning "nothing could be read" -- the single most confusing thing
about the old page.

THE LOGOS, WHICH COST NOTHING
-----------------------------
GibbsCluster already draws a sequence logo per cluster and leaves the PNGs
in its output folder. Part II §24.4: they exist for every past run, so
serving them changes no part of the pipeline. The Streamlit app never showed
them.
"""

import asyncio
from pathlib import Path

from fastapi import APIRouter, HTTPException, Query, status
from fastapi.responses import FileResponse

from veda import steps as step_registry
from veda.api import schemas
from veda.api.deps import CacheDep, ProjectDep
from veda.api.steppaths import project_dir, step_or_404
from veda.services import gibbs, mhcsummary, resultsdb

router = APIRouter(prefix="/projects/{project_id}/steps", tags=["results"])

#: Index builds in flight, by resolved result path. Only ever touched from
#: the event loop, so it needs no lock: two requests for the same table
#: while it indexes join the one build instead of starting a second.
_BUILDS: dict[str, asyncio.Task] = {}


# --- the MHC results table ----------------------------------------------------


def _mhc_step(step_key):
    """The step, refused unless it is one that predicts binding.

    By `kind`, not by key: that is what the registry records, and it is why
    adding a third predictor would not need this file edited.
    """
    step = step_or_404(step_key)
    if step.kind != "mhc":
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            detail=f"{step.label} does not produce a binding table. "
                   "This endpoint is for "
                   + " and ".join(s.label for s in step_registry.ALL
                                  if s.kind == "mhc") + ".")
    return step


def _results_json(project, step):
    """The result file, or a 404 that says what to do about it."""
    path = step_registry.result_path(step, project_dir(project))
    if path is None or not path.is_file():
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            detail=f"{step.label} has not produced results in this project "
                   f"yet. Run it first.")
    return path


async def _index(results_json, cache_dir):
    """The index path, or None while it is still being built.

    The build runs in a worker thread and is remembered by path, so a client
    that polls does not start a second build of the same file, and two
    browser tabs looking at one project share the one.

    WHAT A FINISHED BUILD IS AND IS NOT EVIDENCE OF
    -----------------------------------------------
    Reaching the remembered task at all means `current_path` just found no
    index current for this file. A task that finished long ago does not
    change that: it describes the file as it was when it ran. Running the
    step again is enough to invalidate it, and that is not a rare case --
    it is Start Fresh, and it is any second run with a different allele
    selection.

    Handed back unchecked, as it used to be, that path was either a file
    the tool's own cleanup pass had since swept away -- the index is not
    among the files it keeps, so the table answered 500 under a run that
    had just succeeded -- or, if it survived, the *previous* run's rows
    under the new run's heading, with nothing on screen to say so. The
    second is the worse one and the reason this is checked rather than
    merely caught.

    So the task is consulted for the one thing on-disk state cannot report,
    which is that the build *failed*, and its path is used only while it is
    still the index for this file.
    """
    ready = resultsdb.current_path(results_json, fallback_dir=cache_dir)
    if ready is not None:
        return ready

    key = str(Path(results_json).resolve())
    task = _BUILDS.get(key)

    if task is not None and task.done():
        # Popped before the result is read, so a build that failed is
        # retried on the next request rather than returning the same error
        # forever.
        _BUILDS.pop(key, None)
        built = _finished(task, results_json)
        if resultsdb.is_current(results_json, built):
            return built
        # Stale, or gone. Fall through to a build of what is there now.
        task = None

    if task is None:
        task = asyncio.create_task(asyncio.to_thread(
            resultsdb.ensure, results_json, None, None, cache_dir))
        _BUILDS[key] = task
    return None


def _finished(task, results_json):
    """What the build produced, or the failure as an HTTP answer."""
    try:
        return task.result()
    except OSError as exc:
        raise HTTPException(
            status.HTTP_507_INSUFFICIENT_STORAGE,
            detail=f"Could not write an index for {Path(results_json).name}: "
                   f"{exc}. The results are still on disk; this is the cache "
                   f"that makes them pageable.") from exc
    except Exception as exc:
        raise HTTPException(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Could not index {Path(results_json).name}: {exc}") from exc


@router.get("/{step_key}/results", response_model=schemas.ResultPage)
async def step_results(project: ProjectDep, step_key: str,
                       cache_dir: CacheDep,
                       offset: int = Query(0, ge=0),
                       limit: int = Query(100, ge=1, le=1000),
                       sort: str = Query("rank"),
                       descending: bool = Query(False),
                       level: str = Query(None),
                       allele: str = Query(None),
                       peptide: str = Query(None),
                       protein: str = Query(None)):
    """One page of the binding table, filtered and sorted in SQLite."""
    step = _mhc_step(step_key)
    results_json = _results_json(project, step)

    if sort not in resultsdb.SORTABLE:
        raise HTTPException(
            422,  # named _ENTITY in older starlette, _CONTENT in newer
            detail=f"Cannot sort by {sort!r}. Sortable columns: "
                   + ", ".join(sorted(resultsdb.SORTABLE)))
    if level is not None and level.upper() not in resultsdb.LEVELS:
        raise HTTPException(
            422,
            detail=f"Unknown binding level {level!r}. Use one of: "
                   + ", ".join(resultsdb.LEVELS)
                   + ". NB is this API's name for a non-binder, which the "
                     "result file writes as an empty level.")

    db = await _index(results_json, cache_dir)
    if db is None:
        return schemas.ResultPage(total=0, matched=0, offset=offset,
                                  limit=limit,
                                  columns=list(resultsdb.COLUMNS),
                                  indexing=True)

    result = await asyncio.to_thread(
        resultsdb.page, db, offset=offset, limit=limit, sort=sort,
        descending=descending,
        level=level.upper() if level else None,
        allele=allele, peptide=peptide, protein=protein)
    # `page` already reports its own columns, so they are not passed twice.
    return schemas.ResultPage(**result)


@router.get("/{step_key}/results/facets", response_model=schemas.ResultFacets)
async def step_result_facets(project: ProjectDep, step_key: str,
                             cache_dir: CacheDep):
    """What the table's filter controls should offer."""
    step = _mhc_step(step_key)
    results_json = _results_json(project, step)
    db = await _index(results_json, cache_dir)
    if db is None:
        return schemas.ResultFacets()
    return schemas.ResultFacets(**await asyncio.to_thread(resultsdb.facets, db))


@router.get("/{step_key}/results/summary", response_model=schemas.MhcSummary)
async def step_result_summary(project: ProjectDep, step_key: str):
    """The counts above the table, and which source answered."""
    step = _mhc_step(step_key)
    directory = project_dir(project)
    results_json = step_registry.result_path(step, directory)
    folder = step_registry.folder(step, directory)
    summary = await asyncio.to_thread(
        mhcsummary.summarise, step.key, results_json,
        folder / "netmhc_stats.json",
        step_registry.log_path(step, directory),
        step_registry.status_path(step, directory))
    return schemas.MhcSummary(**summary)


# --- GibbsCluster: solutions and logos ----------------------------------------


def _gibbs_folder(project, step_key):
    """GibbsCluster's output folder, refusing any other step.

    There is one clustering step and its output shape is specific to the
    tool -- a timestamped folder of per-group-count solutions -- so this is
    checked by key rather than pretending it generalises.
    """
    step = step_or_404(step_key)
    if step.key != "gibbscluster":
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            detail=f"{step.label} does not produce clustering solutions. "
                   "That is GibbsCluster.")
    return step, step_registry.folder(step, project_dir(project))


@router.get("/{step_key}/solutions", response_model=schemas.SolutionList)
async def gibbs_solutions(project: ProjectDep, step_key: str):
    """Every clustering solution on disk, fewest groups first.

    All of them, not just the one the tool nominates as optimal: comparing
    them is the work, and the Streamlit page offered the same choice.
    """
    step, folder = _gibbs_folder(project, step_key)
    found = await asyncio.to_thread(gibbs.solutions, folder)
    return schemas.SolutionList(
        solutions=[schemas.Solution(name=s["name"], groups=s["groups"],
                                    kld=s["kld"], best=s["best"])
                   for s in found])


@router.get("/{step_key}/solutions/{name}",
            response_model=schemas.SolutionTable)
async def gibbs_solution(project: ProjectDep, step_key: str, name: str,
                         offset: int = Query(0, ge=0),
                         limit: int = Query(200, ge=1, le=5000)):
    """One solution's peptide table."""
    step, folder = _gibbs_folder(project, step_key)
    found = await asyncio.to_thread(gibbs.solutions, folder)
    match = next((s for s in found if s["name"] == name), None)
    if match is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            detail=f"No solution named {name!r}. This run has: "
                   + (", ".join(s["name"] for s in found) or "none"))
    page = await asyncio.to_thread(gibbs.solution_page, match["path"],
                                   offset, limit)
    return schemas.SolutionTable(groups=match["groups"], **page)


@router.get("/{step_key}/logos", response_model=schemas.LogoGallery)
async def gibbs_logos(project: ProjectDep, project_id: str, step_key: str,
                      solution: str | None = Query(None)):
    """The sequence logos GibbsCluster already drew.

    `solution` narrows the gallery to one clustering solution, which is what
    the page asks for: every solution numbers its clusters from one, so the
    whole gallery of a three-solution run shows three logos called "cluster
    1". Without it, every logo of every solution comes back, labelled.
    """
    step, folder = _gibbs_folder(project, step_key)
    found = await asyncio.to_thread(gibbs.solutions, folder)
    names = [s["name"] for s in found]
    groups = None
    if solution is not None:
        match = next((s for s in found if s["name"] == solution), None)
        if match is None:
            raise HTTPException(
                status.HTTP_404_NOT_FOUND,
                detail=f"No solution named {solution!r}. This run has: "
                       + (", ".join(names) or "none"))
        groups = match["groups"]
    images = await asyncio.to_thread(gibbs.logos, folder, groups)
    base = f"/api/projects/{project_id}/steps/{step_key}/logos"
    return schemas.LogoGallery(
        solution=solution,
        solutions=names,
        images=[schemas.LogoImage(name=i["name"], solution=i["solution"],
                                  groups=i["groups"], cluster=i["cluster"],
                                  size_bytes=i["size_bytes"],
                                  url=f"{base}/{i['name']}")
                for i in images])


@router.get("/{step_key}/logos/{name}", response_class=FileResponse)
async def gibbs_logo(project: ProjectDep, step_key: str, name: str):
    """One logo PNG.

    The name arrives in a URL, so `gibbs.logo_path` reduces it to a basename
    and checks the result is inside the logos directory before opening it.
    """
    step, folder = _gibbs_folder(project, step_key)
    path = await asyncio.to_thread(gibbs.logo_path, folder, name)
    if path is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND,
                            detail=f"No logo named {name!r} in this run.")
    return FileResponse(path, media_type="image/png",
                        headers={"Cache-Control": "no-cache"})
