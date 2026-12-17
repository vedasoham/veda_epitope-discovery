"""Every number the ten publication figures need, read once.

Step 14 draws ten figures and offers about 160 controls over them -- colours,
axis titles, bar widths, fonts, export sizes. Streamlit re-runs the whole
script on every one of those, so the reading of results used to happen on
every click: the FragPipe workbook, both NetMHC result JSONs (gigabytes, on a
real run) and five tool CSVs, re-parsed to move a legend.

So the reading is separated from the drawing, and the result is cached on a
fingerprint of the files it came from. Changing a colour redraws from memory;
a pipeline step finishing invalidates it on the next look.

It is in this package rather than in `dashboard.py` for the usual reason --
`dashboard.py` imports Streamlit, so none of this could be tested or called
from a request handler -- and with the usual consequence: the project
directory is an argument. `dashboard._data()` reached into
`projects.active_dir()`, which reads `st.session_state`, which is why it had
to be imported inside the function body.

THE SHAPE THAT COMES BACK
-------------------------
Per figure, `{"records": [...], "has_data": bool}`, where records are plain
JSON-safe dicts. `has_data` is the difference between "this tool reported
zero" and "this tool has not been run", which the figure grid needs in order
to mute a panel rather than draw a convincing-looking empty chart. The
Streamlit dashboard turns the records back into DataFrames through
`as_frames()`; a React grid will send them as they are.

THE THRESHOLD FIX, WHICH MUST SURVIVE ANY REWRITE
-------------------------------------------------
%rank cutoffs are not the same for the two MHC classes. NetMHCpan calls a
strong binder at <=0.5 and a weak one at <=2.0; NetMHCIIpan at <=1.0 and
<=5.0. This code once applied the class I numbers to both files, so every
class II peptide ranking between 0.5 and 1.0 was demoted to "weak" and one
between 2.0 and 5.0 to "non-binder" -- Figures 3 and 4 then disagreed with
the counts Step 3 itself reported, in figures that go into a paper.

`parsers.parse_netmhc_output` already writes a per-row `level` using the
right threshold for the file it came from. Trust that; the rank arithmetic
below is a fallback for older result files written before the field existed.
"""

import csv
import json
from pathlib import Path

import pandas as pd

from .. import config, projects
from . import fsinfo

#: (strong, weak) %rank cutoffs, per tool. See the module docstring.
MHC_CUTOFFS = {"netmhcpan": (0.5, 2.0), "netmhciipan": (1.0, 5.0)}

#: The ten figures, in the order Step 14 lays them out.
FIGURE_SLUGS = ("fig1", "fig2", "fig3", "fig4", "fig5",
                "fig6", "fig7", "fig8", "fig9", "fig10")

#: Files whose size and mtime decide whether a cached read is still good.
SIGNATURE_FILES = (
    "deeploc2/results.csv",
    "netmhcpan/netmhc_results.json",
    "netmhciipan/netmhc_results.json",
    "peptide.fasta",
    "inputs/safe_peptides.fasta",
    "algpred/algpred/algpred_results.csv",
    "toxinpred/toxinpred/toxinpred_results.csv",
    "il2pred/il2pred/il2pred_results.csv",
    "il4pred/il4pred/il4pred_results.csv",
    "ifnepitope/ifnepitope/ifnepitope_results.csv",
)

SIGNATURE_GLOBS = ("*.xlsx", "vaxign/*.result.tsv")

ALL_LOCALIZATIONS = [
    "Cytoplasm", "Nucleus", "Extracellular", "Cell membrane", "Mitochondrion",
    "Plastid", "Endoplasmic reticulum", "Lysosome/Vacuole", "Golgi apparatus",
    "Peroxisome", "Peripheral", "Transmembrane", "Lipid anchor", "Soluble",
    "Signal peptide", "Nuclear localization signal",
]

#: Bars Figure 5 keeps even at zero, because their absence is itself a result.
REQUESTED_LOCALIZATION_BARS = [
    "Cell membrane", "Mitochondrion", "Plastid", "Endoplasmic reticulum",
    "Golgi apparatus", "Peroxisome", "Signal peptide",
    "Nuclear localization signal",
]


# --- finding the files ------------------------------------------------------

def signature(project_dir):
    """Fingerprint the result files, so a cached read expires when they change.

    Keyed on (name, size, mtime) rather than contents: cheap enough to compute
    on every rerun, and a tool cannot rewrite its results without moving at
    least one of the three.

    The run directory itself is part of the key. Two runs can hold files of
    identical name, size and mtime -- a copied run, or two that skipped the
    same steps -- and without it the second would be served the first's
    numbers.
    """
    project_dir = Path(project_dir)
    parts = [("__run__", str(project_dir), 0)]
    for rel in SIGNATURE_FILES:
        try:
            st_ = (project_dir / rel).stat()
            parts.append((rel, st_.st_size, int(st_.st_mtime)))
        except OSError:
            parts.append((rel, -1, -1))
    for pattern in SIGNATURE_GLOBS:
        for f in sorted(project_dir.glob(pattern)):
            try:
                st_ = f.stat()
                parts.append((f.name, st_.st_size, int(st_.st_mtime)))
            except OSError:
                pass
    return tuple(parts)


#: What step 1 accepts as a FragPipe export, in the order preferred here.
#: It has to agree with services/step1.py UPLOAD_SUFFIXES["fragpipe"]: the
#: figure read only `*.xlsx` while step 1 took .tsv and .csv as well, and
#: FragPipe writes .tsv by default -- so the common case published a
#: figure whose "Total Uploaded Peptides" bar was 0.
EXPORT_SUFFIXES = (".xlsx", ".tsv", ".csv")


def find_fragpipe_export(project_dir):
    """The uploaded FragPipe export, whatever it is called or formatted as.

    The path here was once hardcoded to a single lab's filename, so Figure 1's
    "Total Peptides Uploaded" bar read 0 for every project whose upload
    happened to be called anything else.
    """
    project_dir = Path(project_dir)
    for suffix in EXPORT_SUFFIXES:
        candidates = sorted(project_dir.glob(f"*{suffix}")) + \
            sorted(project_dir.glob(f"uploads/*{suffix}"))
        # "~$name.xlsx" is Excel's lock file for an open workbook, not an
        # export. It parses as nothing and is never what was uploaded.
        candidates = [c for c in candidates if not c.name.startswith("~$")]
        if candidates:
            return candidates[0]
    return None


def count_export_rows(path):
    """How many peptide rows an export holds, or None if it cannot be read."""
    path = Path(path)
    try:
        if path.suffix == ".xlsx":
            return len(pd.read_excel(path))
        # The two text formats differ only in their separator, and
        # sep=None with the python engine sniffs it -- which also covers a
        # .csv that is really tab-separated, as exports often are.
        return len(pd.read_csv(path, sep=None, engine="python"))
    except Exception:
        return None


def find_vaxign_result(project_dir):
    """Vaxign-ML names its output after the input FASTA, not after itself.

    vaxign_worker writes `<input_stem>.result.tsv` (plus a generic result.tsv
    in one branch); a hardcoded "vaxign.result.tsv" matched neither, so
    Figure 6 fell through to its "No data" placeholder on every real run.
    """
    vax_dir = Path(project_dir) / "vaxign"
    for f in sorted(vax_dir.glob("*.result.tsv")):
        return f
    generic = vax_dir / "result.tsv"
    return generic if generic.exists() else None


#: The identifier column each tool writes, and they are all different.
#: AlgPred and IL2Pred say "Subject", ToxinPred says "ID", IFNEpitope says
#: "Seq_ID", IL4Pred says "Sequence_ID". Every reader below used to guess
#: from the pair ("ID", "Subject"), which covers three of the five -- so
#: IFNEpitope and IL4Pred rows came back with an empty identifier, joined
#: against nothing, and dropped out of the figure in silence.
ID_COLUMNS = ("Subject", "ID", "Seq_ID", "Sequence_ID", "Peptide_ID")


def row_id(row):
    """The peptide identifier in a Raghava result row, whatever it is called.

    The leading ">" goes with it: IL4Pred echoes the FASTA header verbatim,
    so its ids arrive as ">pep1" while every other tool writes "pep1". Left
    on, the same peptide is two peptides as soon as two tools name it, and
    a union across tools over-counts.
    """
    for column in ID_COLUMNS:
        value = row.get(column)
        if value:
            return value.strip().lstrip(">").strip()
    return ""


#: The three cytokine steps, and the exact string each writes when it
#: calls a peptide an inducer. Read in step order: IL-2, IL-4, IFN-gamma.
CYTOKINE_RESULTS = (
    ("il2pred/il2pred/il2pred_results.csv", "il2 inducing"),
    ("il4pred/il4pred/il4pred_results.csv", "IL4-inducing"),
    ("ifnepitope/ifnepitope/ifnepitope_results.csv", "IFN-γ inducer"),
)


def _count_fasta(path):
    """Records in a FASTA, or None if it is not there."""
    try:
        with open(path, "r") as handle:
            return sum(1 for line in handle if line.startswith(">"))
    except OSError:
        return None


# --- what the pipeline produced --------------------------------------------

class StateManager:
    """Which tools have run in a project, and how many sequences survived each.

    Reads output files rather than trusting metadata, because metadata is
    written by the app and the files are written by the tools -- and a run
    killed between the two is exactly the case this has to get right.
    """

    def __init__(self, project_dir: Path):
        self.project_dir = Path(project_dir)
        self.meta_file = self.project_dir / config.PROJECT_METADATA_FILENAME
        self.metadata = self._load_metadata()

    def _load_metadata(self):
        try:
            with open(self.meta_file, "r") as handle:
                return json.load(handle)
        except (OSError, json.JSONDecodeError):
            return {}

    def is_tool_run(self, tool_name: str, expected_file: str) -> bool:
        return (self.project_dir / expected_file).exists()

    def load_data(self, expected_file: str):
        """A tool's output as a DataFrame, or None.

        Returns None rather than reporting anything: what a caller does about
        an unreadable file is a UI decision, and this module has no UI.
        """
        file_path = self.project_dir / expected_file
        if not file_path.exists():
            return None
        try:
            if expected_file.endswith(".csv"):
                return pd.read_csv(file_path)
            if expected_file.endswith((".tsv", ".txt")):
                return pd.read_csv(file_path, sep="\t")
            if expected_file.endswith(".json"):
                return pd.read_json(file_path)
        except Exception:
            return None
        return None

    def get_pipeline_counts(self):
        """How many sequences reached each stage. "N/A" where nothing ran.

        "N/A" and 0 mean different things here and the distinction is kept all
        the way to the figures: one is "this stage has not run", the other is
        "this stage ran and nothing survived it".
        """
        counts = {"Input": "N/A", "MHC": "N/A", "Vaxign": "N/A",
                  "Safety": "N/A", "Cytokine": "N/A"}

        def count_fasta(name):
            n = _count_fasta(self.project_dir / name)
            return "N/A" if n is None else n

        meta_uf = self.metadata.get("upload_and_filter", {}).get("outputs", {})
        if meta_uf.get("n_peptides"):
            counts["Input"] = meta_uf["n_peptides"]
        else:
            counts["Input"] = count_fasta("peptide.fasta") or \
                count_fasta("inputs/peptide.fasta")

        counts["MHC"] = count_fasta("inputs/SB_peptides.fasta")
        # The name the Vaxign step actually writes. `vaxign_peptides.fasta`
        # was read here and in two more places below, and is produced by
        # nothing in either tree -- so this stage read "N/A" on every
        # project that had run it. services/vaxign.py OUT_FASTA is the
        # file; the older name is kept as a fallback for a project
        # carried over from a tree that did write it.
        counts["Vaxign"] = (count_fasta("inputs/vaxign_sb_peptides.fasta")
                            if (self.project_dir
                                / "inputs/vaxign_sb_peptides.fasta").exists()
                            else count_fasta("inputs/vaxign_peptides.fasta"))
        counts["Safety"] = count_fasta("inputs/safe_peptides.fasta")

        # A peptide counts once however many of the three call it an
        # inducer. IL4Pred was missing from this union entirely: step 11
        # ran, wrote its file, had that file listed among the ones that
        # expire the figure cache, and was then read by nothing at all.
        cytokine = set()
        for rel, wanted in CYTOKINE_RESULTS:
            res_file = self.project_dir / rel
            if not res_file.exists():
                continue
            try:
                with open(res_file, "r") as handle:
                    for row in csv.DictReader(handle):
                        pred = row.get("Prediction", "").strip()
                        if pred.lower() == wanted.lower():
                            identifier = row_id(row)
                            if identifier:
                                cytokine.add(identifier)
            except Exception:
                pass
        if cytokine:
            counts["Cytokine"] = len(cytokine)

        return counts

    def _header_to_seq(self):
        """Map every FASTA header the tools might cite back to its sequence.

        The Raghava tools echo the header, sometimes truncated at the first
        space, and the MHC results carry the sequence. Without this the two
        halves of the master table never join up.
        """
        mapping = {}
        for name in ("inputs/SB_peptides.fasta", "inputs/WB_peptides.fasta",
                     "inputs/vaxign_sb_peptides.fasta",
                     "inputs/vaxign_peptides.fasta",
                     "inputs/safe_peptides.fasta"):
            path = self.project_dir / name
            if not path.exists():
                continue
            try:
                with open(path, "r") as handle:
                    header = None
                    for line in handle:
                        line = line.strip()
                        if line.startswith(">"):
                            header = line[1:]
                        elif header:
                            mapping[header] = line
                            mapping[header.split()[0]] = line
                            header = None
            except Exception:
                pass
        return mapping

    def get_real_master_df(self):
        """One row per peptide, best candidates first.

        Sorted safe-before-unknown-before-toxic, then by binding rank, then by
        protegenicity and IFN-γ -- which is the order a reader would shortlist
        in.
        """
        data = {}
        header_to_seq = self._header_to_seq()

        for mhc_dir in ("netmhcpan", "netmhciipan"):
            mhc_file = self.project_dir / mhc_dir / "netmhc_results.json"
            if not mhc_file.exists():
                continue
            try:
                with open(mhc_file, "r") as handle:
                    rows = json.load(handle)
                for row in rows:
                    pep = row.get("peptide")
                    if not pep:
                        continue
                    try:
                        rank = float(row.get("rank", 99.9))
                    except (TypeError, ValueError):
                        rank = 99.9
                    allele = row.get("allele", "Unknown")
                    if pep not in data:
                        data[pep] = {
                            "Peptide": pep, "Binding_Rank": rank,
                            "Target_Allele": allele, "Protegenicity": 0.0,
                            "Safety_Status": "Unknown", "IFN_gamma_Score": 0.0,
                        }
                    elif rank < data[pep]["Binding_Rank"]:
                        data[pep]["Binding_Rank"] = rank
                        data[pep]["Target_Allele"] = allele
            except Exception:
                pass

        toxin_file = self.project_dir / "toxinpred" / "toxinpred" / "toxinpred_results.csv"
        alg_file = self.project_dir / "algpred" / "algpred" / "algpred_results.csv"
        toxins, allergens = set(), set()

        for path, id_keys, safe_value, sink in (
                (toxin_file, ("ID", "Subject"), "Non-Toxin", toxins),
                (alg_file, ("Subject", "ID"), "Non-Allergen", allergens)):
            if not path.exists():
                continue
            try:
                with open(path, "r") as handle:
                    for row in csv.DictReader(handle):
                        pid = row_id(row)
                        if row.get("Prediction") != safe_value:
                            sink.add(header_to_seq.get(pid, pid))
            except Exception:
                pass

        for pep in data:
            if pep in toxins or pep in allergens:
                data[pep]["Safety_Status"] = "Toxic"
            elif toxin_file.exists() or alg_file.exists():
                data[pep]["Safety_Status"] = "Safe"

        ifn_file = self.project_dir / "ifnepitope" / "ifnepitope" / "ifnepitope_results.csv"
        if ifn_file.exists():
            try:
                with open(ifn_file, "r") as handle:
                    for row in csv.DictReader(handle):
                        pid = row_id(row)
                        pep = header_to_seq.get(pid, pid)
                        if pep in data:
                            data[pep]["IFN_gamma_Score"] = \
                                1.0 if "inducer" in row.get("Prediction", "").lower() else 0.0
            except Exception:
                pass

        # Same name correction as get_pipeline_counts: reading the file
        # nothing writes left Protegenicity at 0.0 for every peptide in
        # the master table, on every project.
        vax_peps = self.project_dir / "inputs/vaxign_sb_peptides.fasta"
        if not vax_peps.exists():
            vax_peps = self.project_dir / "inputs/vaxign_peptides.fasta"
        if vax_peps.exists():
            try:
                with open(vax_peps, "r") as handle:
                    for line in handle:
                        line = line.strip()
                        if not line.startswith(">") and line in data:
                            data[line]["Protegenicity"] = 1.0
            except Exception:
                pass

        if not data:
            return pd.DataFrame()

        df = pd.DataFrame(list(data.values()))
        order = {"Safe": 0, "Unknown": 1}
        df["Safety_Sort"] = df["Safety_Status"].apply(lambda x: order.get(x, 2))
        df = df.sort_values(
            by=["Safety_Sort", "Binding_Rank", "Protegenicity", "IFN_gamma_Score"],
            ascending=[True, True, False, False])
        return df.drop(columns=["Safety_Sort"])


# --- the ten figures --------------------------------------------------------

def _uploaded_sequences(project_dir):
    """How many sequences step 1 was handed, when it was handed a FASTA.

    Read from the run's own record rather than counted off disk: the
    uploaded file can be deleted from the project folder afterwards, and
    the figure still has to say what the run saw. `n_sequences` is written
    only by FASTA mode -- FragPipe mode records `n_peptides`, which is a
    count *after* filtering and so the other bar of this figure.
    """
    entry = projects.read_metadata(project_dir).get("upload_and_filter")
    if not isinstance(entry, dict):
        return 0
    value = (entry.get("outputs") or {}).get("n_sequences")
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def _panel(records, has_data):
    return {"records": records, "has_data": bool(has_data)}


def load(project_dir, counts):
    """Every number the ten figures need, read once from `project_dir`.

    `counts` is `StateManager.get_pipeline_counts()`. It is passed in rather
    than recomputed so that the dashboard's header and its figures cannot
    disagree about how many peptides there were.
    """
    project_dir = Path(project_dir)
    out = {}

    input_count = counts.get("Input", "N/A")
    # Fall back to 0, never to a plausible-looking number. This value is the
    # "Filtered Input Peptides" bar of Figure 10, which is downloaded as a
    # publication figure, and a placeholder is indistinguishable from a real
    # count once the PNG has left the screen.
    fragpipe_count = input_count if isinstance(input_count, int) else 0

    # --- Figure 1: how much came in, how much survived filtering
    #
    # A FASTA project has no workbook to count. This used to be the whole
    # of the bar, so every project started from a protein FASTA published a
    # figure reading "Total Uploaded Peptides: 0" beside a non-zero
    # "Validated & Filtered" bar -- which says the peptides downstream came
    # from nowhere. In FASTA mode `peptide.fasta` is a byte copy of the
    # upload, so the two bars being equal is not a fudge: it is the true
    # statement that step 1 dropped nothing.
    total_uploaded = 0
    fragpipe_file = find_fragpipe_export(project_dir)
    if fragpipe_file is not None:
        total_uploaded = count_export_rows(fragpipe_file) or 0
    else:
        total_uploaded = _uploaded_sequences(project_dir)

    pep_file = project_dir / "peptide.fasta"
    validated = _count_fasta(pep_file) or 0

    out["fig1"] = _panel(
        [{"Category": "Total Uploaded Peptides", "Count": total_uploaded},
         {"Category": "Validated & Filtered Peptides", "Count": validated}],
        total_uploaded > 0 or validated > 0)

    # --- Figure 2: peptide length distribution
    lengths = []
    if pep_file.exists():
        try:
            with open(pep_file, "r") as handle:
                lengths = [len(line.strip()) for line in handle
                           if not line.startswith(">")]
        except OSError:
            lengths = []
    if lengths:
        counted = pd.Series(lengths).value_counts().sort_index()
        out["fig2"] = _panel(
            [{"Category": int(k), "Count": int(v)} for k, v in counted.items()],
            True)
    else:
        out["fig2"] = _panel([{"Category": "No data", "Count": 0}], False)

    # --- Figures 3 and 4: MHC binding, over unique peptides
    strong, weak, all_peps = set(), set(), set()
    allele_binding = {}
    # Peptide -> the alleles it binds strongly, for Figure 4. Built here so
    # Figure 4 stops re-parsing both JSONs itself on every widget change.
    sb_alleles_per_pep = {}

    for mhc_dir in ("netmhcpan", "netmhciipan"):
        sb_cut, wb_cut = MHC_CUTOFFS[mhc_dir]
        mhc_file = project_dir / mhc_dir / "netmhc_results.json"
        if not mhc_file.exists():
            continue
        try:
            with open(mhc_file, "r") as handle:
                rows = json.load(handle)
            for row in rows:
                pep = row.get("peptide", "")
                if not pep:
                    continue
                allele = row.get("allele", "Unknown")
                all_peps.add(pep)

                try:
                    rank = float(row.get("rank", 99.9))
                except (TypeError, ValueError):
                    rank = 99.9

                level = str(row.get("level") or "").upper()
                if level not in ("SB", "WB", "NB"):
                    level = "SB" if rank <= sb_cut else "WB" if rank <= wb_cut else "NB"

                tally = allele_binding.setdefault(
                    allele, {"Strong": 0, "Weak": 0, "Non": 0})
                if level == "SB":
                    strong.add(pep)
                    tally["Strong"] += 1
                    sb_alleles_per_pep.setdefault(pep, set()).add(allele)
                elif level == "WB":
                    weak.add(pep)
                    tally["Weak"] += 1
                else:
                    tally["Non"] += 1
        except Exception:
            pass

    if sb_alleles_per_pep:
        pairs = sorted(((pep, len(al)) for pep, al in sb_alleles_per_pep.items()),
                       key=lambda t: t[1])
        out["fig4"] = _panel(
            [{"Peptide": p, "Allele_Count": n} for p, n in pairs], True)
    else:
        out["fig4"] = _panel([{"Peptide": "No data", "Allele_Count": 0}], False)

    unique_strong = len(strong)
    out["fig3"] = _panel([
        {"Category": "Input Peptides", "Count": len(all_peps)},
        {"Category": "Strong Binders", "Count": unique_strong},
        {"Category": "Weak Binders", "Count": len(weak - strong)},
        {"Category": "Non Binders", "Count": len(all_peps - strong - weak)},
    ], bool(all_peps))

    # The three most productive alleles, for the Figure 4 caption. Nothing
    # draws this yet -- it was computed and dropped on the floor in the
    # Streamlit version too -- and it is kept because the target spec puts it
    # in the caption. An empty allele_binding used to produce a frame with no
    # columns at all, and the sort then raised KeyError and took the whole
    # step down before it rendered anything.
    ranked = sorted(allele_binding.items(),
                    key=lambda kv: kv[1]["Strong"], reverse=True)
    out["fig4_alleles"] = [a for a, _ in ranked[:3]] or ["No data"]

    # --- Figure 5: subcellular localization
    loc_counts = {k: 0 for k in ALL_LOCALIZATIONS}
    deeploc_file = project_dir / "deeploc2" / "results.csv"
    if deeploc_file.exists():
        try:
            df = pd.read_csv(deeploc_file)
            if "Localizations" in df.columns:
                for locs in df["Localizations"].dropna():
                    for k in ALL_LOCALIZATIONS[:10]:
                        if k.lower() in str(locs).lower():
                            loc_counts[k] += 1
            if "Membrane types" in df.columns:
                for mems in df["Membrane types"].dropna():
                    for k in ("Peripheral", "Transmembrane", "Lipid anchor",
                              "Soluble"):
                        if k.lower() in str(mems).lower():
                            loc_counts[k] += 1
            if "Signals" in df.columns:
                for sigs in df["Signals"].dropna():
                    text = str(sigs).lower()
                    if "signal peptide" in text or "sp" in text:
                        loc_counts["Signal peptide"] += 1
                    if "nuclear localization signal" in text or "nls" in text:
                        loc_counts["Nuclear localization signal"] += 1
            elif "Signal Peptide" in df.columns:
                for sp in df["Signal Peptide"].dropna():
                    if str(sp).lower() in ("yes", "true", "1"):
                        loc_counts["Signal peptide"] += 1
        except Exception:
            pass

    kept = [(k, v) for k, v in loc_counts.items()
            if v > 0 or k in REQUESTED_LOCALIZATION_BARS]
    kept.sort(key=lambda t: t[1], reverse=True)
    if kept:
        out["fig5"] = _panel([{"Category": k, "Count": v} for k, v in kept],
                             any(v > 0 for _, v in kept))
    else:
        out["fig5"] = _panel([{"Category": "No data", "Count": 0}], False)

    # --- Figure 6: protegenicity
    #
    # THE SCORE, NOT THE CLASS CALL. Vaxign-ML's result has both: a
    # `prediction` column, which is 0 or 1, and a `protegenicity` column,
    # which is the 0-100 score it ranked the proteins by. This figure was
    # built from `prediction` and titled "Antigenic Score", so a bar chart
    # that claimed to be a score was in fact 25 bars of 0 with two of 1 --
    # nothing to compare, nothing to rank, and no sign that the real score
    # was in the same file. `prediction` survives in each record, because
    # it is still what the Protective antigens panel counts.
    #
    # It is also proteins, not peptides: Vaxign-ML is given
    # `inputs/SB_proteins.fasta`. The axis titles in figurespec.py say so
    # now.
    fig6_records = None
    vax_file = find_vaxign_result(project_dir)
    if vax_file is not None:
        try:
            vax_df = pd.read_csv(vax_file, sep="\t")
            if "sample" in vax_df.columns and "prediction" in vax_df.columns:
                scored = ("protegenicity" if "protegenicity" in vax_df.columns
                          else "prediction")
                # Named once. Asking pandas for the same column twice --
                # which is what an older result with no `protegenicity`
                # does -- hands back a DataFrame with two columns of that
                # name, and every lookup on a row then returns a Series.
                wanted = ["sample", "prediction"]
                if scored not in wanted:
                    wanted.append(scored)
                head = vax_df[wanted].head(20)
                fig6_records = [
                    {"Peptide": r["sample"], "prediction": r["prediction"],
                     "Antigenic_Score": r[scored]}
                    for _, r in head.iterrows()] or None
        except Exception:
            fig6_records = None
    if fig6_records:
        out["fig6"] = _panel(fig6_records, True)
    else:
        out["fig6"] = _panel(
            [{"Peptide": "No data", "prediction": 0.0, "Antigenic_Score": 0.0}],
            False)

    vax_count = counts.get("Vaxign", "N/A")
    # None, not 0. Figure 10 reads every bar as a subset of the one above
    # it, so a stage with no number at all must not be drawn as a stage
    # that produced nothing: the funnel went 27 strong binders, 0
    # antigenic, 9 non-allergenic, and nothing comes out of zero. The
    # rest of this module keeps "N/A" and 0 apart; this is where it
    # stopped doing so.
    antigenic_count = vax_count if isinstance(vax_count, int) else None

    # --- Figures 7 and 8: allergenicity, then toxicity
    def _verdicts(path, safe_label):
        total, safe, flagged = 0, 0, 0
        if path.exists():
            try:
                with open(path, "r") as handle:
                    for row in csv.DictReader(handle):
                        total += 1
                        if row.get("Prediction") == safe_label:
                            safe += 1
                        else:
                            flagged += 1
            except Exception:
                pass
        return total, safe, flagged

    alg_file = project_dir / "algpred" / "algpred" / "algpred_results.csv"
    total_alg, non_alg, allergenic = _verdicts(alg_file, "Non-Allergen")
    out["fig7"] = _panel([
        {"Category": "Input (Antigenic Peptides)",
         "Count": total_alg if alg_file.exists() else (antigenic_count or 0)},
        {"Category": "Non-Allergen", "Count": non_alg},
        {"Category": "Allergen", "Count": allergenic},
    ], alg_file.exists())

    tox_file = project_dir / "toxinpred" / "toxinpred" / "toxinpred_results.csv"
    total_tox, non_tox, toxic = _verdicts(tox_file, "Non-Toxin")
    out["fig8"] = _panel([
        {"Category": "Input (Non-Allergens)",
         "Count": total_tox if tox_file.exists() else non_alg},
        {"Category": "Non-Toxic", "Count": non_tox},
        {"Category": "Toxic", "Count": toxic},
    ], tox_file.exists())

    # --- Figure 9: cytokine induction
    safe_file = project_dir / "inputs" / "safe_peptides.fasta"
    total_safe = _count_fasta(safe_file) or 0

    # One pass over the three, in step order. IL-4 had no bar at all: the
    # step ran, the file was written, and Figure 9 reported on the two
    # cytokines either side of it as though the third had not been asked.
    # Distinct identifiers, not rows. IFNEpitope in Scan mode writes one
    # row per sliding WINDOW, with Seq_ID repeating down the file, so
    # counting rows counted windows: six peptides scanned at width 9 gave
    # 23 "inducers" against an input bar of 6. In Predict mode -- and for
    # IL2Pred and IL4Pred, which have no scan mode -- each identifier
    # appears once and this is the same number it always was.
    #
    # The step page's own tally still counts rows, and that is right
    # there: it is describing its own file, which really does have 23.
    counted, totals, ran = {}, {}, {}
    for rel, wanted in CYTOKINE_RESULTS:
        res_file = project_dir / rel
        ran[rel] = res_file.exists()
        inducers, scored = set(), set()
        try:
            with open(res_file, "r") as handle:
                for n, row in enumerate(csv.DictReader(handle)):
                    pred = row.get("Prediction", "").strip().lower()
                    # A row with no identifier at all still counts as one;
                    # falling back to the row number keeps it distinct
                    # rather than merging every such row.
                    identifier = row_id(row) or f"__row{n}"
                    scored.add(identifier)
                    # "inducer" bare: an older IFNEpitope build wrote it,
                    # and projects from it are still opened.
                    if pred == wanted.lower() or (
                            "ifnepitope" in rel and pred == "inducer"):
                        inducers.add(identifier)
        except Exception:
            pass
        counted[rel] = len(inducers)
        totals[rel] = len(scored)

    il2_rel, il4_rel, ifn_rel = (rel for rel, _ in CYTOKINE_RESULTS)
    il2_count = counted[il2_rel]
    il4_count = counted[il4_rel]
    ifn_count = counted[ifn_rel]
    il2_file = project_dir / il2_rel
    ifn_file = project_dir / ifn_rel

    # The denominator has to be a set the three numerators came out of.
    # It was the safe-peptide set, falling back to ToxinPred's non-toxic
    # count -- but the cytokine tools are run on whatever input the user
    # chose, which need not be either. On a real project that gave an
    # input bar of 5 beside IL-2 Inducers 26 and IFN-γ Inducers 10. Where
    # the set was never built, the honest denominator is how many
    # peptides these tools actually scored.
    cytokine_input = (total_safe if safe_file.exists()
                      else (max(totals.values(), default=0) or non_tox))

    out["fig9"] = _panel([
        {"Category": "Input (Non-Toxic Peptides)", "Count": cytokine_input},
        {"Category": "IL-2 Inducers", "Count": il2_count},
        {"Category": "IL-4 Inducers", "Count": il4_count},
        {"Category": "IFN-γ Inducers", "Count": ifn_count},
    ], any(ran.values()))

    # --- Figure 10: the attrition through the whole pipeline
    attrition = [
        ("Filtered Input Peptides", fragpipe_count),
        ("MHC Strong Binders", unique_strong),
        ("Antigenic Peptides", antigenic_count),
        ("Non-Allergenic Peptides", non_alg),
        ("Non-Toxic Peptides", non_tox),
        # The last three are branches off the same non-toxic set rather
        # than a chain: a peptide can induce all three or none, so these
        # do not have to descend. The first five do.
        ("IL-2 Inducers", il2_count),
        ("IL-4 Inducers", il4_count),
        ("IFN-γ Inducers", ifn_count),
    ]
    out["fig10"] = _panel(
        [{"Category": k, "Count": v} for k, v in attrition if v is not None],
        any(v for _, v in attrition if v is not None))

    return out


def cached_load(project_dir, counts):
    """`load`, remembered until one of the result files moves.

    Step 14's ~160 controls each trigger a full Streamlit rerun; without this
    every one of them re-read both NetMHC JSONs before anything could redraw.
    """
    key = ("figure_data", str(project_dir), signature(project_dir),
           tuple(sorted(counts.items(), key=lambda kv: kv[0])))
    return fsinfo.cached(key, lambda: load(project_dir, counts),
                         ttl=float("inf"))


def as_frames(bundle):
    """The records as the DataFrames the Streamlit figures already expect.

    A shim, and deliberately a thin one: the figure code is being rewritten
    against the records, and when it is this goes away.
    """
    frames = {}
    for slug in FIGURE_SLUGS:
        panel = bundle.get(slug)
        if panel is None:
            continue
        frames[slug] = pd.DataFrame(panel["records"])
    frames["fig4_alleles"] = list(bundle.get("fig4_alleles", ["No data"]))
    return frames


def has_data(bundle, slug):
    """Did this figure's tool actually run? See the module docstring."""
    panel = bundle.get(slug)
    return bool(panel and panel["has_data"])
