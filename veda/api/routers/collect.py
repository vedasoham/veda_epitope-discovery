"""Step 13: every tool's main result, found, counted and collected.

WHAT IS HARD ABOUT THIS
-----------------------
Nothing agrees on where a result file is. DeepLoc writes `results.csv`,
DeepTMHMM `result.json`, Vaxign-ML `<input>.result.tsv`, the five Raghava
tools nest one directory deeper than their own name, GibbsCluster writes a
whole tree with one `.ds.out` per group count, and the two NetMHC steps
write `netmhc_results.json` next to a stats file with a very similar name.
`veda/results.py` is the single place that knows all of it; this router is
the way in.

WHY THE COLLECTED STATE IS READ OFF THE DISK
--------------------------------------------
The Streamlit page kept what it had collected in `st.session_state`, so a
browser refresh lost the download buttons for files that were sitting right
there in `results/`. The folder is the state. This reads it, which also
means a project collected last month opens with its downloads already
offered.

WHY THE DOWNLOADS STREAM
------------------------
`st.download_button` takes bytes, so the whole file was read into the
server's memory and then pushed over the websocket on every rerun -- for a
workbook holding both NetMHC result sets, that is hundreds of megabytes per
page view. `FileResponse` hands the open file to the ASGI server and lets it
stream.
"""

import asyncio
import zipfile
from pathlib import Path

import pandas as pd
from fastapi import APIRouter, HTTPException, status
from fastapi.responses import FileResponse

from veda import projects as registry_mod
from veda import results as tool_results
from veda.api import schemas
from veda.api.deps import ProjectDep
from veda.api.steppaths import project_dir

router = APIRouter(prefix="/projects/{project_id}", tags=["results"])

ZIP_NAME = "veda_results.zip"
WORKBOOK_NAME = "veda_all_results.xlsx"

#: Content types for what `results/` can hold. A `.xlsx` served as
#: text/plain is a file the browser offers to display rather than save.
MEDIA = {
    ".csv": "text/csv",
    ".xlsx": "application/vnd.openxmlformats-officedocument."
             "spreadsheetml.sheet",
    ".zip": "application/zip",
}


def _collected_dir(project):
    return project_dir(project) / registry_mod.RESULTS_SUBDIR


def _rows_and_totals(frame, collected):
    """The per-tool rows, and the three numbers the KPI cards show.

    `Rows` and `Size_KB` hold None for a tool that has not run, which makes
    them object columns; `.fillna(0)` on those warns about downcasting under
    pandas 2 and is slated to change behaviour, so they are coerced to
    numeric first. That is the Streamlit page's own fix, kept.
    """
    numeric_rows = pd.to_numeric(frame["Rows"], errors="coerce").fillna(0)
    numeric_kb = pd.to_numeric(frame["Size_KB"], errors="coerce").fillna(0)

    rows = []
    for (_, row), n in zip(frame.iterrows(), numeric_rows):
        tool = tool_results.BY_KEY[row["Key"]]
        rows.append(schemas.ToolResultRow(
            step=tool.step, key=row["Key"], tool=row["Tool"],
            found=bool(row["Found"]),
            rows=None if pd.isna(row["Rows"]) else int(n),
            source=row["Source"] or None,
            size_kb=None if pd.isna(row["Size_KB"]) else float(row["Size_KB"]),
            note=row["Note"] or None,
            error=row["Error"] or None,
            canonical=tool.canonical,
            collected=(collected / tool.canonical).exists()))
    return rows, int(numeric_rows.sum()), float(numeric_kb.sum())


def _on_disk(collected):
    """What is in `results/` now. See the module docstring."""
    if not collected.is_dir():
        return None
    files = sorted(p for p in collected.iterdir()
                   if p.is_file() and p.suffix in MEDIA)
    if not files:
        return None
    workbook = collected / WORKBOOK_NAME
    archive = collected / ZIP_NAME
    return schemas.CollectedState(
        n_files=sum(1 for p in files if p.suffix == ".csv"),
        workbook=WORKBOOK_NAME if workbook.exists() else None,
        archive=ZIP_NAME if archive.exists() else None,
        modified=max(p.stat().st_mtime for p in files))


@router.get("/results", response_model=schemas.ResultsSummary)
async def results_summary(project: ProjectDep):
    """One row per tool, and what has been collected already.

    Every row is listed whether or not the tool has run: a table that
    omitted the absent ones could not tell you that step 9 never happened.
    """
    directory = project_dir(project)
    collected = _collected_dir(project)
    frame = await asyncio.to_thread(tool_results.summary, directory)
    rows, total_rows, total_kb = _rows_and_totals(frame, collected)
    return schemas.ResultsSummary(
        n_tools=len(rows),
        n_found=sum(1 for r in rows if r.found),
        total_rows=total_rows,
        total_kb=round(total_kb, 1),
        rows=rows,
        on_disk=_on_disk(collected))


@router.post("/results/collect", response_model=schemas.CollectResult)
async def collect(project: ProjectDep):
    """Write the tidy copy: one CSV per tool, one workbook, one zip.

    A copy and not a move. Each tool's own output stays exactly where it is,
    because every later step and every past project reads it there.
    """
    directory = project_dir(project)
    collected = _collected_dir(project)

    def work():
        written = tool_results.write_canonical(directory, collected)
        sheets, skipped = tool_results.write_workbook(
            directory, collected / WORKBOOK_NAME)
        archive = collected / ZIP_NAME
        if written:
            with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as bundle:
                for _tool, path, _rows in written:
                    bundle.write(path, path.name)
        else:
            # Nothing to put in it. Built unconditionally, this left a
            # 22-byte archive holding nothing -- and `_on_disk` reads the
            # folder rather than this response, so the page then offered
            # it for download while the response said there was none.
            # Deleting rather than skipping, because a previous collect's
            # archive no longer describes a project whose results have
            # since been removed.
            archive.unlink(missing_ok=True)
        return written, sheets, skipped, archive

    try:
        written, sheets, skipped, archive = await asyncio.to_thread(work)
    except OSError as exc:
        raise HTTPException(
            status.HTTP_507_INSUFFICIENT_STORAGE,
            detail=f"Could not write into {registry_mod.RESULTS_SUBDIR}/: "
                   f"{exc.strerror or exc}")

    return schemas.CollectResult(
        files=[schemas.CollectedFile(tool=tool.label, name=path.name,
                                     rows=rows)
               for tool, path, rows in written],
        sheets=[schemas.WorkbookSheet(name=name, rows=rows,
                                      truncated=truncated)
                for name, rows, truncated in sheets],
        skipped=[schemas.SkippedResult(tool=label, reason=reason)
                 for label, reason in skipped],
        workbook=WORKBOOK_NAME,
        archive=archive.name if written else None)


@router.get("/results/files/{name}", response_class=FileResponse)
async def download(project: ProjectDep, name: str):
    """One collected file, streamed.

    The name arrives in a URL, so it is reduced to a basename and the result
    checked to be inside `results/` before anything is opened -- the same
    guard the upload path uses, for the same reason.
    """
    collected = _collected_dir(project)
    base = Path(str(name)).name
    if base in ("", ".", ".."):
        raise HTTPException(status.HTTP_404_NOT_FOUND,
                            detail=f"No file named {name!r}.")
    candidate = (collected / base).resolve()
    try:
        candidate.relative_to(collected.resolve())
    except (ValueError, OSError):
        raise HTTPException(status.HTTP_404_NOT_FOUND,
                            detail=f"No file named {name!r}.")
    if not candidate.is_file():
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            detail=f"{base} has not been collected yet. Press Collect "
                   "first.")
    return FileResponse(
        candidate,
        media_type=MEDIA.get(candidate.suffix, "application/octet-stream"),
        filename=base)
