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

from . import config, pipeline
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
        }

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
              help=f"Which {tool} alleles to score against."),
        Param("threads", "slider", "Threads", _threads_default(),
              minimum=1, maximum=os.cpu_count() or 4, step=1,
              help="How many batches run at once."),
        Param("length", "slider", "Peptide max window size", default_window,
              minimum=min_window, maximum=25, step=1,
              help="Sequences longer than this are chopped into sliding "
                   "windows. Shorter sequences are evaluated as they are."),
        Param("batch_size", "int", "Alleles per batch", mhc_runner.BATCH_SIZE,
              minimum=1, maximum=500, step=1,
              help="A command line has a length limit, and the tool is given "
                   "its alleles on it. This is that limit, not a speed dial."),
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
                  help="A FragPipe export needs its sequences fetched from "
                       "UniProt. A protein FASTA already has them."),
            Param("keywords", "alleles", "Species keywords", [],
                  help="Rows whose identifiers mention one of these are "
                       "kept. Leave empty to keep everything."),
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
        min_len=8, length_note="NetMHCIIpan needs at least 8 amino acids",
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
                  minimum=8, maximum=20, step=1),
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
            Param("plot", "bool", "Long output, with per-residue plots", False),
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
        needs_container=True, may_leave_machine=True,
        params=(
            Param("machine", "select", "Where it runs", "cloud",
                  options=(("cloud", "BioLib cloud"),
                           ("local", "This machine, under Docker")),
                  help="Cloud uploads the sequences to BioLib. Local uploads "
                       "nothing but app metadata and takes about 104 minutes "
                       "on CPU, measured."),
            Param("consent", "bool",
                  "I understand these sequences will be uploaded to BioLib",
                  False,
                  help="Asked only for cloud mode, which is the only mode "
                       "that sends sequence data off this machine."),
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
                           ("virus", "Virus"))),
            Param("threads", "slider", "Threads", 15,
                  minimum=1, maximum=max(15, os.cpu_count() or 15), step=1),
            Param("sudo_password", "text", "Sudo password", None, secret=True,
                  help="Only of use when Docker cannot be reached as your "
                       "own user. Adding yourself to the `docker` group "
                       "fixes it for every step and asks nothing again."),
        ),
    ),
)

#: Steps 8-14 are Phase 4. They are absent rather than stubbed: a client that
#: asks for one gets an honest 404 instead of a panel that cannot run.

BY_KEY = {s.key: s for s in ALL}
BY_LABEL = {s.label: s for s in ALL}

#: The ones that actually run something.
RUNNABLE = tuple(s for s in ALL if s.runner is not None)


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

    Order matters. A missing input is said first because it is the reason a
    user can act on without understanding any of the others.
    """
    project_dir = Path(project_dir)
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

    if step.filter_input and (step.min_len or step.max_len):
        report = fasta.length_report(chosen, min_len=step.min_len,
                                     max_len=step.max_len)
        if not report.get("kept"):
            why = f" -- {step.length_note}" if step.length_note else ""
            return (f"None of the {report.get('total', 0)} sequences in "
                    f"{chosen.name} are usable{why}.")

    if step.kind == "mhc" and not params.get("alleles"):
        return "Choose at least one allele."

    # DeepTMHMM is the one step whose gate depends on a parameter: cloud
    # mode needs consent and nothing else, local mode needs Docker and a
    # mountable folder and no consent.
    if step.may_leave_machine and params.get("machine", "cloud") == "cloud":
        if not params.get("consent"):
            return ("Tick the upload box to enable the run: cloud mode sends "
                    "these sequences to BioLib.")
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

    kwargs["output_dir"] = work
    for name, value in values.items():
        kwargs[name] = value
    return kwargs
