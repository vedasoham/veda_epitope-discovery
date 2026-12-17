"""The step registry: what each of the fourteen steps is, said as data.

WHY THIS EXISTS
---------------
In the Streamlit app a step's identity was spread across three places. Steps
6-12 were `ToolStep` records whose behaviour hung off eight Streamlit
rendering hooks; steps 1-5 were hand-written pages with their parameters
inline in `st.slider(...)` calls; and the paths were rebuilt from scratch in
each page. A number like GibbsCluster's default of 5 clusters existed only as
the third argument to a widget.

That worked for one client. It cannot serve two. So every fact a client needs
in order to draw a step -- its inputs, its parameters and their defaults and
ranges, where its output lands, why its Run button is disabled -- is here, as
data, with no reference to any user interface.

WHAT IS NOT HERE
----------------
Rendering, obviously. But also anything about *a run in progress*: that is
`services/jobs.py` and `services/runstatus.py`. This module answers questions
about a step and a folder. It never starts anything.

THE PATHS ARE A CONTRACT
------------------------
A project folder written by the Streamlit app must be readable here and vice
versa, so the layout below is reproduced exactly, including the piece of it
that looks like a mistake:

    <project>/algpred/algpred/algpred_results.csv

The step's working directory is `<project>/<subdir or key>`, and `result_rel`
is relative to *that*, so AlgPred's results really do sit two folders deep
with the same name twice. It is on disk that way in every project anybody has
run. Flattening it here would orphan all of them.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional

from . import config, pipeline, projects
from .services import bindmount, fasta, mhc_runner, step1
from .workers import deeploc_worker, gibbscluster_worker, vaxign_worker

# --- parameters ---------------------------------------------------------------

#: Parameter kinds a client must know how to draw. Deliberately few: every
#: parameter in VEDA is a number in a range, a choice from a list, or a flag.
KINDS = ("slider", "int", "select", "bool", "text", "alleles")


@dataclass(frozen=True)
class Param:
    """One parameter of one step, with everything needed to draw and check it.

    `default` is the value the Streamlit widget had. These are not arbitrary
    -- several were chosen against measured tool behaviour -- so they are
    carried over rather than re-picked, and the ones with a reason have it
    written next to them in the registry below.
    """

    name: str
    kind: str
    label: str
    default: Any
    minimum: Optional[float] = None
    maximum: Optional[float] = None
    step: Optional[float] = None
    #: (value, label) pairs, in the order to offer them. First is the default.
    options: tuple = ()
    help: str = ""
    #: True for a value that must never be logged or echoed back.
    secret: bool = False
    #: `(name, (values...))` -- this parameter only applies when the named
    #: parameter holds one of those values. IFNEpitope's window is a
    #: scan-mode setting, and in predict mode the tool ignores it. A client
    #: hides it; the server pins it to its default, because a window that
    #: quietly took effect in the wrong mode would change the length filter
    #: and therefore which peptides were scored at all.
    shown_when: Optional[tuple] = None
    #: The sentence that disables Run while this parameter is empty, or
    #: None for one that may be left alone. It lives on the parameter
    #: because the parameter is the only thing that knows it is required,
    #: and because the client has to be able to say it too: the parameters
    #: are held in the browser until Run is pressed, so the server is asked
    #: for a step's state without them and cannot judge them itself. One
    #: string, read by `gate_reason` here and by the Run button there.
    required_reason: Optional[str] = None

    def __post_init__(self):
        if self.kind not in KINDS:
            raise ValueError(f"{self.name}: unknown kind {self.kind!r}")

    def describe(self):
        """JSON for the client. `default` for a secret is always None."""
        return {
            "name": self.name,
            "kind": self.kind,
            "label": self.label,
            "default": None if self.secret else self.default,
            "minimum": self.minimum,
            "maximum": self.maximum,
            "step": self.step,
            "options": [{"value": v, "label": l} for v, l in self.options],
            "help": self.help,
            "secret": self.secret,
            "shown_when": ({"name": self.shown_when[0],
                            "values": list(self.shown_when[1])}
                           if self.shown_when else None),
            "required_reason": self.required_reason,
        }

    def applies(self, params):
        """Does this parameter apply, given the others? See `shown_when`."""
        if not self.shown_when:
            return True
        name, values = self.shown_when
        return (params or {}).get(name) in tuple(values)

    def coerce(self, value):
        """The value as the runner wants it, or raise ValueError.

        Clamping rather than rejecting an out-of-range number is deliberate:
        these came from sliders, where the range was unreachable, and a
        client that sends 11 clusters has a bug this should not turn into a
        failed run three minutes later.
        """
        if self.kind == "bool":
            return bool(value)
        if self.kind == "text":
            return None if value in (None, "") else str(value)
        if self.kind == "select":
            allowed = [v for v, _ in self.options]
            if value not in allowed:
                raise ValueError(
                    f"{self.label}: {value!r} is not one of {allowed!r}")
            return value
        if self.kind == "alleles":
            if isinstance(value, str):
                value = [value]
            return [str(a) for a in (value or [])]
        number = float(value)
        if self.minimum is not None:
            number = max(number, float(self.minimum))
        if self.maximum is not None:
            number = min(number, float(self.maximum))
        return int(number) if self.kind in ("int", "slider") and \
            float(self.default) == int(self.default) else number


def _threads_default():
    """min(4, cpus). Four is not a tuning knob -- see the registry note."""
    return min(4, os.cpu_count() or 4)


# --- steps --------------------------------------------------------------------

#: Peptide inputs the cytokine and safety tools offer, best first. One list,
#: because a tool that silently looks at a different set of files than its
#: neighbour is how a run ends up scoring the wrong peptides.
PEPTIDE_CHOICES = (
    "inputs/safe_peptides.fasta", "inputs/vaxign_sb_peptides.fasta",
    "inputs/vaxign_peptides.fasta", "inputs/SB_peptides.fasta",
    "inputs/WB_peptides.fasta", "inputs/NB_peptides.fasta", "peptide.fasta",
)

#: The same, minus the file the two safety steps themselves produce.
#:
#: `inputs/safe_peptides.fasta` is AlgPred's verdict intersected with
#: ToxinPred's, so offering it back to either of them first means a re-run
#: scores the peptides it already cleared: AlgPred on its own output
#: reports every peptide non-allergenic, which is true and useless, and
#: the intersection rebuilt from it shrinks again. The list is ordered
#: best-first and nothing says the input changed under you, so the trap is
#: silent -- it springs on the second run, not the first.
#:
#: services/safety.py already leaves it out of PEPTIDE_SOURCES for exactly
#: this reason. Steps 10, 11 and 12 do want it and keep the full list;
#: test_api_filters.py pins that, and names only those three.
SAFETY_PEPTIDE_CHOICES = tuple(
    c for c in PEPTIDE_CHOICES if c != "inputs/safe_peptides.fasta")

#: The same, for the tools that score whole proteins.
PROTEIN_CHOICES = (
    "inputs/deeploc_filtered_proteins.fasta", "inputs/safe_proteins.fasta",
    "inputs/SB_proteins.fasta", "inputs/WB_proteins.fasta",
    "inputs/NB_proteins.fasta", "master_proteins.fasta",
)


@dataclass(frozen=True)
class Step:
    """One step. See the module docstring for what belongs here."""

    key: str                    #: its name in project_data.json, and its folder
    label: str                  #: "6. DeepTMHMM", as the sidebar writes it
    tool: str                   #: what a button calls it, e.g. "AlgPred 2.0"
    blurb: str                  #: the line under the title
    #: "upload" -- step 1, which has no tool; "mhc" -- the two batched
    #: binding predictors, which report progress; "tool" -- one subprocess,
    #: one result file; "view" -- reads results, runs nothing.
    kind: str = "tool"

    choices: tuple = ()
    fallback: str = ""
    input_label: str = "Select input peptides"
    runner: Optional[Callable] = None
    result_rel: str = ""
    log_rel: str = ""
    result_label: str = "Result CSV"
    subdir: str = ""
    fasta_arg: str = "fasta_file"
    next_step: str = ""

    min_len: Optional[int] = None
    max_len: Optional[int] = None
    #: The name of a parameter whose value *is* the minimum length. Only
    #: IFNEpitope has one: it cannot score a peptide shorter than its scan
    #: window, so the filter has to follow the slider rather than a constant.
    #: See effective_min_len().
    min_len_param: Optional[str] = None
    #: The fewest sequences the tool can actually work with, when more than
    #: one. Two tools of the five need two: see `gate_reason`, which is
    #: where the measurement is written down.
    min_sequences: Optional[int] = None
    length_note: str = ""
    filter_input: bool = True
    extra_files: tuple = ()

    params: tuple = ()
    #: Runs in a container, so the project folder has to be bind-mountable.
    needs_container: bool = False
    #: Sends sequence data off this machine unless told otherwise.
    may_leave_machine: bool = False

    #: (column, value, sentence, provenance key) -- one count over the result
    #: CSV, which is the whole of five of the seven tool reports.
    tally: Optional[tuple] = None

    @property
    def folder_name(self):
        return self.subdir or self.key

    def describe(self):
        """JSON for the client."""
        return {
            "key": self.key,
            "label": self.label,
            "tool": self.tool,
            "blurb": self.blurb,
            "kind": self.kind,
            "input_label": self.input_label,
            "result_label": self.result_label,
            "next_step": self.next_step or None,
            "min_len": self.min_len,
            "max_len": self.max_len,
            "min_len_param": self.min_len_param,
            "length_note": self.length_note or None,
            "filters_input": self.filter_input,
            "needs_container": self.needs_container,
            "may_leave_machine": self.may_leave_machine,
            "params": [p.describe() for p in self.params],
        }


#: Window size and threads, shared by steps 2 and 3 but not identical: class
#: II peptides are longer, so its window starts at 13 rather than 8 and
#: defaults to 15 rather than 9. Using class I's numbers for class II is the
#: kind of mistake that produces a plausible, wrong answer.
def _mhc_params(min_window, default_window, tool):
    return (
        Param("alleles", "alleles", "Alleles", [],
              required_reason="Choose at least one allele.",
              help=f"Which {tool} alleles to score against."),
        Param("threads", "slider", "Threads", _threads_default(),
              minimum=1, maximum=os.cpu_count() or 4, step=1,
              help="How many batches run at once."),
        Param("length", "slider", "Peptide max window size", default_window,
              minimum=min_window, maximum=25, step=1,
              help="Longer sequences are chopped into sliding windows; "
                   "shorter ones pass through."),
        Param("batch_size", "int", "Alleles per batch", mhc_runner.BATCH_SIZE,
              minimum=1, maximum=500, step=1,
              help="A command line's length limit on alleles, not a speed "
                   "dial."),
    )


ALL = (
    Step(
        key="upload", label="1. Upload & Filter", tool="Upload & Filter",
        blurb="Bring in proteins, pick keywords, and write the peptide file "
              "every later step reads.",
        kind="upload",
        input_label="Select input file",
        # Step 1's inputs are whatever has been put in the project folder,
        # so they cannot be a fixed tuple like every other step's. See
        # available_inputs().
        choices=(),
        runner=step1.run, fasta_arg="source_file",
        result_rel="peptide.fasta", result_label="Peptide FASTA",
        log_rel="step1.log", subdir=".",
        filter_input=False,
        next_step="2. NetMHCpan",
        params=(
            Param("mode", "select", "What kind of file", "fragpipe",
                  options=(("fragpipe", "FragPipe export (TSV, XLSX, CSV)"),
                           ("fasta", "Protein FASTA")),
                  help="A FragPipe export needs its sequences fetched "
                       "from UniProt."),
            Param("keywords", "alleles", "Species keywords", [],
                  help="Rows whose identifiers mention one of these are "
                       "kept."),
        ),
    ),
    Step(
        key="netmhcpan", label="2. NetMHCpan", tool="NetMHCpan",
        blurb="Predicts MHC class I binding for each peptide and allele.",
        kind="mhc",
        choices=("peptide.fasta",), fallback="peptide.fasta",
        input_label="Select input peptides",
        runner=mhc_runner.run_batched,
        result_rel="netmhc_results.json", log_rel="NetMHCpan.log",
        result_label="Result JSON", next_step="3. NetMHCIIpan",
        # The tool itself refuses anything shorter.
        min_len=8, length_note="NetMHCpan needs at least 8 amino acids",
        params=_mhc_params(8, 9, "NetMHCpan"),
    ),
    Step(
        key="netmhciipan", label="3. NetMHCIIpan", tool="NetMHCIIpan",
        blurb="Predicts MHC class II binding for each peptide and allele.",
        kind="mhc",
        choices=("peptide.fasta",), fallback="peptide.fasta",
        input_label="Select input peptides",
        runner=mhc_runner.run_batched,
        result_rel="netmhc_results.json", log_rel="NetMHCIIpan.log",
        result_label="Result JSON", next_step="4. GibbsCluster",
        # Nine, not eight. The Streamlit page filtered class I at 8 and
        # class II at 9 -- two different calls, two different numbers -- and
        # this registry had copied class I's number to both. See
        # prepare_input: the filter decides which peptides the tool is given,
        # so one off-by-one here is a row of predictions that should not
        # exist.
        min_len=9, length_note="NetMHCIIpan needs at least 9 amino acids",
        params=_mhc_params(13, 15, "NetMHCIIpan"),
    ),
    Step(
        key="gibbscluster", label="4. GibbsCluster", tool="GibbsCluster",
        blurb="Finds binding motifs among the peptides, and draws them.",
        choices=PEPTIDE_CHOICES, fallback="inputs/SB_peptides.fasta",
        runner=gibbscluster_worker.run,
        fasta_arg="peptide_file",
        result_rel="gibbscluster.log", log_rel="gibbscluster.log",
        result_label="Run log", next_step="5. DeepLoc2",
        filter_input=False,
        params=(
            Param("clusters", "slider", "Number of clusters", 5,
                  minimum=1, maximum=10, step=1,
                  help="How many motif groups to look for."),
            Param("motif_len", "slider", "Motif length", 9,
                  minimum=8, maximum=20, step=1,
                  help="Motif width in amino acids. 9 is the MHC class I "
                       "core."),
        ),
    ),
    Step(
        key="deeploc2", label="5. DeepLoc2", tool="DeepLoc2",
        blurb="Predicts where in the cell each protein ends up.",
        choices=PROTEIN_CHOICES, fallback="master_proteins.fasta",
        input_label="Select input proteins",
        runner=deeploc_worker.run, fasta_arg="fasta_path",
        result_rel="results.csv", log_rel="deeploc2.log",
        result_label="Result CSV", next_step="6. DeepTMHMM",
        filter_input=False,
        params=(
            Param("model", "select", "Model", "Fast",
                  options=(("Fast", "High-throughput (fast)"),
                           ("Accurate", "High-quality (slow)")),
                  help="Accurate is markedly slower and rarely changes the "
                       "localisation call."),
            Param("plot", "bool", "Long output, with per-residue plots", False,
                  help="Adds one plot per sequence. Slow and large for a "
                       "proteome."),
        ),
    ),
    Step(
        key="deeptmhmm", label="6. DeepTMHMM", tool="DeepTMHMM",
        blurb="Predicts transmembrane regions and signal peptides.",
        choices=PROTEIN_CHOICES, fallback="master_proteins.fasta",
        input_label="Select input proteins",
        runner=pipeline.run_deeptmhmm,
        result_rel="deeptmhmm/result.json", log_rel="deeptmhmm/deeptmhmm.log",
        result_label="Result JSON", next_step="7. Vaxign-ML",
        # result.json keeps one call per protein and drops the per-residue
        # detail. The two files below are where that detail lives, and the
        # worker used to delete them the moment it had written result.json.
        # It keeps them now, so the panel says they are there -- otherwise
        # the only way to find out is to open the folder.
        extra_files=(
            ("Transmembrane regions", "deeptmhmm/deeptmhmm/TMRs.gff3"),
            ("Per-residue topology",
             "deeptmhmm/deeptmhmm/predicted_topologies.3line"),
        ),
        needs_container=True, may_leave_machine=True,
        params=(
            Param("machine", "select", "Where it runs", "cloud",
                  options=(("cloud", "BioLib cloud"),
                           ("local", "This machine, under Docker")),
                  help="Cloud uploads sequences to BioLib. Local uploads "
                       "nothing; about 104 CPU minutes."),
            Param("consent", "bool",
                  "I understand these sequences will be uploaded to BioLib",
                  False,
                  # Its own help said "asked only for cloud mode" while it
                  # was drawn in both. Now it is asked only for cloud mode.
                  shown_when=("machine", ("cloud",)),
                  required_reason="Tick the upload box to enable the run: "
                                  "cloud mode sends these sequences to "
                                  "BioLib.",
                  help="Asked only for cloud mode, the only mode that "
                       "sends sequences off-machine."),
        ),
    ),
    Step(
        key="vaxign_ml", label="7. Vaxign-ML", tool="Vaxign-ML",
        blurb="Scores candidate proteins for protective antigenicity.",
        choices=PROTEIN_CHOICES, fallback="master_proteins.fasta",
        input_label="Select input proteins",
        runner=vaxign_worker.run, subdir="vaxign", fasta_arg="fasta_path",
        # Vaxign-ML names its output after its input, and takes whole
        # proteins, so the length filter the other six use does not apply.
        result_rel="{stem}.result.tsv", log_rel="vaxign.log",
        result_label="Result TSV", filter_input=False,
        next_step="8. AlgPred",
        needs_container=True,
        params=(
            Param("organism_type", "select", "Organism type", "g+",
                  options=(("g+", "Gram-positive bacteria"),
                           ("g-", "Gram-negative bacteria"),
                           ("parasite", "Parasite"),
                           ("fungus", "Fungus")),
                  # One line on purpose. The client appends the list of
                  # options to this, which is the part somebody reaching
                  # for the tooltip actually wants; anything longer stands
                  # tall enough to cover the controls above it. What the
                  # eukaryote models are and what they were trained on is
                  # in <VAXIGN_DIR>/eukaryote-training/README.md.
                  help="Select target organism type."),
            Param("threads", "slider", "Threads", 15,
                  minimum=1, maximum=max(15, os.cpu_count() or 15), step=1,
                  help="CPU threads for Vaxign-ML's numeric libraries. "
                       "Past your core count it slows."),
            Param("sudo_password", "text", "Sudo password", None, secret=True,
                  help="Only needed when Docker is unreachable as your "
                       "own user."),
        ),
    ),
    # --- the five Raghava predictors -----------------------------------------
    #
    # One shape, five tools, and the thresholds are theirs rather than ours:
    # every default below is the number the tool ships with, carried over
    # unchanged. Part II section 28.6 records that none of them has been
    # validated against this pipeline's peptide population and that
    # recalibrating them is a research task, not an engineering one. Changing
    # one here would silently change what every later step sees, so they stay
    # as they are until somebody decides otherwise -- and they are in one
    # place, so that decision is a one-line change.
    #
    # All five share the output-path quirk the module docstring opens with:
    # their runners derive both the output directory and the log file from
    # the *input* file's parent, so the filtered copy that `prepare_input`
    # writes into `<project>/<key>/` is what puts the results at
    # `<project>/<key>/<key>/<key>_results.csv`. See run_kwargs.
    Step(
        key="algpred", label="8. AlgPred", tool="AlgPred 2.0",
        blurb="Flags candidates that are likely allergens.",
        choices=SAFETY_PEPTIDE_CHOICES,
        fallback="inputs/vaxign_sb_peptides.fasta",
        runner=pipeline.run_algpred,
        result_rel="algpred/algpred_results.csv", log_rel="algpred/algpred.log",
        next_step="9. ToxinPred",
        min_len=5, length_note="AlgPred needs at least 5 amino acids",
        min_sequences=2,
        params=(
            Param("threshold", "slider", "Threshold", 0.3,
                  minimum=0.1, maximum=1.0, step=0.01,
                  help="Higher is more specific."),
            Param("model", "select", "Model", 2,
                  options=((2, "Hybrid (BLAST+ARPs)"), (1, "AAC (fast)")),
                  help="Hybrid is AAC plus BLAST. AlgPred's own default "
                       "is AAC."),
        ),
        tally=("Prediction", "Non-Allergen",
               "Non-allergenic: {n} of {total} peptides.", "safe_count"),
    ),
    Step(
        key="toxinpred", label="9. ToxinPred", tool="ToxinPred 2.0",
        blurb="Flags candidates that are likely toxic.",
        choices=SAFETY_PEPTIDE_CHOICES,
        fallback="inputs/vaxign_sb_peptides.fasta",
        runner=pipeline.run_toxinpred,
        result_rel="toxinpred/toxinpred_results.csv",
        log_rel="toxinpred/toxinpred.log", next_step="10. IL2Pred",
        min_len=4, length_note="ToxinPred needs at least 4 amino acids",
        min_sequences=2,
        params=(
            Param("threshold", "slider", "Threshold", 0.6,
                  minimum=0.0, maximum=1.0, step=0.01,
                  help="The score is proportional to toxic potential."),
            Param("model", "select", "Model", 1,
                  options=((1, "AAC-based random forest"), (2, "Hybrid")),
                  help="Random forest on composition is ToxinPred's "
                       "default. Hybrid adds motif search."),
        ),
        tally=("Prediction", "Non-Toxin",
               "Non-toxic: {n} of {total} peptides.", "safe_count"),
    ),
    Step(
        key="il2pred", label="10. IL2Pred", tool="IL2Pred",
        blurb="Predicts which peptides induce IL-2.",
        choices=PEPTIDE_CHOICES, fallback="inputs/safe_peptides.fasta",
        runner=pipeline.run_il2pred,
        result_rel="il2pred/il2pred_results.csv", log_rel="il2pred/il2pred.log",
        next_step="11. IL4Pred",
        # The proteins those safe peptides came from, listed so a missing one
        # is visible here rather than three steps later.
        extra_files=(("Safe proteins", "inputs/safe_proteins.fasta"),),
        params=(
            Param("threshold", "slider", "Threshold", 0.38,
                  minimum=0.0, maximum=1.0, step=0.01,
                  help="At or above this is an IL-2 inducer. IL2Pred's "
                       "own default: 0.38."),
            Param("job", "select", "Job type", 1,
                  options=((1, "IL-2 vs non-IL-2"),
                           (2, "IL-2 vs other cytokine"),
                           (3, "IL-2 vs random")),
                  help="What the model was trained against: non-inducers, "
                       "other cytokines, or random sequence."),
            Param("model", "select", "Model", 1,
                  options=((1, "ET"), (2, "Hybrid")),
                  help="ET, an extra-trees classifier, is default. Hybrid "
                       "adds a motif search."),
        ),
        tally=("Prediction", "il2 inducing",
               "IL-2 inducing: {n} of {total} peptides.", "inducer_count"),
    ),
    Step(
        key="il4pred", label="11. IL4Pred", tool="IL4Pred",
        blurb="Predicts which peptides induce IL-4, in a human or mouse host.",
        choices=PEPTIDE_CHOICES, fallback="inputs/safe_peptides.fasta",
        runner=pipeline.run_il4pred,
        result_rel="il4pred/il4pred_results.csv", log_rel="il4pred/il4pred.log",
        next_step="12. IFNEpitope",
        # Not a preference: IL4Pred 2.0 discards the *entire file* if one
        # peptide falls outside this range, so the pre-filter is the
        # difference between a run and no run at all.
        min_len=config.IL4PRED_MIN_LEN, max_len=config.IL4PRED_MAX_LEN,
        length_note=(f"IL4Pred only accepts {config.IL4PRED_MIN_LEN}-"
                     f"{config.IL4PRED_MAX_LEN} amino acids, so this looks "
                     "like whole proteins rather than peptides"),
        params=(
            Param("threshold", "slider", "Threshold", 0.5,
                  minimum=0.0, maximum=1.0, step=0.01,
                  help="At or above this is an IL-4 inducer. IL4Pred's "
                       "own default: 0.5."),
            Param("host", "select", "Host", 1,
                  options=((1, "Human"), (2, "Mouse")),
                  help="Which host's IL-4 response the model was trained "
                       "on. Pick yours."),
            Param("job", "select", "Model", 1,
                  options=((1, "Main"), (2, "Alternate 1"),
                           (3, "Alternate 2")),
                  help="Which trained model scores the peptides. Main is "
                       "the tool's default."),
        ),
        # il4pred2.py writes "IL4-inducing" / "IL4 non-inducing".
        tally=("Prediction", "IL4-inducing",
               "IL-4 inducing: {n} of {total} peptides.", "inducer_count"),
    ),
    Step(
        key="ifnepitope", label="12. IFNEpitope", tool="IFNEpitope",
        blurb="Predicts which epitopes induce interferon gamma.",
        choices=PEPTIDE_CHOICES, fallback="inputs/safe_peptides.fasta",
        runner=pipeline.run_ifnepitope,
        result_rel="ifnepitope/ifnepitope_results.csv",
        log_rel="ifnepitope/ifnepitope.log", next_step="13. Results",
        # The only step whose length filter is a parameter: the tool cannot
        # score a peptide shorter than the window it scans with.
        min_len_param="window",
        length_note="they are shorter than the scan window",
        params=(
            Param("job", "select", "Job type", 1,
                  options=((1, "1: Predict"), (3, "3: Scan")),
                  help="Predict scores whole sequences; Scan slides a "
                       "window, for whole proteins."),
            Param("host", "select", "Host", 1,
                  options=((1, "Human"), (2, "Mouse")),
                  help="Which host's interferon-gamma response the model "
                       "was trained on."),
            Param("threshold", "slider", "Threshold", 0.49,
                  minimum=0.0, maximum=1.0, step=0.01,
                  help="At or above this is an IFN-gamma inducer. "
                       "IFNEpitope's own default: 0.49."),
            Param("window", "slider", "Window length (scan mode)", 8,
                  minimum=8, maximum=20, step=1, shown_when=("job", (3,)),
                  help="Window length for Scan mode, and the minimum "
                       "scorable length."),
        ),
        tally=("Prediction", "IFN-γ inducer",
               "IFN-γ inducing: {n} of {total} epitopes.", "inducer_count"),
    ),
    # --- the two pages that run nothing --------------------------------------
    Step(
        key="results", label="13. Results", tool="Results",
        blurb="Every tool's main results file, collected under one "
              "consistent naming scheme.",
        kind="view", next_step="14. Publication Figures",
    ),
    Step(
        key="figures", label="14. Publication Figures", tool="Figures",
        blurb="Ten figures over the whole pipeline, each sized and "
              "downloadable on its own.",
        kind="view",
    ),
)

BY_KEY = {s.key: s for s in ALL}
BY_LABEL = {s.label: s for s in ALL}

#: The ones that actually run something.
RUNNABLE = tuple(s for s in ALL if s.runner is not None)

#: The five whose runners derive their own output directory and log file
#: from the input file's parent. See prepare_input() and run_kwargs().
RAGHAVA = ("algpred", "toxinpred", "il2pred", "il4pred", "ifnepitope")


def by_key(key):
    """The step, or None. Callers turn None into a 404."""
    return BY_KEY.get(key)


# --- paths --------------------------------------------------------------------

def folder(step, project_dir):
    """The step's working directory inside a project.

    Step 1's is the project folder itself: `peptide.fasta` and
    `master_proteins.fasta` sit at the top, where every later step looks for
    them, and moving them would orphan every existing project.
    """
    if step.folder_name == ".":
        return Path(project_dir)
    return Path(project_dir) / step.folder_name


def status_path(step, project_dir):
    return folder(step, project_dir) / "status.txt"


def stop_path(step, project_dir):
    return folder(step, project_dir) / "STOP"


def log_path(step, project_dir):
    return folder(step, project_dir) / step.log_rel


def result_path(step, project_dir, input_path=None):
    """Where the result lands. Only Vaxign-ML's depends on the input name."""
    rel = step.result_rel
    if "{stem}" in rel:
        if input_path is None:
            raise ValueError(
                f"{step.key}'s result is named after its input, so one has "
                "to be chosen before the path is known")
        rel = rel.format(stem=Path(input_path).stem)
    if step.kind == "upload":
        return Path(project_dir) / rel
    return folder(step, project_dir) / rel


def available_inputs(step, project_dir):
    """The step's candidate inputs that exist, best first.

    Relative names, as the client offers them. The order is the registry's,
    which is the order of preference: a step offered `safe_peptides.fasta`
    should default to it rather than to whatever sorts first.

    Step 1 is the exception and has to be: its input is whatever was
    uploaded or dropped into the project folder, so there is no fixed list
    to filter. It gets everything in the folder with a suffix it accepts.
    """
    project_dir = Path(project_dir)
    if step.kind == "upload":
        return step1.candidates(project_dir)
    return [rel for rel in step.choices if (project_dir / rel).exists()]


def resolve_input(step, project_dir, chosen=None):
    """The input to use, or None when there is nothing to use.

    `chosen` must be one of the step's own choices. Refusing an arbitrary
    path is the point: this value arrives over HTTP, and a step that
    accepted any path would read and write wherever it was pointed.

    None is returned only for step 1, which has no fallback: every other
    step names the file it expects even when it is absent, and that name is
    what its gate message is about. Step 1 has nothing to name until
    something has been uploaded.
    """
    project_dir = Path(project_dir)
    present = available_inputs(step, project_dir)
    if chosen is not None:
        allowed = step.choices if step.kind != "upload" else tuple(present)
        if chosen not in allowed:
            raise ValueError(
                f"{chosen!r} is not one of {step.tool}'s inputs. "
                f"Expected one of: {', '.join(allowed) or 'nothing yet'}")
        return project_dir / chosen
    if present:
        return project_dir / present[0]
    return project_dir / step.fallback if step.fallback else None


def last_input(step, project_dir, metadata=None):
    """The input the last recorded run of this step was actually given.

    `resolve_input` answers a different question -- "which file would a run
    started now be handed" -- and the two part company the moment a user
    picks anything but the first choice. A step run against
    `WB_peptides.fasta` still resolves to `SB_peptides.fasta`, so anything
    that describes a *finished* run from `resolve_input` describes a run
    that never happened.

    Returned as a relative name, matching `available_inputs`, so a client
    can line it up against the list it is offering. None when the step has
    not run, when its record names no input, or when the file it names is
    outside this project -- a project folder that was copied or moved
    carries absolute paths from wherever it was written, and a path
    pointing out of the folder is not one of this step's choices.
    """
    project_dir = Path(project_dir)
    if metadata is None:
        metadata = projects.read_metadata(project_dir)
    entry = (metadata or {}).get(step.key)
    if not isinstance(entry, dict):
        return None
    inputs = entry.get("inputs")
    if not isinstance(inputs, dict):
        return None
    # `source_file` is what the user picked; `input_file` is what the tool
    # was handed, which is the same path whenever nothing was filtered out.
    named = inputs.get("source_file") or inputs.get("input_file")
    if not named:
        return None
    try:
        rel = Path(named).resolve().relative_to(project_dir.resolve())
    except (ValueError, OSError):
        return None
    rel = rel.as_posix()
    return rel if rel in available_inputs(step, project_dir) else None


def last_parameters(step, project_dir, metadata=None):
    """The parameters the last recorded run of this step was given.

    Keyed by the step's own parameter names, so a client can drop them
    straight into its controls. The record holds the full kwargs handed to
    the runner -- paths, the tool's name, how long it took -- and only the
    names this step declares as parameters come back, because everything
    else is either not a control or not the user's.

    Empty when the step has not run. A finished step whose controls show the
    registry defaults is telling the user that the output in front of them
    came from those defaults, which is true only by coincidence: NetMHCpan
    finished with "0 chosen" in its allele box next to a results table built
    from six of them.
    """
    if metadata is None:
        metadata = projects.read_metadata(project_dir)
    entry = (metadata or {}).get(step.key)
    if not isinstance(entry, dict):
        return {}
    recorded = entry.get("parameters")
    if not isinstance(recorded, dict):
        return {}
    return {p.name: recorded[p.name] for p in step.params
            if p.name in recorded}


# --- the input a runner is actually given --------------------------------------

def effective_min_len(step, params=None):
    """The minimum length to filter at, which for one step is a parameter.

    IFNEpitope cannot score a peptide shorter than the window it scans with,
    so its filter follows the slider rather than a constant. Every other
    step's minimum is fixed by the tool.
    """
    if not step.min_len_param:
        return step.min_len
    value = (params or {}).get(step.min_len_param)
    if value is not None:
        return int(value)
    param = next((p for p in step.params if p.name == step.min_len_param),
                 None)
    return int(param.default) if param is not None else step.min_len


def filters_length(step):
    """Does a run of this step filter its input by length first?"""
    return bool(step.filter_input
                and (step.min_len or step.max_len or step.min_len_param))


def prepare_input(step, project_dir, chosen, params=None):
    """The file the runner is actually given. Returns (path, kept, total).

    `kept` and `total` are None when no filtering applies, which is how a
    caller knows there is no count to report.

    WHY THIS WRITES A FILE
    ----------------------
    Two reasons, and both are load-bearing.

    **The tools' own limits.** IL4Pred 2.0 discards the entire file if one
    peptide falls outside 9-22 aa; AlgPred needs 5 aa, ToxinPred 4,
    IFNEpitope its scan window, NetMHCpan 8 and NetMHCIIpan 9. Streamlit
    filtered into the step's folder before every run, and a run that skips
    this does not fail -- it silently scores a different set of peptides, or
    nothing at all.

    **The output paths.** The five Raghava runners derive both their output
    directory and their log file from the input file's *parent*. Handed
    `<project>/inputs/safe_peptides.fasta` they write results into
    `<project>/inputs/algpred/`; handed the filtered copy at
    `<project>/algpred/input_filtered.fasta` they write them where the
    registry says they are. The doubled folder in
    `<project>/algpred/algpred/algpred_results.csv` is exactly this, and
    every project anybody has run has it that way.

    The filtered file is named `input_filtered.fasta`, which is
    `fasta.filter_by_length`'s own default and therefore the name the
    Streamlit app wrote too.

    THE COPY IS MADE EVEN WHEN NOTHING IS FILTERED OUT
    ---------------------------------------------------
    The second reason above is about *placing* the file, and it applies
    whether or not the step has a length rule. This used to key on
    `filters_length`, so the two steps with `filter_input` and no length
    of their own -- IL2Pred and DeepTMHMM -- were handed the original path
    and wrote their output next to it.

    IL2Pred showed what that costs. It ran, it was right, it produced 677
    predictions, and it put them in `<project>/inputs/il2pred/`, where no
    step and no results page looks. Its own folder held nothing but
    `status.txt`, and the panel reported a completed run with no results:
    indistinguishable from a tool that had quietly done nothing.

    So the condition is `filter_input`, and the length rule only decides
    whether anything is dropped on the way.
    """
    chosen = Path(chosen)
    if not step.filter_input:
        return chosen, None, None
    prepared, kept, total = fasta.filter_by_length(
        chosen, folder(step, project_dir),
        min_len=effective_min_len(step, params),
        max_len=step.max_len)
    # No length rule means nothing was dropped. `kept`/`total` are what the
    # panel's "200 of 200 kept" badge is drawn from, and a step that
    # filters nothing has no such number to show -- None is how the caller
    # knows that, so it must not become "677 of 677".
    if not filters_length(step):
        return prepared, None, None
    return prepared, kept, total


# --- parameters ---------------------------------------------------------------

def defaults(step):
    """Every parameter's default. Secrets come back as None."""
    return {p.name: (None if p.secret else p.default) for p in step.params}


def coerce(step, raw):
    """Check and convert a client's parameters. Raises ValueError.

    Unknown names are refused rather than ignored. A typo in a parameter name
    would otherwise run the tool on its default and look like it worked.
    """
    raw = dict(raw or {})
    known = {p.name: p for p in step.params}
    unknown = sorted(set(raw) - set(known))
    if unknown:
        raise ValueError(
            f"{step.tool} has no parameter named {unknown[0]!r}. "
            f"It takes: {', '.join(sorted(known)) or 'none'}")
    out = {}
    for name, param in known.items():
        if name in raw:
            out[name] = param.coerce(raw[name])
        elif not param.secret:
            out[name] = param.default
        else:
            out[name] = None
    return out


# --- gating -------------------------------------------------------------------

def gate_reason(step, project_dir, params=None, *, docker_ok=None,
                input_path=None):
    """Why this step cannot run, in a sentence, or None.

    The same sentence the Run button is disabled with and the one the API
    returns, because they were two sentences once and they drifted. The five
    reasons are the Streamlit `gate()` hook's, unchanged:

    1. the input file is not there yet
    2. nothing in it is in the tool's length range
    3. cloud consent has not been given
    4. Docker is not reachable, for a step that needs it
    5. the folder cannot be bind-mounted into a container

    Plus one the Streamlit hook did not have: a tool that cannot work with
    a single sequence. See `min_sequences` below.

    Order matters. A missing input is said first because it is the reason a
    user can act on without understanding any of the others.

    `params` of None means "not supplied", which is different from an empty
    dict meaning "supplied and empty". The reasons that read a parameter are
    skipped for None, because a parameter nobody passed cannot be judged and
    a guess is wrong by construction: the step-state endpoints ask without
    parameters -- they are held in the browser until Run -- and guessing
    there reported "Choose at least one allele." however many were chosen,
    for ever, on both MHC steps and on DeepTMHMM's consent. The run itself
    passes the real parameters and is still refused.
    """
    project_dir = Path(project_dir)
    given = params is not None
    params = params or {}

    if step.runner is None:
        return None

    chosen = Path(input_path) if input_path else resolve_input(step, project_dir)
    if chosen is None:
        return ("Nothing to work from yet. Upload a FragPipe export or a "
                "protein FASTA, or point this step at one already in the "
                "project folder.")
    if not chosen.exists():
        return (f"{chosen.name} is not in this project yet. Run an earlier "
                "step to produce it, or choose another file.")

    if filters_length(step):
        report = fasta.length_report(
            chosen, min_len=effective_min_len(step, params),
            max_len=step.max_len)
        if not report.get("kept"):
            why = f" -- {step.length_note}" if step.length_note else ""
            return (f"None of the {report.get('total', 0)} sequences in "
                    f"{chosen.name} are usable{why}.")

    # A one-sequence input, for the two tools that cannot take one.
    #
    # MEASURED, NOT ASSUMED. Part I lists this as open against all five
    # Raghava tools -- "these tools build 1-D arrays and fail scikit-learn's
    # 2-D validation" -- and that is true of two of them. Each was run here
    # on a one-peptide FASTA and on a three-peptide one:
    #
    #   AlgPred 2.0   one: ValueError: Expected 2D array, got 1D array
    #   ToxinPred 2.0 one: no output file, no error beyond its banner
    #   IL2Pred       one: fine, 0.55 s, a one-row result
    #   IL4Pred       one: fine
    #   IFNEpitope    fails at one *and* at three, for an unrelated reason:
    #                 its pickled forest predates scikit-learn 1.3 and the
    #                 installed one refuses it. Written up in PORTED.md.
    #
    # So this gates the two that fail and leaves the two that work alone. A
    # guard over all five would refuse two runs that succeed, which is a
    # worse bug than the one it set out to prevent.
    if step.min_sequences:
        usable = (report["kept"] if filters_length(step)
                  else fasta.count_records(chosen))
        if usable < step.min_sequences:
            return (f"{step.tool} cannot run on {usable} sequence"
                    f"{'' if usable == 1 else 's'}: it builds one row of "
                    f"features and the model refuses a single sample. "
                    f"{chosen.name} needs at least {step.min_sequences}.")

    # A required parameter that is still empty -- the alleles, and cloud
    # consent. Only when the caller actually supplied parameters: see the
    # note on `params` at the top of this function. Each sentence belongs to
    # its parameter, so this loop and the Run button in the client read the
    # same string rather than keeping a copy each.
    if given:
        for spec in step.params:
            if (spec.required_reason and spec.applies(params)
                    and not params.get(spec.name)):
                return spec.required_reason

    # Cloud mode runs on BioLib, so Docker and the bind mount below are
    # beside the point -- which is why this returns rather than falling
    # through. Consent is one of the required parameters above.
    if step.may_leave_machine and params.get("machine", "cloud") == "cloud":
        return None

    if step.needs_container:
        if docker_ok is False:
            return "Docker is not available, so this step cannot run."
        problem = bindmount.docker_problem(project_dir)
        if problem:
            return problem

    return None


# --- putting a run together ---------------------------------------------------

def run_kwargs(step, project_dir, params, *, input_path=None):
    """The keyword arguments the step's runner takes.

    One place, because the mapping from a step's parameters to its runner's
    signature is not uniform and never was: the input argument is called
    `fasta_file`, `fasta_path` or `peptide_file` depending on the tool, the
    two MHC steps take a tool name as well, and Vaxign-ML wants an
    `output_dir` the others derive themselves.
    """
    project_dir = Path(project_dir)
    work = folder(step, project_dir)
    chosen = Path(input_path) if input_path else resolve_input(step, project_dir)
    if chosen is None:
        raise ValueError(f"{step.tool} has no input to work from yet.")
    values = coerce(step, params)

    kwargs = {
        step.fasta_arg: chosen,
        "log_file": log_path(step, project_dir),
        "stop_file": stop_path(step, project_dir),
    }

    if step.kind == "mhc":
        # mhc_runner names its input differently again, and needs the tool.
        kwargs.pop(step.fasta_arg)
        kwargs.pop("log_file")
        kwargs.update({
            "tool_name": step.tool,
            "input_fasta": chosen,
            "output_dir": work,
            "alleles": values["alleles"],
            "threads": values["threads"],
            "length": values["length"],
            "batch_size": values["batch_size"],
        })
        return kwargs

    if step.kind == "upload":
        return {"source_file": chosen, "output_dir": project_dir,
                "mode": values["mode"], "keywords": values["keywords"],
                "log_file": kwargs["log_file"],
                "stop_file": kwargs["stop_file"]}

    if step.key == "deeptmhmm":
        # pipeline.run_deeptmhmm derives its own output directory and takes
        # no log file: the worker writes one next to the results.
        return {"fasta_file": chosen, "stop_file": kwargs["stop_file"],
                "machine": values["machine"]}

    if step.key == "vaxign_ml":
        kwargs.update({
            "output_dir": work,
            "organism_type": values["organism_type"],
            "threads": values["threads"],
            "sudo_password": values["sudo_password"] or None,
        })
        return kwargs

    if step.key in RAGHAVA:
        # These five take neither an output directory nor a log file: their
        # runners derive both from the input file's parent, which is why
        # `prepare_input` writes the filtered copy into the step's folder.
        # Passing either would be a TypeError.
        kwargs.pop("log_file")
        for name, param in ((p.name, p) for p in step.params):
            # A parameter that does not apply is sent at its default, not at
            # whatever the client last had on screen. IFNEpitope's window is
            # the one case: in predict mode the tool ignores it, but it is
            # also this step's minimum length, so a stale 20 from a visit to
            # scan mode would filter peptides out of a predict run.
            kwargs[name] = (values[name] if param.applies(values)
                            else param.default)
        return kwargs

    kwargs["output_dir"] = work
    for name, value in values.items():
        kwargs[name] = value
    return kwargs
