"""Step 14: the numbers for the ten figures, and saving what was drawn.

THE DIVISION OF LABOUR
----------------------
`GET /figures` is one request that returns every number all ten figures
need, plus each figure's identity and the defaults its customizer opens on.
Everything after that -- colours, titles, bar widths, fonts, the broken
axis, the 2-column/1-column toggle -- happens in the browser against those
records. Phase 4's exit gate requires it: "restyle client-side with no
server round trip".

So there is no endpoint here that draws anything, and that is the point.
The Streamlit page re-read both NetMHC result JSONs to move a legend.

WHAT COMES BACK FOR A FIGURE WHOSE TOOL HAS NOT RUN
---------------------------------------------------
`has_data: false`, with its records as they are -- usually zeros. The grid
needs the distinction: an AlgPred run in which every peptide was an
allergen has `Non-Allergen: 0` and `has_data: true`, and a project where
AlgPred never ran has the same zero with `has_data: false`. Drawing those
the same way puts a convincing empty chart in a paper.

SAVING
------
A download goes wherever the browser is configured to put it. These figures
belong to the project, so `POST /figures/{slug}` takes the bytes the browser
rendered and writes them into `<project>/figures/` under the name
`figurespec` dictates -- so a project directory ends up holding everything
that came out of it, and two clients cannot name the same figure
differently.
"""

import asyncio
from pathlib import Path

from fastapi import (APIRouter, File, HTTPException, Query, UploadFile,
                     status)
from fastapi.responses import FileResponse

from veda import figurespec
from veda import projects as registry_mod
from veda.api import schemas
from veda.api.deps import ProjectDep
from veda.api.steppaths import project_dir
from veda.services import figures as figure_data

router = APIRouter(prefix="/projects/{project_id}", tags=["figures"])

#: An SVG of a busy figure runs to a few megabytes; a 4800x3600 PNG at 600
#: DPI can reach twenty. The cap is generous and finite: without one, a
#: request body is bounded only by the disk.
MAX_FIGURE_BYTES = 64 * 1024 * 1024


def _figures_dir(project):
    return project_dir(project) / registry_mod.FIGURES_SUBDIR


@router.get("/figures", response_model=schemas.FigureBundle)
async def figure_bundle(project: ProjectDep,
                        refresh: bool = Query(False)):
    """Every number the ten figures need, read once.

    Cached on a fingerprint of the result files it came from, so a second
    visit costs nothing and a step finishing invalidates it. `refresh=true`
    reads through the cache, for the case where somebody has changed a file
    underneath by hand.
    """
    directory = project_dir(project)

    def read():
        state = figure_data.StateManager(directory)
        counts = state.get_pipeline_counts()
        loader = figure_data.load if refresh else figure_data.cached_load
        return counts, loader(directory, counts)

    counts, bundle = await asyncio.to_thread(read)
    saved = _saved(_figures_dir(project))

    panels = []
    for spec in figurespec.ALL:
        panel = bundle.get(spec.slug) or {"records": [], "has_data": False}
        described = spec.describe()
        described.update({
            "records": panel["records"],
            "has_data": bool(panel["has_data"]),
            "saved": [name for name in spec.filenames.values()
                      if name in saved],
        })
        panels.append(schemas.FigurePanel(**described))

    return schemas.FigureBundle(
        counts={k: (v if isinstance(v, int) else None)
                for k, v in counts.items()},
        alleles=list(bundle.get("fig4_alleles", [])),
        export=schemas.FigureExport(
            dpi=figurespec.EXPORT_DPI, scale=figurespec.EXPORT_SCALE,
            base_dpi=figurespec.BASE_DPI, theme=figurespec.THEME,
            font_family=figurespec.FONT_FAMILY,
            formats=sorted(figurespec.FORMATS),
            palettes={name: list(colors)
                      for name, colors in figurespec.PALETTES.items()}),
        figures=panels)


def _saved(folder):
    """The figure files already in the project, by name."""
    if not folder.is_dir():
        return {}
    return {p.name: p for p in folder.iterdir()
            if p.is_file() and p.name in figurespec.SAVED_NAMES}


@router.get("/figures/saved", response_model=schemas.SavedFigures)
async def saved_figures(project: ProjectDep):
    """What has been written into the project's figures folder."""
    folder = _figures_dir(project)
    found = _saved(folder)
    return schemas.SavedFigures(
        directory=registry_mod.FIGURES_SUBDIR,
        files=[schemas.SavedFigure(name=name,
                                   size_bytes=path.stat().st_size,
                                   modified=path.stat().st_mtime)
               for name, path in sorted(found.items())])


@router.post("/figures/{slug}", response_model=schemas.SavedFigure,
             status_code=status.HTTP_201_CREATED)
async def save_figure(project: ProjectDep, slug: str,
                      format: str = Query(..., pattern="^(png|svg|html)$"),
                      file: UploadFile = File(...)):
    """Write a rendered figure into `<project>/figures/`.

    The browser drew it, so the browser sends it. The name is not the
    client's to choose: it comes from `figurespec`, which is also what the
    download route will serve, so a figure cited in a paper has one name
    whatever drew it.
    """
    spec = figurespec.by_slug(slug)
    if spec is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            detail=f"No figure {slug!r}. This pipeline has: "
                   + ", ".join(s.slug for s in figurespec.ALL))

    payload = await file.read(MAX_FIGURE_BYTES + 1)
    if not payload:
        raise HTTPException(
            422, detail="The uploaded figure is empty. Nothing was written.")
    if len(payload) > MAX_FIGURE_BYTES:
        raise HTTPException(
            status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"A figure over {MAX_FIGURE_BYTES // (1024 * 1024)} MB is "
                   "not a figure. Reduce the export size.")

    folder = _figures_dir(project)
    name = spec.filenames[format]
    try:
        folder.mkdir(parents=True, exist_ok=True)
        # Written beside and moved into place, so an interrupted save does
        # not leave a half-written PNG under the name of a good one.
        partial = folder / f".{name}.partial"
        partial.write_bytes(payload)
        partial.replace(folder / name)
    except OSError as exc:
        raise HTTPException(
            status.HTTP_507_INSUFFICIENT_STORAGE,
            detail=f"Could not write into "
                   f"{registry_mod.FIGURES_SUBDIR}/: {exc.strerror or exc}")

    written = folder / name
    return schemas.SavedFigure(name=name, size_bytes=written.stat().st_size,
                               modified=written.stat().st_mtime)


@router.get("/figures/files/{name}", response_class=FileResponse)
async def download_figure(project: ProjectDep, name: str):
    """A saved figure, streamed back.

    Only the names `figurespec` can produce are served. That is a shorter
    and more honest guard than a traversal check: the set of legal names is
    known in advance, so anything else is a 404 without any path
    arithmetic.
    """
    base = Path(str(name)).name
    if base not in figurespec.SAVED_NAMES:
        raise HTTPException(status.HTTP_404_NOT_FOUND,
                            detail=f"{name!r} is not a figure this pipeline "
                                   "produces.")
    path = _figures_dir(project) / base
    if not path.is_file():
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            detail=f"{base} has not been saved into this project yet.")
    suffix = path.suffix.lstrip(".")
    return FileResponse(path, filename=base,
                        media_type=figurespec.FORMATS.get(
                            suffix, "application/octet-stream"))
