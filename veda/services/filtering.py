"""Turning MHC predictions into the peptide and protein sets Step 5 needs.

This is the junction of the pipeline. NetMHCpan and NetMHCIIpan produce one
row per peptide/allele pair; everything after Step 5 wants the opposite --
one record per peptide, labelled strong, weak or non-binder, plus the
proteins those peptides came out of. The files written here
(`inputs/SB_peptides.fasta` and its siblings) are the input to DeepLoc2,
DeepTMHMM, Vaxign-ML and the whole safety arm.

Lifted out of `src/main.py` as written, with two changes:

  * the class I / class II directory is chosen by `tool_key()`, which tests
    for the "ii". The original tested for "pan", which both tool names
    contain, so selecting NetMHCIIpan read the class I results and built
    class II sets out of class I predictions without saying anything;
  * `summary_path` is always defined, rather than only inside the branch
    that writes the file.

Nothing here imports Streamlit, prints, or knows what a project is. It is
given directories and returns a report.
"""

from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

#: The three binding classes, in the order they are reported.
LEVELS = ("SB", "WB", "NB")

#: What the Step 5 multiselect offers, mapped to the level it means. Plain
#: "SB"/"WB"/"NB" are accepted too, so an API caller need not know the UI's
#: wording.
BINDING_LABELS = {
    "strong binders (sb)": "SB",
    "weak binders (wb)": "WB",
    "non-binders (nb)": "NB",
    "sb": "SB", "wb": "WB", "nb": "NB",
}


class FilterError(Exception):
    """Something the user needs to fix, phrased for them."""


@dataclass
class FilterReport:
    """What was built, and what could not be."""
    peptides: dict = field(default_factory=dict)      # level -> count
    proteins: dict = field(default_factory=dict)      # level -> count
    written: dict = field(default_factory=dict)       # name -> Path
    summary_csv: Path = None
    warnings: list = field(default_factory=list)
    sources_read: list = field(default_factory=list)

    @property
    def total_peptides(self):
        return sum(self.peptides.values())


def tool_key(source):
    """Which results directory a Step 5 source name refers to.

    "NetMHCIIpan" contains "pan" exactly as "NetMHCpan" does, so a test on
    "pan" sends both to class I. The class is the thing that distinguishes
    them, so that is what is tested.
    """
    return "netmhciipan" if "ii" in str(source).lower() else "netmhcpan"


def normalise_binding_types(values):
    """Accept either the UI's labels or bare level codes."""
    out = set()
    for v in values or ():
        level = BINDING_LABELS.get(str(v).strip().lower())
        if level:
            out.add(level)
    return out


def results_json(intermediate_dir, source):
    """Where a source's parsed predictions live."""
    return Path(intermediate_dir) / tool_key(source) / "netmhc_results.json"


def collect_levels(json_paths):
    """Accumulate `peptide -> {level: set(alleles)}` across result files.

    A peptide seen in more than one source keeps the alleles from each: that
    is what makes a peptide "promiscuous across class I and class II" mean
    anything.
    """
    import json

    peptides = {}
    for path in json_paths:
        with open(path, "r") as f:
            records = json.load(f)
        for rec in records:
            seq = rec.get("peptide")
            if not seq:
                continue
            entry = peptides.setdefault(
                seq, {level: set() for level in LEVELS})
            level = rec.get("level")
            entry[level if level in ("SB", "WB") else "NB"].add(
                rec.get("allele"))
    return peptides


def choose_peptides(peptides, binding_types, use_promiscuity=False,
                    promiscuity_threshold=1):
    """Split the accumulated peptides into the requested binding classes.

    Without promiscuity a peptide qualifies on a single allele. With it, it
    must reach the threshold within that class -- a peptide that is a strong
    binder for one allele and the threshold is three does not qualify as SB,
    and is not demoted to WB either; it simply is not in the SB set.
    """
    wanted = normalise_binding_types(binding_types)
    minimum = promiscuity_threshold if use_promiscuity else 1
    chosen = {level: set() for level in LEVELS}
    for seq, alleles in peptides.items():
        for level in LEVELS:
            if level in wanted and len(alleles[level]) >= minimum:
                chosen[level].add(seq)
    return chosen


def write_peptide_fasta(peptides, path, headers=None):
    """One record per peptide, under its original FASTA header where known."""
    peptides = set(peptides)
    if not peptides:
        return 0
    headers = headers or {}
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w") as f:
        for seq in sorted(peptides):
            f.write(f">{headers.get(seq, seq)}\n{seq}\n")
    return len(peptides)


def write_protein_fastas(master_fasta, chosen, out_dir):
    """Every protein whose sequence contains one of the chosen peptides.

    The master FASTA is streamed rather than loaded: it holds every protein
    fetched from UniProt, and a substring test per protein is cheaper than
    building an index of every substring.
    """
    master_fasta = Path(master_fasta)
    counts = {level: 0 for level in LEVELS}
    written = {}
    if not master_fasta.exists():
        return counts, written

    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    handles, seen = {}, {}
    for level in LEVELS:
        if chosen.get(level):
            target = out_dir / f"{level}_proteins.fasta"
            handles[level] = open(target, "w")
            written[f"{level}_proteins"] = target
            seen[level] = set()

    def emit(protein_id, sequence):
        for level, handle in handles.items():
            if protein_id in seen[level]:
                continue
            if any(pep in sequence for pep in chosen[level]):
                handle.write(f">{protein_id}\n{sequence}\n")
                seen[level].add(protein_id)
                counts[level] += 1

    try:
        protein_id, lines = None, []
        with open(master_fasta, "r") as f:
            for line in f:
                line = line.strip()
                if line.startswith(">"):
                    if protein_id:
                        emit(protein_id, "".join(lines))
                    protein_id, lines = line[1:].split()[0], []
                else:
                    lines.append(line)
        if protein_id:
            emit(protein_id, "".join(lines))
    finally:
        for handle in handles.values():
            handle.close()
    return counts, written


def summary_frame(peptides, chosen, annotations=None):
    """One row per selected peptide: its levels, allele counts, and origin.

    The protein columns are what make the file joinable onto the DeepLoc,
    DeepTMHMM and Vaxign-ML outputs. UniProt_ID is the accession the rest of
    the pipeline is keyed on; Header_Accession is what NetMHC itself saw, and
    is filled only where FragPipe's "Mapped Proteins" column overrode it.
    """
    annotations = annotations or {}
    selected = set().union(*(chosen[level] for level in LEVELS)) \
        if chosen else set()

    rows = []
    # Sorted, not set order: set iteration order varies between processes,
    # and that alone made the same inputs produce a byte-different CSV every
    # run. It is necessary but not sufficient -- see the sort below, which
    # has to be told to be stable before this ordering survives it.
    for seq in sorted(selected):
        alleles = peptides.get(seq, {level: set() for level in LEVELS})
        ann = annotations.get(seq, {})
        uniprot = ann.get("uniprot_ids", [])
        accessions = ann.get("accessions", [])
        row = {
            "Peptide": seq,
            "UniProt_ID": "; ".join(uniprot),
            "Header_Accession": ("; ".join(accessions)
                                 if accessions != uniprot else ""),
            "Entry_Name": "; ".join(ann.get("entries", [])),
            "Gene": "; ".join(ann.get("genes", [])),
            "Protein_Description": "; ".join(ann.get("descriptions", [])),
            "FASTA_Header": "; ".join(ann.get("headers", [])),
            "N_Source_Proteins": len(ann.get("proteins", [])),
            "Binding_Levels": ", ".join(
                level for level in LEVELS if seq in chosen.get(level, ())),
        }
        for level in LEVELS:
            row[f"{level}_Allele_Count"] = len(alleles[level])
            row[f"{level}_Allele_List"] = ", ".join(
                sorted(a for a in alleles[level] if a))
        rows.append(row)

    frame = pd.DataFrame(rows)
    if frame.empty:
        return frame
    # Most promiscuous first, counting only the binding events -- a peptide
    # that fails against three thousand alleles is not interesting.
    #
    # The tie-break on Peptide is load-bearing, and the reason is worth
    # recording. Nearly every peptide here is a non-binder, so SB+WB is 0
    # for about 1,650 of 1,815 rows: one enormous tie group. `sort_values`
    # defaults to `kind="quicksort"`, which is not stable, and numpy's
    # introsort changed its permutation of equal keys between 1.x and 2.x --
    # so this same code, on the same input, with the same pandas, produced
    # two different row orders under numpy 1.26 and numpy 2.2. Measured, not
    # theorised: 1,768 of 1,815 rows moved, every value identical.
    #
    # Sorting on the peptide as a second key makes the order a property of
    # the data rather than of the installed numpy. That matters because this
    # CSV is the artefact somebody downloads and cites.
    order = frame["SB_Allele_Count"] + frame["WB_Allele_Count"]
    frame = frame.assign(_order=order).sort_values(
        ["_order", "Peptide"], ascending=[False, True],
        kind="mergesort").drop(columns=["_order"])
    frame.insert(0, "S.No.", range(1, 1 + len(frame)))
    return frame


def build_sets(intermediate_dir, sources, binding_types, *,
               use_promiscuity=False, promiscuity_threshold=1,
               annotate=None):
    """Build every SB/WB/NB file for a project. Returns a FilterReport.

    `annotate` is called once with the set of peptides that were selected and
    should return `{peptide: {uniprot_ids: [...], headers: [...], ...}}`. It
    is a callback because resolving a peptide back to its protein needs the
    uploaded workbook and the project config, which belong to the caller.
    """
    intermediate_dir = Path(intermediate_dir)
    inputs_dir = intermediate_dir / "inputs"
    report = FilterReport()

    paths = []
    for source in sources or ():
        path = results_json(intermediate_dir, source)
        if path.exists():
            paths.append(path)
            report.sources_read.append(str(path.relative_to(intermediate_dir)))
        else:
            report.warnings.append(f"Results for {source} not found. Skipping.")

    if not paths:
        raise FilterError(
            "None of the selected MHC results could be found. Run NetMHCpan "
            "or NetMHCIIpan first.")

    peptides = collect_levels(paths)
    if not peptides:
        raise FilterError("No peptide data could be read from the selected "
                          "MHC results.")

    chosen = choose_peptides(peptides, binding_types,
                             use_promiscuity=use_promiscuity,
                             promiscuity_threshold=promiscuity_threshold)
    if not any(chosen.values()):
        raise FilterError("No peptides matched the selected criteria.")

    selected = set().union(*chosen.values())
    annotations = annotate(selected) if annotate else {}
    headers = {seq: rec["headers"][0]
               for seq, rec in annotations.items() if rec.get("headers")}

    for level in LEVELS:
        target = inputs_dir / f"{level}_peptides.fasta"
        count = write_peptide_fasta(chosen[level], target, headers)
        report.peptides[level] = count
        if count:
            report.written[f"{level}_peptides"] = target

    protein_counts, protein_files = write_protein_fastas(
        intermediate_dir / "master_proteins.fasta", chosen, inputs_dir)
    report.proteins.update(protein_counts)
    report.written.update(protein_files)

    frame = summary_frame(peptides, chosen, annotations)
    if not frame.empty:
        summary_path = inputs_dir / "mhc_filtered_summary.csv"
        summary_path.parent.mkdir(parents=True, exist_ok=True)
        frame.to_csv(summary_path, index=False)
        report.summary_csv = summary_path

    return report
