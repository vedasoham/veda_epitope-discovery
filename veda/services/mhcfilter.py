"""Building the SB/WB/NB sets that every step after NetMHC reads.

This is the hinge of the pipeline. Steps 5 to 12 do not read NetMHC's output
-- they read `inputs/SB_peptides.fasta`, `inputs/SB_proteins.fasta` and
their WB and NB siblings, which this writes. Get the filter wrong and nine
steps run on the wrong peptides without anything failing.

The work is already in `services/filtering.py`, ported unchanged. What this
module adds is the part that belongs to the *project*: finding the uploaded
workbook so gene and description come from the rows the run was actually
built from, recording the choice in the project metadata, and -- new here --
answering what a filter *would* select before any file is written.

WHY A PREVIEW
-------------
The Streamlit page had a promiscuity threshold slider and a Generate button,
and no way to find out what a threshold did except to press the button and
read the result. Pressing it overwrites six FASTA files that nine later steps
read. So the obvious question -- "how many peptides survive at three alleles
instead of one?" -- could only be answered destructively.

`preview()` answers it by doing everything `build_sets` does except the
writing, and `ladder()` answers it for every threshold at once off a single
scan, so the slider can be labelled rather than guessed at.
"""

import json
from pathlib import Path

from veda import config, proteins
from veda.services import filtering
from veda.services.uploads import safe_path

#: The MHC steps whose results can be filtered on, as `filtering.tool_key`
#: names them. Not every step: only the two that assign binding levels.
SOURCES = ("NetMHCpan", "NetMHCIIpan")

#: How far the threshold ladder goes. Beyond this a peptide is promiscuous
#: in any sense anyone means by the word, and the curve is flat.
LADDER_MAX = 12


def available(project_dir):
    """Which MHC results this project actually has, with their paths."""
    project_dir = Path(project_dir)
    found = []
    for source in SOURCES:
        path = filtering.results_json(project_dir, source)
        found.append({
            "source": source,
            "path": str(path),
            "present": path.exists(),
        })
    return found


def annotator(project_dir):
    """The `annotate` callback `filtering.build_sets` wants, for this project.

    `peptide.fasta` is the authority for what was submitted to NetMHC and
    its headers carry the accession. The uploaded workbook adds gene and
    description, which exist nowhere else -- and it is filtered with the
    same species keywords step 1 used, so the annotation describes exactly
    the rows the run was built from rather than the whole upload.

    An unreadable or missing workbook is not an error: the index still has
    accessions, and losing a `Gene` column is not a reason to refuse to
    build the sets.
    """
    project_dir = Path(project_dir)
    workbook, keywords = _workbook(project_dir)

    def annotate(wanted):
        return proteins.build_peptide_protein_index(
            project_dir / "peptide.fasta", workbook=workbook,
            keywords=keywords, wanted=wanted)

    return annotate


def _workbook(project_dir):
    """The uploaded FragPipe workbook and step 1's keywords, if recorded.

    Only a real spreadsheet: `build_peptide_protein_index` reads it with
    pandas' Excel reader, and a project whose input was a protein FASTA has
    no workbook to find.
    """
    cfg_path = project_dir / "project_config.json"
    try:
        with open(cfg_path, "r") as handle:
            cfg = json.load(handle)
    except (OSError, ValueError):
        return None, None
    name = cfg.get("uploaded_filename", "")
    if not name:
        return None, None
    # The upload lands in the project folder itself -- `UPLOAD_DIR` and
    # `INTERMEDIATE_DIR` were both the project path in the Streamlit app, and
    # the folders it wrote are the folders this has to read.
    source = safe_path(project_dir, name)
    if (source is None or not source.exists()
            or source.suffix.lower() not in (".xlsx", ".xls")):
        return None, None
    return source, cfg.get("selected_organisms_keywords", [])


# --- asking before writing ----------------------------------------------------


def _scan(project_dir, sources):
    """`peptide -> {level: {alleles}}` for the chosen sources.

    Raises `filtering.FilterError` with the same wording `build_sets` uses,
    so a preview and a build refuse for the same reasons in the same words.
    """
    project_dir = Path(project_dir)
    paths, warnings, read = [], [], []
    for source in sources or ():
        path = filtering.results_json(project_dir, source)
        if path.exists():
            paths.append(path)
            read.append(str(path.relative_to(project_dir)))
        else:
            warnings.append(f"Results for {source} not found. Skipping.")
    if not paths:
        raise filtering.FilterError(
            "None of the selected MHC results could be found. Run NetMHCpan "
            "or NetMHCIIpan first.")
    peptides = filtering.collect_levels(paths)
    if not peptides:
        raise filtering.FilterError("No peptide data could be read from the "
                                    "selected MHC results.")
    return peptides, warnings, read


def preview(project_dir, sources, binding_types, *, use_promiscuity=False,
            promiscuity_threshold=1):
    """What this filter would select. Writes nothing.

    The counts are the same numbers `build()` would report, because they
    come from the same two functions -- so a preview that says 412 and a
    build that writes 400 is not a thing that can happen.
    """
    peptides, warnings, read = _scan(project_dir, sources)
    chosen = filtering.choose_peptides(
        peptides, binding_types, use_promiscuity=use_promiscuity,
        promiscuity_threshold=promiscuity_threshold)
    return {
        "sources_read": read,
        "warnings": warnings,
        "n_peptides_scanned": len(peptides),
        "peptides": {level: len(chosen[level]) for level in filtering.LEVELS},
        "n_selected": len(set().union(*chosen.values())) if chosen else 0,
        "ladder": _ladder(peptides, binding_types),
    }


def _ladder(peptides, binding_types):
    """Counts per level at every promiscuity threshold, off one scan.

    This is what makes the threshold a decision rather than a guess: the
    slider can say "3 alleles: 412 SB peptides" instead of a bare number.
    """
    rungs = []
    for threshold in range(1, LADDER_MAX + 1):
        chosen = filtering.choose_peptides(
            peptides, binding_types, use_promiscuity=True,
            promiscuity_threshold=threshold)
        counts = {level: len(chosen[level]) for level in filtering.LEVELS}
        rungs.append({"threshold": threshold, "peptides": counts})
        if not any(counts.values()):
            # Nothing survives here, so nothing survives above it either.
            break
    return rungs


# --- writing ------------------------------------------------------------------


def build(project_dir, sources, binding_types, *, use_promiscuity=False,
          promiscuity_threshold=1):
    """Write the six FASTA files and the summary CSV. Records the choice.

    Raises `filtering.FilterError` when there is nothing to build from or
    nothing matched -- both of which are the user's answer, not a crash.
    """
    project_dir = Path(project_dir)
    report = filtering.build_sets(
        project_dir, sources, binding_types,
        use_promiscuity=use_promiscuity,
        promiscuity_threshold=promiscuity_threshold,
        annotate=annotator(project_dir))

    inputs_dir = project_dir / "inputs"
    config.update_project_metadata(
        project_dir, "mhc_filtering",
        inputs={"mhc_tools": list(sources)},
        outputs={
            "summary_csv": str(report.summary_csv or ""),
            **{f"{level}_peptides": str(inputs_dir / f"{level}_peptides.fasta")
               for level in filtering.LEVELS},
            **{f"{level}_proteins": str(inputs_dir / f"{level}_proteins.fasta")
               for level in filtering.LEVELS},
        },
        parameters={
            "binding_types": list(binding_types),
            "mhc_sources": list(sources),
            "use_promiscuity": use_promiscuity,
            "promiscuity_threshold": promiscuity_threshold,
            "counts": {f"{level}_peptides": report.peptides.get(level, 0)
                       for level in filtering.LEVELS},
        })

    return {
        "sources_read": list(report.sources_read),
        "warnings": list(report.warnings),
        "peptides": {level: report.peptides.get(level, 0)
                     for level in filtering.LEVELS},
        "proteins": {level: report.proteins.get(level, 0)
                     for level in filtering.LEVELS},
        "summary_csv": str(report.summary_csv) if report.summary_csv else None,
        "written": {name: str(path) for name, path in report.written.items()},
    }


# --- reading back what was written -------------------------------------------


def state(project_dir):
    """What is on disk now: which sets exist, and how big they are.

    So a client can show the current filter without rebuilding it. The
    recorded parameters come back too, because "SB, WB, promiscuity 3" is
    the only way to know why the files hold what they hold.
    """
    project_dir = Path(project_dir)
    inputs_dir = project_dir / "inputs"
    sets = {}
    for level in filtering.LEVELS:
        for kind in ("peptides", "proteins"):
            path = inputs_dir / f"{level}_{kind}.fasta"
            sets[f"{level}_{kind}"] = {
                "path": str(path),
                "present": path.is_file(),
                "n_records": _count_records(path),
            }
    summary = inputs_dir / "mhc_filtered_summary.csv"
    return {
        "sources": available(project_dir),
        "sets": sets,
        "summary_csv": str(summary) if summary.is_file() else None,
        "recorded": _recorded(project_dir),
    }


def _count_records(path):
    """FASTA records, counted without reading the sequences into memory."""
    try:
        with open(path, "rb") as handle:
            return sum(1 for line in handle if line.startswith(b">"))
    except OSError:
        return 0


def _recorded(project_dir):
    """The parameters the last build recorded, or None."""
    path = Path(project_dir) / config.PROJECT_METADATA_FILENAME
    try:
        with open(path, "r") as handle:
            meta = json.load(handle)
    except (OSError, ValueError):
        return None
    # `update_project_metadata` keys by step name at the top level. Reading a
    # nested "steps" object that is not there would make this silently
    # always-None, which looks exactly like "never built".
    entry = meta.get("mhc_filtering")
    if not isinstance(entry, dict):
        return None
    return entry.get("parameters")


def summary_page(project_dir, offset=0, limit=100):
    """A page of the promiscuity table, most promiscuous first.

    `filtering.summary_frame` already sorted it that way and wrote it, so
    this reads rather than re-sorts: the CSV is the artefact the user can
    download and cite, and a viewer that ordered it differently would make
    row 1 of the page a different peptide from row 1 of the file.
    """
    import pandas as pd

    path = Path(project_dir) / "inputs" / "mhc_filtered_summary.csv"
    if not path.is_file():
        return None
    frame = pd.read_csv(path)
    limit = max(1, min(int(limit), 5000))
    offset = max(0, int(offset))
    window = frame.iloc[offset:offset + limit]
    return {
        "total": int(len(frame)),
        "offset": offset,
        "limit": limit,
        "columns": [str(c) for c in frame.columns],
        "rows": window.where(window.notna(), None).to_dict(orient="records"),
    }
