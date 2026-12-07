"""The MHC filter, and Vaxign-ML's shortlist.

These two endpoints are not steps. They run no tool and start no
subprocess; they read what the tools produced and write the files the next
tools consume. Streamlit put them inside the step 5 and step 7 pages as
buttons, which is why nothing else could reach them.

WHY THE FILTER IS THE MOST DANGEROUS WRITE IN THE APP
-----------------------------------------------------
Steps 5 through 12 do not read NetMHC's output. They read
`inputs/SB_peptides.fasta`, `inputs/SB_proteins.fasta` and their WB and NB
siblings, which `POST /filters/mhc` writes. A wrong filter means nine steps
run on the wrong peptides and every one of them succeeds.

So there is a preview, and it is a separate endpoint from the build rather
than a flag on it. The preview answers "what would this select" from the
same two functions the build uses, and writes nothing. The only way to find
that out before was to press the button.

The build runs in a worker thread: it scans the result JSONs, resolves every
selected peptide back to its protein through the uploaded workbook, and
scans `master_proteins.fasta` once per level. On a large project that is
seconds, not milliseconds, and the event loop should not be holding still
for it.
"""

import asyncio

from fastapi import APIRouter, HTTPException, Query, status

from veda import steps as step_registry
from veda.api import schemas
from veda.api.deps import ProjectDep
from veda.api.steppaths import project_dir
from veda.services import filtering, mhcfilter, safety, vaxign

router = APIRouter(prefix="/projects/{project_id}", tags=["filters"])


# --- the MHC filter -----------------------------------------------------------


@router.get("/filters/mhc", response_model=schemas.FilterState)
async def filter_state(project: ProjectDep):
    """The sets on disk now, and the filter that produced them."""
    return schemas.FilterState(
        **await asyncio.to_thread(mhcfilter.state, project_dir(project)))


@router.post("/filters/mhc/preview", response_model=schemas.FilterPreview)
async def filter_preview(project: ProjectDep, body: schemas.FilterRequest):
    """What this filter would select. Writes nothing."""
    try:
        out = await asyncio.to_thread(
            mhcfilter.preview, project_dir(project), body.sources,
            body.binding_types,
            use_promiscuity=body.use_promiscuity,
            promiscuity_threshold=body.promiscuity_threshold)
    except filtering.FilterError as exc:
        # The user's answer, not a crash: there is nothing to filter, or
        # nothing matched. 422 rather than 500, with the reason intact.
        raise HTTPException(422, detail=str(exc)) from exc
    return schemas.FilterPreview(**out)


@router.post("/filters/mhc", response_model=schemas.FilterResult,
             status_code=status.HTTP_201_CREATED)
async def filter_build(project: ProjectDep, body: schemas.FilterRequest):
    """Write the six FASTA files and the summary CSV.

    201, because this creates the files the rest of the pipeline reads.
    """
    try:
        out = await asyncio.to_thread(
            mhcfilter.build, project_dir(project), body.sources,
            body.binding_types,
            use_promiscuity=body.use_promiscuity,
            promiscuity_threshold=body.promiscuity_threshold)
    except filtering.FilterError as exc:
        raise HTTPException(422, detail=str(exc)) from exc
    return schemas.FilterResult(**out)


@router.get("/filters/mhc/summary", response_model=schemas.FilterSummaryPage)
async def filter_summary(project: ProjectDep,
                         offset: int = Query(0, ge=0),
                         limit: int = Query(100, ge=1, le=5000)):
    """A page of the promiscuity table."""
    page = await asyncio.to_thread(
        mhcfilter.summary_page, project_dir(project), offset, limit)
    if page is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            detail="No filtered summary yet. Build the MHC filtered sets "
                   "first (POST /filters/mhc).")
    return schemas.FilterSummaryPage(**page)


# --- Vaxign-ML's shortlist ----------------------------------------------------


# --- the safety intersection --------------------------------------------------
#
# Not a step either, and for the same reason as the two above: it writes the
# file steps 10, 11 and 12 read. In Streamlit it was an expander on step
# 10's page, so the only way to build `inputs/safe_peptides.fasta` was to
# open that one page, and the only way to learn whether it was worth
# building was to build it.


@router.get("/filters/safety", response_model=schemas.SafetySummary)
async def safety_summary(project: ProjectDep):
    """AlgPred and ToxinPred, and how many peptides passed both."""
    return schemas.SafetySummary(
        **await asyncio.to_thread(safety.summary, project_dir(project)))


@router.post("/filters/safety", response_model=schemas.SafetyResult)
async def safety_build(project: ProjectDep):
    """Write `inputs/safe_peptides.fasta`, and the proteins those came from.

    422 carries the reason, and there are three of them -- no results yet,
    an empty intersection, nothing to take sequences from -- because each is
    a different thing for the user to do next. A 500 would collapse them
    into "it broke".
    """
    try:
        written = await asyncio.to_thread(safety.build, project_dir(project))
    except ValueError as exc:
        raise HTTPException(422, detail=str(exc))
    except OSError as exc:
        raise HTTPException(
            status.HTTP_507_INSUFFICIENT_STORAGE,
            detail=f"Could not write into inputs/: {exc.strerror or exc}")
    return schemas.SafetyResult(**written)


def _vaxign_paths(project):
    """Vaxign-ML's output folder and the result file in it.

    The result is named after its input (`{stem}.result.tsv`), so
    `steps.result_path` needs to be told which input was used. For reading a
    finished run that would mean asking the client to remember a choice the
    folder already records, so the file is found instead -- see
    `vaxign.result_file`.
    """
    step = step_registry.by_key("vaxign_ml")
    directory = project_dir(project)
    folder = step_registry.folder(step, directory)
    return step, vaxign.result_file(folder), directory


@router.get("/steps/vaxign_ml/antigens",
            response_model=schemas.AntigenSummary)
async def vaxign_antigens(project: ProjectDep):
    """Which candidate proteins Vaxign-ML called protective."""
    _, results, _ = _vaxign_paths(project)
    return schemas.AntigenSummary(
        **await asyncio.to_thread(vaxign.summarise, results))


@router.post("/steps/vaxign_ml/antigens/extract",
             response_model=schemas.ExtractResult)
async def vaxign_extract(project: ProjectDep,
                         body: schemas.ExtractRequest = None):
    """Narrow the strong binders to the protective proteins.

    200 rather than 201 even on success: `written: false` with a note is a
    normal outcome -- nothing qualified -- and a status code that flipped
    between the two would make a client branch on the wrong thing.
    """
    _, results, directory = _vaxign_paths(project)
    protective = body.protective if body is not None else None
    return schemas.ExtractResult(**await asyncio.to_thread(
        vaxign.extract_sb, directory, protective, results))
