"""One main results file per tool.

Each of the twelve steps leaves its output under its own conventions, and no
two of them agree: DeepLoc writes results.csv, DeepTMHMM writes result.json,
Vaxign-ML names its table after the input FASTA (<stem>.result.tsv), the two
NetMHC steps write netmhc_results.json next to a stats file and the raw .txt,
the five Raghava tools nest one directory deeper than their own name
(algpred/algpred/algpred_results.csv), and GibbsCluster writes a whole tree
with one .ds.out per group count. Finding "the" result for a tool therefore
meant knowing all eleven conventions.

This module is the single place that knows them. Every tool resolves to one
file through `locate`, loads into one DataFrame through `load`, and
`write_canonical` lays them out under results/ with consistent, sorted,
step-numbered names:

    results/02_netmhcpan.csv        results/08_algpred.csv
    results/03_netmhciipan.csv      results/09_toxinpred.csv
    results/04_gibbscluster.csv     results/10_il2pred.csv
    results/05_deeploc.csv          results/11_il4pred.csv
    results/06_deeptmhmm.csv        results/12_ifnepitope.csv
    results/07_vaxign_ml.csv

Patterns are listed in priority order and the first match wins, so a project
laid out by the Streamlit app and one driven from pipeline.run_mhc -- which
names its JSON after the input stem rather than netmhc_results.json -- both
resolve.
"""

import json
from pathlib import Path

import pandas as pd


# --- per-tool loaders --------------------------------------------------------

def _load_csv(path):
    return pd.read_csv(path)


def _load_tsv(path):
    return pd.read_csv(path, sep="\t")


def _load_netmhc_json(path):
    """netmhc_results.json is a flat list of one dict per peptide/allele pair.

    The same directory also holds netmhc_stats.json, which is a single summary
    dict. Feeding that to DataFrame() raises "If using all scalar values, you
    must pass an index", so reject it by shape here as well as by the exclude
    list on the registry entry -- a glob cannot express "not that one".
    """
    with open(path, "r") as f:
        rows = json.load(f)
    if not isinstance(rows, list):
        raise ValueError(f"{path.name} is a {type(rows).__name__}, not a list of "
                         "predictions (is it the stats file?)")
    return pd.DataFrame(rows)


def _load_deeptmhmm_json(path):
    """result.json holds {"proteins": [...]}, one record per protein.

    Each record carries class, topology, length, num_tmrs plus the full
    sequence and a nested gff_entries list. The nested list cannot go in a
    cell, and the sequence makes the table unreadable, so both are dropped --
    TMRs.gff3 and predicted_topologies.3line sit beside result.json for anyone
    who wants the per-residue detail.
    """
    with open(path, "r") as f:
        blob = json.load(f)
    rows = blob.get("proteins", blob) if isinstance(blob, dict) else blob
    df = pd.DataFrame(rows)
    df = df.drop(columns=[c for c in ("gff_entries", "sequence")
                          if c in df.columns])
    # Reading order, not the order the worker's dict happened to be built
    # in -- which put a 350-character topology string in column two and
    # the protein's name in column four. Anything the file has that is not
    # named here keeps its place at the end rather than being dropped.
    front = [c for c in ("id", "class", "length", "num_tmrs")
             if c in df.columns]
    rest = [c for c in df.columns if c not in front and c != "topology"]
    tail = ["topology"] if "topology" in df.columns else []
    return df[front + rest + tail]


# GibbsCluster .ds.out columns, by position. Every line begins with a literal
# "G" -- the header included -- and label tokens (o, ip, il, dp, dl, sS, bgG,
# bgS, cS) are interleaved with their values, so the fields have to be taken by
# index rather than by splitting on the header.
_GIBBS_FIELDS = [
    (1, "Group"), (2, "Num"), (3, "Sequence"), (4, "Core"), (6, "Offset"),
    (8, "InsertPos"), (10, "InsertLen"), (12, "DeletePos"), (14, "DeleteLen"),
    (15, "Annotation"), (17, "SelfScore"), (19, "BgGroup"), (21, "BgScore"),
    (23, "ClusterScore"),
]


def _load_gibbs_ds_out(path):
    """Every gibbs.<N>g.ds.out under one run, tagged with its group count.

    GibbsCluster is run once per candidate number of clusters, so there is no
    single .ds.out to call "the" result. Concatenating them with a Groups
    column keeps every assignment the tool produced in one table.
    """
    frames = []
    for ds in sorted(path.parent.glob("*.ds.out")):
        groups = ds.name.split(".")[1].rstrip("g") if "." in ds.name else ""
        rows = []
        for line in ds.read_text(errors="replace").splitlines():
            parts = line.split()
            # A data row is "G <group number> ...". The header is "G Gn Num ...",
            # so it is the digit after the G that marks one, not the G itself.
            if len(parts) < 24 or parts[0] != "G" or not parts[1].isdigit():
                continue
            rows.append({name: parts[i] for i, name in _GIBBS_FIELDS})
        if rows:
            df = pd.DataFrame(rows)
            df.insert(0, "Groups", groups)
            frames.append(df)
    if not frames:
        return pd.DataFrame()
    return pd.concat(frames, ignore_index=True)


# --- the registry ------------------------------------------------------------

class ToolResult:
    """Where one tool's main results file lives, and how to read it."""

    def __init__(self, step, key, label, canonical, patterns, loader, note="",
                 exclude=()):
        self.step = step
        self.key = key
        self.label = label
        self.canonical = canonical
        self.patterns = patterns
        self.loader = loader
        self.note = note
        # Filenames a pattern would otherwise sweep up. "netmhcpan/*.json" has
        # to stay broad, because pipeline.run_mhc names its output after the
        # input stem rather than netmhc_results.json -- but that same glob
        # matches netmhc_stats.json, which sorts first and is not predictions.
        self.exclude = set(exclude)

    def locate(self, project_dir):
        """First match in priority order, or None."""
        project_dir = Path(project_dir)
        for pattern in self.patterns:
            for hit in sorted(project_dir.glob(pattern)):
                if hit.name in self.exclude:
                    continue
                if hit.is_file() and hit.stat().st_size > 0:
                    return hit
        return None

    def load(self, project_dir):
        """The results as a DataFrame, or None if the tool has not run."""
        path = self.locate(project_dir)
        if path is None:
            return None
        return self.loader(path)


TOOL_RESULTS = [
    ToolResult(2, "netmhcpan", "NetMHCpan (MHC I)", "02_netmhcpan.csv",
               ["netmhcpan/netmhc_results.json", "netmhcpan/*.json"],
               _load_netmhc_json, exclude=["netmhc_stats.json", "progress.json", "status.json"],
               note="one row per peptide/allele pair, with %rank and level"),
    ToolResult(3, "netmhciipan", "NetMHCIIpan (MHC II)", "03_netmhciipan.csv",
               ["netmhciipan/netmhc_results.json", "netmhciipan/*.json"],
               _load_netmhc_json, exclude=["netmhc_stats.json", "progress.json", "status.json"],
               note="one row per peptide/allele pair, with %rank and level"),
    ToolResult(4, "gibbscluster", "GibbsCluster", "04_gibbscluster.csv",
               ["gibbscluster/*/res/*.ds.out", "gibbscluster/res/*.ds.out"],
               _load_gibbs_ds_out,
               note="every group count in one table, tagged by Groups"),
    ToolResult(5, "deeploc", "DeepLoc 2.1", "05_deeploc.csv",
               ["deeploc2/results.csv", "deeploc/results.csv",
                "deeploc2/*.csv", "deeploc/*.csv"],
               _load_csv,
               note="subcellular localisation per protein"),
    ToolResult(6, "deeptmhmm", "DeepTMHMM", "06_deeptmhmm.csv",
               # The doubled folder first, because that is where the worker
               # writes: `pipeline.run_deeptmhmm` derives its own output
               # directory inside the step folder. Listing only the shallow
               # paths meant a finished thirty-eight-minute run was reported
               # as "not run" and left out of the workbook and the zip. The
               # shallow ones stay for a project written by an older build.
               ["deeptmhmm/deeptmhmm/result.json", "deeptmhmm/result.json",
                "deeptmhmm/deeptmhmm/*.json", "deeptmhmm/*.json"],
               _load_deeptmhmm_json,
               note="topology class per protein; .gff3/.3line keep the detail"),
    ToolResult(7, "vaxign", "Vaxign-ML", "07_vaxign_ml.csv",
               ["vaxign/*.result.tsv", "vaxign/result.tsv"],
               _load_tsv,
               note="protegenicity score per protein"),
    ToolResult(8, "algpred", "AlgPred 2.0", "08_algpred.csv",
               ["algpred/algpred/algpred_results.csv", "algpred/algpred_results.csv"],
               _load_csv, note="allergenicity per peptide"),
    ToolResult(9, "toxinpred", "ToxinPred 2.0", "09_toxinpred.csv",
               ["toxinpred/toxinpred/toxinpred_results.csv",
                "toxinpred/toxinpred_results.csv"],
               _load_csv, note="toxicity per peptide"),
    ToolResult(10, "il2pred", "IL2Pred", "10_il2pred.csv",
               ["il2pred/il2pred/il2pred_results.csv", "il2pred/il2pred_results.csv"],
               _load_csv, note="IL-2 induction per peptide"),
    ToolResult(11, "il4pred", "IL4Pred", "11_il4pred.csv",
               ["il4pred/il4pred/il4pred_results.csv", "il4pred/il4pred_results.csv"],
               _load_csv, note="IL-4 induction per peptide (9-22 aa only)"),
    ToolResult(12, "ifnepitope", "IFNEpitope 2.0", "12_ifnepitope.csv",
               ["ifnepitope/ifnepitope/ifnepitope_results.csv",
                "ifnepitope/ifnepitope_results.csv"],
               _load_csv, note="IFN-gamma induction per peptide"),
]

BY_KEY = {t.key: t for t in TOOL_RESULTS}


# --- collection --------------------------------------------------------------

def summary(project_dir):
    """One row per tool: where its results are, how many, how big.

    Loading is attempted so the row count is real rather than a file size, but
    a tool whose output cannot be parsed reports the error instead of taking
    the caller down.
    """
    project_dir = Path(project_dir)
    rows = []
    for tool in TOOL_RESULTS:
        path = tool.locate(project_dir)
        row = {"Step": tool.step, "Key": tool.key, "Tool": tool.label,
               "Found": path is not None,
               "Rows": None, "Source": "", "Size_KB": None, "Note": tool.note,
               "Error": ""}
        if path is not None:
            # GibbsCluster's loader reads every .ds.out beside the located one,
            # so naming a single file there would understate what was read.
            if tool.key == "gibbscluster":
                row["Source"] = str(path.parent.relative_to(project_dir)) + "/*.ds.out"
            else:
                row["Source"] = str(path.relative_to(project_dir))
            row["Size_KB"] = round(path.stat().st_size / 1024, 1)
            try:
                df = tool.loader(path)
                row["Rows"] = 0 if df is None else len(df)
            except Exception as exc:
                row["Error"] = f"{type(exc).__name__}: {exc}"
        rows.append(row)
    return pd.DataFrame(rows)


def write_canonical(project_dir, out_dir=None):
    """Write one consistently named CSV per tool that has run.

    Returns a list of (tool, path, rows) for what was written, and leaves the
    tools' own output exactly where it is -- this is a second, tidier copy, not
    a move, so nothing downstream breaks.
    """
    project_dir = Path(project_dir)
    out_dir = Path(out_dir) if out_dir else project_dir / "results"
    out_dir.mkdir(parents=True, exist_ok=True)

    written = []
    for tool in TOOL_RESULTS:
        try:
            df = tool.load(project_dir)
        except Exception:
            continue
        if df is None or df.empty:
            continue
        dest = out_dir / tool.canonical
        df.to_csv(dest, index=False)
        written.append((tool, dest, len(df)))
    return written


def write_workbook(project_dir, out_path):
    """Every tool's results in one .xlsx, one sheet per tool.

    Sheet names are "<step>_<key>" so they sort in pipeline order. Excel caps a
    sheet at 1,048,576 rows and a name at 31 characters; both are enforced here
    rather than left to fail at write time.
    """
    project_dir = Path(project_dir)
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    sheets, skipped = [], []
    with pd.ExcelWriter(out_path, engine="openpyxl") as writer:
        for tool in TOOL_RESULTS:
            try:
                df = tool.load(project_dir)
            except Exception as exc:
                skipped.append((tool.label, f"{type(exc).__name__}: {exc}"))
                continue
            if df is None or df.empty:
                continue
            truncated = False
            if len(df) > 1_048_575:
                df = df.head(1_048_575)
                truncated = True
            name = f"{tool.step:02d}_{tool.key}"[:31]
            df.to_excel(writer, sheet_name=name, index=False)
            sheets.append((name, len(df), truncated))
        if not sheets:
            # openpyxl refuses to save a workbook with no sheets at all.
            pd.DataFrame({"note": ["No tool results found in this project."]}).to_excel(
                writer, sheet_name="empty", index=False)
    return sheets, skipped
