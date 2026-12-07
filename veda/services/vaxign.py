"""Reading Vaxign-ML's verdict, and narrowing the peptides to match it.

Vaxign-ML scores whole proteins for protective antigenicity and writes a TSV
with a `prediction` column: 1 for protective, 0 for not. On its own that is a
list of protein names, which is not something the later steps can run on --
they run on peptides.

`extract_sb` closes that gap. It takes the proteins Vaxign-ML called
protective, intersects them with the peptides NetMHCpan called strong
binders, and writes `inputs/vaxign_sb_peptides.fasta`: the strong-binding
peptides of the protective proteins, which is the shortlist the safety and
cytokine steps are meant to run on.

THE ACCESSION IS IN THE MIDDLE OF THE HEADER
--------------------------------------------
`SB_peptides.fasta` carries UniProt-style headers -- `sp|P0DQD2|INLB_LISMN
...` -- and Vaxign-ML reports the bare accession, `P0DQD2`. So the match is
on the second pipe-separated field, not on the header. A header with no
pipes contributes no peptide rather than matching everything, which is the
safe direction: a shortlist that is too short is visible, and one that
quietly contains every peptide is not.
"""

from pathlib import Path

from veda import config

#: The column Vaxign-ML writes its verdict in, and the value that means
#: protective. Lowercased on read, because the header's case has changed
#: between versions of the tool.
PREDICTION_COLUMN = "prediction"
PROTECTIVE = 1

#: Where the shortlist goes, and what it is narrowed from.
SB_FASTA = "inputs/SB_peptides.fasta"
OUT_FASTA = "inputs/vaxign_sb_peptides.fasta"


def result_file(folder):
    """Vaxign-ML's result TSV in a finished run's folder, or None.

    Found rather than computed. The name is `{input stem}.result.tsv`, so
    `steps.result_path` cannot name it without being told which input was
    used -- and for *reading* a run that already happened, asking the caller
    to remember that is asking it to re-derive something the folder already
    says. Newest wins if a folder holds more than one, which is what a
    re-run against a different input leaves behind.
    """
    folder = Path(folder)
    if not folder.is_dir():
        return None
    found = sorted(folder.glob("*.result.tsv"),
                   key=lambda p: p.stat().st_mtime, reverse=True)
    return found[0] if found else None


def summarise(results_tsv):
    """How many candidates were protective, and which. Never raises.

    `source` separates "the file says none were protective" from "the file
    could not be read" -- the same distinction the MHC summary makes, and
    for the same reason: the two look identical as a zero.
    """
    import pandas as pd

    out = {"n_candidates": 0, "n_protective": 0, "protective": [],
           "source": "none", "note": None}
    path = Path(results_tsv) if results_tsv else None
    if path is None or not path.is_file():
        return out
    try:
        frame = pd.read_csv(path, sep="\t")
    except Exception as exc:                # noqa: BLE001 - reported, not raised
        out["note"] = f"The result file could not be read: {exc}"
        return out

    frame.columns = frame.columns.str.strip().str.lower()
    out["n_candidates"] = int(len(frame))
    if PREDICTION_COLUMN not in frame.columns:
        out["note"] = (f"The result file has no `{PREDICTION_COLUMN}` column, "
                       "so there is no summary of it.")
        return out

    # Coerced rather than compared as text: the column has arrived as "1",
    # 1 and 1.0 from different versions of the tool.
    verdict = pd.to_numeric(frame[PREDICTION_COLUMN],
                            errors="coerce").fillna(0)
    protective = frame[verdict == PROTECTIVE]
    out["source"] = "results"
    out["n_protective"] = int(len(protective))
    if "sample" in frame.columns:
        out["protective"] = [str(name) for name in protective["sample"]]
    else:
        out["note"] = ("The result file has no `sample` column, so the "
                       "protective proteins cannot be named -- only counted.")
    return out


def _sb_peptides(path):
    """`peptide -> (accession, header)` from an SB FASTA.

    One peptide per record and the accession out of the middle of the
    header. A record whose header has no pipes is skipped: see the module
    docstring on why that is the safe direction.
    """
    by_peptide = {}
    try:
        handle = open(path, encoding="utf-8", errors="replace")
    except OSError:
        return by_peptide
    with handle:
        header = accession = None
        for line in handle:
            line = line.strip()
            if line.startswith(">"):
                header = line[1:]
                parts = header.split("|")
                accession = parts[1] if len(parts) >= 2 else None
            elif line and accession:
                by_peptide[line] = (accession, header)
                # Cleared so a wrapped sequence contributes its first line
                # only, which is what the Streamlit version did and what
                # `write_peptide_fasta` produces anyway.
                accession = None
    return by_peptide


def extract_sb(project_dir, protective=None, results_tsv=None):
    """Write the strong-binding peptides of the protective proteins.

    `protective` is the list of protein accessions; when it is None it is
    read out of `results_tsv`, so a client can ask for the extraction
    without first fetching the summary.

    Returns a report. Writes nothing and reports a reason when there is
    nothing to write -- an empty shortlist file would be worse than none,
    because the next step would happily run on it.
    """
    project_dir = Path(project_dir)
    sb_fasta = project_dir / SB_FASTA
    out_fasta = project_dir / OUT_FASTA

    if protective is None:
        protective = summarise(results_tsv)["protective"]
    protective = set(protective or ())

    report = {"n_protective": len(protective), "n_extracted": 0,
              "path": str(out_fasta), "written": False, "note": None}
    if not protective:
        report["note"] = ("No proteins were predicted protective, so there "
                          "is nothing to extract.")
        return report

    by_peptide = _sb_peptides(sb_fasta)
    if not by_peptide:
        report["note"] = (f"`{SB_FASTA}` is missing or empty. Build the MHC "
                          "filtered sets first.")
        return report

    kept = sorted(pep for pep, (accession, _) in by_peptide.items()
                  if accession in protective)
    if not kept:
        report["note"] = ("None of the strong-binding peptides come from "
                          "those proteins, so no file was written.")
        return report

    out_fasta.parent.mkdir(parents=True, exist_ok=True)
    with open(out_fasta, "w", encoding="utf-8") as handle:
        for pep in kept:
            header = by_peptide[pep][1] or f"peptide_{pep}"
            handle.write(f">{header}\n{pep}\n")

    report["n_extracted"] = len(kept)
    report["written"] = True
    config.update_project_metadata(
        project_dir, "vaxign_sb_extraction",
        inputs={"sb_peptides": str(sb_fasta)},
        outputs={"extracted_peptides": str(out_fasta)},
        parameters={"protective_proteins_count": len(protective),
                    "extracted_peptides_count": len(kept)})
    return report
