"""AlgPred and ToxinPred, intersected: the peptides that passed both.

WHAT THIS IS FOR
----------------
Steps 10, 11 and 12 -- the three cytokine predictors -- all run on
`inputs/safe_peptides.fasta`, and nothing writes that file except this.
It is the peptides AlgPred called non-allergenic *and* ToxinPred called
non-toxic: an intersection of two result CSVs, resolved back to sequences
from whichever peptide FASTA the project has.

In the Streamlit app this was an expander on step 10's page, so the only way
to build the file was to visit that page and press the button, and the only
way to find out whether it was worth pressing was to press it. Here the
counts are readable without writing anything (`summary`) and the write is a
separate call (`build`), which is what lets step 10 show the intersection as
a card before anybody commits to it.

THE TWO CSVs DO NOT AGREE ON WHAT AN ID IS CALLED
-------------------------------------------------
AlgPred 2.0 writes `Subject`; ToxinPred 2.0 writes `ID`. Both are the FASTA
header. Each is looked up under its own name first and the other second,
which is what the Streamlit code did and is worth keeping: a tool that
changes the column name between versions then still resolves instead of
silently intersecting two empty sets, and an empty intersection is
indistinguishable from "nothing was safe".

ZERO AND ABSENT ARE DIFFERENT ANSWERS
-------------------------------------
A real project in this lab's data has five peptides, three of them
non-toxic and *none* of them non-allergenic. Its intersection is empty
because AlgPred ran and rejected everything -- not because AlgPred has not
run. `summary` reports `present` separately from the counts for exactly
this reason, the same distinction `services/figures.py` draws with
`has_data`.

ONE STREAMLIT BEHAVIOUR DELIBERATELY NOT REPRODUCED
---------------------------------------------------
The old code read the source peptide FASTA with an inline loop that kept
only the *first* line of each record's sequence, so a wrapped FASTA would
have contributed truncated peptides. This uses `fasta.iter_records`, which
joins them. For the unwrapped files the pipeline actually writes the two
are identical; for a wrapped one the old result was wrong.
"""

import csv
from pathlib import Path

from . import fasta

#: (result file, the prediction that means "safe", id columns to try).
ALGPRED = ("algpred/algpred/algpred_results.csv", "Non-Allergen",
           ("Subject", "ID"))
TOXINPRED = ("toxinpred/toxinpred/toxinpred_results.csv", "Non-Toxin",
             ("ID", "Subject"))

SAFE_PEPTIDES = "inputs/safe_peptides.fasta"
SAFE_PROTEINS = "inputs/safe_proteins.fasta"

#: Where the peptide sequences come from, best first. The safety CSVs carry
#: ids; only these carry sequences.
PEPTIDE_SOURCES = ("inputs/vaxign_peptides.fasta",
                   "inputs/vaxign_sb_peptides.fasta",
                   "inputs/SB_peptides.fasta", "peptide.fasta")

#: Whole proteins, for the tools that want them rather than epitopes.
PROTEIN_SOURCES = ("inputs/SB_proteins.fasta", "master_proteins.fasta")


def _read(project_dir, spec):
    """One safety result: `(present, total, safe ids)`.

    An unreadable file is reported as absent rather than as empty: the
    caller's next move -- "run step 8" against "nothing was safe" -- is a
    different sentence, and guessing wrong wastes an hour of someone's time.
    """
    rel, safe_value, columns = spec
    path = Path(project_dir) / rel
    if not path.exists():
        return {"present": False, "total": 0, "safe": 0, "ids": set(),
                "path": rel, "error": None}
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            reader = csv.DictReader(handle)
            field = next((c for c in columns
                          if c in (reader.fieldnames or [])), columns[-1])
            total, ids = 0, set()
            for row in reader:
                total += 1
                if row.get("Prediction") == safe_value:
                    ids.add(row.get(field))
    except (OSError, csv.Error) as exc:
        return {"present": False, "total": 0, "safe": 0, "ids": set(),
                "path": rel, "error": f"{type(exc).__name__}: {exc}"}
    ids.discard(None)
    return {"present": True, "total": total, "safe": len(ids), "ids": ids,
            "path": rel, "error": None}


def _source(project_dir, candidates):
    """The first of those files that exists, as a relative name, or None."""
    for rel in candidates:
        if (Path(project_dir) / rel).exists():
            return rel
    return None


def summary(project_dir):
    """The intersection, without writing anything.

    This is step 10's card: two tools' counts, how many peptides are in
    both, where the sequences would come from, and what is on disk already.
    """
    project_dir = Path(project_dir)
    alg = _read(project_dir, ALGPRED)
    tox = _read(project_dir, TOXINPRED)
    both = alg["ids"] & tox["ids"] if alg["present"] and tox["present"] \
        else set()

    written = project_dir / SAFE_PEPTIDES
    existing = None
    if written.exists():
        existing = {
            "path": SAFE_PEPTIDES,
            "n_peptides": sum(1 for _ in fasta.iter_records(written)),
            "modified": written.stat().st_mtime,
        }

    return {
        "algpred": {k: v for k, v in alg.items() if k != "ids"},
        "toxinpred": {k: v for k, v in tox.items() if k != "ids"},
        "both": len(both),
        "ready": alg["present"] and tox["present"],
        "peptide_source": _source(project_dir, PEPTIDE_SOURCES),
        "protein_source": _source(project_dir, PROTEIN_SOURCES),
        "existing": existing,
    }


def build(project_dir):
    """Write `safe_peptides.fasta`, and the proteins those came from.

    Raises ValueError with the sentence to show when there is nothing to
    write: no results yet, an empty intersection, or no FASTA to take the
    sequences from. Each is a different thing to do next.
    """
    project_dir = Path(project_dir)
    alg = _read(project_dir, ALGPRED)
    tox = _read(project_dir, TOXINPRED)

    missing = [name for name, result in (("AlgPred", alg), ("ToxinPred", tox))
               if not result["present"]]
    if missing:
        raise ValueError(
            f"{' and '.join(missing)} ha{'s' if len(missing) == 1 else 've'} "
            "no results in this project yet. Run step 8 and step 9 first.")

    safe = alg["ids"] & tox["ids"]
    if not safe:
        raise ValueError(
            f"No peptide was called both non-allergenic and non-toxic. "
            f"AlgPred cleared {alg['safe']} of {alg['total']}, ToxinPred "
            f"{tox['safe']} of {tox['total']}, and the two do not overlap.")

    source_rel = _source(project_dir, PEPTIDE_SOURCES)
    if source_rel is None:
        raise ValueError(
            "No peptide FASTA to take the sequences from. Expected one of: "
            + ", ".join(PEPTIDE_SOURCES))
    sequences = {header: seq for header, seq
                 in fasta.iter_records(project_dir / source_rel)}

    out_peptides = project_dir / SAFE_PEPTIDES
    out_peptides.parent.mkdir(parents=True, exist_ok=True)
    # Sorted, so the file is the same file whichever order the CSV rows came
    # in, and a diff between two runs means something.
    written = set()
    with open(out_peptides, "w", encoding="utf-8") as out:
        for name in sorted(safe):
            if name in sequences:
                out.write(f">{name}\n{sequences[name]}\n")
                written.add(sequences[name])

    result = {
        "peptides": {"path": SAFE_PEPTIDES, "n": len(written),
                     "source": source_rel},
        "proteins": None,
        # Named rather than silently dropped: an id in both result files
        # that is not in any peptide FASTA means the FASTA and the results
        # are from different runs, which is worth saying out loud.
        "unresolved": sorted(name for name in safe if name not in sequences),
    }
    if not written:
        return result

    protein_rel = _source(project_dir, PROTEIN_SOURCES)
    if protein_rel is None:
        return result

    # A protein is kept when one of the safe peptides appears in it. The
    # match is on the sequence, not the id: a peptide's header names the
    # protein it was cut from, but the two files' headers do not have to
    # agree, and the sequence is the thing that is actually true.
    out_proteins = project_dir / SAFE_PROTEINS
    kept = 0
    with open(out_proteins, "w", encoding="utf-8") as out:
        for header, body in fasta.iter_records(project_dir / protein_rel):
            if any(peptide in body for peptide in written):
                out.write(f">{header}\n{body}\n")
                kept += 1
    result["proteins"] = {"path": SAFE_PROTEINS, "n": kept,
                          "source": protein_rel}
    return result
