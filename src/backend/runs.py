"""One analysis, one directory.

The app worked on a single flat `data/` directory, so starting a second
analysis overwrote the first: there was nowhere else for `peptide.fasta` or
`netmhcpan/` to go. A *run* is now a directory of its own, and the home page
picks which one the rest of the app reads and writes.

Nothing is migrated. `data/` itself is still offered as a run -- "the original
run" -- whenever it holds pipeline output, so opening the new UI over an
existing install touches not one byte of anyone's results. New runs are
created under `data/runs/<slug>/`, which cannot be confused with the legacy
run's own output: every pattern in `backend.results` is rooted at the run
directory and reaches at most three segments down (`gibbscluster/*/res/*.ds.out`),
so a sibling under `runs/` never matches.

Progress is read off the disk rather than from a status file. A status file is
one more thing to go stale -- the app already had a run wedged on "running"
after a restart -- whereas the tool registry in `backend.results` already
knows where each of steps 2-12 leaves its output, and whether a file is there
is not a question that can be answered wrongly. Step 1 is the only one that
needs its own check, because its output is an input file rather than a tool
result.
"""

import json
import re
import unicodedata
from datetime import datetime
from pathlib import Path

from backend import results as tool_results

RUNS_SUBDIR = "runs"

#: The sidebar's step labels, in order. The pipeline steps are 1-12; 13 and 14
#: are views over whatever those produced, so they carry no tool key and do not
#: count toward progress. These strings are the values `main.py` compares
#: against in its `step == "..."` chain, so they must stay character-identical.
STEP_LABELS = [
    "1. Upload & Filter",
    "2. NetMHCpan",
    "3. NetMHCIIpan",
    "4. GibbsCluster",
    "5. DeepLoc2",
    "6. DeepTMHMM",
    "7. Vaxign-ML",
    "8. AlgPred",
    "9. ToxinPred",
    "10. IL2Pred",
    "11. IL4Pred",
    "12. IFNEpitope",
    "13. Results",
    "14. Publication Figures",
]

#: step label -> the `backend.results` tool key that proves it ran.
STEP_TOOL_KEY = {
    "2. NetMHCpan": "netmhcpan",
    "3. NetMHCIIpan": "netmhciipan",
    "4. GibbsCluster": "gibbscluster",
    "5. DeepLoc2": "deeploc",
    "6. DeepTMHMM": "deeptmhmm",
    "7. Vaxign-ML": "vaxign",
    "8. AlgPred": "algpred",
    "9. ToxinPred": "toxinpred",
    "10. IL2Pred": "il2pred",
    "11. IL4Pred": "il4pred",
    "12. IFNEpitope": "ifnepitope",
}

#: Steps that count toward "7 of 12".
PIPELINE_STEPS = [s for s in STEP_LABELS if s.startswith(tuple(
    f"{n}." for n in range(1, 13)))]

#: Any one of these means step 1 produced something. Step 1's output is an
#: input to everything downstream rather than a tool result, so it is not in
#: the `backend.results` registry and needs naming here.
_STEP1_MARKERS = (
    "peptide.fasta",
    "master_proteins.fasta",
    "inputs/SB_peptides.fasta",
    "inputs/WB_peptides.fasta",
    "inputs/NB_peptides.fasta",
    "inputs/deeploc_filtered_proteins.fasta",
)

_SLUG_STRIP = re.compile(r"[^a-z0-9]+")


def slugify(label, fallback="run"):
    """A directory-safe name that still reads like what the user typed.

    Accented letters fold to their base ("Tau-Café" -> "tau-cafe") rather than
    vanishing. A letter with no ASCII form at all, such as a Greek one, is
    dropped -- "Tau β-screen" is "tau-screen", not "tau-b-screen", because
    there is no honest single-letter transliteration of β. Separator runs
    collapse, so dropping a character never leaves a double hyphen behind, and
    a label that reduces to nothing falls back rather than producing a
    directory named "" or ".".
    """
    text = unicodedata.normalize("NFKD", str(label or ""))
    text = text.encode("ascii", "ignore").decode("ascii").lower()
    text = _SLUG_STRIP.sub("-", text).strip("-")
    return text[:60] or fallback


class Run:
    """One analysis directory, and what can be read off it."""

    def __init__(self, directory, label=None, legacy=False):
        self.dir = Path(directory)
        self.legacy = legacy
        self._label = label

    # --- identity ---------------------------------------------------------

    @property
    def slug(self):
        return "__legacy__" if self.legacy else self.dir.name

    @property
    def label(self):
        if self._label:
            return self._label
        if self.legacy:
            # Name the original run after whatever was uploaded into it, which
            # is the only description of it that exists.
            cfg = self.dir / "project_config.json"
            if cfg.exists():
                try:
                    with open(cfg) as f:
                        name = json.load(f).get("uploaded_filename")
                    if name:
                        return f"Original run — {Path(name).stem}"
                except Exception:
                    pass
            return "Original run"
        return self.dir.name.replace("-", " ").replace("_", " ").strip() or self.dir.name

    @property
    def created(self):
        """Best available creation time, or None.

        For a new run the directory's own mtime is right. For the legacy run
        the directory is `data/` itself, which is touched whenever any tool
        writes, so its config file is the better witness.
        """
        candidates = []
        if self.legacy:
            cfg = self.dir / "project_config.json"
            if cfg.exists():
                candidates.append(cfg.stat().st_mtime)
        if self.dir.exists():
            candidates.append(self.dir.stat().st_mtime)
        if not candidates:
            return None
        return datetime.fromtimestamp(min(candidates))

    # --- progress ---------------------------------------------------------

    def step1_done(self):
        for rel in _STEP1_MARKERS:
            p = self.dir / rel
            try:
                if p.is_file() and p.stat().st_size > 0:
                    return True
            except OSError:
                continue
        # An upload recorded in the metadata counts even if the FASTA was
        # later moved or renamed by hand.
        data = self.metadata()
        return bool(data.get("upload_and_filter") or data.get("fetch_sequences"))

    def metadata(self):
        """`project_data.json`, or {} -- it is absent until a step records one."""
        p = self.dir / "project_data.json"
        if not p.exists():
            return {}
        try:
            with open(p) as f:
                data = json.load(f)
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def done_steps(self):
        """The set of pipeline step labels whose output is on disk."""
        done = set()
        if self.step1_done():
            done.add("1. Upload & Filter")
        for label, key in STEP_TOOL_KEY.items():
            tool = tool_results.BY_KEY.get(key)
            if tool is None:
                continue
            try:
                if tool.locate(self.dir) is not None:
                    done.add(label)
            except OSError:
                continue
        return done

    def progress(self):
        """(done, total) over the twelve pipeline steps."""
        return len(self.done_steps()), len(PIPELINE_STEPS)

    def status(self):
        """"empty", "in_progress" or "complete"."""
        done, total = self.progress()
        if done == 0:
            return "empty"
        return "complete" if done >= total else "in_progress"

    def next_step(self):
        """The first pipeline step with nothing on disk.

        A finished run has no next step, so it opens on its results instead of
        bouncing the user back to step 1.
        """
        done = self.done_steps()
        for label in PIPELINE_STEPS:
            if label not in done:
                return label
        return "13. Results"

    def has_results(self):
        """Is there anything for the Results and Figures pages to show?"""
        return bool(self.done_steps() - {"1. Upload & Filter"})

    def __repr__(self):
        return f"<Run {self.slug!r} {self.progress()[0]}/{self.progress()[1]}>"


# --- discovery ------------------------------------------------------------

def legacy_run(data_dir):
    """`data/` itself as a run, or None if it holds no pipeline output.

    A fresh install has an empty `data/`, and offering it as a nameless empty
    run alongside the real ones would only be confusing.
    """
    data_dir = Path(data_dir)
    if not data_dir.is_dir():
        return None
    run = Run(data_dir, legacy=True)
    if run.done_steps() or (data_dir / "project_config.json").exists():
        return run
    return None


def list_runs(data_dir):
    """Every run, newest first, with the legacy run last.

    The legacy run sorts last regardless of time: it is the one run that
    predates this UI, so it is history rather than the likely target.
    """
    data_dir = Path(data_dir)
    runs = []
    runs_root = data_dir / RUNS_SUBDIR
    if runs_root.is_dir():
        for child in runs_root.iterdir():
            if child.is_dir() and not child.name.startswith("."):
                runs.append(Run(child))
    runs.sort(key=lambda r: (r.created or datetime.min), reverse=True)

    legacy = legacy_run(data_dir)
    if legacy is not None:
        runs.append(legacy)
    return runs


def find_run(data_dir, slug):
    """The run with this slug, or None. `slug` comes from the UI, so it is
    matched against known runs rather than joined onto a path."""
    if not slug:
        return None
    for run in list_runs(data_dir):
        if run.slug == slug:
            return run
    return None


def create_run(data_dir, label=None):
    """A new, empty run directory.

    The name is the slug of what the user typed, prefixed with the date so the
    directory listing sorts chronologically on its own. A collision gets a
    numeric suffix rather than silently reusing a directory that already has
    results in it.
    """
    data_dir = Path(data_dir)
    runs_root = data_dir / RUNS_SUBDIR
    runs_root.mkdir(parents=True, exist_ok=True)

    stem = f"{datetime.now():%Y-%m-%d}-{slugify(label)}"
    target = runs_root / stem
    n = 2
    while target.exists():
        target = runs_root / f"{stem}-{n}"
        n += 1
    target.mkdir(parents=True)
    return Run(target, label=label or None)


# --- the active run -------------------------------------------------------

#: Where the chosen run's slug lives. Streamlit re-executes the whole script on
#: every interaction, so the active run has to be resolved from session state
#: each time rather than held in a module global.
ACTIVE_KEY = "veda_active_run"
VIEW_KEY = "veda_view"


def _session():
    """Streamlit's session state, or None when running headless.

    Imported lazily and defensively so this module stays importable from a
    test or a script, where there is no script run context and touching
    session state raises.
    """
    try:
        import streamlit as st
        _ = st.session_state  # raises outside a script run
        return st.session_state
    except Exception:
        return None


def data_root():
    """The directory that holds all runs."""
    from config import DATA_DIR
    return Path(DATA_DIR)


def active_run():
    """The run the user opened, or None when on the home page."""
    state = _session()
    if state is None:
        return None
    slug = state.get(ACTIVE_KEY)
    if not slug:
        return None
    run = find_run(data_root(), slug)
    if run is None:
        # The directory was deleted or renamed underneath us; fall back to the
        # home page rather than writing into a path that no longer exists.
        state[ACTIVE_KEY] = None
        return None
    return run


def active_dir():
    """Where the app should read and write right now.

    Falls back to `data/` itself, which is what every path in the app meant
    before runs existed -- so a code path reached without an active run (a
    direct link, or a stale session) behaves exactly as it used to instead of
    raising.
    """
    run = active_run()
    return run.dir if run is not None else data_root()


def set_active(run):
    """Open a run, or pass None to return to the home page."""
    state = _session()
    if state is None:
        return
    state[ACTIVE_KEY] = run.slug if run is not None else None


def current_view():
    """"home" or "pipeline"."""
    state = _session()
    if state is None:
        return "home"
    view = state.get(VIEW_KEY)
    if view not in ("home", "pipeline"):
        view = "home"
    # A pipeline view without a run is not a state the UI can render.
    if view == "pipeline" and active_run() is None:
        return "home"
    return view


def set_view(view):
    state = _session()
    if state is not None:
        state[VIEW_KEY] = view if view in ("home", "pipeline") else "home"


def open_run(run, step=None):
    """Open a run at a given step (default: where it left off)."""
    set_active(run)
    set_view("pipeline")
    state = _session()
    if state is not None:
        state["pipeline_step_radio"] = step or run.next_step()


def go_home():
    set_view("home")
    set_active(None)
